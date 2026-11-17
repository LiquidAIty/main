"""Finite offline prediction-task comparison; never publishes or changes the application."""
# Entity: Trading
# Relationship: Freezes offline prediction tasks, runs isolated model comparisons on past-only data, and retains task-specific research evidence.

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback
import warnings

for _key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ.setdefault(_key, '1')
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / 'outputs/trader-kronos-study-2026-11-15'
OUT = CONTROL / 'broad-discovery-2026-11-16'
FRAMES = ['1Hour', '2Hour', '4Hour', '1Day', '1Week']
SYMBOLS = ['RDW', 'SPY', 'AAPL', 'JPM', 'XOM', 'JNJ']
HORIZONS = dict(zip(FRAMES, [12, 12, 18, 12, 5]))
VERSION = 'offline-discovery-v4'
MANIFEST = OUT / 'manifest-v4.json'
CLASS_TASKS = {'direction': 3, 'barrier': 3, 'breakout': 2, 'reversal': 2, 'tail': 2}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save(path, value):
    """Research records are immutable. A changed recipe requires a different identity."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, allow_nan=False, default=lambda x: x.item() if isinstance(x, np.generic) else str(x))
    if path.exists():
        if read(path) != json.loads(text):
            raise RuntimeError(f'Refusing to replace existing evidence: {path}')
        return
    temporary = path.with_suffix('.writing')
    with temporary.open('x', encoding='utf-8') as stream:
        stream.write(text)
    temporary.rename(path)


def specification():
    rows = []
    def add(group, method, task, inputs='returns', policy='single', **extra):
        ident = f'{method}-{task}-{inputs}-{policy}'
        rows.append(dict(id=ident, group=group, method=method, task=task, inputs=inputs, policy=policy,
            horizonPolicy='full and short prefix; distinct scores, not distinct candidate counts',
            requiredData='completed OHLCV with availability timestamps; SPY past context when market inputs are used',
            hypothesis=f'{method} using {inputs} with {policy} training adds information for {task} beyond its paired training-only baseline.',
            training='expanding prefix, maximum 1000 training origins per symbol; label ends no later than query cutoff; preprocessing fitted on training only; fixed seed 443',
            calibration='none unless explicitly stated; raw model probabilities scored as uncalibrated',
            baseline='empirical training frequencies for classes/events; historical mean for continuous targets; flat and momentum controls separately',
            primaryMetric=('multiclass Brier' if task in CLASS_TASKS else 'pinball' if task=='quantiles' else 'QLIKE' if task=='variance' else 'integrated survival Brier' if task=='time_event' else 'absolute error'),
            falsifier='No positive paired improvement on separately held-out evaluation; development winner alone is insufficient.',
            smoke='measured execution and RSS recorded in raw results, not guessed', **extra))
    for m in ['ar', 'arima', 'ets']:
        add('statistical',m,'return','levels' if m!='ar' else 'returns')
    for m,t,x,p in [
        ('ridge','return','returns','single'),('ridge','return','returns','pooled'),
        ('ridge','excess','market','pooled'),('ridge','mfe','candle','pooled'),('ridge','mae','candle','pooled'),
        ('ridge','variance','candle','pooled'),('ridge','range','candle','pooled'),
        ('elasticnet','return','returns','single'),('elasticnet','return','market','pooled'),
        ('logistic','direction','returns','single'),('logistic','direction','market','pooled'),
        ('logistic','barrier','candle','pooled'),('logistic','breakout','candle','pooled'),
        ('logistic','reversal','candle','pooled'),('logistic','tail','market','pooled'),
        ('quantile','quantiles','returns','pooled'),('logistic','time_event','candle','pooled')]:
        add('statistical',m,t,x,p)
    for m in ['lightgbm','catboost','randomforest','extratrees']:
        for t,x in [('direction','market'),('return','returns'),('barrier','candle'),('reversal','candle'),('tail','market')]:
            add('trees',m,t,x,'pooled')
    for m,t,x,p in [
        ('locallevel','return','levels','single'),('localtrend','return','levels','single'),
        ('markov','return','returns','single'),('markov','variance','returns','single'),
        ('hmm','direction','returns','single'),('analogue','direction','shape','single'),
        ('analogue','quantiles','shape','single'),('analogue','barrier','shape','pooled'),
        ('analogue','return','market','pooled'),('analogue','time_event','shape','single'),
        ('matrixprofile','return','shape','single'),('matrixprofile','reversal','shape','single'),
        ('change_ridge','return','returns','pooled'),('change_logistic','direction','market','pooled'),
        ('analogue','excess','market','pooled')]:
            add('state',m,t,x,p)
    for m,t,x,p in [
        ('mlp','direction','returns','pooled'),('mlp','direction','market','pooled'),
        ('mlp','return','returns','pooled'),('mlp','excess','market','pooled'),
        ('mlp','barrier','candle','pooled'),('mlp','tail','market','pooled'),
        ('dlinear','return','levels','single'),('dlinear','return','returns','single'),
        ('nlinear','return','levels','single'),('nlinear','return','scaled_returns','single'),
        ('tcn','return','market','pooled'),('tcn','quantiles','levels','pooled'),
        ('nhits','return','levels','pooled'),('nbeats','return','levels','pooled'),
        ('patchtst','return','levels','pooled')]:
            add('neural',m,t,x,p)
    for m,t,x in [
        ('kronos-small','return','ohlcv'),('kronos-mini','return','ohlcv'),
        ('kronos-small','direction','sample_distribution'),('kronos-small','barrier','sample_distribution'),
        ('kronos-small','mfe','sample_distribution'),('kronos-small','excess','ohlcv'),
        ('bolt','return','levels'),('bolt','quantiles','levels'),('bolt','return','returns'),
        ('bolt','return','scaled_returns'),('chronos2','return','levels'),('chronos2','return','returns'),
        ('chronos2','return','market'),('timesfm','return','levels'),('timesfm','return','returns')]:
            add('pretrained',m,t,x,'zero_shot', contamination='Pinned weights and source cutoff required; unknown where not disclosed.')
    for m,t,x,p in [
        ('historical','variance','returns','single'),('ewma','variance','returns','single'),
        ('garch','variance','returns','single'),('gjr','variance','returns','single'),
        ('egarch','variance','returns','single'),('har_rv','variance','realized_variance','single'),
        ('student_t','tail','returns','single'),('empirical','quantiles','returns','single'),
        ('lightgbm','range','candle','pooled'),('equal','return','oos_predictions','pooled'),
        ('shrinkage','return','oos_predictions','pooled'),('stack','return','oos_predictions','pooled'),
        ('bias','return','oos_predictions','single'),('regime_combo','return','oos_predictions','pooled'),
        ('frozen_inversion','direction','oos_predictions','pooled')]:
            add('volatility_combination',m,t,x,p)
    assert len(rows)==100 and len({r['id'] for r in rows})==100
    for row in rows:
        if row['policy']=='zero_shot':row['training']='No weight fitting. Pinned pretrained context-only inference; compatible saved outputs reused and labeled.'
        elif row['method'] in ['ar','arima','ets','locallevel','localtrend','markov','hmm']:
            row['training']='Contiguous trailing prefix up to 600 closes; >=100 returns, >=200 for regimes; fixed model recipe fit at each cutoff.'
        elif row['method'] in ['historical','ewma','garch','gjr','egarch','student_t','har_rv']:
            row['training']='Contiguous trailing prefix up to 600 completed returns; >=200; no gap-crossing increment or future observation.'
        elif row['method'] in ['dlinear','nlinear','tcn','nhits','nbeats','patchtst']:
            row['training']='100 fixed gradient steps; input64; contiguous past-only series up to1000 rows, minimum160; no test early stopping.'
    return rows


def export_data():
    # The existing owner provides its calendar and prepared completed bars, not new calendar math.
    spec=importlib.util.spec_from_file_location('control_study', ROOT/'scripts/trading-forecast-study.py')
    control=importlib.util.module_from_spec(spec); spec.loader.exec_module(control)
    payload={}; hashes={}
    for tf in FRAMES:
        allrows={s:read(CONTROL/'data'/f'{s}-{tf}.json')['rows'] for s in SYMBOLS}
        start=min(control._timestamp(r[0]['timestamp']) for r in allrows.values())-pd.Timedelta(days=8)
        calendar=control._bar_windows(start,control._timestamp(control.ASOF),tf)
        slots={control._timestamp(t).isoformat():i for i,(t,end) in enumerate(calendar)}
        for symbol,rows in allrows.items():
            cleaned=[]
            for row in rows:
                stamp=control._timestamp(row['timestamp']).isoformat()
                if stamp not in slots: continue
                cleaned.append({**row,'timestamp':stamp,'availableAfter':control._timestamp(row['availableAfter']).isoformat(),'slot':slots[stamp]})
            payload[f'{symbol}/{tf}']=cleaned
            hashes[f'{symbol}/{tf}']=sha(read(CONTROL/'data'/f'{symbol}-{tf}.json'))
    manifest=dict(version=VERSION,candidates=specification(),sourceHashes=hashes,
        stageA=[1,4,7,9],stageB=[10,11,12,13,14,15],stageCHeldOutSymbols=['QQQ','IWM','TLT'],
        temporalConfirmation='Unavailable in the already-inspected frozen windows. Do not relabel old confirmation as untouched.',
        stageCPolicy='Recipes locked before evaluating newly fetched held-out symbols; shared dates remain dependent market events.',
        featureLookback=64,seed=443,minimumTrainingOrigins=80,minimumClassCount=5,
        labels=dict(direction='terminal log return outside +/-max(0.002,0.25*sigma64*sqrt(H))',
        barrier='first high/low beyond origin*exp(+/-max(0.004,sigma64*sqrt(H))); same-bar both => ambiguous',
        breakout='origin closes beyond prior20 extreme in pre-cutoff trend direction; terminal remains beyond that bound',
        reversal='pre-cutoff 8-bar return direction; terminal return opposite and larger than direction threshold',
        excursions='max high/min low relative to origin; not inferred from marginal quantiles',
        variance='mean squared close-to-close log return over target H observed steps, overnight gaps included in next close return',
        time_event='first absolute close displacement above barrier; right censored at H, survival Brier across H steps'),
        trainingPolicy='Targets complete no later than query cutoff, strict temporal purge; train-only standardization; no calibration fit on test.',
        notes=['IEX limited feed, not consolidated trade tape.','Fixed family recipes; stage A is hypothesis discovery, not trading edge.','Short horizon is prefix of full saved forecast only where explicitly recorded.'])
    save(MANIFEST,manifest);save(OUT/'data.json',payload)
    save(OUT/'windows.json',read(CONTROL/'windows.json'))
    print(json.dumps({'event':'frozen','candidates':len(manifest['candidates']),'families':len(set(r['method'] for r in manifest['candidates'])),'series':len(payload)}),flush=True)


def epoch(t):
    return pd.Timestamp(t).timestamp()


@lru_cache(maxsize=1)
def data():
    result={}
    for key,rows in read(OUT/'data.json').items():
        result[key]=dict(rows=rows, close=np.array([r['close'] for r in rows]),
            high=np.array([r['high'] for r in rows]),low=np.array([r['low'] for r in rows]),
            open=np.array([r['open'] for r in rows]),volume=np.array([r['volume'] for r in rows]),
            available=np.array([epoch(r['availableAfter']) for r in rows]),
            slot=np.array([r['slot'] for r in rows]), index={r['timestamp']:i for i,r in enumerate(rows)})
    return result


def make_example(symbol,tf,i,h):
    d=data()[f'{symbol}/{tf}']; c=d['close']; r=np.diff(np.log(c[max(0,i-64):i+1]))
    if i<64 or not np.all(d['slot'][i-64:i+1]==np.arange(d['slot'][i]-64,d['slot'][i]+1)):
        return None
    sigma=max(float(r.std(ddof=1)),1e-6); origin=c[i]
    previous=c[i-14:i]; hi=d['high'][i-13:i+1];lo=d['low'][i-13:i+1]
    atr=float(np.maximum(hi-lo,np.maximum(abs(hi-previous),abs(lo-previous))).mean())
    threshold=max(.002,.25*sigma*math.sqrt(h)); barrier=max(.004,sigma*math.sqrt(h))
    ret=np.array([np.log(c[i]/c[i-l])/sigma for l in [1,2,4,8,16,32,64]])
    volatility=np.array([np.diff(np.log(c[i-l:i+1])).std()/sigma for l in [4,8,16,32]])
    body=(c[i]-d['open'][i])/max(atr,1e-8)
    candle=np.array([body,(d['high'][i]-max(c[i],d['open'][i]))/max(atr,1e-8),
        (min(c[i],d['open'][i])-d['low'][i])/max(atr,1e-8),atr/origin,
        (c[i]-d['low'][i-19:i+1].min())/max(d['high'][i-19:i+1].max()-d['low'][i-19:i+1].min(),1e-8),
        np.log1p(d['volume'][i])-np.log1p(np.median(d['volume'][i-63:i+1]))])
    dt=pd.Timestamp(d['rows'][i]['availableAfter']).tz_convert('America/New_York')
    calendar=np.array([math.sin(2*math.pi*dt.weekday()/5),math.cos(2*math.pi*dt.weekday()/5),dt.hour/24])
    m=data()[f'SPY/{tf}'];mi=bisect_right(m['available'],d['available'][i])-1
    market_valid=mi>=64 and m['rows'][mi]['timestamp']==d['rows'][i]['timestamp'] and np.all(m['slot'][mi-64:mi+1]==np.arange(m['slot'][mi]-64,m['slot'][mi]+1))
    market=np.array([np.log(m['close'][mi]/m['close'][mi-l])/sigma for l in [1,4,8,16,32]]) if market_valid else None
    shape=np.log(c[i-19:i+1]/c[i-19])/sigma
    result=dict(symbol=symbol,timeframe=tf,i=i,origin=float(origin),cutoff=float(d['available'][i]),
        patternStart=float(d['available'][i-64]),shapeStart=float(d['available'][i-19]),sigma=sigma,threshold=threshold,barrier=barrier,
        features=dict(returns=np.r_[ret,volatility],candle=np.r_[ret,volatility,candle,calendar],
            shape=shape),
        momentum=float(np.log(c[i]/c[i-h])),targets=None)
    if market_valid:result['features']['market']=np.r_[ret,volatility,candle,calendar,market,ret[[0,2,3,4,5]]-market]
    if i+h>=len(c) or not np.all(d['slot'][i:i+h+1]==np.arange(d['slot'][i],d['slot'][i]+h+1)):return result
    future=c[i+1:i+h+1]; step=np.diff(np.log(c[i:i+h+1]));term=float(np.log(future[-1]/origin))
    up=d['high'][i+1:i+h+1]>=origin*np.exp(barrier);down=d['low'][i+1:i+h+1]<=origin*np.exp(-barrier)
    barrier_label=2
    for j,(a,b) in enumerate(zip(up,down)):
        opening=d['open'][i+j+1]
        if opening>=origin*np.exp(barrier):barrier_label=1;break
        if opening<=origin*np.exp(-barrier):barrier_label=0;break
        if a or b:barrier_label=None if a and b else 1 if a else 0;break
    direction=2 if term>threshold else 0 if term< -threshold else 1
    sign=1 if c[i]>c[i-8] else -1 if c[i]<c[i-8] else 0
    upper=float(d['high'][i-20:i].max());lower=float(d['low'][i-20:i].min())
    eligible=sign!=0 and (origin>upper if sign>0 else origin<lower)
    mt=bisect_right(m['available'],d['available'][i+h])-1
    market_valid=market_valid and mt>=0 and m['rows'][mt]['timestamp']==d['rows'][i+h]['timestamp']
    crossing=np.flatnonzero(abs(np.log(future/origin))>=barrier)
    result['labelEnd']=float(d['available'][i+h])
    result['targets']=dict(return_=term,direction=direction,barrier=barrier_label,
        breakout=int(future[-1]>upper if sign>0 else future[-1]<lower) if eligible else None,
        reversal=int(term*sign < -threshold) if sign else None,
        mfe=max(0.,float(np.log(d['high'][i+1:i+h+1].max()/origin))),mae=min(0.,float(np.log(d['low'][i+1:i+h+1].min()/origin))),
        variance=float(np.mean(step**2)),varianceSteps=(step**2).tolist(),range=float(np.log(d['high'][i+1:i+h+1].max()/d['low'][i+1:i+h+1].min())),
        tail=int(term< -barrier),time_event=int(crossing[0]+1) if len(crossing) else h+1,
        quantiles=term,excess=term-float(np.log(m['close'][mt]/m['close'][mi])) if market_valid else None)
    return result


@lru_cache(maxsize=32)
def examples(tf,h):
    return [x for s in SYMBOLS for i in range(64,len(data()[f'{s}/{tf}']['close'])-h)
        if (x:=make_example(s,tf,i,h)) and x['targets'] is not None]


def target(row,task):
    return row['targets']['return_' if task=='return' else task]


def train_set(candidate,query,h):
    rows=[r for r in examples(query['timeframe'],h) if r['labelEnd']<=query['cutoff']
        and (candidate['policy']!='single' or r['symbol']==query['symbol']) and target(r,candidate['task']) is not None
        and (candidate['inputs']!='market' or 'market' in r['features'])]
    kept=[]
    for s in SYMBOLS:
        kept.extend([r for r in rows if r['symbol']==s][-1000:])
    if len(kept)<80: raise ValueError(f'insufficient_training_origins:{len(kept)}<80')
    assert max(r['labelEnd'] for r in kept)<=query['cutoff']
    return kept


def baseline_value(task,training,h):
    y=np.array([target(r,task) for r in training],dtype=float)
    if task in CLASS_TASKS:
        return ((np.bincount(y.astype(int),minlength=CLASS_TASKS[task])+.5)/(len(y)+.5*CLASS_TASKS[task])).tolist()
    if task=='quantiles':return np.quantile(y,[.1,.5,.9]).tolist()
    if task=='time_event':return [float(np.mean(y>step)) for step in range(1,h+1)]
    return float(np.mean(y))


def loss(task,pred,truth,h):
    if task in CLASS_TASKS:
        p=np.asarray(pred);one=np.eye(CLASS_TASKS[task])[int(truth)]
        return float(np.sum((p-one)**2))
    if task=='quantiles':
        error=truth-np.asarray(pred);return float(np.mean(np.maximum(np.array([.1,.5,.9])*error,(np.array([.1,.5,.9])-1)*error)))
    if task=='variance':return float(math.log(max(pred,1e-12))+truth/max(pred,1e-12))
    if task=='time_event':return float(np.mean((np.asarray(pred)-(np.arange(1,h+1)<truth))**2))
    return abs(float(pred)-truth)


def evaluate(candidate,tf,symbol,window,short=False,seed=443,ablation=None):
    h=max(1,HORIZONS[tf]//3) if short else HORIZONS[tf]
    ident=dict(version=VERSION,recipeHash=recipe_hash(candidate['id']),candidate=candidate['id'],tf=tf,symbol=symbol,window=window['id'],h=h,seed=seed,ablation=ablation)
    path=OUT/'raw'/f'{sha(ident)}.json'
    if path.exists(): return read(path)
    begin=time.perf_counter();result={**ident,'status':'failed','stage':'A' if window['index'] in [1,4,7,9] else 'B', 'cutoff':window['cutoff']}
    try:
        d=data()[f'{symbol}/{tf}'];stamp=pd.Timestamp(window['origin']).isoformat();i=d['index'].get(stamp)
        if i is None:raise ValueError('missing_origin')
        query=make_example(symbol,tf,i,h)
        if query is None or query['targets'] is None:raise ValueError('incomplete_contiguous_history_or_targets')
        if candidate['inputs']=='market' and 'market' not in query['features']:raise ValueError('missing_contiguous_asof_market_context')
        actual_times=[d['rows'][j]['timestamp'] for j in range(i+1,i+h+1)]
        assert actual_times==[pd.Timestamp(t).isoformat() for t in window['targets'][:h]],'target_timestamp_mismatch'
        truth=target(query,candidate['task'])
        if truth is None:raise ValueError('target_not_applicable_at_origin')
        training=train_set(candidate,query,h)
        module=predictors()
        asof={key:{name:(value[:bisect_right(datum['available'],query['cutoff'])] if name not in ['index'] else None)
            for name,value in datum.items() if name!='index'} for key,datum in data().items()}
        safequery={k:v for k,v in query.items() if k not in ['targets','labelEnd']}
        safequery['componentRecipes']={key:recipe_hash(key) for key in ['ridge-return-returns-pooled','ar-return-returns-single','bolt-return-levels-zero_shot']}
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always');prediction,detail=module.predict(candidate,training,safequery,h,seed,ablation,CONTROL,asof)
        arr=np.asarray(prediction,dtype=float)
        if not np.all(np.isfinite(arr)):raise ValueError('nonfinite_prediction')
        if candidate['task'] in CLASS_TASKS and (len(arr)!=CLASS_TASKS[candidate['task']] or min(arr)<0 or abs(arr.sum()-1)>1e-6):raise ValueError('malformed_probabilities')
        if candidate['task']=='variance' and float(arr)<=0:raise ValueError('nonpositive_variance')
        if candidate['task']=='time_event' and (len(arr)!=h or min(arr)<0 or max(arr)>1 or np.any(np.diff(arr)>1e-12)):raise ValueError('malformed_survival_function')
        if candidate['task']=='quantiles' and len(arr)!=3:raise ValueError('wrong_quantile_length')
        policybase=baseline_value(candidate['task'],training,h)
        commontraining=train_set({**candidate,'policy':'single','inputs':'returns'},query,h)
        base=baseline_value(candidate['task'],commontraining,h)
        candidate_loss=loss(candidate['task'],prediction,truth,h);baseline_loss=loss(candidate['task'],base,truth,h)
        if candidate['task']=='variance':
            actualsteps=query['targets']['varianceSteps'];predsteps=detail.get('stepVariance',[prediction]*h)
            if len(predsteps)!=h or min(predsteps)<=0:raise ValueError('invalid_per_step_variance')
            candidate_loss=float(np.mean([loss('variance',p,y,1) for p,y in zip(predsteps,actualsteps)]))
            baseline_loss=float(np.mean([loss('variance',base,y,1) for y in actualsteps]))
            detail['observedSquaredLogReturns']=actualsteps
        import psutil
        result.update(status='ok',prediction=prediction,actual=truth,baseline=base,
            loss=candidate_loss,baselineLoss=baseline_loss,policyMatchedBaseline=policybase,
            task=candidate['task'],method=candidate['method'],inputs=candidate['inputs'],policy=candidate['policy'],
            trainingCount=len(training),latestTrainingTarget=max(r['labelEnd'] for r in training),labelEnd=query['labelEnd'],
            targetTimestamps=actual_times,origin=query['origin'],sigma=query['sigma'],threshold=query['threshold'],
            momentum=query['momentum'],detail=detail,warnings=[str(w.message) for w in caught][:10],
            processRssMiB=psutil.Process().memory_info().rss/1024**2)
    except Exception as error:
        result.update(reason=f'{type(error).__name__}: {error}',traceback=traceback.format_exc(limit=4))
    result['seconds']=time.perf_counter()-begin
    save(path,result)
    print(json.dumps({k:result.get(k) for k in ['candidate','tf','symbol','window','h','status','reason','seconds']}),flush=True)
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['freeze','run','smoke','report']);p.add_argument('--group');p.add_argument('--method');p.add_argument('--stage',default='A');p.add_argument('--shard',type=int,default=0);p.add_argument('--shards',type=int,default=1)
    args=p.parse_args()
    if args.command=='freeze':return export_data()
    manifest=read(MANIFEST);candidates=[c for c in manifest['candidates'] if (not args.group or c['group']==args.group) and (not args.method or c['method']==args.method)]
    if args.command=='report':return report()
    windows=read(OUT/'windows.json');indices=manifest['stage'+args.stage]
    for ci,candidate in enumerate(candidates):
        if ci%args.shards!=args.shard:continue
        for tf in (['1Hour','1Week'] if args.command=='smoke' else FRAMES):
            for wi in (indices[:1] if args.command=='smoke' else indices):
                for symbol in (['SPY'] if args.command=='smoke' else SYMBOLS):
                    evaluate(candidate,tf,symbol,windows[tf][wi])


def report():
    rows=[read(p) for p in (OUT/'raw').glob('*.json')];groups=defaultdict(list)
    for r in rows:groups[(r['candidate'],r['tf'],r['h'],r['recipeHash'],r['stage'],r['seed'],str(r['ablation']))].append(r)
    summary=[]
    for (c,tf,h,recipe,stage,seed,ablation),allrows in sorted(groups.items()):
        ok=[r for r in allrows if r['status']=='ok'];bydate=defaultdict(list)
        for r in ok:bydate[r['window']].append(r['baselineLoss']-r['loss'])
        differences=np.array([np.mean(bydate[k]) for k in sorted(bydate)]);ci=None
        if len(differences)>=6:
            rng=np.random.default_rng(443);n=len(differences);boot=[]
            for _ in range(1000):
                starts=rng.integers(0,n,size=math.ceil(n/2));indices=np.array([[s%n,(s+1)%n] for s in starts]).ravel()[:n]
                boot.append(differences[indices].mean())
            ci=np.quantile(boot,[.025,.975]).tolist()
        summary.append(dict(candidate=c,timeframe=tf,horizon=h,scheduled=len(allrows),available=len(ok),windows=len(bydate),
            baselineLoss=float(np.mean([r['baselineLoss'] for r in ok])) if ok else None,
            candidateLoss=float(np.mean([r['loss'] for r in ok])) if ok else None,
            pairedImprovement=float(differences.mean()) if len(differences) else None,
            circularTwoWindowBlockBootstrap95=ci,recipeHash=recipe,stage=stage,seed=seed,ablation=ablation,
            seconds=sum(r['seconds'] for r in allrows),failures=dict(Counter(r.get('reason') for r in allrows if r['status']!='ok'))))
    stamp=time.strftime('%Y%m%dT%H%M%S',time.gmtime());save(OUT/'reports'/f'{stamp}.json',dict(rows=len(rows),results=summary))
    print(json.dumps({'records':len(rows),'ok':sum(r['status']=='ok' for r in rows),'failed':sum(r['status']!='ok' for r in rows),'groups':len(summary)}),flush=True)


@lru_cache(maxsize=1)
def predictors():
    spec=importlib.util.spec_from_file_location('discovery_models',ROOT/'scripts/trading-model-discovery-models.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=128)
def recipe_hash(candidate_id):
    import inspect
    manifest=read(MANIFEST);candidate=next(c for c in manifest['candidates'] if c['id']==candidate_id);module=predictors()
    names=module.source_owners(candidate['method'],candidate['inputs'])
    sources={name:inspect.getsource(getattr(module,name)) for name in names}
    for function in [make_example,train_set,target,baseline_value,loss,evaluate]:sources[function.__name__]=inspect.getsource(function)
    if candidate['method'] in ['dlinear','nlinear','tcn','nhits','nbeats','patchtst','chronos2','timesfm'] or (candidate['method']=='bolt' and candidate['inputs']!='levels'):
        sources['neural']=hashlib.sha256((ROOT/'scripts/trading-model-discovery-neural.py').read_bytes()).hexdigest()
    return sha({'candidate':candidate,'data':manifest['sourceHashes'],'labels':manifest['labels'],'version':VERSION,'source':sources})


if __name__=='__main__':main()
