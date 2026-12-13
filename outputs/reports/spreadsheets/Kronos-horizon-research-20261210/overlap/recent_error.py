# Entity: Trading
# Relationship: Compares inverse recent resolved price-error weights and audits how an older forecast's observed miss relates to the next prediction.

import bisect
from collections import defaultdict
from statistics import correlation, mean, median

from compare_saved_paths import OUT, block_ci, combine, load_paths, metrics, save_csv, sign


def evaluate(symbol,bars,paths,actual_rows,member_rows):
    errors=defaultdict(list)
    for issue,path in paths.items():
        for d,(lead,px,_) in path.items():
            errors[lead].append((d,abs(px-bars[d]['close'])/bars[issue]['close']))
    for values in errors.values():values.sort()
    ix={b['session']:i for i,b in enumerate(bars)}
    groups=defaultdict(list)
    for r in member_rows:
        if r['symbol']==symbol:groups[r['cutoff'],r['target']].append(r)
    results=[];diagnostics=[]
    for latest in actual_rows:
        if latest['symbol']!=symbol or latest['method']!='latest' or latest['mode']!='raw':continue
        cut,d=ix[latest['cutoff']],ix[latest['target']]
        samples=groups[latest['cutoff'],latest['target']]
        mark=bars[cut]['close']; actual=bars[d]['close']; prior=bars[d-1]['close']
        weights=[];latest_candle=samples[0]['open'] is not None
        for member in samples:
            records=errors[member['lead']]; n=bisect.bisect_right(records,(cut,float('inf')))
            mae=mean(e[1] for e in records[n-7:n]) if n>=7 else None
            weights.append(mae)
            if member['age']>0:
                forecast_at_cut=member['base']; px=member['px']; rebased=px*mark/forecast_at_cut
                diagnostics.append(dict(symbol=symbol,cutoff=latest['cutoff'],target=latest['target'],horizon=latest['horizon'],
                    issueAge=member['age'],currentMissBps=(forecast_at_cut/mark-1)*1e4,
                    nextRawMissBps=(px-actual)/mark*1e4, nextRebasedMissBps=(rebased-actual)/mark*1e4,
                    rebaseDeltaAbsBps=(abs(rebased-actual)-abs(px-actual))/mark*1e4))
        if all(w is None for w in weights):continue
        zeros=any(w==0 for w in weights)
        inverse=[float(w==0) if zeros else (1./w if w else 0.) for w in weights]
        for mode in ('raw','rebased'):
            transformed=[]
            for m in samples:
                factor=1 if mode=='raw' else m['factor']
                transformed.append({**m,**{k:m[k]*factor if m[k] is not None else None for k in ('px','prior','open','close')}})
            px=combine(transformed,inverse,'px',False);prev=combine(transformed,inverse,'prior',False)
            o=combine(transformed,inverse,'open',False);c=combine(transformed,inverse,'close',False)
            results.append(dict(symbol=symbol,cutoff=latest['cutoff'],target=latest['target'],horizon=latest['horizon'],
                period=latest['period'],mode=mode,method='inverse_recent7_return_mae',activeContributors=sum(w>0 for w in inverse),
                weightsByAge=','.join(f'{m["age"]}={w/sum(inverse):.8f}' for m,w in zip(samples,inverse)),
                directionHit=sign(px-mark)==sign(actual-mark),closeAbsError=abs(px-actual),
                returnAbsErrorBps=abs(px-actual)/mark*1e4,signedReturnErrorBps=(px-actual)/mark*1e4,
                stepDirectionHit=sign(px-prev)==sign(actual-prior) if prev else None,
                stepReturnAbsErrorBps=abs(px/prev-actual/prior)*1e4 if prev else None,
                candleDirectionHit=sign(c-o)==sign(actual-bars[d]['open']) if latest_candle and o is not None else None,
                latestAbsErrorBps=latest['returnAbsErrorBps'],noChangeAbsErrorBps=abs(mark-actual)/mark*1e4))
    return results,diagnostics


def write_results(dest,results,diagnostics):
    save_csv(dest/'inverse-error-target-scores.csv.gz',results)
    groups=defaultdict(list)
    for r in results:
        for s in (r['symbol'],'all'):
            for period in (r['period'],'full'):groups[s,r['horizon'],r['mode'],period].append(r)
    summary=[]
    for (s,h,mode,period),group in groups.items():
        summary.append(dict(symbol=s,horizon=h,mode=mode,period=period,**metrics(group),
            maeDeltaVsLatestBps=mean(r['returnAbsErrorBps']-r['latestAbsErrorBps'] for r in group),
            maeDeltaVsNoChangeBps=mean(r['returnAbsErrorBps']-r['noChangeAbsErrorBps'] for r in group)))
    save_csv(dest/'inverse-error-quality.csv',summary)
    groups=defaultdict(list)
    for r in diagnostics:groups[r['horizon'],r['issueAge']].append(r)
    rows=[]
    for (h,age),g in groups.items():
        x=[r['currentMissBps'] for r in g];y=[r['nextRawMissBps'] for r in g]
        if len(set(x))<=1 or len(set(y))<=1:continue
        rows.append(dict(horizon=h,age=age,observations=len(g),targetDates=len({r['target'] for r in g}),
            observedVsFutureErrorCorrelation=correlation(x,y),meanAbsoluteRevisionBenefitBps=-mean(r['rebaseDeltaAbsBps'] for r in g),
            medianRebaseBenefitBps=-median(r['rebaseDeltaAbsBps'] for r in g)))
    save_csv(dest/'observed-miss-vs-next-miss.csv',rows)


if __name__=='__main__':
    import csv,gzip
    with gzip.open(OUT/'matched-target-constituents.csv.gz','rt',encoding='utf-8') as stream:
        members=list(csv.DictReader(stream))
    for v in members:
        for k in ('age','lead','horizon'):v[k]=int(v[k])
        for k in ('px','prior','factor','base','open','close'):v[k]=float(v[k]) if v[k] else None
    with gzip.open(OUT/'target-scores.csv.gz','rt',encoding='utf-8') as stream:
        observed=[r for r in csv.DictReader(stream) if r['method']=='latest' and r['mode']=='raw']
    for r in observed:r['horizon']=int(r['horizon']);r['returnAbsErrorBps']=float(r['returnAbsErrorBps'])
    scores=[];audit=[]
    for symbol in ('SPY','GLD','USO'):
        bars,paths,_=load_paths(symbol)
        values,diagnostics=evaluate(symbol,bars,paths,observed,members)
        scores.extend(values);audit.extend(diagnostics)
    write_results(OUT,scores,audit)
