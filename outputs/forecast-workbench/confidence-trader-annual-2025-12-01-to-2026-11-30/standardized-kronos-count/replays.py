# Entity: Trading
# Relationship: Replays only distinct Kronos sizing arms through the existing annual evaluator and accounts for the same saved winning trades.

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from math import fsum
from statistics import median
from time import perf_counter

from prepare import ARMS, FITS, HERE, KRONOS, MARKETS, ROOT, SOURCE, module, replay, save_csv


BUNDLE = None
EXISTING_ARMS = {'prior-OFF': 'fixed', 'prior-7': '7'}


def configure():
    replay.HERE = HERE


def local_path(case, arm):
    return HERE/'receipts'/f"{case['ticker']}--{case['bot']}--{arm}.json.gz"


def verified_path(case, arm):
    previous = EXISTING_ARMS.get(arm)
    if arm=='off-B' and BUNDLE['equivalentBaseline'][case['ticker']]:
        previous = 'fixed'
    if previous is not None:
        path = SOURCE/'receipts'/f"{case['ticker']}--{case['bot']}--{previous}.json.gz"
        if case['fills'] and not path.is_file():
            raise FileNotFoundError(path)
        return path
    return local_path(case,arm)


def run_cases(phase, workers):
    cases = BUNDLE['cases']
    (HERE/'receipts').mkdir(exist_ok=True)
    todo = {}
    reused = 0
    for i,case in enumerate(cases):
        if not case['fills'] or not replay.eligible(case):
            continue
        winners = any(position['pnl']>0 for position in case['positions'])
        if phase=='winners' and not winners:
            continue
        for arm in ARMS:
            if verified_path(case,arm).is_file():
                reused += 1
            else:
                todo.setdefault(i,[]).append(arm)
    count = sum(map(len,todo.values()))
    done = 0
    failures = []
    started=perf_counter()
    print(phase,'pending replays',count,'existing receipts',reused,flush=True)
    with ProcessPoolExecutor(max_workers=workers,initializer=configure) as pool:
        futures={pool.submit(replay.account_batch,i,arms): (i,arms) for i,arms in todo.items()}
        for future in as_completed(futures):
            try:
                for row in future.result():
                    done+=1
                    if done<=5 or done%25==0 or done==count:
                        print(done,'/',count,row['ticker'],row['bot'],row['arm'],
                              f'{perf_counter()-started:.1f}s',flush=True)
            except Exception as error:
                index,arms=futures[future]
                case=cases[index]
                failures.append([case['ticker'],case['bot'],arms,repr(error)])
                print('FAILED',failures[-1],flush=True)
    (HERE/f'{phase}-run.json').write_text(json.dumps(dict(completed=done,reused=reused,failures=failures,
                                                         elapsedSeconds=perf_counter()-started),indent=2)+'\n',encoding='utf-8')
    if failures:
        raise RuntimeError(f'{len(failures)} account groups have replay failures.')


def winner_report(report):
    prices={ticker:{b['session']:b['close'] for b in replay.read(ROOT/'market'/f'{ticker}-daily.json')['rows']
                    if b['session'] in BUNDLE['sessions']} for ticker in MARKETS}
    records=[]
    common=defaultdict(dict)
    for case in BUNDLE['cases']:
        wins=[trade for trade in case['positions'] if trade['pnl']>0]
        if not wins or not replay.eligible(case):
            continue
        ticker,bot=case['ticker'],case['bot']
        for arm in ('original',*EXISTING_ARMS,*ARMS):
            saved=case if arm=='original' else replay.read(verified_path(case,arm))
            by_entry=report.positions(saved['positions'],saved['openPosition'])
            for original in wins:
                key=report.entry_key(original)
                record=dict(ticker=ticker,bot=bot,entry=key[0],side=key[1],arm=arm,
                            originalPnl=original['pnl'],source=case['source'],
                            replayId=case['source'] if arm=='original' else saved['id'],
                            included=key in by_entry,pnl=0.,additionalPnl=-original['pnl'],
                            peak=0.,tradeDrawdown=None,closedAtLoss=False,adds=0,addPrincipal=0.,addSizes='[]')
                if key in by_entry:
                    trade,closed=by_entry[key]
                    actual=report.exposure(trade,closed,prices[ticker],saved.get('countAddOrderIds',()))
                    record.update(pnl=actual['pnl'],additionalPnl=actual['pnl']-original['pnl'],
                                  peak=actual['peakPrincipal'],tradeDrawdown=actual['dollarDrawdown'],
                                  closedAtLoss=closed and actual['pnl']<0,adds=actual['countAdds'],
                                  addPrincipal=actual['countPrincipal'],addSizes=actual['allAddSizes'])
                records.append(record)
                common[ticker,bot,*key][arm]=record
    assert len(common)==906 and all(len(v)==1+len(EXISTING_ARMS)+len(ARMS) for v in common.values())
    results=[]
    for ticker in MARKETS:
        market=[r for r in records if r['ticker']==ticker]
        original_peak=fsum(r['peak'] for r in market if r['arm']=='original')
        for arm in ('original',*EXISTING_ARMS,*ARMS):
            group=[r for r in market if r['arm']==arm]
            pnl=fsum(r['pnl'] for r in group)
            peak=fsum(r['peak'] for r in group)
            results.append(dict(ticker=ticker,arm=arm,originalWinnerCount=len(group),
                                missedEntries=sum(not r['included'] for r in group),pnl=pnl,
                                increase=fsum(r['additionalPnl'] for r in group),peak=peak,
                                additionalPeak=peak-original_peak,
                                profitPerPeakDollar=pnl/peak if peak else None,
                                worstTradeDrawdown=max((r['tradeDrawdown'] for r in group if r['tradeDrawdown'] is not None),default=0.),
                                winnersClosedAtLoss=sum(r['closedAtLoss'] for r in group),countAdds=sum(r['adds'] for r in group),
                                addedPrincipal=fsum(r['addPrincipal'] for r in group)))
    paired=[]
    for ticker in MARKETS:
        for window in FITS:
            chosen=[v for key,v in common.items() if key[0]==ticker]
            similar=[]
            for record in chosen:
                peaks=[record[f'{window}-{mode}']['peak'] for mode in 'ABC']
                if min(peaks)>0 and max(peaks)-min(peaks)<=.01*max(peaks):
                    similar.append(record)
            for method in ('A','C'):
                changes=[r[f'{window}-{method}']['pnl']-r[f'{window}-B']['pnl'] for r in similar]
                paired.append(dict(ticker=ticker,fitness=window,arm=method,comparedWith='B',
                                   comparableWinningTrades=len(similar),profitChange=fsum(changes),
                                   medianChange=median(changes) if changes else None))
    save_csv('winners-with-equal-peak.csv',paired)
    save_csv('original-winning-trades.csv',records)
    save_csv('winning-summary.csv',results)
    return results


def full_report(report):
    report.HERE=HERE
    report.ARMS=ARMS
    report.completed_path=verified_path
    report.budgets=lambda _bundle: budget_rows()
    report.write_report=render
    report.main()
    loser_cohort()


def loser_cohort():
    import csv

    with (HERE/'full-trade-cohort.csv').open(encoding='utf-8-sig',newline='') as stream:
        losses=[row for row in csv.DictReader(stream)
                if row['originalClosed']=='True' and float(row['originalPnl'])<0]
    output=[]
    for ticker in MARKETS:
        for arm in ARMS:
            cohort=[row for row in losses if row['ticker']==ticker and row['arm']==arm]
            closed_loss=fsum(float(row['originalPnl']) for row in cohort)
            replayed=fsum(float(row['pnl']) if row['status']=='observed' else 0. for row in cohort)
            matched=[row for row in cohort if row['status']=='observed']
            output.append(dict(ticker=ticker,arm=arm,originalClosedLosers=len(cohort),
                               missedEntries=sum(row['status']!='observed' for row in cohort),
                               originalPnl=closed_loss,replayedPnl=replayed,change=replayed-closed_loss,
                               originalLosersMadeWorse=sum(float(row['pnl'])<float(row['originalPnl'])-.005 for row in matched),
                               countAdds=sum(int(row['countAdds']) for row in matched),
                               addedPrincipal=fsum(float(row['countPrincipal']) for row in matched)))
    save_csv('original-loser-cohort.csv',output)


def budget_rows():
    timings = replay.read(ROOT/'volatility-sensitivity'/'model-audit.json')['rows']
    median_seconds = {row['model']:row['secondsP50'] for row in timings
                      if row['ticker']=='Pooled' and row['lead']==1 and row.get('secondsP50') is not None}
    prefix = replay.read(HERE/'kronos-prefix.json')['pairedOrigins']
    warm_single = median(row['runs'][0]['seconds'] for row in prefix[1:])
    warm_seven = median(row['runs'][1]['seconds'] for row in prefix[1:])
    other = fsum(median_seconds[model] for model in BUNDLE['retainedDirectional'] if model!=KRONOS)
    vol = fsum(median_seconds[model] for model in BUNDLE['volatility'])
    rows=[]
    for arm in ARMS:
        fitted=arm.startswith('7')
        initialization = 7*(other+warm_single) if fitted else 0.
        scoring = 21*(other+vol+median_seconds[KRONOS])
        rows.append(dict(arm=arm,scoredSessions=21,scoredRequests=378,directionalInitialization=112 if fitted else 0,
                         totalCachedVolatility=490 if fitted else 378,
                         projectedKronosCandlesDuringInitialization=7 if fitted else 0,
                         earlierKronosPathRequestsRemoved=6 if fitted else 0,
                         unchangedVolatilityColdInitialization=60,
                         estimatedSerialMinutes=(scoring+initialization)/60,
                         estimatedInitMinutes=initialization/60.,
                         warmLocalKronosOneCandleSeconds=warm_single,warmLocalKronosSevenCandleSeconds=warm_seven))
    return rows


def render(bundle, summary, forecasts, original_rows, exclusions):
    import csv

    peaks = defaultdict(float)
    for row in original_rows:
        key = row['ticker'],row['bot']
        peaks[key] = max(peaks[key],row['peakPrincipal'])
    original_capital = {ticker:fsum(p for (t,_),p in peaks.items() if t==ticker) for ticker in MARKETS}
    with (HERE/'full-accounts.csv').open(encoding='utf-8-sig',newline='') as stream:
        accounts=list(csv.DictReader(stream))
    qualification=[]
    for ticker in MARKETS:
        for arm in ARMS:
            cohort=[r for r in accounts if r['ticker']==ticker and r['arm']==arm]
            profitable=[r for r in cohort if float(r['originalPnl'])>0]
            qualification.append(dict(ticker=ticker,arm=arm,originalProfitPositive=len(profitable),
                                      matchedOriginalProfitGatePassed=sum(float(r['pnl'])>float(r['originalPnl']) for r in profitable)))
    save_csv('historical-profitability-gate.csv',qualification)
    lines=['# Standardized fitness and conditional Kronos pyramiding','',
           'Each ticker below uses 100 separate $100,000 historical accounts. The table adds their P&L solely for comparison. '
           'Drawdown uses each market’s aligned sum of daily account equity. The archived 16-model roster, two volatility '
           'forecasts, native entries, exits, risk controls, capital and costs were fixed.','',
           'OFF uses full signed votes. Fitness 7 uses one next-candle Fit Factor per model. A uses immediate Count. '
           'B includes all valid decayed later Kronos votes. C includes those votes only when Kronos agrees with the other 15 models.','',
           '| Market | Arm | Original net P&L | Net P&L | Extra peak principal | P&L per peak dollar | Drawdown | Count adds | Added principal | Closed losses | Winners closed at a loss |',
           '| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for row in summary:
        if row['group']=='ALL':
            continue
        lines.append(f"| {row['group']} | {row['arm']} | ${row['allOriginalPnl']:,.2f} | ${row['allPnl']:,.2f} | "
                     f"${row['allPeakPrincipalSum']-original_capital[row['group']]:,.2f} | "
                     f"{row['allNetPerPeakDollar']:.2%} | {row['sumEquityDrawdown']:.2%} | {row['allCountAdds']} | "
                     f"${row['allCountPrincipal']:,.2f} | {row['allClosedLosses']} | {row['winnersTurnedLosses']} |")
    lines += ['', 'Full-vote B reused exact saved receipts wherever its decision inputs matched byte for byte. '
              'Earlier 7-outcome receipts are available in the winner comparison. Economic comparisons keep the same capital '
              'limits and also report a matched subset whose peak principal differs by no more than 1%.', '',
              'No population, production, or account setting was changed. The historical study was used to compare candidates. '
              'A separate, untouched chronological window is required to qualify one for use.', '',
              '[By-market account and winner aggregates](summary.csv) · [Winning trades](original-winning-trades.csv) · '
              '[Entire original trade cohort](full-trade-cohort.csv) · [Equivalent-capital winners](winners-with-equal-peak.csv) · '
              '[Conditional Kronos correctness](conditional-accuracy.csv) · [Forecast budget](forecast-budget.csv) · '
              '[Historical profitability gate](historical-profitability-gate.csv) · '
              '[Original losing trades](original-loser-cohort.csv)']
    (HERE/'results.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main():
    global BUNDLE
    parser=argparse.ArgumentParser()
    parser.add_argument('phase',choices=('winners','full'))
    parser.add_argument('--workers',type=int,default=5)
    options=parser.parse_args()
    configure()
    BUNDLE=replay.read(HERE/'validated-inputs.json.gz')
    if BUNDLE.get('controlArm') != 'off-B':
        BUNDLE['controlArm']='off-B'
        replay.write(HERE/'validated-inputs.json.gz',BUNDLE)
    report=module('standardized_count_report_support',ROOT/'winning-trade-fitness'/'report.py')
    run_cases(options.phase,options.workers)
    if options.phase=='winners':
        winner_report(report)
    else:
        full_report(report)


if __name__=='__main__':
    main()
