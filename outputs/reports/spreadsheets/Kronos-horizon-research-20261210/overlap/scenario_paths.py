# Entity: Trading
# Relationship: Supplies native bot scenario replay with target-dated true OHLCV from saved Kronos candles and causal rolling transformations.

import csv
import gzip
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

OUT = Path(__file__).resolve().parent
FIELDS=('open','high','low','close','volume')


def aggregate(group,mode,method):
    items=[]
    for item in group:
        if item.get('open') is None or item.get('volume') is None:continue
        age=item['age']
        if method=='latest' and age:continue
        recency=1/(1+age) if method in ('recency','recency_fitness','calibrated_recency') else 1.
        fit=(item['fitness'] if method in ('fitness','recency_fitness') else
             item['reliability'] if method=='calibrated_recency' else 1.)
        if fit is None or fit<=0:continue
        weight=recency*fit
        factor=item['factor'] if mode=='rebased' else 1.
        values={k:item[k]*(1. if k=='volume' else factor) for k in FIELDS}
        items.append((age,weight,values))
    if not items:
        return dict(status='unavailable',contributors=0,ages='',**dict.fromkeys(FIELDS))
    total=math.fsum(w for _,w,_ in items)
    if method=='median':
        values={k:median(v[k] for _,_,v in items) for k in FIELDS}
    else:
        values={k:math.fsum(w*v[k] for _,w,v in items)/total for k in FIELDS}
    if not (0<values['low']<=min(values['open'],values['close'])<=max(values['open'],values['close'])<=values['high']
            and values['volume']>=0):
        raise ValueError('Aggregated OHLCV has invalid geometry.')
    return dict(status='available',contributors=len(items),ages='|'.join(str(age) for age,_,_ in items),**values)


def main():
    groups=defaultdict(list)
    with gzip.open(OUT/'matched-target-constituents.csv.gz','rt',encoding='utf-8',newline='') as stream:
        for r in csv.DictReader(stream):
            for k in FIELDS+('fitness','factor'):
                r[k]=float(r[k]) if r[k] else None
            for k in ('age','horizon','lead'):r[k]=int(r[k])
            groups[r['symbol'],r['cutoff'],r['target'],r['horizon']].append(r)
    path=OUT/'native-scenario-ohlcv.csv.gz'
    with gzip.open(path,'wt',encoding='utf-8',newline='',compresslevel=1) as stream:
        writer=None
        for (symbol,cutoff,target,h),group in groups.items():
            for method in ('latest','median','recency','fitness','recency_fitness'):
                for mode in (('raw',) if method=='latest' else ('raw','rebased')):
                    row=dict(symbol=symbol,cutoff=cutoff,target=target,horizon=h,method=method,mode=mode,
                             **aggregate(group,mode,method))
                    if writer is None:
                        writer=csv.DictWriter(stream,fieldnames=row);writer.writeheader()
                    writer.writerow(row)
    print(path,len(groups),'symbol/cutoff/target cells from existing arrays')


if __name__=='__main__':
    import sys
    if len(sys.argv)==1:
        main()
    else:
        from compare_saved_paths import fitness,load_paths,save_csv
        with Path(sys.argv[1]).open(encoding='utf-8-sig',newline='') as f:cases=list(csv.DictReader(f))
        joined=[]
        for symbol in sorted({t['symbol'] for t in cases}):
            bars,paths,_=load_paths(symbol,future_target_calendar=True)
            by_date={b['session']:i for i,b in enumerate(bars)}
            score=fitness(bars,paths)
            for t in (c for c in cases if c['symbol']==symbol):
                cutoff=t['cutoff'][:10];i=by_date[cutoff];mark=bars[i]['close']
                for h in range(1,8):
                    d=i+h;group=[]
                    for age in range(8-h):
                        origin=i-age;p=paths.get(origin,{})
                        if d not in p:continue
                        lead,px,c=p[d]
                        if c is None:continue
                        base=mark if age==0 else p.get(i,(None,None,None))[1]
                        group.append(dict(**{k:c[k] for k in FIELDS},age=age,fitness=score(lead,i),
                                          factor=(mark/base if base else None)))
                    for method in ('latest','median','fitness','recency','recency_fitness'):
                        for mode in (('raw',) if method=='latest' else ('raw','rebased')):
                            use=[a for a in group if mode=='raw' or a['factor'] is not None]
                            joined.append(dict(symbol=symbol,bot=t['bot'],ordinal=t['ordinal'],cutoff=cutoff,
                                target=bars[d]['session'],horizon=h,method=method,mode=mode,
                                **aggregate(use,mode,method)))
        dest=Path(sys.argv[2]);save_csv(dest,joined);print(dest,len(joined),'path cells',flush=True)
