# Entity: Trading
# Relationship: Uses matched, separately identified annual replay variants to measure individual Count inputs and sizing factors.

from concurrent.futures import ProcessPoolExecutor, as_completed
from itertools import product
from json import loads
from time import perf_counter

import dynamic_policy as policy
import run
from dynamic_forecasts import DirectionalFitness, KRONOS, read_price

REFERENCE = policy.INTEGRATED
VARIANTS = ('without-historical-analogue', 'without-hmm', 'unit-kronos-factor',
            'unit-volatility-factor', 'unit-zone-factor', 'without-critical-zone-harvest')
ROSTERS = {'without-historical-analogue': 'analogue.direction', 'without-hmm': 'hmm.direction'}
PREFIX = 'attribution-'
CASES = ('SPY/kaufman_gap_momentum', 'GLD/ehlers_autolength_cci', 'USO/trix_signal')
CRITICAL_ZONE_REASONS = {'observed-zone-proximity', 'near-zone-and-consensus-contact'}
ORIGINAL_PERMISSION = policy.integrated_permission


def init():
    run.configure((REFERENCE,))
    bundle = run.replay.WORKER_INPUTS
    for name in VARIANTS:
        arm = PREFIX+name
        bundle['fitnessWindows'][arm] = 7
        for ticker in run.MARKETS:
            count = bundle['profiles'][ticker]['count']
            count[arm] = count[run.BASE]


def directional_subset(ticker, rows, model):
    bundle = run.replay.WORKER_INPUTS
    evidence = run.replay.read(run.ANNUAL/'research-evidence'/f'{ticker}.json.gz')
    votes = {at:event['votes'] for at,event in evidence['events'].items()}
    paths = read_price(ticker,KRONOS,set(rows),votes)
    fits = DirectionalFitness(evidence, bundle['retainedDirectional'], bundle['sessions'][0], bundle['policy'])
    saved = {r['origin']:r for r in policy.csv_rows('kronos-equal-fraction-origins.csv') if r['ticker']==ticker}
    result={}
    for at,row in rows.items():
        fitness=fits.observe(at)[model]
        vote=votes.get(at,{}).get(model,{}).get('1')
        removed=(fitness or 0.)*(vote or 0.)
        k=saved[at]
        remaining=float(k['otherModelsCount'] or 0.)-removed
        immediate=float(k['kronosVote'] or 0.)
        kronos_fit=float(k['kronosFit'] or 0.)
        aligned=remaining*immediate>0 and bool(k['kronosFit'])
        later=loads(k['laterVotes'] or '{}')
        direction=row['d']-removed if row['d'] is not None else None
        later_prices=paths.get(at,{}).get('path',[])[1:7]
        result[at]={**row,'d':direction,'kronosLater':kronos_fit*sum(later.values())/7 if aligned else 0.,
                    'alignedPath':[price for price in later_prices if price is not None] if aligned else []}
    return result


def changed_permission(row, side, name):
    if name == 'unit-kronos-factor':
        return ORIGINAL_PERMISSION({**row,'kronosLater':0.},side)
    if name == 'unit-volatility-factor':
        return ORIGINAL_PERMISSION({**row,'qualifiedVolatility':1.},side)
    result=ORIGINAL_PERMISSION(row,side)
    if name=='unit-zone-factor' and result['zoneMultiplier']>0:
        result['zoneMultiplier']=1.
    if name=='without-critical-zone-harvest':
        reasons=result['warningReasons']
        if CRITICAL_ZONE_REASONS.intersection(reasons):
            result['allowReversePyramid']=any(reason not in CRITICAL_ZONE_REASONS for reason in reasons)
            result['warningReasons']=[reason for reason in reasons if reason not in CRITICAL_ZONE_REASONS]
    return result


def replay_variant(index,name):
    bundle=run.replay.WORKER_INPUTS
    case=bundle['cases'][index]
    ticker=case['ticker']
    arm=PREFIX+name
    receipt=run.series(case,arm)
    if receipt.exists():
        return run.replay.read(receipt)
    original=run.WORKER['dynamic'][ticker]
    arms, harvests = policy.DYNAMIC_ARMS, policy.HARVESTS
    policy.DYNAMIC_ARMS=(*arms,arm)
    policy.HARVESTS=(*harvests,arm)
    policy.INTEGRATED=arm
    policy.integrated_permission=lambda row,side: changed_permission(row,side,name)
    try:
        if name in ROSTERS:
            run.WORKER['dynamic'][ticker]=directional_subset(ticker,original,ROSTERS[name])
        return run.run_arm((index,arm))
    finally:
        run.WORKER['dynamic'][ticker]=original
        policy.integrated_permission=ORIGINAL_PERMISSION
        policy.DYNAMIC_ARMS,policy.HARVESTS,policy.INTEGRATED=arms,harvests,REFERENCE


def main():
    bundle=run.replay.read(run.INPUTS)
    cases={f"{case['ticker']}/{case['bot']}":(i,case) for i,case in enumerate(bundle['cases'])}
    selected=[cases[key] for key in CASES]
    controls={(case['ticker'],case['bot']):run.replay.read(run.series(case,REFERENCE)) for _,case in selected}
    started=perf_counter()
    completed=[]
    def capture(row):
        control=controls[row['ticker'],row['bot']]
        m, base = row['metrics'], control['metrics']
        completed.append(dict(ticker=row['ticker'],bot=row['bot'],variant=row['arm'],receipt=row['id'],
                              controlReceipt=control['id'],netPnl=m['pnl'],pnlChange=m['pnl']-base['pnl'],
                              peakPrincipal=m['peak_commitment'],peakChange=m['peak_commitment']-base['peak_commitment'],
                              dollarDrawdown=m['dollar_drawdown'],drawdownChange=m['dollar_drawdown']-base['dollar_drawdown'],
                              capitalEfficiency=m['pnl']/m['peak_commitment'] if m['peak_commitment'] else None,
                              countAddOrders=len(row['countAddOrderIds']),harvestFills=len(row['reductions']),
                              fees=m['fees'],cashMinimum=m['minimum_cash']))
    pending=[]
    for (index,case),name in product(selected,VARIANTS):
        receipt=run.series(case,PREFIX+name)
        if receipt.exists():
            capture(run.replay.read(receipt))
        else:
            pending.append((index,name))
    print(len(completed),'saved variants reused;',len(pending),'to evaluate',flush=True)
    if pending:
        with ProcessPoolExecutor(max_workers=min(6,len(pending)),initializer=init) as pool:
            tasks=[pool.submit(replay_variant,*request) for request in pending]
            for task in as_completed(tasks):
                capture(task.result())
    run.write_csv('integrated-outer-zones-matched-attribution-replays.csv',sorted(completed,key=lambda r:(r['ticker'],r['variant'])))
    print(f'{len(completed)} matched variants in {perf_counter()-started:.1f}s',flush=True)


if __name__=='__main__':
    main()
