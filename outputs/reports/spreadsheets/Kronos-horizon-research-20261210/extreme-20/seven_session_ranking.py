# Entity: Trading
# Relationship: Compares seven-session realized and forward capital efficiency at concurrent native entry decisions from retained receipts.
import csv
import gzip
import json
import sys
from collections import defaultdict
from datetime import datetime
from math import fsum
from pathlib import Path
from statistics import correlation

from run_extremes import HERE, ROOT, YEAR, write, write_rows

sys.path.insert(0,str(ROOT/'apps/python-models'))
sys.path.insert(0,str(HERE.parents[1]/'annual-native-vs-ORB-20261210'))
from app.python_models.quant_study_runner import commitment
from rank_native import source_records


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        return list(csv.DictReader(stream))


def at(value):
    return datetime.fromisoformat(value)


def historical_windows(cases):
    groups=defaultdict(list)
    for case in cases:
        groups[case['symbol'],case['bot']].append(case)
    result={}
    with gzip.open(YEAR/'winning-trade-fitness/original-extension-receipts.json.gz','rt') as stream:
        extension=json.load(stream)
    for symbol in ('SPY','GLD','USO'):
        bars=json.loads((YEAR/'market'/f'{symbol}-daily.json').read_bytes())['rows']
        market={bar['session']:bar for bar in bars}
        for bot,fills,equity,*_ in source_records(symbol,extension):
            if (symbol,bot) not in groups:
                continue
            day_index={day['session']:i for i,day in enumerate(equity)}
            for case in groups[symbol,bot]:
                end=at(case['cutoff'])
                index=day_index.get(case['cutoff'][:10],-1)
                if index<6 or at(market[equity[index]['session']]['availableAfter'])>end:
                    continue
                first=index-6
                start=at(market[equity[first]['session']]['timestamp'])
                carried=[f for f in fills if at(f['timestamp'])<start]
                window=[f for f in fills if start<=at(f['timestamp'])<=end]
                mean,_=commitment(window,start,end,opening_fills=carried)
                dollar_days=mean*(end-start).total_seconds()/86400
                if dollar_days<=0:
                    continue
                net=equity[index]['equity']-(equity[first-1]['equity'] if first else 100000.)
                result[case['caseId']]=dict(pastSevenNet=net,pastSevenDollarDays=dollar_days,
                                            historicalScore=net/dollar_days)
    return result


def forward_window(arm, row):
    if row['gate'] not in ('accepted','rejected') or not row['receipt'] or not row['simEntryPrice']:
        return None
    with gzip.open(arm/'simulation-receipts'/row['receipt'],'rt') as stream:
        receipt=json.load(stream)
    fills=receipt['scenarioFills']
    first=at(fills[0]['timestamp'])
    if row['simExit']:
        last=max(at(f['timestamp']) for f in fills if f['session']==row['simExit'] and f['side']=='sell')
    else:
        last=at(receipt['predictedBars'][6]['availableAfter'])
    if last<=first:
        return None
    chosen=[f for f in fills if at(f['timestamp'])<=last]
    mean,_=commitment(chosen,first,last)
    dollar_days=mean*(last-first).total_seconds()/86400
    if dollar_days<=0:
        return None
    net=float(row['predictedNet'])
    return dict(forwardSevenNet=net,forwardSevenDollarDays=dollar_days,forwardScore=net/dollar_days,
                forecastHoldingDays=(last-first).total_seconds()/86400)


def main():
    outcomes=HERE/'outcomes.csv'
    selection={case['caseId']:case for case in rows(HERE/'selection.csv')}
    history=historical_windows(selection.values())
    options=[]; slates=defaultdict(list)
    for item in rows(outcomes):
        if item['horizon']!='7':
            continue
        case=selection[item['id']]
        past=history.get(item['id'])
        forecast=forward_window(HERE,item)
        row=dict(id=item['id'],symbol=case['symbol'],bot=case['bot'],cutoff=case['cutoff'],gate=item['gate'],
                 actualNet=float(case['pnlAfterFees']),actualDollarDays=float(case['capitalDays']),
                 actualEfficiency=float(case['profitPerCapitalDay']),**(past or {}),**(forecast or {}))
        if past and forecast:
            row['combinedScore']=(past['historicalScore']+forecast['forwardScore'])/2
            slates[row['cutoff']].append(row)
        options.append(row)
    observations=[]
    for cutoff, group in sorted(slates.items()):
        if len(group)<2:
            continue
        for method in ('equal','historicalScore','forwardScore','combinedScore'):
            best=group if method=='equal' else [row for row in group if row[method]==max(r[method] for r in group)]
            observations.append(dict(cutoff=cutoff,method=method,options=len(group),selected=len(best),
                realizedNet=fsum(r['actualNet'] for r in best)/len(best),
                realizedDollarDays=fsum(r['actualDollarDays'] for r in best)/len(best)))
    scores=[]
    complete=[row for row in options if 'combinedScore' in row]
    for method in ('equal','historicalScore','forwardScore','combinedScore'):
        group=[r for r in observations if r['method']==method]
        actual=fsum(r['realizedNet'] for r in group)
        denominator=fsum(r['realizedDollarDays'] for r in group)
        compared=[row[method] for row in complete] if method!='equal' else []
        target=[row['actualEfficiency'] for row in complete]
        corr=correlation(compared,target) if len(set(compared))>1 and len(set(target))>1 else None
        scores.append(dict(method=method,concurrentCutoffs=len(group),selectedNetScaledForTies=actual,
                           realizedDollarDays=denominator,realizedNetPer1000DollarDays=1000*actual/denominator if denominator else None,
                           projectedVsRealizedPearson=corr))
    write_rows(HERE/'seven-session-ranking-options.csv',options)
    write_rows(HERE/'seven-session-ranking-comparison.csv',scores)
    write(HERE/'seven-session-ranking-scope.json',dict(cases=len(options),bothScores=len(complete),
        cutoffsWithCompetition=len({r['cutoff'] for r in observations}),
        comparison='Seven real completed sessions and seven projected sessions. Slates are retrospective native-entry candidates from the extreme-outcome sample, with no shared-account execution or independent validation.'))
    print(scores,flush=True)


if __name__=='__main__':
    main()
