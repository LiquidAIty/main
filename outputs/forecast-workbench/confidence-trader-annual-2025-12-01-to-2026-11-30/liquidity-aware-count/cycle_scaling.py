# Entity: Trading
# Relationship: Compares candle and trade capital multiples and verifies Count resets within the same saved original position.

import argparse
from collections import defaultdict
from math import fsum, isclose
from statistics import median, quantiles

from dynamic_policy import FULL_HARVEST, INTEGRATED
from run import ANNUAL, BASE, INPUTS, count_lots, replay, series, write_csv
from trade_risk_reward import CUT, FORECAST, harvest_cycles, trades


def scaling(case,saved,arm,bars,last,group):
    days=[r['session'] for r in bars]
    indexes={day:i for i,day in enumerate(days)}
    ids=set(saved['countAddOrderIds'])
    reduction_ids=defaultdict(list)
    for fill in saved.get('reductions',()):
        reduction_ids[fill['orderId']].append(fill)
    by_trade=[]
    for t,closed in trades(saved).values():
        entry=t['open']
        end=t['closes'][-1]['session'] if closed else last
        opening=fsum(fill['quantity']*fill['price'] for fill in (entry,*t['adds'])
                     if fill['orderId']==entry['orderId'])
        assert opening>0
        timeline=[]
        count_lots(t,ids,bars[indexes[last]]['close'],reduction_ids,timeline=timeline)
        cycles=list(harvest_cycles(timeline,entry['side'],bars[indexes[last]]['close'],last,reduction_ids))
        current={r['time']:r for r in timeline}
        fills={r['session'] for r in t['adds'] if r['orderId'] in ids}
        run=longest=0
        last_state={'native':0.,'count':0.}
        daily=[]
        for day in days[indexes[entry['session']]:indexes[end]+1]:
            last_state=current.get(day,last_state)
            run=run+1 if day in fills else 0
            longest=max(longest,run)
            count=last_state['count']
            native=last_state['native']
            daily.append(dict(candle=day,countAddFilled=day in fills,countPrincipal=count,nativePrincipal=native,
                              countMultiple=count/opening,totalMultiple=(count+native)/opening))
        metadata=dict(study=group,ticker=case['ticker'],bot=case['bot'],arm=arm,
                      originalEntry=entry['session'],side=entry['side'],openingPrincipal=opening,receipt=saved['id'])
        peaks=dict(peakCountMultiple=max(r['count']/opening for r in timeline),
                   peakTotalMultiple=max((r['native']+r['count'])/opening for r in timeline),
                   countAddCandles=len(fills),consecutiveCountAddCandles=longest,
                   closedCountCycles=sum(r['settled'] for r in cycles))
        for i,cycle in enumerate(cycles):
            following=cycles[i+1] if i+1<len(cycles) else None
            cycle['nextCycleStart']=following['cycleStart'] if following else None
            cycle['sessionsUntilNextAdd']=(indexes[following['cycleStart']]-indexes[cycle['cycleEnd']]
                                          if following and cycle['settled'] else None)
        by_trade.append(({**metadata,**peaks},[{**metadata,**row} for row in daily],
                         [{**metadata,**cycle} for cycle in cycles]))
    return by_trade


def summarize(trades_rows,candle_rows):
    grouped=defaultdict(list)
    candles=defaultdict(list)
    for row in trades_rows:
        grouped[row['study'],row['ticker'],row['arm']].append(row)
    for row in candle_rows:
        candles[row['study'],row['ticker'],row['arm']].append(row)
    for key,rows in sorted(grouped.items()):
        days=[r for r in candles[key] if r['countPrincipal']>0]
        active=[r for r in rows if r['countAddCandles']]
        count_multiples=[r['countMultiple'] for r in days]
        peaks=[r['peakCountMultiple'] for r in active]
        yield dict(study=key[0],ticker=key[1],arm=key[2],trades=len(rows),countTrades=len(active),countCandles=len(days),
                   medianCandleCountMultiple=median(count_multiples) if count_multiples else None,
                   p95CandleCountMultiple=quantiles(count_multiples,n=20,method='inclusive')[18] if len(count_multiples)>1 else None,
                   medianTradePeakCountMultiple=median(peaks) if peaks else None,
                   maxTradePeakCountMultiple=max(peaks,default=None),
                   maxTradePeakTotalMultiple=max(r['peakTotalMultiple'] for r in rows),
                   longestConsecutiveCountAddCandles=max(r['consecutiveCountAddCandles'] for r in rows))


def verify_full_harvest(saved):
    reductions={r['orderId'] for r in saved['reductions']}
    decisions={r['orderId']:r for r in saved['permissionDecisions'] if r.get('orderId')}
    for order in reductions:
        r=decisions[order]
        assert r['countExposureTarget']==0 and isclose(r['quantity'],r['zoneCountRoom'])
    return len(reductions)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--cases',nargs='+',default=())
    parser.add_argument('--integrated',action='store_true')
    args=parser.parse_args()
    keys=set(args.cases)
    if not keys and not args.integrated:
        parser.error('Select pilot cases or use --integrated for the full cohort.')
    bundle=replay.read(INPUTS)
    markets={t:replay.read(ANNUAL/'market'/f'{t}-daily.json')['rows'] for t in
             {case['ticker'] for case in bundle['cases'] if replay.eligible(case)}}
    last=bundle['sessions'][-1]
    output,days,cycles=[],[],[]
    confirmations=0
    for case in bundle['cases']:
        if not replay.eligible(case) or not case['fills']:
            continue
        market=markets[case['ticker']]
        chosen=f"{case['ticker']}/{case['bot']}" in keys
        if args.integrated:
            if keys and not chosen:
                continue
            arms=(BASE,INTEGRATED)
        else:
            arms=(BASE,FORECAST,FULL_HARVEST) if chosen else (BASE,)
        for arm in arms:
            saved=replay.read(series(case,arm))
            if arm in (FULL_HARVEST,INTEGRATED):
                confirmations+=verify_full_harvest(saved)
            groups=(('Integrated structural zones',) if args.integrated else
                    ('Archived add-only','Matched pilots') if chosen and arm==BASE else
                    ('Matched pilots',) if chosen else ('Archived add-only',))
            for group in groups:
                for trade,candles,settlements in scaling(case,saved,arm,market,last,group):
                    if group=='Matched pilots' and trade['originalEntry']<CUT:
                        continue
                    output.append(trade)
                    days.extend(candles)
                    cycles.extend(settlements)
    assert confirmations>0
    prefix=(('integrated-outer-zones-pilot' if keys else 'integrated-outer-zones')+'-pyramid'
            if args.integrated else 'pyramid')
    write_csv(f'{prefix}-multiples-by-trade.csv',output)
    write_csv(f'{prefix}-multiples-by-candle.csv',days)
    write_csv(f'{prefix}-multiples-summary.csv',list(summarize(output,days)))
    write_csv(f'{prefix}-cycle-sequences.csv',cycles)
    print(confirmations,'filled full-target reduction orders verified',flush=True)


if __name__=='__main__':
    main()
