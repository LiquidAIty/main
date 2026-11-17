"""Task-specific offline results, coverage and receipt-level counterexamples."""
# Entity: Trading
# Relationship: Summarizes immutable broad-discovery receipts by task and timeframe without selecting or deploying a production model.

from collections import Counter,defaultdict
import csv
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import time
import numpy as np
from scipy.stats import spearmanr

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('discovery',HERE/'trading-model-discovery.py')
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)


def mean(values):return float(np.mean(values)) if len(values) else None


def class_metrics(rows,n,probability_outputs=True):
    matrix=np.zeros((n,n),dtype=int);base=np.zeros((n,n),dtype=int);logloss=[];bins=defaultdict(list)
    for r in rows:
        actual=int(r['actual']);p=np.array(r['prediction']);b=np.array(r['baseline'])
        matrix[actual,p.argmax()]+=1;base[actual,b.argmax()]+=1
        logloss.append(-np.log(max(p[actual],1e-12)));bins[min(4,int(p.max()*5))].append((float(p.max()),int(p.argmax()==actual)))
    counts=matrix.sum(axis=1);available=counts>0
    result=dict(confusion=matrix.tolist(),classCounts=counts.tolist(),accuracy=float(np.trace(matrix)/matrix.sum()),
        balancedAccuracy=float(np.mean(np.diag(matrix)[available]/counts[available])),
        baselineBalancedAccuracy=float(np.mean(np.diag(base)[available]/counts[available])),
        logLoss=mean(logloss),brierNormalization='sum over classes (binary value is twice scalar binary Brier)',
        calibrationBins=[dict(bin=i,count=len(v),meanConfidence=mean([p for p,y in v]),hitRate=mean([y for p,y in v])) for i,v in sorted(bins.items())])
    if not probability_outputs:
        for key in ['logLoss','brierNormalization','calibrationBins']:result.pop(key)
        result['interpretation']='Hard directions derived from point forecasts; not probability estimates or calibrated confidence.'
    return result


def summarize(rows):
    groups=defaultdict(list)
    for r in rows:groups[(r['candidate'],r['tf'],r['h'],r['stage'],r['seed'],str(r['ablation']))].append(r)
    # Every predefined Stage A opportunity remains in the denominator, including not-yet-run cases.
    for candidate in s.specification():
        for tf in s.FRAMES:groups.setdefault((candidate['id'],tf,s.HORIZONS[tf],'A',443,'None'),[])
    tables=[]
    for (candidate,tf,h,stage,seed,ablation),allrows in sorted(groups.items()):
        ok=[r for r in allrows if r['status']=='ok'];task=next(c['task'] for c in s.specification() if c['id']==candidate)
        dates=defaultdict(list)
        for r in ok:dates[r['window']].append(r['baselineLoss']-r['loss'])
        block=np.array([np.mean(dates[key]) for key in sorted(dates)]);interval=None
        if len(block)>=6:
            rng=np.random.default_rng(443);boot=[]
            for _ in range(2000):
                starts=rng.integers(len(block),size=(len(block)+1)//2);indices=np.array([(i%len(block),(i+1)%len(block)) for i in starts]).ravel()[:len(block)]
                boot.append(block[indices].mean())
            interval=np.quantile(boot,[.025,.975]).tolist()
        scheduled=24 if stage=='A' else 36 if stage=='B' else len(allrows)
        summary=dict(candidate=candidate,task=task,timeframe=tf,horizon=h,stage=stage,seed=seed,ablation=ablation,
            scheduled=scheduled,attempted=len(allrows),notAttempted=max(0,scheduled-len(allrows)),outputs=len(ok),coverage=len(ok)/max(1,scheduled),marketDateClusters=len(dates),
            meanLoss=mean([r['loss'] for r in ok]),baselineLoss=mean([r['baselineLoss'] for r in ok]),
            pairedImprovement=mean(block),twoWindowBlockBootstrap95=interval,
            seconds=sum(r['seconds'] for r in allrows),medianEvaluationSeconds=mean([]) if not ok else float(np.median([r['seconds'] for r in ok])),
            reusedForecasts=sum(bool(r.get('detail',{}).get('cached')) for r in ok),
            reusedFits=sum(bool(r.get('detail',{}).get('fitReused')) for r in ok),
            reasons=dict(Counter(r.get('reason') for r in allrows if r['status']!='ok')),
            confirmation='not evaluated' if stage in ['A','B'] else 'held-out-symbol only; known market dates')
        if ok and task in s.CLASS_TASKS:summary.update(class_metrics(ok,s.CLASS_TASKS[task]))
        elif ok and task in ['return','excess','mfe','mae','range']:
            summary.update(signedBias=mean([r['prediction']-r['actual'] for r in ok]),
                zeroBaselineError=mean([abs(r['actual']) for r in ok]),
                meanAbsoluteError=mean([abs(r['prediction']-r['actual']) for r in ok]))
            if task=='return':
                direction=[];baseline=[]
                for r in ok:
                    label=lambda value:2 if value>r['threshold'] else 0 if value< -r['threshold'] else 1
                    direction.append(dict(actual=label(r['actual']),prediction=np.eye(3)[label(r['prediction'])].tolist(),baseline=np.eye(3)[label(r['momentum'])].tolist()))
                summary['derivedMeaningfulDirection']=class_metrics(direction,3,False)
        elif ok and task=='quantiles':
            summary.update(intervalCoverage=mean([r['prediction'][0]<=r['actual']<=r['prediction'][2] for r in ok]),
                crossedOutputs=sum(not(r['prediction'][0]<=r['prediction'][1]<=r['prediction'][2]) for r in ok))
        if ok:
            ordered=sorted(ok,key=lambda r:r['loss']-r['baselineLoss'])
            summary['representativeReceipts']={name:dict(symbol=r['symbol'],window=r['window'],actual=r['actual'],prediction=r['prediction'],loss=r['loss'],baselineLoss=r['baselineLoss'],receipt=r['receipt'])
                for name,r in [('good',ordered[0]),('typical',ordered[len(ordered)//2]),('bad',ordered[-1])]}
        tables.append(summary)
    return tables


def ranking(rows):
    groups=defaultdict(list)
    for r in rows:
        if r['status']=='ok' and r['task'] in ['return','excess']:groups[(r['candidate'],r['tf'],r['h'],r['stage'],r['window'])].append(r)
    result=[]
    for (candidate,tf,h,stage,window),group in groups.items():
        if len({r['symbol'] for r in group})!=6:continue
        predicted=np.array([r['prediction'] for r in group]);actual=np.array([r['actual'] for r in group]);momentum=np.array([r['momentum'] for r in group])
        ic=float(spearmanr(predicted,actual).statistic) if len(set(predicted))>1 and len(set(actual))>1 else None
        bic=float(spearmanr(momentum,actual).statistic) if len(set(momentum))>1 and len(set(actual))>1 else None
        order=np.argsort(predicted,kind='stable');top=group[int(order[-1])]['symbol'];bottom=group[int(order[0])]['symbol']
        result.append(dict(candidate=candidate,timeframe=tf,horizon=h,stage=stage,window=window,rankIC=ic,baselineMomentumRankIC=bic,
            top=top,bottom=bottom,topMinusBottom=float(actual[order[-1]]-actual[order[0]]),
            interpretation='ranking derived from point forecasts; not a separately trained LambdaRank model; six-asset pilot'))
    return result


def main():
    allrows=[];expected={c['id']:s.recipe_hash(c['id']) for c in s.specification()}
    for path in (s.OUT/'raw').glob('*.json'):
        r=s.read(path)
        if r['version']==s.VERSION and r.get('recipeHash')==expected.get(r['candidate']):allrows.append({**r,'receipt':str(path)})
    tables=summarize(allrows);ranks=ranking(allrows);stamp=time.strftime('%Y%m%dT%H%M%SZ',time.gmtime());out=s.OUT/'reports'/stamp;out.mkdir(parents=True,exist_ok=False)
    environment={d.metadata['Name']:d.version for d in importlib.metadata.distributions() if d.metadata['Name']}
    s.save(out/'environment.json',environment);s.save(out/'task-tables.json',tables);s.save(out/'cross-sectional-ranking.json',ranks)
    s.save(out/'source-snapshot.json',{name:(HERE/name).read_text(encoding='utf-8') for name in [
        'trading-model-discovery.py','trading-model-discovery-models.py','trading-model-discovery-neural.py','test_trading_model_discovery.py']})
    s.save(out/'manifest.json',s.read(s.MANIFEST))
    nativeRanking=[s.read(p) for p in (s.OUT/'ranking').glob('*.json')]
    s.save(out/'native-ranking.json',nativeRanking)
    counts=dict(candidateSpecifications=100,additionalDirectRankingSpecifications=1,candidatesWithReceipts=len({r['candidate'] for r in allrows}),
        successfulCandidates=len({r['candidate'] for r in allrows if r['status']=='ok'}),receiptCount=len(allrows),
        scheduledMainOpportunities=12000,notAttemptedMainOpportunities=12000-len(allrows),
        directRankingReceipts=len(nativeRanking),directRankingDateWindows=len({(r['timeframe'],r['window']) for r in nativeRanking}),
        statuses=dict(Counter(r['status'] for r in allrows)),uniqueScheduledSymbolWindows=len({(r['symbol'],r['tf'],r['window']) for r in allrows}),
        uniqueTimeframeDateWindows=len({(r['tf'],r['window']) for r in allrows}),
        successfulUncachedComputationReceipts=sum(r['status']=='ok' and not r.get('detail',{}).get('cached') and not r.get('detail',{}).get('fitReused') for r in allrows),
        seeds=sorted({r['seed'] for r in allrows}),cachedEvaluations=sum(bool(r.get('detail',{}).get('cached')) for r in allrows))
    bycandidate=defaultdict(list)
    for t in tables:bycandidate[t['candidate']].append(t)
    counts['completedMainCandidateSchedules']=sum(len(v)==5 and all(t['attempted']==24 for t in v) for v in bycandidate.values())
    counts['mainCandidatesWithAll120Outputs']=sum(len(v)==5 and all(t['outputs']==24 for t in v) for v in bycandidate.values())
    counts['reviewState']='Stopped for owner review. No Stage B/C, new batches or automatic deployment.'
    s.save(out/'counts.json',counts)
    for task in sorted({t['task'] for t in tables}):
        selected=[t for t in tables if t['task']==task]
        with (out/f'{task}.csv').open('x',newline='',encoding='utf-8-sig') as stream:
            fields=['candidate','timeframe','horizon','stage','scheduled','attempted','notAttempted','outputs','coverage','marketDateClusters','baselineLoss','meanLoss','pairedImprovement','seconds','confirmation']
            writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(selected)
    lines=['# Offline discovery — measured snapshot','',f'Generated {stamp}. Development results only; not a trading-edge claim.','',
        f"{counts['receiptCount']} receipts; {counts['successfulCandidates']} candidates with successful outputs; {counts['uniqueTimeframeDateWindows']} timeframe/date windows.",
        '','Different symbols, methods and seeds on one market period are not independent experiments. Four-date Stage A cells do not receive a reliability interval.','',
        'All previously inspected windows remain development. True untouched later-period confirmation is not available in this frozen dataset.','']
    for task in sorted({t['task'] for t in tables}):
        lines.extend([f'## {task}','','| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |','|---|---|---:|---:|---:|---:|'])
        for t in [t for t in tables if t['task']==task]:
            fmt=lambda x:'—' if x is None else f'{x:.6g}'
            lines.append(f"| {t['candidate']} | {t['timeframe']} | {t['outputs']}/{t['scheduled']} | {fmt(t['baselineLoss'])} | {fmt(t['meanLoss'])} | {fmt(t['pairedImprovement'])} |")
        lines.append('')
    (out/'Results.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps({'report':str(out),**counts}),flush=True)


if __name__=='__main__':main()
