# Entity: Trading
# Relationship: Tests the chart Harvest OR condition against a re-evaluated Count control using saved cutoff inputs.

import argparse
import csv
from math import isclose

from audit_harvest import capital_timeline, event_rows, financial
from current_zone_harvest import REFERENCE, run_variant, snapshots
import dynamic_policy
import run
from app.python_models.quant_backtests import _read_report
from app.python_models.quant_study_policy import LIQUIDITY_HARVEST_ARMS


CASES = {'GLD': 'ehlers_autolength_cci', 'USO': 'trix_signal'}
CONTROL, TREATMENT = 'current-zone-recomputed-control', 'current-zone-recomputed-harvest'


def market_inputs(ticker, count):
    def number(row, key):
        return float(row[key]) if row[key] else None

    with (run.HERE/'integrated-outer-zones-forecast-origins.csv').open(newline='',encoding='utf-8') as stream:
        saved = {r['origin']:r for r in csv.DictReader(stream) if r['ticker']==ticker}
    result = {}
    for cutoff, score in count.items():
        row = saved[cutoff]
        band = {}
        for side in ('support','resistance'):
            low, high = number(row,side+'Low'), number(row,side+'High')
            band[side] = dict(low=low,high=high) if low is not None and high is not None else None
        result[cutoff] = dict(
            mark=number(row,'mark'),d=score['d'],band=band,atr=number(row,'atr'),
            consensus=number(row,'fitnessWeightedMeanPrice'),
            consensusError=number(row,'consensusErrorBufferAtr'),
            kronosLater=number(row,'kronosLaterContribution'),
            alignedPath=[price for i in range(2,8) if (price := number(row,f'kronosLead{i}Close')) is not None]
            if row['kronosAligned']=='True' else [],
            qualifiedVolatility=number(row,'qualifiedVolatilityMultiplier'),
        )
    return result


def verify_permissions(reference, inputs):
    compared = 0
    for row in reference['permissionDecisions']:
        old = row['zonePermissions']
        side = 1 if row['positionDirection']=='long' else -1
        fresh = dynamic_policy.integrated_permission(inputs[row['cutoff']],side)
        for field in ('positionRelativeCount','baseSizingCount','mark','kronosMultiplier','zoneMultiplier',
                      'targetMultiplier','safeDistanceAtr','effectiveDistanceAtr','consensusDistanceAtr','kronosDistanceAtr'):
            a,b = old.get(field),fresh.get(field)
            if a != b and (a is None or b is None or not isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)):
                raise ValueError(f"Count input differs at {row['cutoff']} for {field}: {a}, {b}")
        if old.get('warningReasons') != ['renewed-target-at-or-below-native']:
            for field in ('warningReasons','allowPyramid','allowReversePyramid'):
                if old[field] != fresh[field]:
                    raise ValueError(f"Count rule differs at {row['cutoff']} for {field}")
        compared += 1
    return compared


def fill_signature(receipt):
    trades = receipt['positions'] + ([receipt['openPosition']] if receipt.get('openPosition') else [])
    return [[(f['session'],f['side'],f['quantity'],f['price'],f['tradeCost'])
             for f in (trade['open'],*trade['adds'],*trade['closes'])] for trade in trades]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('ticker',choices=CASES)
    args = parser.parse_args()
    ticker,bot = args.ticker,CASES[args.ticker]
    run.configure()
    bundle = run.replay.WORKER_INPUTS
    index,case = next((i,c) for i,c in enumerate(bundle['cases']) if (c['ticker'],c['bot'])==(ticker,bot))
    reference = run.replay.read(run.series(case,REFERENCE))
    data = market_inputs(ticker,bundle['profiles'][ticker]['count'][run.BASE])
    print(ticker,'verified archived permission inputs',verify_permissions(reference,data),flush=True)
    scope = _read_report(run.ANNUAL,'scope.json')
    retained,market = snapshots(ticker,scope['feed'],3)
    receipts = {}
    for arm,policy in ((CONTROL,None),(TREATMENT,LIQUIDITY_HARVEST_ARMS['E'])):
        saved = run_variant(index,arm,policy,retained,reference,market_inputs=data)
        if arm==CONTROL:
            if fill_signature(saved)!=fill_signature(reference) or saved['equity']!=reference['equity']:
                raise ValueError(f'{ticker}: regenerated control changed historical fills or equity.')
            print(ticker,'control fills and equity match the prior Count replay',flush=True)
        if any('missing-decision-evidence' in row['zonePermissions'].get('warningReasons',())
               for row in saved['permissionDecisions']):
            raise ValueError(f'{ticker} {arm}: a decision cutoff lacked retained market/forecast evidence.')
        saved['liveEnabled'] = False
        saved['baselineReceipt'] = reference['id']
        run.replay.write(run.series(case,arm),saved)
        receipts[arm] = saved
        print(ticker,arm,saved['realized'],saved['metrics']['pnl'],flush=True)
    rows, events = [], []
    for arm,saved in receipts.items():
        trades,daily,_,fills = capital_timeline(saved,market)
        events.extend(event_rows(saved,arm,fills,receipts[CONTROL],market))
        for period,start in (('full',bundle['sessions'][0]),('late','2026-08-01')):
            rows.append(dict(ticker=ticker,arm=arm,period=period,**financial(saved,trades,daily,start)))
    run.write_csv(f'corrected-harvest-{ticker}-capital.csv',rows)
    if events:
        run.write_csv(f'corrected-harvest-{ticker}-fills.csv',events)


if __name__=='__main__':
    main()
