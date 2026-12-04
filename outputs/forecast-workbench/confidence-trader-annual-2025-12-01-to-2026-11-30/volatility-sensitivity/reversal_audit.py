# Entity: Trading
# Relationship: Inspects saved reversal probabilities, realization alignment and Count abstentions without changing model behavior.

import json
from collections import defaultdict
from datetime import datetime
from statistics import mean, median

import numpy as np

from app.python_models.forecast_features import forecast_category, make_example
from model_audit import COMPONENTS, ROOT, SCOPE, at, load, ratio, write
from replay_study import CALIBRATION


def rank_skill(samples):
    ordered = sorted(samples)
    hits = sum(right for _,right in ordered)
    misses = len(ordered)-hits
    ranks = 0.
    i = 0
    while i<len(ordered):
        j=i+1
        while j<len(ordered) and ordered[j][0]==ordered[i][0]:
            j+=1
        ranks += sum(y for _,y in ordered[i:j])*(i+j+1)/2
        i=j
    return ratio(ranks-hits*(hits+1)/2,hits*misses)


def main():
    models = [m for m in SCOPE['models'] if COMPONENTS[m].task=='reversal']
    evidence = defaultdict(list)
    coverage = defaultdict(int)
    for ticker in SCOPE['symbols']:
        prices=load(f'market/{ticker}-daily.json')['rows']
        row_arrays = dict(rows=prices,slot=np.arange(len(prices)),
                          available=np.asarray([datetime.fromisoformat(at(r['availableAfter'])).timestamp()
                                                for r in prices]),
                          **{key:np.asarray([r[key] for r in prices]) for key in ('open','high','low','close','volume')})
        days={}
        for i,day in enumerate(prices[:-1]):
            out = prices[i+1]
            if out['session'] not in SCOPE['scoredSessions']:
                continue
            data=make_example({f'{ticker}/1Day':row_arrays},ticker,'1Day',i,1)
            days[at(day['availableAfter'])]=(out,data['targets']['reversal'])
        for model in models:
            seen=set()
            with (ROOT/'forecasts'/f'{ticker}-{model}.jsonl').open(encoding='utf8') as stream:
                for row in map(json.loads,stream):
                    origin=at(row['studyIssue'])
                    if origin not in days or row['status']!='complete' or origin in seen:
                        continue
                    seen.add(origin)
                    coverage[ticker,model]+=1
                    coverage['Pooled',model]+=1
                    actual,label=days[origin]
                    if label is None:
                        continue
                    if at(row['targetAvailability'][0])!=at(actual['availableAfter']) or at(row['targets'][0])!=at(actual['timestamp']):
                        raise ValueError('A saved reversal forecast has a displaced target.')
                    p=row['native']['value'][1]
                    category=forecast_category(row['native'],'reversal')
                    if (p>.5)!=(category==1):
                        raise ValueError('The model probabilities and Count category disagree.')
                    item=(actual['session'],float(p),int(label),category)
                    evidence[ticker,model].append(item)
                    evidence['Pooled',model].append(item)
    result=[]
    for (ticker,model),samples in sorted(evidence.items()):
        past=[o for d,p,o,c in samples if d<=CALIBRATION]
        reference=mean(past)
        for name,rows in [('Full year',samples),('After May 29',[r for r in samples if r[0]>CALIBRATION])]:
            hits=sum(o for _,_,o,_ in rows)
            signaled=[o for _,_,o,c in rows if c==1]
            score=mean((p-o)**2 for _,p,o,_ in rows)
            stable=mean((reference-o)**2 for _,_,o,_ in rows)
            result.append(dict(ticker=ticker,model=model,period=name,completed=coverage[ticker,model],
                recorded=len(rows),observed=hits,baseRate=hits/len(rows),ties=sum(c is None for _,_,_,c in rows),
                calls=len(signaled),correct=sum(signaled),precision=ratio(sum(signaled),len(signaled)),
                recall=ratio(sum(signaled),hits),medianProbability=median(p for _,p,_,_ in rows),
                maximumProbability=max(p for _,p,_,_ in rows),meanProbability=mean(p for _,p,_,_ in rows),
                brier=score,baselineBrier=stable,rateThroughMay=reference,auc=rank_skill([(p,o) for _,p,o,_ in rows])))
    write('reversal-audit.json',dict(rows=result,rule='A positive reversal class must win the binary classifier probabilities to enter Count. Neutral/no-reversal calls have no signed contribution.',
        benchmark='Constant reversal probability from outcomes through May 29. Its full-year comparison includes the calibration prefix.'))
    for row in result:
        if row['ticker']=='Pooled':
            print(row,flush=True)


if __name__=='__main__':
    main()
