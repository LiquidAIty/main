# Entity: Trading
# Relationship: Measures dependence on unusually large trades and invested capital in the matched annual research receipts.

from bisect import bisect_left
from collections import defaultdict
from math import ceil, fsum
from statistics import median

from dynamic_policy import csv_rows
from run import write_csv

PREFIX='integrated-outer-zones'
BUCKETS=('0–10%','10–25%','25–50%','50–75%','75–100%','Above 100% of pre-entry equity')


def num(value):
    return float(value) if value not in ('',None) else None


def quantile(values,q):
    ordered=sorted(values)
    if not ordered:
        return None
    return ordered[ceil(q*len(ordered))-1]


def mean_if(values):
    return median(values) if values else None


def indexes(rows):
    return {(r['ticker'],r['bot'],r['arm'],r['entry'],r['side']):r for r in rows}


def main():
    basis=indexes(csv_rows(f'{PREFIX}-all-trades-ledger.csv'))
    trade_risk=indexes(csv_rows(f'{PREFIX}-matched-trade-risk.csv'))
    curves=csv_rows(f'{PREFIX}-candle-pnl.csv')
    cycles=csv_rows(f'{PREFIX}-count-cycles.csv')
    decisions=csv_rows(f'{PREFIX}-trade-decisions.csv')
    funded_native={(r['ticker'],r['bot'],r['arm'],r['session']) for r in decisions
                   if float(r['nativePrincipalBefore'])>0 or r['entry']==r['session']}
    arms=defaultdict(list)
    deployment=defaultdict(list)
    for key,r in basis.items():
        if r['closed']!='True':
            continue
        merged={**trade_risk[key],**r}
        arms[r['ticker'],r['arm']].append(merged)
        bracket=BUCKETS[bisect_left((.10,.25,.50,.75,1.),float(r['peakFractionOfEntryEquity']))]
        deployment[r['ticker'],r['arm'],bracket].append(merged)
    daily=defaultdict(list)
    for r in curves:
        daily[r['ticker'],r['arm']].append(r)
    settled=defaultdict(list)
    for cycle in cycles:
        if cycle['settled']=='True':
            settled[cycle['ticker'],cycle['arm']].append(float(cycle['countPnl']))
    summary, concentration, buckets = [], [], []
    for (ticker,arm), sample in arms.items():
        candles=daily[ticker,arm]
        funded_count=[r for r in candles if float(r['countPeakPrincipal'])>0]
        funded=[r for r in candles if (ticker,r['bot'],arm,r['session']) in funded_native or float(r['countPeakPrincipal'])>0]
        capital_candles=fsum(float(r['countPeakPrincipal']) for r in candles)
        count_cycles=settled[ticker,arm]
        entry_changes=[float(r['netPnl'])-float(r['originalNet']) for r in sample if num(r['originalNet']) is not None]
        summary.append(dict(ticker=ticker,arm=arm,closedTrades=len(sample),fundedCandles=len(funded),
                            countFundedCandles=len(funded_count),medianPerTrade=median(float(r['netPnl']) for r in sample),
                            medianIncrementalPerMatchedTrade=mean_if(entry_changes),
                            medianCountNetPerTrade=median(float(r['countPnl']) for r in sample),
                            medianNativePerTrade=median(float(r['nativePortionPnl']) for r in sample),
                            medianPnlPerFundedCandle=mean_if([float(r['totalCandle']) for r in funded]),
                            medianIncrementalPerFundedCandle=mean_if([float(r['totalChangeVsOriginal']) for r in funded]),
                            medianCountNetPerCountFundedCandle=mean_if([float(r['countNetCandle']) for r in funded_count]),
                            settledCountCycles=len(count_cycles),
                            percentProfitableCycles=100*sum(x>0 for x in count_cycles)/len(count_cycles) if count_cycles else None,
                            medianPeakTradePrincipal=median(float(r['peakPrincipal']) for r in sample),
                            p95PeakTradePrincipal=quantile([float(r['peakPrincipal']) for r in sample],.95),
                            maxPeakTradePrincipal=max(float(r['peakPrincipal']) for r in sample),
                            maxMarkedAdverseUsd=max(float(r['worstMarkedLoss']) for r in sample),
                            originalWinnersBecameLosses=sum(r['originalWinner']=='True' and float(r['netPnl'])<0 for r in sample),
                            originalLosersMadeWorse=sum(num(r['originalNet']) is not None and
                                float(r['netPnl'])<float(r['originalNet'])<0 for r in sample),
                            countPnlPer1000DollarCandles=1000*fsum(float(r['countNetCandle']) for r in candles)/capital_candles if capital_candles else None))
        for source,column in (('combined','netPnl'),('native','nativePortionPnl'),('incremental Count','countPnl')):
            profits=sorted((float(r[column]) for r in sample if float(r[column])>0),reverse=True)
            gross=fsum(profits)
            net=fsum(float(r[column]) for r in sample)
            for percent in (1,5,10):
                n=ceil(len(profits)*percent/100)
                top=fsum(profits[:n])
                concentration.append(dict(ticker=ticker,arm=arm,profitSource=source,winnerTrades=len(profits),
                                          topPercent=percent,topTradeCount=n,
                                          shareOfPositivePnl=top/gross if gross else None,
                                          shareOfNetPnl=top/net if net>0 else None,
                                          topTradeNet=profits[0] if profits else None))
    for (ticker,arm,bracket),sample in deployment.items():
        buckets.append(dict(ticker=ticker,arm=arm,capitalBucket=bracket,trades=len(sample),
                            profitable=sum(float(r['netPnl'])>0 for r in sample),
                            medianNativePnl=median(float(r['nativePortionPnl']) for r in sample),
                            medianCountPnl=median(float(r['countPnl']) for r in sample),
                            medianCombinedPnl=median(float(r['netPnl']) for r in sample),
                            medianPeakCapital=median(float(r['peakPrincipal']) for r in sample),
                            maxMarkedAdverseUsd=max(float(r['worstMarkedLoss']) for r in sample)))
    for label,rows in (('capital-efficiency-and-consistency',summary),('winner-concentration',concentration),
                      ('capital-commitment-buckets',buckets)):
        write_csv(f'{PREFIX}-{label}.csv',rows)
    print(len(basis),'trade records classified under actual pre-entry account equity',flush=True)


if __name__=='__main__':
    main()
