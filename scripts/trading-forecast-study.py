"""Explicit finite Kronos study. Never starts the app or changes live settings."""
# Entity: Trading
# Relationship: Executes the owner-requested frozen market screen and bounded parameter study through existing forecast computations, retaining all outputs separately from operational settings.

import argparse
from dataclasses import asdict
from functools import lru_cache
from concurrent.futures import ProcessPoolExecutor
import hashlib
import inspect
import json
import math
from pathlib import Path
import random
import sys
import time
from uuid import UUID, uuid5

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps' / 'python-models'))
from app.python_models.alpaca_market_data import HistoricalBars, MarketBar
from app.python_models.trading_forecast import (_MODELS, _timestamp, _bar_windows, _prepare_history,
    _read_completed_pool, _forecast_market_bars, _valid_bar, price_forecast_defaults, _kronos_predictor)
from app.python_models.trading_forecast_validation import recent_fit_metrics, fit_tolerance, sample_quality, FIT_RULE_VERSION
from app.python_models.trading_chart_context import supertrend
from app.python_models.trading_statistics import volatility_comparison

SYMBOLS = ('RDW', 'SPY', 'AAPL', 'JPM', 'XOM', 'JNJ')
FRAMES = ('1Hour', '2Hour', '4Hour', '1Day', '1Week')
SCOPE = ('cc1deb71-d059-46b8-975d-e2473dacf132', 'deck_builder', 'card_trading_workbench')
ASOF = '2026-11-14T01:00:00Z'
TRAINING_END = '2024-07-01T00:00:00Z'
NAMESPACE = UUID('317eaa71-cd1c-4adb-9cb2-6e143647b6c1')
WORKERS = 2
MAX_NEW_CASES = None
EXPOSED = {
 '1Hour': [('2026-10-23T13:00:00Z','2026-10-26T15:00:00Z'),('2026-11-06T14:00:00Z','2026-11-09T16:00:00Z'),('2026-11-10T14:00:00Z','2026-11-13T20:00:00Z')],
 '2Hour': [('2026-11-11T14:00:00Z','2026-11-13T20:00:00Z')],
 '4Hour': [('2026-11-06T12:00:00Z','2026-11-13T20:00:00Z')],
 '1Day': [('2026-10-01T00:00:00Z','2026-10-14T23:59:59Z'),('2026-10-19T00:00:00Z','2026-11-13T23:59:59Z')],
 '1Week': [('2026-06-29T00:00:00Z','2026-11-13T23:59:59Z')],
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded=json.dumps(value, indent=2, allow_nan=False, default=lambda x:x.item() if isinstance(x,np.generic) else str(x))
    temporary=path.with_suffix(path.suffix+'.writing')
    with temporary.open('x', encoding='utf-8') as stream:
        stream.write(encoded)
    temporary.rename(path)


def append_result(out,name,value):
    import msvcrt
    lock_path=out/'artifact-append.lock'
    with lock_path.open('a+b') as lock:
        if lock.tell()==0: lock.write(b'0'); lock.flush()
        lock.seek(0); msvcrt.locking(lock.fileno(),msvcrt.LK_LOCK,1)
        try:
            with (out/name).open('a',encoding='utf-8') as stream:
                stream.write(json.dumps(value,allow_nan=False,default=lambda x:x.item() if isinstance(x,np.generic) else str(x))+'\n')
        finally:
            lock.seek(0); msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def baseline(tf):
    settings = price_forecast_defaults(tf)
    if tf == '1Week': settings.update(history_limit=48, horizon=5, temperature=.5, top_p=.75, sample_count=16)
    return {**settings, 'top_k': 0, 'seed': 443, 'model_variant': 'small'}


def canonical(config):
    result = dict(config)
    if result['top_k'] > 0: result['top_p'] = 1.
    if result['top_k'] == 1: result.update(temperature=1., seed=443)
    return result


def prepare(out):
    if (out/'manifest.json').exists():
        preflight(out)
        print('Frozen manifest and all inputs verified; not replacing them.', flush=True); return
    out.mkdir(parents=True, exist_ok=True)
    from app.python_models.trading_forecast_store import read_forecasts
    weekly = read_forecasts(*SCOPE, 'caff4da9-b1db-4808-981d-9749a2c931e8')
    expected = dict(historyLimit=48, sampleCount=16, temperature=.5, topP=.75, topK=0, seed=443, modelVariant='mini', garchReturns=200)
    assert weekly['horizon'] == 5 and all(weekly['parameters'][key] == value for key,value in expected.items())
    prior_files = list((ROOT/'outputs/trader-input-sensitivity-2026-11-15').rglob('*.json*'))
    prior_files += list((ROOT/'outputs/01a1a895-17eb-70f2-aaa7-825737e1b728').rglob('*.json*'))
    prior_files += list((ROOT/'outputs/01a1a895-17eb-70f2-aaa7-825737e1b728').glob('*.xlsx'))
    protected = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in prior_files}
    from app.python_models.postgres import connect_postgres
    with connect_postgres() as connection, connection.cursor() as cursor:
        cursor.execute('SELECT forecast_id,payload FROM ag_catalog.trading_forecasts WHERE project_id=%s', (SCOPE[0],))
        protected_records = {str(key): digest(value) for key,value in cursor.fetchall()}
    owners = ['trading_forecast.py','trading_forecast_validation.py','trading_chart_context.py','trading_statistics.py']
    manifest = dict(studyId=out.name, asOf=ASOF, symbols=SYMBOLS, timeframes=FRAMES,
        checkpoint={variant:_MODELS[variant][:4] for variant in ('mini','small')},
        productionRule=FIT_RULE_VERSION, workingWeeklyRecord=weekly['forecastId'], weeklySettings=expected,
        settings={tf:baseline(tf) for tf in FRAMES}, seeds=[443,444,445,446,447],
        modelThreads=4, contextBounds=[16,400], temperatureBounds=[.3,1.5], topPBounds=[.5,1.],
        topKValues=[0,1,2,5,10,50], sampleCounts=[1,4,8,10,16],
        mixedBudgetPerTimeframe=64, refinementBudgetPerTimeframe=0,
        parameterBudgetNote='Two endpoint OFAT probes per factor plus active top-k modes; 32 seeded mixed configurations per RDW/SPY/timeframe. No outcome-driven budget extension.',
        modelPolicy='Small primary; mini paired fixed-settings control on RDW/SPY. Weekly settings custom. No normal Forecast-click retries in this study.',
        protection=protected, protectedRecords=protected_records,
        ownerHashes={name:hashlib.sha256((ROOT/'apps/python-models/app/python_models'/name).read_bytes()).hexdigest() for name in owners},
        numericalTolerance='Diagnostic only: 8 * float32 epsilon * max(1, abs(all OHLC)). Production strict validity unchanged.',
        eventMatching='Same direction, one-to-one within +/-2 bars; maximize matches then minimize absolute lag then chronological tie-break. Signed lag=projected-actual.',
        directionBaseline='sign(origin close - close H completed bars before origin), with the same origin quote-tick flat threshold.',
        metricPolicy='All scheduled windows and usable-only separately; actual flat excluded and reported; predicted flat abstention. Strict fit diagnostic only. No fitting thresholds changed.',
        selectionRule='Development only: rank by usable terminal hit rate over all scheduled nonflat windows, usable coverage, negative terminal-return error, negative normalized MAE, stable config hash. Mixed initial screen on dev09; top2 per ticker/TF rechecked dev07/08/09 at seed443, then winner checked seeds443-447. Lock before confirmation. One winner per RDW/SPY/TF; best pooled RDW/SPY winner perTF transfers to other four symbols.',
        confirmationPolicy='Latest10 previously-unscored nonoverlapping windows; preceding10 development. Known scored intervals union excluded across all symbols. Retrospective confirmation, not prospectively collected blind data. Confirmation uses seed443; finalist seed robustness is separate development evidence.',
        exposedIntervals=EXPOSED, postTrainingOnly=True, publishedToApp=False)
    write_new(out/'manifest.json',manifest)
    window_map={}
    for tf in FRAMES:
        horizon=baseline(tf)['horizon']
        calendar=[(stamp,end) for stamp,end in _bar_windows(_timestamp(TRAINING_END),_timestamp(ASOF),tf)
                  if stamp>=_timestamp(TRAINING_END) and end<=_timestamp(ASOF)]
        chosen=[]; end=len(calendar)
        while len(chosen)<20 and end>=horizon+1:
            targets=calendar[end-horizon:end]; origin=calendar[end-horizon-1]
            if not any(_timestamp(lo)<=stamp<=_timestamp(hi) for stamp,_ in targets for lo,hi in EXPOSED[tf]):
                chosen.append(dict(origin=origin[0].isoformat(),cutoff=origin[1].isoformat(),
                    targets=[stamp.isoformat() for stamp,_ in targets],targetAvailability=[end.isoformat() for _,end in targets]))
            end-=horizon
        chosen.reverse()
        for index,window in enumerate(chosen): window.update(index=index,split='development' if index<10 else 'confirmation',id=f'{tf}-{index:02d}')
        window_map[tf]=chosen
    write_new(out/'windows.json',window_map)
    for symbol in SYMBOLS:
        for tf in FRAMES:
            path=out/'data'/f'{symbol}-{tf}.json'
            if path.exists(): continue
            oldest=_timestamp(window_map[tf][0]['cutoff'])
            begin=oldest-pd.Timedelta(days=1200*(8 if tf=='1Week' else 3))
            bars=_read_completed_pool(symbol,tf,begin,_timestamp(ASOF),1400)
            rows=[]; reason=bars.diagnostics
            if bars.status=='available' and not bars.diagnostics:
                try: rows,_=_prepare_history(bars,_timestamp(ASOF),10000,require_full_window=False)
                except Exception as error: reason=str(error)
            payload=dict(snapshot=asdict(bars),rows=rows,reason=reason,snapshotHash=digest(asdict(bars)))
            write_new(path,payload)
            print(json.dumps(dict(event='data_frozen',symbol=symbol,timeframe=tf,bars=len(rows),reason=reason)),flush=True)


@lru_cache(maxsize=32)
def dataset(directory,symbol,tf):
    data=read(Path(directory)/'data'/f'{symbol}-{tf}.json')
    raw=data['snapshot']; bars=HistoricalBars(**{**raw,'bars':[MarketBar(**row) for row in raw['bars']]})
    return data,bars


def sign(value,tick):
    return 0 if abs(value)<=tick or math.isclose(abs(value),tick,abs_tol=1e-12,rel_tol=1e-12) else (1 if value>0 else -1)


@lru_cache(maxsize=600)
def frozen_outcome(directory,symbol,tf,window_id):
    """Scheduled market outcomes exist independently of model availability."""
    out=Path(directory); data,_=dataset(directory,symbol,tf)
    window=next(w for w in read(out/'windows.json')[tf] if w['id']==window_id)
    lookup={_timestamp(r['timestamp']):r for r in data['rows']}
    actual=[lookup.get(_timestamp(t)) for t in window['targets']]
    before=[r for r in data['rows'] if _timestamp(r['availableAfter'])<=_timestamp(window['cutoff'])
            and _timestamp(r['timestamp'])<=_timestamp(window['origin'])]
    if data['reason'] or any(r is None for r in actual) or not before or _timestamp(before[-1]['timestamp'])!=_timestamp(window['origin']):
        return dict(status='unavailable',actualDirection=None,trendBaselineDirection=None,trendBaselineCorrect=None)
    origin=before[-1]['close']; h=len(actual); tick=.01 if origin>=1 else .0001
    direction=sign(actual[-1]['close']-origin,tick)
    trend=sign(origin-before[-h-1]['close'],tick) if len(before)>h else None
    return dict(status='available',actualDirection=direction,trendBaselineDirection=trend,
        trendBaselineCorrect=trend==direction if direction and trend is not None else None)


@lru_cache(maxsize=600)
def completed_history(directory,symbol,tf,cutoff):
    data,_=dataset(directory,symbol,tf); at=_timestamp(cutoff)
    return [r for r in data['rows'] if _timestamp(r['availableAfter'])<=at]


def verify_trial(out,trial):
    data,_=dataset(str(out),trial['symbol'],trial['timeframe'])
    window=next(w for w in read(out/'windows.json')[trial['timeframe']] if w['id']==trial['window'])
    assert trial['snapshot']==data['snapshotHash'] and trial['cutoff']==window['cutoff'], 'Trial snapshot/cutoff drift'
    identity={k:trial[k] for k in ('symbol','timeframe','window','configuration','snapshot')}
    assert digest(identity)==trial['case'], 'Trial identity drift'
    record=trial.get('record')
    if record:
        expected=_MODELS[trial['configuration']['model_variant']][:4]
        assert tuple(record[k] for k in ('modelRef','modelRevision','tokenizerRef','tokenizerRevision'))==tuple(expected), 'Model/tokenizer drift'
        assert _timestamp(record['cutoff'])==_timestamp(window['cutoff']), 'Model cutoff drift'
        if record.get('points'):
            assert [_timestamp(r['timestamp']) for r in record['points']]==[_timestamp(t) for t in window['targets']], 'Target timestamp drift'
        if record.get('history'):
            history=completed_history(str(out),trial['symbol'],trial['timeframe'],window['cutoff'])[-trial['configuration']['history_limit']:]
            assert record['history']==history, 'Model input history drift'
    if trial.get('actual'):
        lookup={_timestamp(r['timestamp']):r for r in data['rows']}
        assert trial['actual']==[lookup[_timestamp(t)] for t in window['targets']], 'Actual target drift'
    return trial


def preflight(out):
    """Fail closed on frozen-input or inference-owner drift; never rerun to hide it."""
    manifest=read(out/'manifest.json'); windows=read(out/'windows.json')
    assert manifest['settings']=={tf:baseline(tf) for tf in FRAMES}, 'Baseline settings drift'
    assert manifest['checkpoint']=={v:list(_MODELS[v][:4]) for v in ('mini','small')}, 'Checkpoint drift'
    assert manifest['productionRule']==FIT_RULE_VERSION, 'Acceptance rule drift'
    for tf in FRAMES:
        calendar=_bar_windows(_timestamp(TRAINING_END),_timestamp(ASOF),tf)
        chosen=[]; end=len(calendar); horizon=baseline(tf)['horizon']
        while len(chosen)<20 and end>=horizon+1:
            targets=calendar[end-horizon:end]; origin=calendar[end-horizon-1]
            if not any(_timestamp(lo)<=stamp<=_timestamp(hi) for stamp,_ in targets for lo,hi in EXPOSED[tf]):
                chosen.append(dict(origin=origin[0].isoformat(),cutoff=origin[1].isoformat(),
                    targets=[stamp.isoformat() for stamp,_ in targets],targetAvailability=[at.isoformat() for _,at in targets]))
            end-=horizon
        chosen.reverse()
        for i,w in enumerate(chosen): w.update(index=i,split='development' if i<10 else 'confirmation',id=f'{tf}-{i:02d}')
        assert chosen==windows[tf], 'Frozen calendar/window drift'
        for symbol in SYMBOLS:
            data,bars=dataset(str(out),symbol,tf)
            assert digest(data['snapshot'])==data['snapshotHash'], 'Raw snapshot drift'
            if data['rows']:
                rows,_=_prepare_history(bars,_timestamp(ASOF),10000,require_full_window=False)
                assert rows==data['rows'], 'Completed-bar derivation drift'
    owners={}
    for name,original in manifest['ownerHashes'].items():
        raw=(ROOT/'apps/python-models/app/python_models'/name).read_bytes()
        current=hashlib.sha256(raw).hexdigest(); restored=raw.decode()
        if current!=original:
            if name=='trading_forecast.py':
                start=restored.index("        if saved.get('kind') == 'study':")
                stop=restored.index('        if not saved.get("history")',start)
                restored=restored[:start]+restored[stop:]
            elif name=='trading_forecast_validation.py':
                restored=restored.replace('_timestamp, _valid_bar, _future_timestamps, _bar_windows','_timestamp, _valid_bar, _future_timestamps')
                start=restored.index('        canonical = dict(_bar_windows(')
                stop=restored.index('        if (observed[-1]',start)
                restored=restored[:start]+restored[stop:]
            assert hashlib.sha256(restored.encode()).hexdigest()==original, f'Unreviewed owner drift: {name}'
        owners[name]=dict(original=original,current=current,reviewedOriginalReconstruction=True)
    path=out/'method-revision.json'
    contract=dict(version='study-audit-v2',windowsHash=digest(windows),owners=owners,
        changes='Study-only read context and saved replay cutoff recheck. Removing exactly those additions in memory reproduces each original owner SHA256. Neither changes raw inference or study metrics. Ranking now weights seed clusters equally and includes unavailable scheduled outcomes.',
        legacyProvenance='Initial trials did not record this revision. Their original checkpoint, exact frozen model inputs and targets are individually verified; no retrospective claim of a pre-inference function hash.',
        helperHashes={f.__name__:hashlib.sha256(inspect.getsource(f).encode()).hexdigest()
            for f in (measurements,validity,events,frozen_outcome,rank_trials)})
    if path.exists(): assert read(path)==contract, 'Study method drift after audit revision'
    else: write_new(path,contract)


def require_cases(out,jobs):
    missing=[]
    for _,symbol,tf,window,config,_ in jobs:
        data,_=dataset(str(out),symbol,tf)
        key=digest(dict(symbol=symbol,timeframe=tf,window=window['id'],configuration=canonical(config),snapshot=data['snapshotHash']))
        path=out/'trials'/f'{key}.json'
        if not path.exists(): missing.append(key); continue
        trial=verify_trial(out,read(path))
        assert trial.get('metrics') is not None or trial.get('reason'), 'Missing result or explicit unavailability'
    if missing: raise RuntimeError(f'Incomplete scheduled coverage: {len(set(missing))} cases missing; selection remains locked.')


def flips(initial,rows):
    result=[]; previous=initial
    for i,row in enumerate(rows,1):
        if row['direction']!=previous: result.append((i,row['direction']))
        previous=row['direction']
    return result


def events(initial,actual,predicted):
    observed, projected=flips(initial,actual),flips(initial,predicted)
    @lru_cache(None)
    def match(i,j):
        if i==len(observed) or j==len(projected): return ()
        choices=[match(i+1,j),match(i,j+1)]
        if observed[i][1]==projected[j][1] and abs(observed[i][0]-projected[j][0])<=2:
            choices.append(((observed[i][0],projected[j][0],observed[i][1]),)+match(i+1,j+1))
        return min(choices,key=lambda xs:(-len(xs),sum(abs(a-b) for a,b,_ in xs),xs))
    pairs=match(0,0)
    return dict(actualFlips=observed,projectedFlips=projected,matched=len(pairs),falseWarnings=len(projected)-len(pairs),
        missedFlips=len(observed)-len(pairs),signedLagBars=[p-a for a,p,_ in pairs],
        stateMatches=sum(a['direction']==p['direction'] for a,p in zip(actual,predicted)),bars=len(actual),
        persistenceStateMatches=sum(a['direction']==initial for a in actual),
        precision=len(pairs)/len(projected) if projected else None,recall=len(pairs)/len(observed) if observed else None)


def validity(record,atr):
    paths=record.get('samplePaths',[]); tick=.01 if record['history'][-1]['close']>=1 else .0001
    details=[]; first=[]; invalid=0; numerical=0; total=0
    for path in paths:
        initial=None
        for index,b in enumerate(path.get('points',[]),1):
            total+=1
            if _valid_bar(b): continue
            invalid+=1; initial=initial or index
            vals=[b.get(k) for k in ('open','high','low','close','volume')]
            reasons=[]
            if any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in vals):
                reasons=[dict(condition='nonfinite',size=None)]
            else:
                for reason,size in [('low_above_body',b['low']-min(b['open'],b['close'])),('high_below_body',max(b['open'],b['close'])-b['high'])]:
                    if size>0: reasons.append(dict(condition=reason,size=size,ticks=size/tick,atr=size/atr if atr else None))
                if min(vals[:4])<=0: reasons.append(dict(condition='nonpositive_price',size=abs(min(vals[:4]))))
                if vals[4]<0: reasons.append(dict(condition='negative_volume',size=abs(vals[4])))
            tolerance=float(8*np.finfo(np.float32).eps*max(1,*[abs(v) for v in vals[:4] if isinstance(v,(int,float)) and math.isfinite(v)]))
            noise=bool(reasons) and all(r['condition'] in ('low_above_body','high_below_body') and r['size']<=tolerance for r in reasons)
            numerical+=noise
            details.append(dict(path=path.get('sampleIndex'),bar=index,reasons=reasons,numericalBoundaryOnly=noise,tolerance=tolerance))
        if len(path.get('points',[]))!=record['horizon']: initial=initial or 1
        first.append(initial)
    return dict(totalBars=total,invalidBars=invalid,invalidPaths=sum(x is not None for x in first),totalPaths=len(paths),
        numericalBoundaryBars=numerical,firstInvalidSteps=first,violations=details,
        prefixSurvival=[sum(first_bad is None or first_bad>h for first_bad in first) for h in range(1,record['horizon']+1)])


def measurements(record,actual,history,tolerance):
    origin=history[-1]['close']; tick=tolerance['flatTolerance']; chart=record.get('chart',{})
    realized=sign(actual[-1]['close']-origin,tick)
    h=len(actual); trend_baseline=sign(origin-history[-h-1]['close'],tick) if len(history)>h else None
    result=dict(actualDirection=realized,trendBaselineDirection=trend_baseline,
        trendBaselineCorrect=trend_baseline==realized if realized and trend_baseline is not None else None,
        quality=sample_quality(record),validity=validity(record,tolerance['atr14']), raw=None,valid=None)
    for name,closes in [('raw',[b.get('close') for b in record.get('points',[])]),('valid',[s['mean'] for s in chart.get('steps',[])])]:
        if len(closes)!=h or any(not isinstance(x,(float,int)) or not math.isfinite(x) or x<=0 for x in closes): continue
        metrics=recent_fit_metrics(closes,[a['close'] for a in actual],origin,tolerance['priceTolerance'],tick,actual_ranges=[(a['low'],a['high']) for a in actual])
        metrics.update(signedBias=float(np.mean(np.asarray(closes)-[a['close'] for a in actual])),
            normalizedMae=metrics['priceMae']/origin,meanPriceErrorRatio=metrics['priceMae']/metrics['unchangedCloseMae'] if metrics['unchangedCloseMae'] else None,
            rankIC=float(spearmanr(closes,[a['close'] for a in actual]).statistic) if np.ptp(closes)>0 and np.ptp([a['close'] for a in actual])>0 else None)
        result[name]=metrics
    result['strictAccepted']=bool(result['quality']['status']=='available' and result['valid'] and result['valid']['fitPass'])
    if result['raw'] and result['valid']:
        result['filterDirectionChanged']=result['raw']['predictedDirection']!=result['valid']['predictedDirection']
        result['filterMaxMeanShift']=max(abs(p['close']-s['mean']) for p,s in zip(record['points'],chart['steps']))
    actual_st=supertrend(history,forecast_rows=actual)
    result['supertrend']=dict(actualFlips=flips(actual_st['direction'],actual_st['projection']),initialDirection=actual_st['direction'],mean=None,paths=[])
    if chart.get('candles'):
        predicted=supertrend(history,forecast_rows=chart['candles'])
        assert predicted['points']==actual_st['points']
        result['supertrend']['mean']=events(actual_st['direction'],actual_st['projection'],predicted['projection'])
    indices={p['sampleIndex'] for p in chart.get('trajectories',[])}
    for path in record.get('samplePaths',[]):
        if path['sampleIndex'] not in indices: continue
        predicted=supertrend(history,forecast_rows=path['points'])
        assert predicted['points']==actual_st['points']
        result['supertrend']['paths'].append(dict(sampleIndex=path['sampleIndex'],**events(actual_st['direction'],actual_st['projection'],predicted['projection'])))
    return result


def run_case(out,symbol,tf,window,config,arm):
    config=canonical(config); data,bars=dataset(str(out),symbol,tf)
    identity=dict(symbol=symbol,timeframe=tf,window=window['id'],configuration=config,snapshot=data['snapshotHash'])
    key=digest(identity); path=out/'trials'/f'{key}.json'
    recovered=None
    if path.exists():
        try: previous=read(path)
        except json.JSONDecodeError:
            text=path.read_text(encoding='utf-8'); at=text.index('"record":')+len('"record":')
            recovered,_=json.JSONDecoder().raw_decode(text[at:].lstrip())
            assert recovered.get('samplePaths') and recovered['modelExecution']=='completed'
            path.rename(path.with_suffix('.incomplete'))
            print(json.dumps(dict(event='recovered_raw_output',case=key,noModelRerun=True)),flush=True)
        else:
            verify_trial(out,previous)
            append_result(out,'references.jsonl',dict(arm=arm,case=key,window=window['id'],symbol=symbol,timeframe=tf))
            return previous
    result=dict(case=key,arm=arm,**identity,split=window['split'],cutoff=window['cutoff'],status='unavailable',reason=None,record=None,metrics=None,
        outcome=frozen_outcome(str(out),symbol,tf,window['id']),methodRevision='study-audit-v2')
    lookup={_timestamp(row['timestamp']):row for row in data['rows']}
    actual=[lookup.get(_timestamp(t)) for t in window['targets']]
    before=[r for r in data['rows'] if _timestamp(r['availableAfter'])<=_timestamp(window['cutoff']) and _timestamp(r['timestamp'])<=_timestamp(window['origin'])]
    if data['reason'] or any(a is None for a in actual) or not before or _timestamp(before[-1]['timestamp'])!=_timestamp(window['origin']):
        result['reason']=data['reason'] or 'Missing origin/target observations; no imputation or replacement window.'
    elif config['history_limit']+config['horizon']>_MODELS[config['model_variant']][4] or len(before)<config['history_limit']:
        result['reason']='Full requested context unavailable or model context capacity exceeded; no truncation.'
    elif config['model_variant']=='small' and config['history_limit']>256 and config['sample_count']>8:
        result['reason']='Memory envelope: prior small400/N16 run was interrupted for memory pressure. This study permits >256 context only with <=8 samples.'
    else:
        tolerance=fit_tolerance(before[-baseline(tf)['history_limit']:])
        started=time.perf_counter()
        record=recovered or _forecast_market_bars(symbol,tf,end=window['cutoff'],include_volatility=False,include_replay=False,_bars=bars,**config)
        result.update(status=record['status'],record=record,seconds=time.perf_counter()-started)
        if recovered: result.update(recoveredArtifactWrite=True,seconds=record['runtime']['seconds'])
        if record.get('history') and record.get('samplePaths'):
            assert [_timestamp(p['timestamp']) for p in record['points']]==[_timestamp(t) for t in window['targets']]
            assert all(_timestamp(b['availableAfter'])<=_timestamp(window['cutoff']) for b in record['history'])
            result['metrics']=measurements(record,actual,before[-400:],tolerance)
            result['actual']=actual
            result['indicatorHistory']=before[-400:]
        else: result['reason']=record.get('diagnostics') or record['status']
    write_new(path,result)
    append_result(out,'trials.jsonl',result)
    append_result(out,'references.jsonl',dict(arm=arm,case=key,window=window['id'],symbol=symbol,timeframe=tf))
    m=result.get('metrics') or {}; q=m.get('quality',{})
    print(json.dumps(dict(event='trial',arm=arm,symbol=symbol,tf=tf,window=window['id'],model=config['model_variant'],status=result['status'],valid=q.get('validPaths'),total=q.get('requestedPaths'),terminal=(m.get('valid') or {}).get('terminalDirectionCorrect'),seconds=result.get('seconds'),reason=result['reason'])),flush=True)
    return result


def configurations(tf,symbol,excluded=()):
    base=baseline(tf); choices=[]
    changes={'history_limit':[16,min(400,max(base['history_limit']*2,128))], 'temperature':[.3,1.5],
        'top_p':[.5,1.], 'top_k':[1,2,5,10,50], 'sample_count':[1,4,16], 'seed':[444,445,446,447]}
    for factor,values in changes.items():
        for value in values:
            config=canonical({**base,factor:value})
            if config!=base: choices.append((factor,config))
    for context,temperature,top_p in ((128,1.,.9),(48,.6,.75),(40,.8,.75)):
        config=canonical({**base,'history_limit':context,'temperature':temperature,'top_p':top_p,'sample_count':16})
        if config!=base: choices.append(('known-recipe',config))
    rng=random.Random(443+FRAMES.index(tf)*10+SYMBOLS.index(symbol)); unique=set(excluded)|{digest(c) for _,c in choices}; mixed=[]
    while len(mixed)<32:
        config=canonical({**base,'history_limit':rng.choice(sorted({16,32,48,64,90,128,256,400,base['history_limit']})),
            'temperature':rng.choice([.3,.5,.6,.8,1.,1.2,1.5]),'top_k':rng.choice([0,0,0,2,5,10,50]),
            'top_p':rng.choice([.5,.65,.75,.9,1.]),'sample_count':rng.choice([1,4,8,10,16])})
        if config['history_limit']>256 and config['sample_count']>8: continue
        key=digest(config)
        if key in unique or config==base: continue
        unique.add(key); mixed.append(('mixed',config))
    return choices+mixed


def worker_init():
    torch.set_num_threads(4)


def execute_job(job):
    return run_case(*job)['case']


def run_jobs(jobs):
    if not jobs: return
    out=jobs[0][0]
    budget=out/'execution-budget.json'
    if not budget.exists():
        write_new(budget,dict(maxKronosExecutions=1000,reason='Latest owner instruction: approximately400 existing plus600 more; no configuration optimization.'))
    existing={path.stem:read(path) for path in (out/'trials').glob('*.json')}
    completed=sum((r.get('record') or {}).get('modelExecution')=='completed' for r in existing.values())
    remaining=max(0,read(budget)['maxKronosExecutions']-completed)
    if MAX_NEW_CASES is not None: remaining=min(remaining,MAX_NEW_CASES)
    pending=[]
    for job in jobs:
        _,symbol,tf,window,config,arm=job; data,_=dataset(str(out),symbol,tf)
        key=digest(dict(symbol=symbol,timeframe=tf,window=window['id'],configuration=canonical(config),snapshot=data['snapshotHash']))
        if key in existing:
            append_result(out,'references.jsonl',dict(arm=arm,case=key,window=window['id'],symbol=symbol,timeframe=tf))
        elif len(pending)<remaining: pending.append(job)
    print(json.dumps(dict(event='execution_budget',alreadyCompleted=completed,newScheduled=len(pending),limit=1000)),flush=True)
    with ProcessPoolExecutor(max_workers=WORKERS,initializer=worker_init) as executor:
        for _ in executor.map(execute_job,pending,chunksize=1): pass


def screen(out,split,only_timeframe=None):
    windows=read(out/'windows.json')
    jobs=[]
    for variant in ('small','mini'):
        for tf in FRAMES:
            if only_timeframe and tf!=only_timeframe: continue
            for symbol in SYMBOLS if variant=='small' else ('RDW','SPY'):
                if not (out/'data'/f'{symbol}-{tf}.json').exists():
                    print(json.dumps(dict(event='data_pending',symbol=symbol,timeframe=tf)),flush=True)
                    continue
                for window in windows[tf]:
                    if window['split']==split: jobs.append((out,symbol,tf,window,{**baseline(tf),'model_variant':variant},'fixed'))
    # Round-robin windows then model/frame/market prevents a capped run budget
    # from spending the whole confirmation budget on the first timeframe.
    jobs.sort(key=lambda job:(job[3]['index'],job[4]['model_variant']!='small',FRAMES.index(job[2]),SYMBOLS.index(job[1])))
    run_jobs(jobs)


def parameters(out):
    windows=read(out/'windows.json')
    design={}
    for tf in FRAMES:
        used=set()
        for symbol in ('RDW','SPY'):
            design[f'{symbol}-{tf}']=configurations(tf,symbol,used)
            used.update(digest(config) for factor,config in design[f'{symbol}-{tf}'] if factor=='mixed')
        assert len(used)==64
    if not (out/'parameter-matrix.json').exists(): write_new(out/'parameter-matrix.json',design)
    assert design==read(out/'parameter-matrix.json') or {k:[list(x) for x in v] for k,v in design.items()}==read(out/'parameter-matrix.json')
    jobs=[]
    for tf in FRAMES:
        for symbol in ('RDW','SPY'):
            window=next(w for w in windows[tf] if w['index']==9)
            for factor,config in design[f'{symbol}-{tf}']: jobs.append((out,symbol,tf,window,config,'parameter-'+factor))
    run_jobs(jobs)


def all_trials(out):
    result=[]
    for path in sorted((out/'trials').glob('*.json')):
        try:
            trial=verify_trial(out,read(path))
            trial['outcome']=frozen_outcome(str(out),trial['symbol'],trial['timeframe'],trial['window'])
            result.append(trial)
        except json.JSONDecodeError:
            print(json.dumps(dict(event='incomplete_artifact_pending_recovery',file=path.name)),flush=True)
    return result


def rank_trials(rows):
    # Seeds repeat the same market event. Each symbol/window has equal weight.
    groups={}
    for row in rows: groups.setdefault((row['symbol'],row['window']),[]).append(row)
    nonflat=[group for group in groups.values() if group[0]['outcome'].get('actualDirection')]
    usable_groups=[[r for r in group if (r.get('metrics') or {}).get('quality',{}).get('status')=='available' and r['metrics']['valid']] for group in nonflat]
    hits=sum(sum(bool((r.get('metrics') or {}).get('quality',{}).get('status')=='available' and (r['metrics'].get('valid') or {}).get('terminalDirectionCorrect') is True) for r in group)/len(group) for group in nonflat)
    coverage=sum(sum((r.get('metrics') or {}).get('quality',{}).get('status')=='available' for r in group)/len(group) for group in groups.values())
    error=np.mean([np.mean([r['metrics']['valid']['terminalReturnError'] for r in group]) for group in usable_groups if group]) if any(usable_groups) else 1e30
    mae=np.mean([np.mean([r['metrics']['valid']['normalizedMae'] for r in group]) for group in usable_groups if group]) if any(usable_groups) else 1e30
    return (-hits/max(1,len(nonflat)), -coverage/max(1,len(groups)),float(error),float(mae))


def lock_comparisons(out):
    """Freeze the engineering comparison, not an outcome-selected recipe."""
    path=out/'comparison-lock.json'
    contract=dict(version='fixed-factor-evidence-v1',configurations={tf:baseline(tf) for tf in FRAMES},
        controlModels=['small','mini'],controlSymbols=['RDW','SPY'],
        windowsHash=digest(read(out/'windows.json')),seed=443,
        decision='Owner replaced best-configuration optimization with bounded factor characterization. No winner is selected or promoted.',
        confirmation='Fixed baseline settings on all remaining windows, including failures. GaussianNB unchanged. No confirmation-driven parameter edits.')
    if path.exists(): assert read(path)==contract, 'Comparison contract drift'
    else: write_new(path,contract)


def confirmation(out):
    lock_comparisons(out)
    screen(out,'confirmation')


def lower_source(out,symbol,tf,windows):
    from app.python_models.alpaca_market_data import get_historical_bars,AlpacaInstrumentRef
    resolution={'1Hour':'15Min','2Hour':'1Hour','4Hour':'2Hour','1Day':'1Hour','1Week':'1Day'}[tf]
    path=out/'lower'/f'{symbol}-{tf}.json'
    if path.exists(): return read(path)
    start=_timestamp(windows[0]['cutoff'])-pd.Timedelta(days=8)
    end=_timestamp(windows[-1]['targetAvailability'][-1])+pd.Timedelta(seconds=1)
    cursor=start; rows=[]; reason=None; complete=False
    for _ in range(10):
        page=get_historical_bars(AlpacaInstrumentRef(symbol),resolution,start=cursor.isoformat(),end=end.isoformat(),limit=1000,feed='iex',sort='asc')
        if page.status not in ('available','empty') or page.diagnostics:
            reason=page.diagnostics or page.status; break
        rows.extend(asdict(b) for b in page.bars)
        if not page.truncated: complete=True; break
        if not page.bars: reason='Truncated empty source page.'; break
        cursor=max(_timestamp(b.timestamp) for b in page.bars)+pd.Timedelta(microseconds=1)
    if not complete and reason is None: reason='Bounded source-page limit reached.'
    availability=dict(_bar_windows(start,end,resolution,include_extended=True))
    result=dict(timeframe=resolution,source='Alpaca IEX raw',start=start.isoformat(),end=end.isoformat(),reason=reason,
        rows=[dict(b,availableAfter=availability[_timestamp(b['timestamp'])].isoformat()) for b in rows
              if _valid_bar(b) and _timestamp(b['timestamp']) in availability])
    result['hash']=digest(result)
    write_new(path,result); return result


def variance_scores(predicted,proxy):
    p=np.asarray(predicted); y=np.asarray(proxy)
    return dict(QLIKE=float(np.mean(np.log(p)+y/p)),MSE=float(np.mean((p-y)**2)),MAE=float(np.mean(abs(p-y))))


def garch_cell(out,symbol,tf):
    windows=read(out/'windows.json')[tf]; data,_=dataset(str(out),symbol,tf)
    lower=lower_source(out,symbol,tf,windows); lookup={_timestamp(r['timestamp']):r for r in data['rows']}
    count=200 if tf=='1Week' else 600
    for window in windows:
        path=out/'garch'/f'{symbol}-{window["id"]}.json'
        if path.exists(): continue
        result=dict(symbol=symbol,timeframe=tf,window=window['id'],split=window['split'],cutoff=window['cutoff'],
            status='unavailable',historyReturns=count,units='squared percent log returns per individual bar',
            returnConvention='100*log(C_t/C_previous); overnight/session gaps retained in consecutive close returns',
            proxy='(observed_return - pre-cutoff fitted mean)^2',lowerSource=lower['hash'],lowerTimeframe=lower['timeframe'])
        before=[r for r in data['rows'] if _timestamp(r['availableAfter'])<=_timestamp(window['cutoff']) and _timestamp(r['timestamp'])<=_timestamp(window['origin'])]
        actual=[lookup.get(_timestamp(t)) for t in window['targets']]
        if len(before)<count+1 or any(a is None for a in actual):
            result['reason']='Required observed returns or aligned target candles unavailable.'
        else:
            history=before[-count-1:]
            expected=_bar_windows(_timestamp(history[0]['timestamp']),_timestamp(window['cutoff']),tf)
            expected=[t for t,c in expected if _timestamp(history[0]['timestamp'])<=t<=_timestamp(window['origin']) and c<=_timestamp(window['cutoff'])]
            if expected!=[_timestamp(r['timestamp']) for r in history]:
                result['reason']='Observed calendar gaps; no irregular intervals substituted.'
            else:
                forecast=volatility_comparison(history,len(actual),tf)
                forecast['targetTimestamps']=window['targets']
                result['forecast']=forecast
                if forecast['status']!='available': result['reason']=forecast.get('reason')
                else:
                    values=[before[-1]['close'],*[a['close'] for a in actual]]
                    returns=100*np.diff(np.log(values)); mu=forecast['parameters']['mean']
                    proxy=(returns-mu)**2; variances=forecast['varianceForecast']
                    constant=float(np.var(100*np.diff(np.log([r['close'] for r in history])),ddof=1))
                    result.update(status='available',observedReturns=returns.tolist(),observedSquaredResidual=proxy.tolist(),
                        constantVariance=constant,garchScore=variance_scores(variances,proxy),baselineScore=variance_scores([constant]*len(proxy),proxy))
                    previous=before[-1]; realized=[]
                    for actual_bar in actual:
                        rows=[r for r in lower['rows'] if _timestamp(previous['availableAfter'])<_timestamp(r['availableAfter'])<=_timestamp(actual_bar['availableAfter'])]
                        reason=lower['reason']
                        if len(rows)<2: reason=reason or 'Fewer than two aligned lower-timeframe closes.'
                        elif not math.isclose(rows[-1]['close'],actual_bar['close'],rel_tol=1e-8,abs_tol=1e-8): reason=reason or 'Lower source closing price does not reconcile with parent close.'
                        if reason: realized.append(dict(timestamp=actual_bar['timestamp'],status='unavailable',reason=reason))
                        else:
                            lower_returns=100*np.diff(np.log([previous['close'],*[r['close'] for r in rows]]))
                            # Both comparators use the same proxy. Uniform drift allocation is
                            # explicit; raw RV is retained so this approximation is inspectable.
                            adjusted=float(np.sum((lower_returns-mu/len(lower_returns))**2))
                            realized.append(dict(timestamp=actual_bar['timestamp'],status='available',bars=len(rows),
                                rawRV=float(np.sum(lower_returns**2)),meanAdjustedRV=adjusted,
                                lowerReturns=lower_returns.tolist(),returnReconciliation=float(np.sum(lower_returns)-100*math.log(actual_bar['close']/previous['close']))))
                        previous=actual_bar
                    result['lowerRealized']=realized
                    result['lowerMeanTreatment']='Pre-cutoff fitted parent-bar mean allocated equally across retained lower increments. Includes overnight bridge. This is an explicit drift-allocation approximation, not intrabar risk-neutral variance.'
                    indices=[i for i,r in enumerate(realized) if r['status']=='available']
                    if indices:
                        target=[realized[i]['meanAdjustedRV'] for i in indices]
                        result['lowerGarchScore']=variance_scores([variances[i] for i in indices],target)
                        result['lowerBaselineScore']=variance_scores([constant]*len(indices),target)
        write_new(path,result)
    return symbol+'-'+tf


def garch(out):
    method=dict(model='Existing Gaussian GARCH(1,1); no retuning',histories={'1Week':200,'other':600},
        schedule='Exactly the frozen Kronos origins and targets; per-step, never cumulative.',
        primaryProxy='Squared percent log return minus fitted pre-cutoff mean, then squared.',
        lowerProxy='Sum of squared aligned lower log-return residuals; fitted parent mean divided equally among observed increments; raw RV also retained.',
        baseline='Constant sample variance of the identical pre-cutoff returns; both comparators scored against the identical proxy.',
        loss='QLIKE log(v)+proxy/v; MSE and MAE supplementary; paired differences clustered by frozen market window.')
    if not (out/'garch-method.json').exists(): write_new(out/'garch-method.json',method)
    with ProcessPoolExecutor(max_workers=2,initializer=worker_init) as executor:
        futures=[executor.submit(garch_cell,out,symbol,tf) for tf in FRAMES for symbol in SYMBOLS]
        for future in futures: print('GARCH complete '+future.result(),flush=True)


def publish(out):
    from app.python_models.trading_forecast_store import require_forecast_card,save_forecast
    from app.python_models.postgres import connect_postgres
    card=require_forecast_card(*SCOPE)
    with connect_postgres() as connection,connection.cursor() as cursor:
        cursor.execute("SELECT forecast_id FROM ag_catalog.trading_forecasts WHERE project_id=%s AND payload->>'kind'='study'",(SCOPE[0],))
        retained={str(row[0]) for row in cursor.fetchall()}
    count=0
    for trial in all_trials(out):
        fid=str(uuid5(NAMESPACE,out.name+trial['case']))
        if fid in retained: continue
        volatility_path=out/'garch'/f'{trial["symbol"]}-{trial["window"]}.json'
        if not volatility_path.exists(): continue
        config=trial['configuration']; data,_=dataset(str(out),trial['symbol'],trial['timeframe'])
        window=next(w for w in read(out/'windows.json')[trial['timeframe']] if w['id']==trial['window'])
        before=[r for r in data['rows'] if _timestamp(r['availableAfter'])<=_timestamp(trial['cutoff']) and _timestamp(r['timestamp'])<=_timestamp(window['origin'])]
        actual=trial.get('actual') or [r for r in data['rows'] if _timestamp(r['timestamp']) in [_timestamp(t) for t in window['targets']]]
        record=dict(trial['record']) if trial['record'] else dict(schemaVersion='trading.forecast.v1',status=trial['status'],
            modelExecution='not_attempted',generatedAt=pd.Timestamp.now(tz='UTC').isoformat(),cutoff=trial['cutoff'],
            horizon=config['horizon'],modelRef=_MODELS[config['model_variant']][0],modelRevision=_MODELS[config['model_variant']][1],
            history=[],points=[],samplePaths=[],warnings=[],marketData=dict(symbol=trial['symbol'],timeframe=trial['timeframe'],feed='iex'),
            parameters=dict(historyLimit=config['history_limit'],temperature=config['temperature'],topP=config['top_p'],topK=config['top_k'],sampleCount=config['sample_count'],seed=config['seed'],modelVariant=config['model_variant']),runtime=dict(device='cpu',seconds=None))
        metrics=trial.get('metrics') or {}; quality=metrics.get('quality',{})
        record.update(forecastId=fid,kind='study',studySummary=dict(studyId=out.name,trialId=trial['case'],window=trial['window'],
            arm=trial['arm'],split=trial['split'],validPaths=quality.get('validPaths',0),requestedPaths=config['sample_count'],
            reason=trial['reason'] or quality.get('reason')),studyData=dict(actual=actual,indicatorHistory=before[-400:],metrics=metrics))
        volatility=read(volatility_path)
        record['volatilityComparison']=volatility.get('forecast',dict(status='unavailable',reason=volatility.get('reason')))
        save_forecast(*SCOPE,record,str(card['current_revision_id']))
        count+=1
    print(json.dumps(dict(event='published_study_views',new=count,previous=len(retained))),flush=True)


def reconstruct(out):
    fields=['open','high','low','close','volume','amount']
    for model in ('mini','small'):
        predictor=_kronos_predictor(model)
        for trial in all_trials(out):
            if trial['arm']!='fixed' or trial['configuration']['model_variant']!=model or not trial.get('record') or not trial['record'].get('history'): continue
            path=out/'reconstruction'/f'{trial["case"]}.json'
            if path.exists(): continue
            history=trial['record']['history']
            x=np.asarray([[b['open'],b['high'],b['low'],b['close'],b['volume'],b['volume']*sum(b[k] for k in fields[:4])/4] for b in history],dtype=np.float32)
            mean=x.mean(axis=0); scale=x.std(axis=0)+1e-5
            normalized=np.clip((x-mean)/scale,-5,5)
            with torch.no_grad():
                tensor=torch.from_numpy(normalized[None])
                decoded=predictor.tokenizer.decode(predictor.tokenizer.encode(tensor,half=True),half=True).cpu().numpy()[0]*scale+mean
            points=[dict(timestamp=b['timestamp'],**dict(zip(fields,map(float,values)))) for b,values in zip(history,decoded)]
            mock=dict(history=history,horizon=len(history),samplePaths=[dict(sampleIndex=1,points=points)])
            write_new(path,dict(kind='observed_tokenizer_round_trip_not_forecast',case=trial['case'],symbol=trial['symbol'],
                timeframe=trial['timeframe'],window=trial['window'],model=model,validity=validity(mock,fit_tolerance(history)['atr14']),
                observed=history,reconstruction=points,closeMae=float(np.mean(abs(decoded[:,3]-x[:,3])))))
    print('Reconstruction diagnostics retained; no forecasts rerun.',flush=True)


def pattern(out,split):
    from sklearn.naive_bayes import GaussianNB
    windows=read(out/'windows.json'); length=20
    if split=='confirmation': lock_comparisons(out)
    method=dict(model='sklearn GaussianNB',parameters=dict(var_smoothing=1e-9),
        input='20 completed log-close observations, each subsequence z-normalized using its own values only.',
        labels='Direction of the following H-bar realized return using the existing origin quote-tick flat convention.',
        historyPolicy='At most1000 completed bars. Labeled origins spaced H bars. Labels finish before the current20-bar query begins; chronological fitting only.',
        caveats='Gaussian conditional feature distributions with naive conditional independence; normalized curve features are correlated. Scores are uncalibrated, not market probabilities. No predicted prices, OHLC, projected Supertrend or parameter tuning.',
        unavailableAlternatives='Public kNN and DecisionTree imports blocked by Windows Application Control dependencies. No policy bypass or alternative binary loading attempted.',
        sources=['https://scikit-learn.org/stable/modules/generated/sklearn.naive_bayes.GaussianNB.html',
                 'https://scikit-learn.org/stable/modules/naive_bayes.html'])
    if not (out/'pattern-method.json').exists(): write_new(out/'pattern-method.json',method)
    def shape(rows):
        x=np.log([r['close'] for r in rows]); scale=float(np.std(x))
        return (x-x.mean())/scale if scale>1e-12 else None
    for tf in FRAMES:
        h=baseline(tf)['horizon']
        for symbol in SYMBOLS:
            data,_=dataset(str(out),symbol,tf); bytime={_timestamp(r['timestamp']):r for r in data['rows']}
            calendar=dict(_bar_windows(_timestamp(data['rows'][0]['timestamp']),_timestamp(ASOF),tf)) if data['rows'] else {}
            labels=sorted(calendar); positions={t:i for i,t in enumerate(labels)}
            for window in windows[tf]:
                if window['split']!=split: continue
                path=out/'pattern'/f'{symbol}-{window["id"]}.json'
                if path.exists(): continue
                started=time.perf_counter()
                before=[r for r in data['rows'] if _timestamp(r['availableAfter'])<=_timestamp(window['cutoff']) and _timestamp(r['timestamp'])<=_timestamp(window['origin'])][-1000:]
                actual=[bytime.get(_timestamp(t)) for t in window['targets']]
                result=dict(symbol=symbol,timeframe=tf,window=window['id'],split=split,cutoff=window['cutoff'],status='unavailable',reason=None)
                if len(before)<length+h+5 or any(a is None for a in actual): result['reason']='Insufficient eligible observations or missing target candle.'
                else:
                    query=before[-length:]; query_shape=shape(query); x=[]; y=[]; donors=[]
                    def contiguous(rows):
                        indices=[positions.get(_timestamp(r['timestamp'])) for r in rows]
                        return all(i is not None for i in indices) and all(b-a==1 for a,b in zip(indices,indices[1:]))
                    for end in range(length-1,len(before)-length-h,h):
                        sample=before[end-length+1:end+1]; target=before[end+1:end+h+1]
                        if not contiguous([*sample,*target]) or _timestamp(target[-1]['availableAfter'])>_timestamp(query[0]['timestamp']): continue
                        vector=shape(sample)
                        if vector is None: continue
                        tick=.01 if sample[-1]['close']>=1 else .0001
                        label=sign(target[-1]['close']-sample[-1]['close'],tick)
                        x.append(vector); y.append(label); donors.append(dict(origin=sample[-1]['timestamp'],targetEnd=target[-1]['timestamp'],availableAfter=target[-1]['availableAfter'],direction=label))
                    if query_shape is None or not contiguous(query): result['reason']='Query shape constant or calendar-discontinuous.'
                    elif len(x)<5: result['reason']='Fewer than five eligible labeled historical patterns.'
                    else:
                        classifier=GaussianNB(var_smoothing=1e-9).fit(x,y)
                        predicted=int(classifier.predict([query_shape])[0])
                        tick=.01 if before[-1]['close']>=1 else .0001; realized=sign(actual[-1]['close']-before[-1]['close'],tick)
                        trend=sign(before[-1]['close']-before[-h-1]['close'],tick)
                        result.update(status='available',predictedDirection=predicted,actualDirection=realized,
                            terminalDirectionCorrect=predicted==realized if realized else None,trendBaselineDirection=trend,
                            trendBaselineCorrect=trend==realized if realized else None,trainingExamples=len(x),
                            classScores={str(int(label)):float(value) for label,value in zip(classifier.classes_,classifier.predict_proba([query_shape])[0])},
                            classCounts={str(label):y.count(label) for label in sorted(set(y))},trainingOrigins=donors,
                            queryHistory=query,actual=actual,indicatorHistory=before[-400:])
                result['seconds']=time.perf_counter()-started
                write_new(path,result)
            print(f'Pattern classifier complete {symbol} {tf} {split}',flush=True)


def bolt(out):
    """Independent close-only comparator; never fabricates candles from quantiles."""
    from chronos import ChronosBoltPipeline
    import importlib.metadata
    lock_comparisons(out); torch.set_num_threads(2)
    model='amazon/chronos-bolt-tiny'; revision='a0e552de83495b5c28c14c71c374f3e33280b340'
    method=dict(model=model,revision=revision,package=importlib.metadata.version('chronos-forecasting'),
        output='Native 0.5 quantile: median close, not an ensemble mean. Other quantiles are not sampled paths or OHLC.',
        input='Identical frozen completed close history, input counts and target timestamps as fixed-small Kronos.',
        contextLimit=2048,horizonLimit=64,temperature=None,seedSearch=False,device='cpu',dtype='float32',
        limitation='Training-set overlap for this comparator is not independently established. Retrospective comparison, not a guaranteed post-training holdout.',
        sources=['https://huggingface.co/amazon/chronos-bolt-tiny/blob/'+revision+'/config.json',
            'https://github.com/amazon-science/chronos-forecasting/blob/v2.3.2/src/chronos/chronos_bolt.py'])
    path=out/'bolt-method.json'
    if path.exists(): assert read(path)==method
    else: write_new(path,method)
    started=time.perf_counter()
    pipeline=ChronosBoltPipeline.from_pretrained(model,revision=revision,device_map='cpu',dtype=torch.float32,use_safetensors=True)
    pipeline.model.eval(); cold=time.perf_counter()-started
    print(json.dumps(dict(event='bolt_loaded',coldSeconds=cold,quantiles=pipeline.quantiles)),flush=True)
    windows=read(out/'windows.json')
    for tf in FRAMES:
        config=baseline(tf); count=config['history_limit']; h=config['horizon']
        assert count<=2048 and h<=64
        for symbol in SYMBOLS:
            data,_=dataset(str(out),symbol,tf); lookup={_timestamp(r['timestamp']):r for r in data['rows']}
            for window in windows[tf]:
                destination=out/'bolt'/f'{symbol}-{window["id"]}.json'
                if destination.exists(): continue
                before=completed_history(str(out),symbol,tf,window['cutoff']); history=before[-count:]
                actual=[lookup.get(_timestamp(t)) for t in window['targets']]
                result=dict(symbol=symbol,timeframe=tf,window=window['id'],split=window['split'],cutoff=window['cutoff'],
                    snapshot=data['snapshotHash'],model=model,revision=revision,history=history,horizon=h,
                    targets=window['targets'],status='unavailable',reason=None,pointStatistic='median',coldLoadSeconds=cold,
                    outcome=frozen_outcome(str(out),symbol,tf,window['id']))
                if len(history)!=count or any(r is None for r in actual) or _timestamp(history[-1]['timestamp'])!=_timestamp(window['origin']):
                    result['reason']='Missing exact origin, context or target observations; no imputation.'
                else:
                    started=time.perf_counter()
                    with torch.inference_mode():
                        values=pipeline.predict(inputs=torch.tensor([r['close'] for r in history],dtype=torch.float32),
                            prediction_length=h,limit_prediction_length=True)[0].cpu().numpy()
                    result.update(seconds=time.perf_counter()-started,quantileLevels=pipeline.quantiles,quantiles=values.tolist(),actual=actual)
                    finite=bool(np.all(np.isfinite(values))); positive=bool(np.all(values>0)); ordered=bool(np.all(np.diff(values,axis=0)>=0))
                    result['quality']=dict(finite=finite,positive=positive,orderedQuantiles=ordered)
                    if finite and positive:
                        median=values[pipeline.quantiles.index(.5)].tolist(); tolerance=fit_tolerance(history)
                        metrics=recent_fit_metrics(median,[r['close'] for r in actual],history[-1]['close'],tolerance['priceTolerance'],
                            tolerance['flatTolerance'],actual_ranges=[(r['low'],r['high']) for r in actual])
                        result.update(status='available',median=median,metrics=metrics)
                    else: result['reason']='Nonfinite or nonpositive price output; native values retained.'
                write_new(destination,result)
            print(f'Chronos-Bolt complete {symbol} {tf}',flush=True)


def main():
    global WORKERS, MAX_NEW_CASES
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['prepare','development','parameters','confirmation','garch','publish','reconstruction','pattern-development','pattern-confirmation','bolt'])
    parser.add_argument('--output',default=str(ROOT/'outputs/trader-kronos-study-2026-11-15'))
    parser.add_argument('--timeframe',choices=FRAMES)
    parser.add_argument('--workers',type=int,choices=[1,2,3],default=2)
    parser.add_argument('--max-new-cases',type=int)
    args=parser.parse_args(); out=Path(args.output).resolve(); torch.set_num_threads(4)
    if args.max_new_cases is not None and args.max_new_cases<0: parser.error('max-new-cases must be nonnegative')
    WORKERS=args.workers; MAX_NEW_CASES=args.max_new_cases
    if args.stage!='prepare': preflight(out)
    if args.stage=='prepare': prepare(out)
    elif args.stage=='development': screen(out,'development',args.timeframe)
    elif args.stage=='parameters': parameters(out)
    elif args.stage=='garch': garch(out)
    elif args.stage=='publish': publish(out)
    elif args.stage=='reconstruction': reconstruct(out)
    elif args.stage=='bolt': bolt(out)
    elif args.stage.startswith('pattern-'): pattern(out,args.stage.split('-',1)[1])
    elif args.stage=='confirmation': confirmation(out)


if __name__=='__main__': main()
