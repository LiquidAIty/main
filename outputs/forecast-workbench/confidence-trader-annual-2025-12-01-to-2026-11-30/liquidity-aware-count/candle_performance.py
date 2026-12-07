# Entity: Trading
# Relationship: Reconciles each pilot account's daily Count gains, exposure, and native result against unchanged original controls.

import argparse
from collections import defaultdict
from math import fsum, isclose

from dynamic_policy import FULL_HARVEST, INTEGRATED
from run import ANNUAL, BASE, INPUTS, count_lots, replay, series, write_csv
from trade_risk_reward import CUT, FORECAST, trades


def daily(case,saved,arm,bars,last,starting_capital):
    adds=set(saved.get('countAddOrderIds',()))
    reductions={r['orderId'] for r in saved.get('reductions',())}
    quotes={r['session']:r['close'] for r in bars}
    fills=defaultdict(list)
    for trade,_ in trades(saved).values():
        timeline=[]
        count_lots(trade,adds,quotes[last],reductions,timeline=timeline)
        sign=1 if trade['open']['side']=='buy' else -1
        for event in timeline:
            event['signedQuantity']=sign*event['countQuantity']
            fills[event['time']].append(event)
    rows=saved['equity']
    original={r['session']:r['equity'] for r in case['equity']}
    cash=quantity=principal=prior_mark=cumulative=0.
    prior_bot=prior_original=starting_capital
    for day in rows:
        date=day['session']
        peak=principal
        realized=0.
        for f in sorted(fills[date],key=lambda r:r['sequence']):
            cash+=f['countCashFlow']
            quantity=f['signedQuantity']
            principal=f['count']
            peak=max(peak,principal)
            realized+=f['countRealizedPnl']
        mark=cash+quantity*quotes[date]
        change=mark-prior_mark
        cumulative+=change
        total_change=day['equity']-prior_bot
        original_change=original[date]-prior_original
        yield dict(ticker=case['ticker'],bot=case['bot'],arm=arm,session=date,receipt=saved.get('id',case['source']),
                   countNetCandle=change,countRealizedCandle=realized,countChangeUnrealized=change-realized,
                   countCumulative=mark,countPeakPrincipal=peak,countClosingPrincipal=principal,
                   nativePortionCandle=total_change-change,originalBotCandle=original_change,
                   totalCandle=total_change,totalChangeVsOriginal=total_change-original_change)
        prior_mark,prior_bot,prior_original=mark,day['equity'],original[date]
    assert isclose(prior_mark,cumulative,rel_tol=0.,abs_tol=1e-7)


def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[r['ticker'],r['bot'],r['arm'],'Full replay'].append(r)
        if r['session']>=CUT:
            groups[r['ticker'],r['bot'],r['arm'],'After selection cutoff'].append(r)
    for (ticker,bot,arm,period),r in sorted(groups.items()):
        net=fsum(x['countNetCandle'] for x in r)
        peak=max(x['countPeakPrincipal'] for x in r)
        capital_days=fsum(x['countPeakPrincipal'] for x in r)
        wins=[x['countNetCandle'] for x in r if x['countNetCandle']>.005]
        losses=[-x['countNetCandle'] for x in r if x['countNetCandle']<-.005]
        yield dict(ticker=ticker,bot=bot,arm=arm,period=period,candles=len(r),
                   fundedCandles=sum(x['countPeakPrincipal']>0 for x in r),
                   winningCandles=len(wins),losingCandles=len(losses),
                   averageCandleWin=fsum(wins)/len(wins) if wins else None,
                   averageCandleLoss=fsum(losses)/len(losses) if losses else None,
                   worstCandleLoss=max(losses,default=0.),netCountPnl=net,
                   netRealized=fsum(x['countRealizedCandle'] for x in r),
                   changeUnrealized=fsum(x['countChangeUnrealized'] for x in r),
                   peakCountPrincipal=peak,peakPrincipalDollarCandles=capital_days,
                   netPerPeakDollar=net/peak if peak else None,
                   netPer1000DollarCandles=1000*net/capital_days if capital_days else None,
                   nativePortion=fsum(x['nativePortionCandle'] for x in r),
                   originalBot=fsum(x['originalBotCandle'] for x in r),
                   combinedIncrementVsOriginal=fsum(x['totalChangeVsOriginal'] for x in r))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--cases',nargs='+',default=())
    parser.add_argument('--integrated',action='store_true')
    args=parser.parse_args()
    keys=set(args.cases)
    if not keys and not args.integrated:
        parser.error('Select cases for the older pilot, or use --integrated for the full matched cohort.')
    bundle=replay.read(INPUTS)
    rows=[]
    evaluated=0
    for case in bundle['cases']:
        ticker,bot=case['ticker'],case['bot']
        if not replay.eligible(case) or not case['fills'] or keys and f'{ticker}/{bot}' not in keys:
            continue
        bars=replay.read(ANNUAL/'market'/f'{ticker}-daily.json')['rows']
        evaluated+=1
        arms=('original',BASE,INTEGRATED) if args.integrated else (BASE,FORECAST,FULL_HARVEST)
        for arm in arms:
            saved=case if arm=='original' else replay.read(series(case,arm))
            compare=list(daily(case,saved,arm,bars,bundle['sessions'][-1],bundle['startingCapital']))
            assert len(compare)==len(bundle['sessions'])
            rows.extend(compare)
    assert (not keys or evaluated==len(keys)) and len(rows)==evaluated*3*len(bundle['sessions'])
    prefix=('integrated-outer-zones-pilot' if keys else 'integrated-outer-zones') if args.integrated else 'matched-pilot'
    write_csv(f'{prefix}-candle-pnl.csv',rows)
    write_csv(f'{prefix}-candle-efficiency.csv',list(summarize(rows)))
    print(len(rows),'reconciled candle rows',flush=True)


if __name__=='__main__':
    main()
