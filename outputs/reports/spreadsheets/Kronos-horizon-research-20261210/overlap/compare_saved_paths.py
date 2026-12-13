# Entity: Trading
# Relationship: Grades archived Kronos forecasts at dated decision cutoffs and compares same-target combinations without making new forecasts.

import bisect
import csv
import gzip
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median, pstdev

import psutil

proc = psutil.Process()
proc.cpu_affinity([3])
for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[key] = '1'

OUT = Path(__file__).resolve().parent
REPO = next(path for path in OUT.parents if (path/'apps/python-models').is_dir())
BASE = REPO/'outputs/forecast-workbench'
YEAR = BASE/'confidence-trader-annual-2025-12-01-to-2026-11-30'
sys.path.insert(0,str(REPO/'apps/python-models'))
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.frogtrader_agreement import FIT_HALF_LIFE

MODEL = 'kronos-mini.ohlc'
RECIPE = forecast_recipe(COMPONENTS[MODEL], '1Day')
START, END = '2025-12-01', '2026-11-30'
FITS = [2**(-age/FIT_HALF_LIFE) for age in range(6,-1,-1)]
METRICS = ['directionHit','candleDirectionHit','stepDirectionHit','closeAbsError','returnAbsErrorBps',
           'signedReturnErrorBps','stepReturnAbsErrorBps']


def iso(s):
    return datetime.fromisoformat(s)


def sign(x):
    return int(x>0)-int(x<0)


def finite(x):
    return type(x) in (int,float) and math.isfinite(x)


def valid_candle(c):
    return (c and c.get('valid',True) and all(finite(c.get(k)) for k in ('open','high','low','close','volume'))
            and 0<c['low']<=min(c['open'],c['close'])<=max(c['open'],c['close'])<=c['high'] and c['volume']>=0)


def load_paths(symbol, future_target_calendar=False):
    bars=json.loads((YEAR/'market'/f'{symbol}-daily.json').read_bytes())['rows']
    if future_target_calendar:
        from datetime import timedelta
        from pandas_market_calendars import get_calendar
        last_date=iso(bars[-1]['availableAfter']).date()
        schedule=get_calendar('NYSE').schedule(last_date+timedelta(days=1),last_date+timedelta(days=20))
        bars.extend(dict(session=day.date().isoformat(),
                         timestamp=day.tz_localize('America/New_York').tz_convert('UTC').isoformat(),
                         availableAfter=trading.market_close.isoformat()) for day,trading in schedule.iterrows())
    days={b['session']:i for i,b in enumerate(bars)}
    paths={}
    source_counts=Counter()
    for archive in (YEAR,BASE/'anniversary-count-study',BASE/'preconflict-count-study'):
        src=archive/'forecasts'/f'{symbol}-{MODEL}.jsonl'
        for row in map(json.loads,src.open(encoding='utf-8')):
            if row.get('status')!='complete' or row.get('modelRecipe')!=RECIPE:continue
            market=row.get('marketData') or {}
            if (market.get('symbol'),market.get('feed'),market.get('adjustment'),market.get('regularSession'))!=(symbol,'sip','raw',True):continue
            cut=row['cutoff']; i=days.get(cut[:10])
            if i is None or i in paths or iso(cut)!=iso(bars[i]['availableAfter']):continue
            hist=row.get('history') or []
            if not hist or any(hist[-1].get(k)!=bars[i][k] for k in ('open','high','low','close','volume')):continue
            # The annual scope owns annual origins, including explicitly unavailable leads.
            if archive!=YEAR and bars[i]['session']>='2025-11-28':continue
            native=row['native']; steps=native.get('countPath',[])
            point_map={c['timestamp']:c for c in (native.get('candles') or {}).get('points',[]) if valid_candle(c)}
            valid={}
            for h,step in enumerate(steps,1):
                d=days.get(step['target'][:10])
                if (d is None or d!=i+h or iso(step['target'])!=iso(bars[d]['timestamp'])
                    or iso(step['availableAfter'])!=iso(bars[d]['availableAfter'])):continue
                px=step.get('close')
                if finite(px) and px>0:valid[d]=(h,px,point_map.get(step['target']))
            paths[i]=valid
            source_counts[archive.name]+=1
    return bars,paths,source_counts


def fitness(bars,paths):
    history=defaultdict(list)
    for i,path in sorted(paths.items()):
        for d,(h,px,_) in path.items():
            if 'close' not in bars[d] or 'close' not in bars[d-1]:continue
            before=bars[i]['close'] if h==1 else path.get(d-1,(0,None,None))[1]
            if before is None:continue
            actual=bars[d]['close']-bars[d-1]['close']
            correct=sign(px-before)==sign(actual)
            history[h].append((d,correct))
    results={}
    for h,observations in history.items():
        observations.sort()
        for n,(d,_) in enumerate(observations):
            if n>=6:
                last=observations[n-6:n+1]
                results[h,d]=sum(w*v[1] for v,w in zip(last,FITS))/sum(FITS)
    def at(h,i):
        found=bisect.bisect_right(history[h],(i,True))-1
        return results.get((h,history[h][found][0])) if found>=6 else None
    return at


def combine(items, weights, field, use_median):
    selected=[(e[field],w) for e,w in zip(items,weights) if e.get(field) is not None and w>0]
    if not selected:return None
    if use_median:return median(x for x,w in selected)
    total=sum(w for x,w in selected)
    return sum(x*w for x,w in selected)/total


def compare(symbol, *, inputs=None, decision_sessions=None):
    bars,paths,sources=inputs or load_paths(symbol)
    print(symbol,'saved paths',dict(sources),flush=True)
    fit=fitness(bars,paths); rows=[]; signals=[]; constituents=[]
    max_h=max(h for p in paths.values() for h,_,_ in p.values())
    for i,latest in sorted(paths.items()):
        cutoff=bars[i]['session']; mark=bars[i]['close']
        if decision_sessions is not None and cutoff not in decision_sessions:continue
        if i+1>=len(bars) or bars[i+1]['session']<START:continue
        for d,(h,latest_close,latest_candle) in sorted(latest.items()):
            date=bars[d]['session']
            if not START<=date<=END:continue
            actual=bars[d]['close'];before=bars[d-1]['close']; open_=bars[d]['open']
            raw=[]
            for age in range(max_h-h+1):
                origin=i-age; p=paths.get(origin,{})
                if d not in p:continue
                lead,px,c=p[d]
                base=bars[i]['close'] if age==0 else p.get(i,(0,None,None))[1]
                prior=bars[origin]['close'] if d==origin+1 else p.get(d-1,(0,None,None))[1]
                if base is None:continue # raw and rebase use identical contributors.
                raw.append(dict(age=age,lead=lead,px=px,base=base,prior=prior,fitness=fit(lead,i),
                    close=c['close'] if c else None,open=c['open'] if c else None,low=c['low'] if c else None,
                    high=c['high'] if c else None,volume=c['volume'] if c else None))
            if not raw or raw[0]['age']!=0:continue
            key=dict(symbol=symbol,cutoff=cutoff,target=date,horizon=h,month=date[:7],
                     period='Dec–Jul' if date<'2026-08-01' else 'Aug–Nov',contributors=len(raw))
            for m in raw:
                constituents.append({**key,'forecastOrigin':bars[i-m['age']]['session'],**m,'factor':mark/m['base']})
            for mode in ('raw','rebased'):
                members=[]
                for item in raw:
                    factor=1. if mode=='raw' else mark/item['base']
                    members.append({**item,**{k:item[k]*factor if item[k] is not None else None
                                              for k in ('px','prior','close','open','low','high')}})
                returns=[v['px']/mark-1 for v in members]
                counts=Counter(sign(r) for r in returns); agreement=max(counts.values())/len(returns)
                previous=next((r for r in members if r['age']==1),None)
                signals.append({**key,'mode':mode,'agreement':agreement,'dispersionBps':pstdev(returns)*1e4,
                    'meanReturnBps':mean(returns)*1e4,'latestReturnBps':returns[0]*1e4,
                    'latestRevisionBps':(members[0]['px']-previous['px'])/mark*1e4 if previous else None,
                    'directionFlip':sign(returns[0])!=sign(previous['px']/mark-1) if previous else None,
                    'pluralityHit':next(iter(counts.most_common()))[0]==sign(actual-mark)
                        if len(counts)==1 or counts.most_common(2)[0][1]>counts.most_common(2)[1][1] else None,
                    'unanimous':len(counts)==1,'actualReturnBps':(actual/mark-1)*1e4})
                for method in ('latest','no_change','median','recency','fitness','recency_fitness'):
                    use_median=method=='median'
                    if method in ('latest','no_change'):weights=[float(q==0) for q in range(len(members))]
                    else:
                        weights=[(1/(1+m['age']) if method in ('recency','recency_fitness') else 1.)
                                 *((m['fitness'] or 0) if method in ('fitness','recency_fitness') else 1.) for m in members]
                    if sum(weights)<=0:continue
                    px=combine(members,weights,'px',use_median)
                    prior=combine(members,weights,'prior',use_median)
                    actual_ohlc=[(m,w) for m,w in zip(members,weights) if m['open'] is not None and w>0]
                    genuine=latest_candle is not None and bool(actual_ohlc)
                    oc=combine(members,weights,'open',use_median) if genuine else None
                    cc=combine(members,weights,'close',use_median) if genuine else None
                    if method=='no_change':
                        px=prior=mark
                        if genuine:oc=cc=mark
                    hi=combine(members,weights,'high',use_median) if genuine else None
                    lo=combine(members,weights,'low',use_median) if genuine else None
                    if method=='no_change' and genuine:hi=lo=mark
                    if genuine and not lo<=min(oc,cc)<=max(oc,cc)<=hi:raise ValueError('Invalid OHLC aggregation')
                    record={**key,'mode':mode,'method':method,'activeContributors':sum(w>0 for w in weights),
                        'actualClose':actual,'decisionClose':mark,'forecastClose':px,
                        'directionHit':sign(px-mark)==sign(actual-mark),'closeAbsError':abs(px-actual),
                        'returnAbsErrorBps':abs(px-actual)/mark*1e4,'signedReturnErrorBps':(px-actual)/mark*1e4,
                        'stepDirectionHit':sign(px-prior)==sign(actual-before) if prior is not None else None,
                        'stepReturnAbsErrorBps':abs(px/prior-actual/before)*1e4 if prior is not None else None,
                        'candleDirectionHit':sign(cc-oc)==sign(actual-open_) if genuine else None,
                        'forecastCandleOpen':oc,'forecastCandleClose':cc,'forecastCandleHigh':hi,'forecastCandleLow':lo,
                        'weightsByAge':','.join(f'{m["age"]}={weight/sum(weights):.8f}' for weight,m in zip(weights,members))
                            if method!='median' else 'unweighted median',
                        'agreement':agreement,
                        'dispersionBps':pstdev(returns)*1e4}
                    rows.append(record)
    return rows,signals,constituents


def save_csv(path,rows):
    if not rows:return
    with (gzip.open(path,'wt',newline='',encoding='utf-8') if path.suffix=='.gz'
          else path.open('w',newline='',encoding='utf-8')) as out:
        writer=csv.DictWriter(out,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)


def metrics(samples):
    result={'n':len(samples),'targetDates':len({v['target'] for v in samples})}
    for metric in METRICS:
        values=[v[metric] for v in samples if v[metric] is not None]
        result[metric]=mean(values) if values else None
        result[metric+'N']=len(values)
    return result


def block_ci(pairs):
    # Within each horizon: same target day across tickers is one cluster, blocks preserve serial effects.
    by_day=defaultdict(list)
    for r,b in pairs:by_day[r['target']].append(r['returnAbsErrorBps']-b['returnAbsErrorBps'])
    cluster=[mean(by_day[d]) for d in sorted(by_day)]
    if not cluster:return (None,None,None)
    rng=random.Random(443);n=len(cluster); block=min(10,n);boot=[]
    for _ in range(600):
        samples=[]
        while len(samples)<n:
            start=rng.randrange(n);samples.extend(cluster[(start+i)%n] for i in range(block))
        boot.append(sum(samples[:n])/n)
    boot.sort();return mean(cluster),boot[14],boot[584]


def main():
    allrows=[];signals=[];constituents=[]
    for symbol in ('SPY','GLD','USO'):
        rows,events,members=compare(symbol);allrows.extend(rows);signals.extend(events);constituents.extend(members)
    save_csv(OUT/'matched-target-constituents.csv.gz',constituents)
    save_csv(OUT/'target-scores.csv.gz',allrows);save_csv(OUT/'agreement-by-target.csv.gz',signals)
    ix={(r['symbol'],r['cutoff'],r['target'],r['mode'],r['method']):r for r in allrows}
    groups=defaultdict(list);pooled=defaultdict(list)
    for r in allrows:
        groups[r['symbol'],r['horizon'],r['method'],r['mode'],r['period']].append(r)
        groups[r['symbol'],r['horizon'],r['method'],r['mode'],'full'].append(r)
        pooled[r['horizon'],r['method'],r['mode']].append(r)
    summary=[]
    for (s,h,m,mode,period),rows in groups.items():
        summary.append(dict(symbol=s,horizon=h,method=m,mode=mode,period=period,**metrics(rows)))
    save_csv(OUT/'quality-by-symbol-horizon-period.csv',summary)
    paired=[]
    for (h,m,mode),rows in pooled.items():
        get=lambda r,kind:ix[r['symbol'],r['cutoff'],r['target'],mode,kind]
        latest=[(r,get(r,'latest')) for r in rows]
        nochange=[(r,get(r,'no_change')) for r in rows]
        err,lo,hi=block_ci(latest) if m not in ('latest','no_change') else (None,None,None)
        paired.append(dict(horizon=h,method=m,mode=mode,**metrics(rows),
            maeBpsVsLatest=mean(a['returnAbsErrorBps']-b['returnAbsErrorBps'] for a,b in latest),
            maeBpsVsNoChange=mean(a['returnAbsErrorBps']-b['returnAbsErrorBps'] for a,b in nochange),
            directionPpVsLatest=100*mean(int(a['directionHit'])-int(b['directionHit']) for a,b in latest),
            directionPpVsNoChange=100*mean(int(a['directionHit'])-int(b['directionHit']) for a,b in nochange),
            dateEqualWeightedDeltaBps=err,block95LowerBps=lo,block95UpperBps=hi,
            datesWithOverlap=len({r['target'] for r in rows if r['contributors']>=2}),
            observationsWithOverlap=sum(r['contributors']>=2 for r in rows)))
    save_csv(OUT/'quality-pooled-paired.csv',paired)
    buckets=defaultdict(list)
    for r in signals:
        if r['contributors']>=3:
            buckets[r['horizon'],r['mode'],'unanimous' if r['unanimous'] else ('majority_2of3' if r['agreement']>=2/3 else 'mixed')].append(r)
    summary=[]
    for (h,mode,bin_),rows in buckets.items():
        latest=[ix[r['symbol'],r['cutoff'],r['target'],mode,'latest'] for r in rows]
        plurality=[r['pluralityHit'] for r in rows if r['pluralityHit'] is not None]
        rev=[r for r in rows if r['directionFlip'] is not None]
        summary.append(dict(horizon=h,mode=mode,bucket=bin_,n=len(rows),targetDates=len({r['target'] for r in rows}),
            meanDispersionBps=mean(r['dispersionBps'] for r in rows),meanLatestAccuracy=mean(r['directionHit'] for r in latest),
            pluralityAccuracy=mean(plurality) if plurality else None,decisivePluralityN=len(plurality),
            medianAbsoluteRevisionBps=median(abs(r['latestRevisionBps']) for r in rev) if rev else None,
            directionFlipRate=mean(r['directionFlip'] for r in rev) if rev else None))
    save_csv(OUT/'agreement-quality.csv',summary)
    print('resolved forecast scores',len(allrows),'output',OUT,flush=True)


if __name__=='__main__':
    main()
