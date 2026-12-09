# Entity: Trading
# Relationship: Replays bounded liquidity-aware Count permissions through the saved annual evaluator and records matched trade attribution.

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from datetime import date
import json
from math import fsum
import sys
from time import perf_counter

from zones import ANNUAL, HERE, MARKETS, write_csv
from research_strategy import ARMS, BASE, REJECTION, TOUCH, permissions, research_strategy
import dynamic_policy

STANDARD = ANNUAL/'standardized-kronos-count'
sys.path.insert(0,str(STANDARD))
import replays as standard
from app.python_models.quant_study_policy import principal_balances

replay = standard.replay
CORE_WORKER = replay.worker
INPUTS = STANDARD/'validated-inputs.json.gz'
ZONE_RECORDS = HERE/'zone-event-origins.csv'
CONFIG = HERE/'selected-combination.json'
WORKER = {}


def read_zones():
    markets = defaultdict(dict)
    with ZONE_RECORDS.open(encoding='utf-8',newline='') as stream:
        for row in csv.DictReader(stream):
            key = int(row['side']),row['family'],int(row['horizon'])
            if key[1:] in (TOUCH,REJECTION):
                markets[row['ticker']][row['origin'],*key] = row
    return markets


def current_arms():
    return ARMS + ('boost-touch-ungated',) + (('combined',) if CONFIG.exists() else ())


def definition(arm):
    if arm=='combined':
        return tuple(replay.read(CONFIG)['modes']), True
    if arm=='boost-touch-ungated':
        return ('boost-touch',),False
    return (arm,),True


def series(case,arm):
    folder = STANDARD if arm in (BASE,'7-B','7-C') else HERE
    priority = arm=='reduce-rejection' and case['config']['engine']=='channel_20_10'
    modifier='--original-add-priority' if priority else ''
    return folder/'receipts'/f"{case['ticker']}--{case['bot']}--{arm}{modifier}.json.gz"


def configure(arms=()):
    WORKER['records'] = read_zones()
    bundle = replay.read(INPUTS)
    active=(*current_arms(),*dynamic_policy.DYNAMIC_ARMS)
    bundle.update(studyId='liquidity-aware-count',fitnessWindows={arm:7 for arm in active})
    for ticker in MARKETS:
        count = bundle['profiles'][ticker]['count']
        count.update({arm:count[BASE] for arm in active})
    if set(arms).intersection(dynamic_policy.DYNAMIC_ARMS):
        WORKER['dynamic']=dynamic_policy.load(bundle,integrated=dynamic_policy.INTEGRATED in arms)
    replay.HERE = HERE
    replay.WORKER_INPUTS = bundle
    replay.worker = run_arm


def run_arm(job, *, persist=True):
    from app.python_models import workbench_bots
    import optimization_runs

    index,arm = job
    modes, gated = definition(arm)
    case = replay.WORKER_INPUTS['cases'][index]
    bundle = replay.WORKER_INPUTS
    original_id = bundle['studyId']
    if arm=='reduce-rejection' and case['config']['engine']=='channel_20_10':
        bundle['studyId'] += '-original-add-priority'
    factory, extended = workbench_bots.strategy_for,optimization_runs.extended_result
    reductions, runs = [],[]

    def capture(*args,**kwargs):
        run = extended(*args,**kwargs)
        run['decisions'].extend([d['intradayOrder'] for d in run['decisions'] if d.get('intradayOrder')])
        runs.append(run)
        return run

    callback=None
    if arm in dynamic_policy.DYNAMIC_ARMS:
        dynamic=WORKER['dynamic'][case['ticker']]
        callback=lambda at,held,factor: dynamic_policy.permission(arm,dynamic,at,held,factor)
    workbench_bots.strategy_for = research_strategy(factory,WORKER['records'][case['ticker']],modes,gated,reductions,
                                                     policy=callback,harvest=arm in dynamic_policy.HARVESTS,
                                                     full_harvest=arm in (dynamic_policy.FULL_HARVEST,dynamic_policy.INTEGRATED),
                                                     independent_count=arm==dynamic_policy.INTEGRATED)
    optimization_runs.extended_result = capture
    try:
        result = CORE_WORKER(job,persist=False)
        run, = runs
        result.update(
            reductions=reductions,
            permissionDecisions=[d for d in run['decisions'] if 'zonePermissions' in d],
            tradedNotional=fsum(f['quantity']*f['price'] for f in run['fills']),
        )
        intraday = {d['session']:d['intradayHarvest'] for d in run['decisions'] if 'intradayHarvest' in d}
        if intraday:
            result['intradayHarvest'] = intraday
        if persist:
            replay.write(series(case,arm),result)
        return result
    finally:
        bundle['studyId'] = original_id
        workbench_bots.strategy_for = factory
        optimization_runs.extended_result = extended


def possible_events(ticker, records, arms, count, dynamic=None):
    risks = replay.read(ANNUAL/'research-evidence'/f'{ticker}.json.gz')['events']
    result=defaultdict(list)
    clock={(cutoff,side):record['session'] for (cutoff,side,family,horizon),record in records.items()
           if (family,horizon)==TOUCH}
    if dynamic:
        clock.update({(cutoff,side):r['session'] for cutoff,r in dynamic.items() for side in (-1,1)})
    for (cutoff,side),session in clock.items():
        risk=risks.get(cutoff,{}).get('risk',{})
        both=all(risk.get(model,{}).get('change')==1 for model in ('garch.variance','gjr.variance'))
        immediate=count.get(cutoff,{}).get('d')
        may_add=side<0 or immediate is not None and immediate>0
        for arm in arms:
            base_factor=2. if both else 1.
            if arm in dynamic_policy.DYNAMIC_ARMS:
                gate=dynamic_policy.permission(arm,dynamic,cutoff,side,base_factor)
            else:
                modes,gated=definition(arm)
                gate=permissions(records,cutoff,side,modes,gated,base_factor)
            factors_differ=gate.get('targetMultiplier',base_factor if gate['allowVolatilityBoost'] else 1.)!=base_factor
            adds=may_add and (not gate['allowPyramid'] or factors_differ or abs(gate.get('sizingDelta',0.))>1e-12)
            if adds or gate['allowReversePyramid']:
                result[arm].append((session,side,adds,gate['allowReversePyramid']))
    return result


def overlap(baseline, events, arm):
    if not baseline['countAddOrderIds'] and arm not in (*dynamic_policy.MODULATION[1:],
                                                        dynamic_policy.KRONOS_FRACTION,dynamic_policy.SYSTEM):
        return False
    positions = [(trade,trade['closes'][-1]['session']) for trade in baseline['positions']]
    if baseline['openPosition']:
        positions.append((baseline['openPosition'],'9999'))
    ids=set(baseline['countAddOrderIds'])
    for date,side,adds,reduction in events:
        for trade,closed in positions:
            held_side = 1 if trade['open']['side']=='buy' else -1
            holding=side==held_side and trade['open']['session']<=date<=closed
            has_added=reduction and any(fill['orderId'] in ids and fill['session']<=date for fill in trade['adds'])
            if holding and (adds or has_added):
                return True
    return False


def run_phase(phase, arms, worker_count, label=None, case_keys=()):
    bundle = replay.read(INPUTS)
    records = read_zones()
    dynamic=dynamic_policy.load(bundle) if set(arms).intersection(
        arm for arm in dynamic_policy.DYNAMIC_ARMS if arm!=dynamic_policy.INTEGRATED) else {}
    event_arms=[arm for arm in arms if arm!=dynamic_policy.INTEGRATED]
    events={ticker:possible_events(ticker,records[ticker],event_arms,bundle['profiles'][ticker]['count'][BASE],dynamic.get(ticker))
            for ticker in MARKETS}
    cases = bundle['cases']
    (HERE/'receipts').mkdir(exist_ok=True)
    existing, no_effect, requests = 0,0,{}
    for index,case in enumerate(cases):
        if case_keys and f"{case['ticker']}/{case['bot']}" not in case_keys:
            continue
        if not replay.eligible(case) or not case['fills']:
            continue
        if phase=='winners' and not any(trade['pnl']>0 for trade in case['positions']):
            continue
        baseline = replay.read(series(case,BASE))
        for arm in arms:
            path = series(case,arm)
            if path.exists():
                existing += 1
            elif arm==dynamic_policy.INTEGRATED or overlap(baseline,events[case['ticker']][arm],arm):
                requests.setdefault(index,[]).append(arm)
            else:
                replay.write(path,{**baseline,'arm':arm,'economicReuse':baseline['id'],
                                    'processSeconds':0.,'reductions':[],'permissionDecisions':[]})
                no_effect += 1
    started=perf_counter()
    pending, done = sum(map(len,requests.values())),0
    print(phase,'new',pending,'verified no-overlap reuse',no_effect,'existing',existing,flush=True)
    with ProcessPoolExecutor(max_workers=worker_count,initializer=configure,initargs=(arms,)) as pool:
        tasks={pool.submit(replay.account_batch,index,group):index for index,group in requests.items()}
        for task in as_completed(tasks):
            rows = task.result()
            done += len(rows)
            if done%20<len(rows) or done==pending:
                print(done,'/',pending,rows[-1]['ticker'],rows[-1]['bot'],f'{perf_counter()-started:.1f}s',flush=True)
    (HERE/f'{label or phase}-replays.json').write_text(json.dumps(dict(completed=done,noEffectReuse=no_effect,
                priorReceipts=existing,elapsedSeconds=perf_counter()-started),indent=2),encoding='utf-8')


def count_lots(position, identifiers, final_mark, reduction_ids=(), exposure=None, final_day=None, timeline=None):
    side = 1 if position['open']['side']=='buy' else -1
    book, audited = [],[]
    opening_or_add = [position['open'],*position['adds']]
    all_fills = sorted([*opening_or_add,*position['closes']],key=lambda f:f['id'])
    open_ids = {fill['id'] for fill in opening_or_add}
    principal=peak=principal_days=0.
    previous=date.fromisoformat(position['open']['session'])
    for fill in all_fills:
        units = fill['quantity']
        per_fee = fill['tradeCost']/units
        count_cash=0.
        count_realized=0.
        released_basis=0.
        day=date.fromisoformat(fill['session'])
        principal_days+=principal*(day-previous).days
        previous=day
        if fill['id'] in open_ids:
            lot = dict(session=fill['session'],orderId=fill['orderId'],quantity=units,price=fill['price'],
                       pnl=-fill['tradeCost'],realized=0.,fees=fill['tradeCost'])
            book.append([units,lot,per_fee])
            if fill['orderId'] in identifiers:
                audited.append(lot)
                principal+=units*lot['price']
                peak=max(peak,principal)
                count_cash=-side*units*lot['price']-fill['tradeCost']
        else:
            while units>1e-8:
                index = next(i for i,(_,lot,_) in enumerate(book) if lot['orderId'] in identifiers) if fill['orderId'] in reduction_ids else 0
                available,lot,entry_fee = book[index]
                filled=min(available,units)
                net=filled*(side*(fill['price']-lot['price'])-per_fee)
                lot['pnl'] += net
                lot['realized'] += net-filled*entry_fee
                lot['fees'] += filled*per_fee
                if lot['orderId'] in identifiers:
                    principal-=filled*lot['price']
                    released_basis+=filled*lot['price']
                    count_cash+=filled*(side*fill['price']-per_fee)
                    count_realized+=net-filled*entry_fee
                units -= filled
                if available-filled>1e-8:
                    book[index][0] -= filled
                else:
                    del book[index]
        if timeline is not None:
            native=fsum(units*lot['price'] for units,lot,_ in book if lot['orderId'] not in identifiers)
            count_quantity=fsum(units for units,lot,_ in book if lot['orderId'] in identifiers)
            timeline.append(dict(time=fill['session'],sequence=fill['id'],order=fill['orderId'],
                                 native=native,count=max(0.,principal),countQuantity=count_quantity,
                                 countCashFlow=count_cash,countRealizedPnl=count_realized,releasedBasis=released_basis))
    for quantity,lot,_ in book:
        lot['pnl'] += side*(final_mark-lot['price'])*quantity
    if exposure is not None:
        if final_day is not None:
            principal_days+=principal*(date.fromisoformat(final_day)-previous).days
        exposure.update(peak=peak,dollarDays=principal_days)
    return audited


def bot_entry_fills(position, count_ids=()):
    return [(f['session'],f['side'],f['price'],f['quantity'])
            for f in [position['open'],*position['adds']] if f['orderId'] not in count_ids]


def report(phase,arms,label=None,case_keys=()):
    bundle = replay.read(INPUTS)
    report = standard.module('zone_report_support',ANNUAL/'winning-trade-fitness'/'report.py')
    pairs, account_rows, flips, blocked, fills = [],[],[],[],[]
    markets = {ticker:{b['session']:b['close'] for b in
                       replay.read(ANNUAL/'market'/f'{ticker}-daily.json')['rows']} for ticker in MARKETS}
    curve=defaultdict(list)
    for case in bundle['cases']:
        if case_keys and f"{case['ticker']}/{case['bot']}" not in case_keys:
            continue
        if not replay.eligible(case):
            continue
        ticker,bot=case['ticker'],case['bot']
        if not case['fills']:
            if phase=='full':
                assert not case['positions'] and not case['openPosition'] and case['pnl']==0
                for arm in (BASE,'7-B',*arms):
                    curve[ticker,arm].append([bundle['startingCapital']]*len(bundle['sessions']))
                    account_rows.append(dict(ticker=ticker,bot=bot,arm=arm,receipt='no-original-entry',
                                             originalPnl=0.,pnl=0.,peak=0.,dd=0.,dollarDrawdown=0.,fees=0.,
                                             turnover=0.,countAdds=0,reductions=0,reducedCash=0.,reducedPnl=0.,
                                             reAddFills=0,harvestCycles=0,reAddFees=0.,reAddPrincipal=0.,
                                             accountCountPnl=0.,accountCountRealized=0.,accountCountUnrealized=0.,
                                             accountNativePortionPnl=0.,peakCountPrincipal=0.,
                                             nativeEntryDifferences=0,nativeAdditionalEntryKeys=0))
            continue
        originals = report.positions(case['positions'],case['openPosition'])
        winners = {k:v for k,v in originals.items() if v[1] and v[0]['pnl']>0}
        if phase=='winners' and not winners:
            continue
        reference= replay.read(series(case,BASE))
        prior_positions = report.positions(reference['positions'],reference['openPosition'])
        prices=markets[ticker]
        last_mark=prices[bundle['sessions'][-1]]
        baseline_ids = set(reference['countAddOrderIds'])
        baseline_lots={key:count_lots(trade,baseline_ids,last_mark) for key,(trade,_) in prior_positions.items()}
        for arm in (BASE,'7-B',*arms):
            saved=reference if arm==BASE else replay.read(series(case,arm))
            observed=report.positions(saved['positions'],saved['openPosition'])
            count_ids=set(saved['countAddOrderIds'])
            reductions=saved.get('reductions',[])
            reduction_ids={r['orderId'] for r in reductions}
            readds=cycles=0
            readd_fees=readd_principal=0.
            inventory={}
            for key,(trade,_) in observed.items():
                exposure={}
                attributed=count_lots(trade,count_ids,last_mark,reduction_ids,exposure,bundle['sessions'][-1])
                inventory[key]=attributed,exposure
                trim_ids=[fill['id'] for fill in trade['closes'] if fill['orderId'] in reduction_ids]
                if trim_ids:
                    reentered=[fill for fill in trade['adds'] if fill['orderId'] in count_ids and fill['id']>min(trim_ids)]
                    add_ids=[fill['id'] for fill in reentered]
                    readd_fees+=fsum(fill['tradeCost'] for fill in reentered)
                    readd_principal+=fsum(fill['price']*fill['quantity'] for fill in reentered)
                    readds+=len(add_ids)
                    events=sorted([(identity,True) for identity in trim_ids]+[(identity,False) for identity in add_ids])
                    cycles+=sum(previous and not current for (_,previous),(_,current) in zip(events,events[1:]))
            fills.extend(dict(ticker=ticker,bot=bot,arm=arm,**r) for r in reductions)
            m=saved['metrics']
            count_pnl=fsum(lot['pnl'] for lots,_ in inventory.values() for lot in lots)
            count_realized=fsum(lot['realized'] for lots,_ in inventory.values() for lot in lots)
            native_differences=sum(key not in observed or bot_entry_fills(trade)!=bot_entry_fills(observed[key][0],count_ids)
                                   for key,(trade,_) in originals.items())
            curve[ticker,arm].append([r['equity'] for r in saved['equity']])
            account_rows.append(dict(ticker=ticker,bot=bot,arm=arm,receipt=saved['id'],originalPnl=case['pnl'],
                                     pnl=m['pnl'],peak=m['peak_commitment'],dd=m['drawdown'],
                                     dollarDrawdown=m['dollar_drawdown'],fees=m['fees'],turnover=m['turnover'],
                                     countAdds=sum(fill['orderId'] in count_ids for trade,_ in observed.values()
                                                   for fill in trade['adds']),reductions=len(reductions),
                                     reducedCash=fsum(r['cashValue'] for r in reductions),
                                     reducedPnl=fsum(r['incrementalNet'] for r in reductions),reAddFills=readds,
                                     harvestCycles=cycles,reAddFees=readd_fees,reAddPrincipal=readd_principal,
                                     accountCountPnl=count_pnl,accountCountRealized=count_realized,
                                     accountCountUnrealized=count_pnl-count_realized,
                                     accountNativePortionPnl=m['pnl']-count_pnl,
                                     peakCountPrincipal=max((exposure['peak'] for _,exposure in inventory.values()),default=0.),
                                     nativeEntryDifferences=native_differences,
                                     nativeAdditionalEntryKeys=len(set(observed)-set(originals))))
            disrupted={row['session'] for row in saved.get('permissionDecisions',[])
                       if row.get('zoneSuppressedMultiplier') or row.get('orderStatus')=='count_declined_zone_add'}
            for key,(original,_) in (winners if phase=='winners' else originals).items():
                original_exposure=report.exposure(original,originals[key][1],prices,())
                current=observed.get(key)
                impact=report.exposure(*current,prices,count_ids) if current else None
                pnl=impact['pnl'] if impact else 0.
                peak=impact['peakPrincipal'] if impact else 0.
                attributed,count_exposure=inventory.get(key,([],{}))
                if current:
                    trade=current[0]
                    if reduction_ids:
                        transactions=sorted([trade['open'],*trade['adds'],*trade['closes']],key=lambda f:f['id'])
                        peak=max(peak_amount for _,peak_amount,_ in principal_balances(
                            transactions,count_add_orders=count_ids,reduction_orders=reduction_ids))
                is_win=key in winners
                became_loss=is_win and current is not None and current[1] and pnl<0
                lots = [f for f in current[0]['adds'] if f['orderId'] in count_ids] if current else []
                matched=dict(ticker=ticker,bot=bot,entry=key[0],side=key[1],arm=arm,receipt=saved['id'],
                             originalWinner=is_win,originalPnl=original_exposure['pnl'],pnl=pnl,
                             incrementalPnl=pnl-original_exposure['pnl'],peak=peak,
                             originalPeak=original_exposure['peakPrincipal'],becameLoss=became_loss,
                             nativePortionPnl=pnl-fsum(lot['pnl'] for lot in attributed),
                             countLotPnl=fsum(lot['pnl'] for lot in attributed),
                             countLotRealized=fsum(lot['realized'] for lot in attributed),
                             countLotUnrealized=fsum(lot['pnl']-lot['realized'] for lot in attributed),
                             countLotFees=fsum(lot['fees'] for lot in attributed),
                             countLotPeak=count_exposure.get('peak',0.),
                             countLotDollarDays=count_exposure.get('dollarDays',0.),
                             tradeDrawdown=impact['dollarDrawdown'] if impact else 0.,
                             countAdds=len(lots),countAddedShares=fsum(f['quantity'] for f in lots),
                             countAddedPrincipal=fsum(f['quantity']*f['price'] for f in lots),
                             closed=current[1] if current else False,matched=current is not None)
                pairs.append(matched)
                if became_loss:
                    flips.append({**matched,'tradeId':f'{ticker}/{bot}/{key[0]}/{key[1]}',
                                  'countFills':json.dumps(lots,separators=(',',':'))})
                if arm not in (BASE,'7-B'):
                    active=defaultdict(float)
                    for lot in lots:
                        active[lot['session']]+=lot['quantity']
                    for lot in baseline_lots.get(key,()):
                        retained=min(active[lot['session']],lot['quantity'])
                        active[lot['session']]-=retained
                        prevented=lot['quantity']-retained
                        if prevented>0:
                            blocked.append(dict(ticker=ticker,bot=bot,arm=arm,entry=key[0],
                                                addDate=lot['session'],missedShares=prevented,
                                                contemporaneousPermissionBlock=lot['session'] in disrupted,
                                                baselineNet=lot['pnl']*prevented/lot['quantity']))
    output=label or phase
    write_csv(f'{output}-trade-comparison.csv',pairs)
    write_csv(f'{output}-accounts.csv',account_rows)
    control={(r['ticker'],r['bot'],r['entry'],r['side']):r for r in pairs if r['arm']==BASE and r['matched']}
    summary=[]
    for ticker in MARKETS:
        for arm in (BASE,'7-B',*arms):
            trades=[r for r in pairs if r['ticker']==ticker and r['arm']==arm]
            accounts=[r for r in account_rows if r['ticker']==ticker and r['arm']==arm]
            if not accounts:
                continue
            total=fsum(r['pnl'] for r in accounts)
            peak=fsum(r['peak'] for r in accounts)
            owned_peak=fsum(r['peakCountPrincipal'] for r in accounts)
            owned_pnl=fsum(r['accountCountPnl'] for r in accounts)
            dd,ratio=report.portfolio_drawdown(curve[ticker,arm],bundle['startingCapital'])
            equivalent=[]
            original_flips=[]
            new_flips=0
            for row in trades:
                prior=control.get((ticker,row['bot'],row['entry'],row['side']))
                if prior and prior['becameLoss']:
                    original_flips.append((row,prior['pnl']))
                elif row['becameLoss']:
                    new_flips+=1
                if prior and row['matched'] and max(row['peak'],prior['peak'])>0 and abs(
                        row['peak']-prior['peak'])<=.01*max(row['peak'],prior['peak']):
                    equivalent.append(row['pnl']-prior['pnl'])
            summary.append(dict(ticker=ticker,arm=arm,wins=sum(r['originalWinner'] for r in trades),
                                originalTradePnl=fsum(r['originalPnl'] for r in trades),
                                tradePnl=fsum(r['pnl'] for r in trades),
                                countLotPnl=fsum(r['countLotPnl'] for r in trades),
                                countLotRealized=fsum(r['countLotRealized'] for r in trades),
                                countLotUnrealized=fsum(r['countLotUnrealized'] for r in trades),
                                countLotFees=fsum(r['countLotFees'] for r in trades),
                                countLotPeakSum=fsum(r['countLotPeak'] for r in trades),
                                countLotDollarDays=fsum(r['countLotDollarDays'] for r in trades),
                                accountCountPnl=owned_pnl,accountCountPeakSum=owned_peak,
                                accountCountProfitPerPeakDollar=owned_pnl/owned_peak if owned_peak else None,
                                accountCountRealized=fsum(r['accountCountRealized'] for r in accounts),
                                accountCountUnrealized=fsum(r['accountCountUnrealized'] for r in accounts),
                                accountNativePortionPnl=fsum(r['accountNativePortionPnl'] for r in accounts),
                                nativeEntryDifferences=sum(r['nativeEntryDifferences'] for r in accounts),
                                nativeAdditionalEntryKeys=sum(r['nativeAdditionalEntryKeys'] for r in accounts),
                                previousWinnerFlipCount=len(original_flips),
                                previousWinnerFlipsRecovered=sum(r['closed'] and r['pnl']>=0 for r,_ in original_flips),
                                previousWinnerFlipsStillLoss=sum(r['becameLoss'] for r,_ in original_flips),
                                previousWinnerFlipsUnresolved=sum(not r['closed'] for r,_ in original_flips),
                                previousWinnerFlipPnlChange=fsum(r['pnl']-prior for r,prior in original_flips),
                                newWinnerFlips=new_flips,
                                tradePeak=fsum(r['peak'] for r in trades),
                                maxTradeDrawdown=max(r['tradeDrawdown'] for r in trades),
                                matchedEqualPeakTrades=len(equivalent),equalPeakNetChange=fsum(equivalent),
                                winnersClosedAtLoss=sum(r['becameLoss'] for r in trades),
                                originalAccountPnl=fsum(r['originalPnl'] for r in accounts),
                                accountPnl=total,accountPeak=peak,accountProfitPerPeakDollar=total/peak if peak else None,
                                equityDrawdown=ratio,equityDrawdownDollars=dd,fees=fsum(r['fees'] for r in accounts),
                                countAdds=sum(r['countAdds'] for r in accounts),reductions=sum(r['reductions'] for r in accounts),
                                reAddFills=sum(r['reAddFills'] for r in accounts),
                                harvestCycles=sum(r['harvestCycles'] for r in accounts),
                                reAddFees=fsum(r['reAddFees'] for r in accounts),
                                reAddPrincipal=fsum(r['reAddPrincipal'] for r in accounts),
                                reducedPnl=fsum(r['reducedPnl'] for r in accounts),reducedCash=fsum(r['reducedCash'] for r in accounts),
                                turnover=fsum(r['turnover'] for r in accounts)))
    write_csv(f'{output}-summary.csv',summary)
    for name,rows in (('original-winners-closed-at-loss',flips),('missing-baseline-adds',blocked),
                      ('count-reduction-fills',fills)):
        if rows:
            write_csv(f'{output}-{name}.csv',rows)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('phase',choices=('winners','full'))
    parser.add_argument('--workers',type=int,default=5)
    parser.add_argument('--arms',nargs='+',choices=(*current_arms(),*dynamic_policy.DYNAMIC_ARMS),default=current_arms())
    parser.add_argument('--label')
    parser.add_argument('--cases',nargs='+',default=())
    args=parser.parse_args()
    known={f"{r['ticker']}/{r['bot']}" for r in replay.read(INPUTS)['cases']} if args.cases else set()
    if set(args.cases)-known:
        parser.error(f"Unknown cases: {', '.join(sorted(set(args.cases)-known))}")
    label=args.label or (f'pilot-{args.phase}' if args.cases else None)
    run_phase(args.phase,args.arms,args.workers,label,args.cases)
    report(args.phase,args.arms,label,args.cases)


if __name__=='__main__':
    main()
