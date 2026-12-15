# Entity: Trading
# Relationship: Runs a selected fixed model on completed market observations and backtests the same inference function against subsequent actual bars.

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from threading import Lock, local
from time import perf_counter
import math
import re

import numpy as np
import pandas as pd

from app.python_models import forecast_estimators as estimators
from app.python_models import forecast_neural as neural
from app.python_models.forecast_components import COMPONENTS, RELATIVE_BASKET, forecast_recipe
from app.python_models.forecast_features import make_example, loss
from app.python_models.trading_forecast import (_MODELS, _PREDICTION_LOCK, _bar_windows, _future_timestamps,
    _predict_history, _prepare_history, _read_completed_pool, _timestamp, _valid_bar, forecast_presentation, price_forecast_defaults)
from app.python_models.trading_statistics import _fit_garch, _variance_forecast
from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars

PEERS = ('SPY','AAPL','JPM','XOM','JNJ','RDW')
FRAMES = ('5Min','15Min','30Min','1Hour','2Hour','4Hour','1Day','1Week')
_LOAD_LOCKS = tuple(Lock() for _ in range(17))


def required_symbols(spec,symbol,benchmark='SPY'):
    peers=PEERS if spec.policy=='pooled' else ('SPY',) if spec.inputs=='market' else ()
    relative=(benchmark,) if spec.method=='jev' and spec.task=='relative' else ()
    return list(dict.fromkeys((symbol,*peers,*relative)))


@lru_cache(maxsize=40)
def _series(symbol, frame, end, count=640):
    cutoff = _timestamp(end)
    days = {'1Week': 4900,'1Day': 1050,'4Hour': 680,'2Hour': 390,'1Hour': 260,'30Min':130,'15Min':65,'5Min':24}[frame]
    start = cutoff - timedelta(days=math.ceil(days*count/640))
    raw = _read_completed_pool(symbol, frame, start, cutoff, count)
    if raw.status != 'available':
        raise ValueError(raw.diagnostics or raw.status)
    rows, _ = _prepare_history(raw, cutoff, count, require_full_window=False)
    # Common exchange-calendar slot numbers for every instrument in this snapshot.
    slot = {stamp:i for i,(stamp,_) in enumerate(_bar_windows(start,cutoff,frame))}
    return dict(rows=rows, **{f:np.asarray([r[f] for r in rows]) for f in ('open','high','low','close','volume')},
                available=np.asarray([_timestamp(r['availableAfter']).timestamp() for r in rows]),
                slot=np.asarray([slot[_timestamp(r['timestamp'])] for r in rows]))


def series(symbol, frame, end, count=640):
    with _LOAD_LOCKS[hash((symbol,frame,end,count)) % len(_LOAD_LOCKS)]:
        return _series(symbol,frame,end,count)


def _prefix(dataset, timestamp):
    result = {}
    for key, item in dataset.items():
        end = int(np.searchsorted(item['available'], timestamp, side='right'))
        result[key] = {k:v[:end] for k,v in item.items()}
    return result


@lru_cache(maxsize=48)
def _examples(ticker, frame, h, anchor, cutoff, with_spy):
    source = {f'{ticker}/{frame}':series(ticker,frame,anchor)}
    if with_spy:
        source[f'SPY/{frame}']=series('SPY',frame,anchor)
    return _completed_examples(_prefix(source,cutoff),ticker,frame,h,cutoff)


def _completed_examples(data,ticker,frame,h,cutoff):
    end=len(data[f'{ticker}/{frame}']['close'])
    return [row for i in range(max(64,end-1000-h),end-h)
            if (row:=make_example(data,ticker,frame,i,h)) and row['targets'] and row['labelEnd']<=cutoff]


_direction_windows = local()


def _daily_direction_examples(dataset, ticker, cutoff):
    """Reuse the overlapping labeled examples of a frozen 640-bar daily window."""
    key = ticker + '/1Day'
    data = dataset[key]
    if len(data['rows']) != 640 or data['available'][-1] > cutoff:
        return _completed_examples(dataset, ticker, '1Day', 1, cutoff)
    # Only MLP returns and analogue shapes use this path. Neither feature nor
    # the direction label uses SPY covariates. Keep peer samples independent.
    single = {key: data}
    cache = vars(_direction_windows)
    previous = cache.get(key)
    columns = ('open', 'high', 'low', 'close', 'volume', 'available')
    stamps = tuple((r['timestamp'], r['availableAfter']) for r in data['rows'])
    gaps = np.diff(data['slot'])
    if (previous and previous[0][1:] == stamps[:-1]
            and np.array_equal(previous[1][1:], gaps[:-1])
            and all(previous[2][k].dtype == data[k].dtype
                    and np.array_equal(previous[2][k][1:], data[k][:-1]) for k in columns)):
        rows = [dict(r, i=r['i']-1) for r in previous[3] if r['i'] > 64]
        latest = make_example(single, ticker, '1Day', 638, 1)
        if latest and latest['targets'] and latest['labelEnd'] <= cutoff:
            rows.append(latest)
    else:
        rows = _completed_examples(single, ticker, '1Day', 1, cutoff)
    if key not in cache and len(cache) >= 8:
        cache.pop(next(iter(cache)))
    cache[key] = stamps, gaps, {k:data[k].copy() for k in columns}, rows
    return rows


def _training(dataset, spec, symbol, frame, h, cutoff, anchor, *, frozen=False):
    training = []
    for key,d in dataset.items():
        ticker = key.split('/')[0]
        if spec.policy == 'single' and ticker != symbol:
            continue
        if frozen and frame == '1Day' and h == 1 and spec.id in ('mlp.direction','analogue.direction'):
            rows = _daily_direction_examples(dataset, ticker, cutoff)
        elif frozen:
            rows = _completed_examples(dataset,ticker,frame,h,cutoff)
        else:
            rows = _examples(ticker,frame,h,anchor,cutoff,spec.inputs=='market' or spec.task=='excess')
        training.extend(row for row in rows if spec.inputs in row['features'] and estimators.yvalue(row,spec.task) is not None)
    if len(training)<80:
        raise ValueError(f'Fixed training profile requires 80 completed labeled windows; found {len(training)}.')
    return training


def _bands(stamps, low, high):
    points=[dict(timestamp=t,low=float(a),high=float(b)) for t,a,b in zip(stamps,low,high,strict=True)]
    if any(not math.isfinite(p['low']) or not math.isfinite(p['high']) or not 0<p['low']<=p['high'] for p in points):
        raise ValueError('Price uncertainty requires finite, positive and ordered bounds.')
    return points


def _line(stamps, values):
    points=[dict(timestamp=t,value=float(v)) for t,v in zip(stamps,values,strict=True)]
    if any(not math.isfinite(point['value']) or point['value']<=0 for point in points):
        raise ValueError('Price forecasts require a finite positive price at every target.')
    return points


@lru_cache(maxsize=8)
def _daily_realized_variance(symbol, end):
    cutoff = _timestamp(end)
    begin = cutoff - timedelta(days=112)
    slots_by_date = {}
    for stamp, available in _bar_windows(begin, cutoff, '5Min'):
        day = stamp.tz_convert('America/New_York').date()
        slots_by_date.setdefault(day, []).append((stamp, available))
    slots_by_date = {day: [stamp for stamp, _ in slots] for day, slots in slots_by_date.items()
                     if slots[0][0] >= begin and slots[-1][1] <= cutoff}
    expected = {stamp for slots in slots_by_date.values() for stamp in slots}
    if not expected:
        raise ValueError('HAR-RV has no completed daily sessions at this cutoff.')
    seen = {}
    cursor, end_stamp = min(expected), max(expected)
    for _ in range(14):
        batch = get_historical_bars(AlpacaInstrumentRef(symbol), '5Min', start=cursor.isoformat(),
                                    end=end_stamp.isoformat(), limit=1000, feed='iex', sort='asc')
        if batch.status not in ('available', 'empty') or batch.diagnostics:
            raise ValueError(f'HAR-RV five-minute IEX source unavailable: {batch.diagnostics or batch.status}')
        stamps = [_timestamp(bar.timestamp) for bar in batch.bars]
        if stamps != sorted(set(stamps)) or any(not cursor <= stamp <= end_stamp for stamp in stamps):
            raise ValueError('HAR-RV source returned duplicate, unordered or out-of-window bars.')
        seen.update((stamp, bar) for stamp, bar in zip(stamps, batch.bars) if stamp in expected)
        if not batch.truncated:
            break
        if not stamps:
            raise ValueError('HAR-RV source returned an incomplete empty page.')
        cursor = stamps[-1] + timedelta(microseconds=1)
    else:
        raise ValueError('HAR-RV five-minute IEX source exceeded its bounded history read.')
    result = {}
    for day, slots in slots_by_date.items():
        if all(stamp in seen for stamp in slots):
            prices = np.asarray([seen[slots[0]].open, *[seen[stamp].close for stamp in slots]])
            if np.isfinite(prices).all() and (prices > 0).all():
                result[day] = float(np.sum(np.diff(np.log(prices)) ** 2))
    return result


def _har_at_origin(symbol, frame, horizon, observations, origin_index, anchor, *, realized=None):
    if frame != '1Day':
        raise ValueError(f'HAR-RV is unavailable for {symbol} {frame}. The supported source is five-minute IEX regular sessions for daily forecasts.')
    if realized is None:
        realized = _daily_realized_variance(symbol, anchor)
    past = []
    for row in reversed(observations[:origin_index + 1]):
        day = _timestamp(row['timestamp']).tz_convert('America/New_York').date()
        if day not in realized:
            break
        past.append(realized[day])
    if len(past) < 60:
        raise ValueError(f'HAR-RV unavailable for {symbol} daily: {len(past)} consecutive complete five-minute sessions; requires 60.')
    variance = estimators.har_realized_variance(past[::-1], horizon)
    return variance, realized, len(past)


def _inference(spec, data, symbol, frame, h, stamps, anchor, recipe=None, position=None, *, frozen=False, sample_seed=443):
    key = f'{symbol}/{frame}'
    item = data[key]
    rows = item['rows']
    origin = rows[-1]['close']
    q = make_example(data,symbol,frame,len(rows)-1,h)
    if not q:
        raise ValueError('The origin lacks 65 consecutive completed market bars for this profile.')
    if spec.inputs == 'market' and 'market' not in q['features']:
        raise ValueError('Missing aligned SPY observations for market features.')
    method,task = spec.method,spec.task
    cfg = {**asdict(spec),'id':spec.id}
    lines, bands, levels = [], [], []
    detail = {}
    candle = None
    classes = {'direction':['Bearish','Neutral','Bullish'], 'barrier':['Lower first','Upper first','Neither'],
               'reversal':['Continuation','Reversal'],'breakout':['Breakout failed','Breakout held'],'tail':['No tail','Downside tail']}
    if task=='direction_sequence':
        from app.python_models.forecast_jev import direction_sequence
        value,detail=direction_sequence(recipe['modelRef'],h,rows)
        return dict(value=value,detail=detail,label='Per-bar directions',lines=[],bands=[],levels=[])
    if (recipe or {}).get('countEvidence') in ('bar-directions.v1','bar-directions.v2'):
        if method=='hmm':
            value,detail=estimators.hmm_direction(q,h,data,443,lead_directions=True)
        elif method=='gaussiannb':
            value,detail=estimators.pattern_current(rows,frame,h,lead_directions=True)
        else:
            training=_training(data,spec,symbol,frame,h,q['cutoff'],anchor,frozen=frozen)
            if method=='analogue':
                value,detail=estimators.analogue(cfg,training,q,h,lead_directions=True)
            else:
                value,detail=estimators.supervised_lead_directions(cfg,training,q,443)
            detail['latestTrainingOutcome']=max(item['labelEnd'] for item in training)
        if method in ('ridge','elasticnet','hmm'):
            lines=[_line(stamps,origin*np.exp(np.cumsum(detail['stepLogReturns'])))]
        return dict(value=value,detail=dict(detail,countEvidence=recipe['countEvidence']),
                    label='Per-bar directions',lines=lines,bands=[],levels=[])
    if method.startswith('kronos-'):
        variant = method.split('-')[1]
        params = price_forecast_defaults(frame)
        window = rows[-params['history_limit']:]
        if len(estimators.contiguous(item,params['history_limit']))!=params['history_limit']:
            raise ValueError('The fixed Kronos profile requires consecutive observed bars across its entire input.')
        prediction = _predict_history(window,pd.Series(pd.to_datetime(stamps,utc=True)),variant,params['sample_count'],sample_seed,
                temperature=.5 if frame=='1Week' else .6,top_p=params['top_p'],top_k=0)
        candle = forecast_presentation(dict(**prediction,status='available',generatedAt=rows[-1]['availableAfter'],
            cutoff=rows[-1]['availableAfter'],marketData=dict(symbol=symbol,timeframe=frame,feed='iex',adjustment='raw'),
            modelRef=_MODELS[variant][0],modelRevision=_MODELS[variant][1],horizon=h,history=window,warnings=[],
            parameters=dict(historyLimit=len(window),seed=sample_seed,sampleCount=params['sample_count'],modelVariant=variant),
            runtime=dict(device='cpu',seconds=None)))
        if candle['chart']['status']!='available':
            return dict(value=None, detail=dict(validPaths=0,requestedPaths=params['sample_count']),
                        label='Kronos paths unavailable',lines=[],bands=[],levels=[],candles=candle)
        value = math.log(candle['chart']['steps'][-1]['mean']/origin)
        detail = dict(validPaths=candle['chart']['validPaths'],requestedPaths=params['sample_count'],statistic=candle['chart']['meanSource'])
    elif method=='garch':
        n = 200 if frame=='1Week' else 600
        closes = estimators.contiguous(item,n+1)
        if len(closes) != n+1:
            raise ValueError(f'GARCH requires {n} consecutive completed returns.')
        fitted = _fit_garch(100 * np.diff(np.log(closes)))
        if fitted is None:
            raise ValueError('GARCH did not converge to finite stationary parameters at the forecast origin.')
        parameters = {key:fitted[key] for key in ('mean','omega','alpha','beta')}
        detail = dict(stepVariance=(np.asarray(_variance_forecast(fitted,h))/10000).tolist(),parameters=parameters,
                      meanPercentReturn=parameters['mean'],units='squared decimal log return per bar')
        value = float(np.mean(detail['stepVariance']))
    elif method=='jev':
        from app.python_models.forecast_jev import direction_choice, market_question
        if task == 'direction':
            answer = direction_choice(symbol,frame,h,rows)
            return dict(value={'BUY':2,'NO_TRADE':1,'SELL':0}[answer['choice']],detail=answer,label=answer['choice'],
                        lines=[],bands=[],levels=[],scoreKind='class')
        question = recipe['marketQuestion']
        benchmark_rows = data.get(f"{question.get('benchmark')}/{frame}", {}).get('rows', [])
        answer = market_question(task, symbol, frame, h, rows, question, benchmark_rows=benchmark_rows,
                                 band=q['barrier'], position=position)
        levels = answer['input'].get('levels')
        return dict(value=question['classes'].index(answer['choice']), label=answer['choice'], detail=answer,
                    lines=[], bands=[], levels=list(levels.values()) if levels else [], scoreKind='jev-choice')
    elif method=='gaussiannb':
        signal, detail = estimators.pattern_current(rows,frame,h)
        return dict(value=signal+1,detail=detail,label=classes[task][signal+1],lines=[],bands=[],levels=[],scoreKind='class')
    elif spec.group in ('Neural','Foundation'):
        capture = lambda c,q,h,seed,payload: payload
        with _PREDICTION_LOCK:
            if spec.group=='Foundation':
                value,detail = neural.pretrained(cfg,q,h,data,capture)
                raw = detail['nativeOutput']
                lines.append(_line(stamps,raw['values']))
                for lo,hi in [('.1','.9'),('.2','.8')]:
                    quantiles = raw['quantiles']
                    if str(float(lo)) in quantiles and str(float(hi)) in quantiles:
                        bands.append(_bands(stamps,quantiles[str(float(lo))],quantiles[str(float(hi))]))
            else:
                value,detail = neural.trained(cfg,q,h,443,data,capture)
                raw = detail['nativeOutput']
                paths = np.asarray(raw['values']).T
                if task=='quantiles':
                    idx = [next(i for i,c in enumerate(raw['columns']) if part in c) for part in ('lo-80','median','hi-80')]
                    bands.append(_bands(stamps,paths[idx[0]],paths[idx[2]])); lines.append(_line(stamps,paths[idx[1]]))
                else:
                    lines.append(_line(stamps,paths[0]))
    elif spec.group=='Time series':
        value,detail = estimators.statistical(cfg,q,h,data)
        if 'logPricePath' in detail: lines.append(_line(stamps,np.exp(detail['logPricePath'])))
        elif task=='return': lines.append(_line(stamps,origin*np.exp(np.cumsum(detail['stepForecasts']))))
    elif spec.group=='Risk and distribution':
        value,detail = estimators.volatility(cfg,q,h,data,443)
    elif method=='hmm':
        value,detail = estimators.hmm_direction(q,h,data,443)
    else:
        training = _training(data,spec,symbol,frame,h,q['cutoff'],anchor,frozen=frozen)
        if method in ('analogue','matrixprofile'):
            value,detail = estimators.analogue(cfg,training,q,h)
        else:
            value,detail = estimators.supervised(cfg,training,q,h,443,None)
        detail['latestTrainingOutcome'] = max(r['labelEnd'] for r in training)
    if not np.all(np.isfinite(value)): raise ValueError('Model returned nonfinite values.')
    if task in classes:
        label = classes[task][int(np.argmax(value))] + f' ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â· {max(value):.1%}'
        if task=='barrier':
            levels = [origin*math.exp(-q['barrier']),origin*math.exp(q['barrier'])]
    elif task=='variance':
        variance = detail.get('stepVariance')
        if variance is not None:
            sigma = np.sqrt(variance)
            bands.append(_bands(stamps,origin*np.exp(-sigma),origin*np.exp(sigma)))
        label = f'{math.sqrt(value):.2%} volatility per bar'
    elif task=='quantiles':
        if len(value)!=3 or not value[0]<=value[1]<=value[2]:
            raise ValueError('Model quantiles crossed. An ordered interval is unavailable.')
        if not bands: levels = [origin*math.exp(v) for v in value]
        label = f'10ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÂ¢Ã¢â€šÂ¬Ã…â€œ90%: {origin*math.exp(value[0]):.2f} ÃƒÆ’Ã‚Â¢ÃƒÂ¢Ã¢â‚¬Å¡Ã‚Â¬ÃƒÂ¢Ã¢â€šÂ¬Ã…â€œ {origin*math.exp(value[-1]):.2f}'
    elif task=='time_event':
        label = f'Event by horizon: {1-value[-1]:.1%}'
    elif task in ('range','excess'):
        label = f'{math.expm1(value):+.2%} {spec.use.lower()}'
    else:
        label = f'{origin*math.exp(value):.2f} ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â· {math.expm1(value):+.2%}'
        if not lines and not candle: levels = [origin*math.exp(value)]
    state = detail.get('filteredEndpoint')
    if state:
        index = int(np.argmax(state))
        label += f' ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â· Regime {index + 1} ({state[index]:.0%})'
    return dict(value=value,detail=detail,label=label,lines=lines,bands=bands,levels=levels,candles=candle)


def project_kronos_count(native, targets, availability, origin_close):
    """Average valid sampled closes on their issued target, retaining missing leads as gaps."""
    by_target = {_timestamp(target): [] for target in targets}
    for sample in native['candles']['samplePaths']:
        candidates = {}
        for candle in sample['points']:
            try:
                target = _timestamp(candle['timestamp'])
            except (KeyError, ValueError, TypeError):
                continue
            if target in by_target:
                candidates[target] = None if target in candidates or not _valid_bar(candle) else candle['close']
        for target, close in candidates.items():
            if close is not None:
                by_target[target].append(close)
    path = []
    for target, end in zip(targets, availability, strict=True):
        closes = by_target[_timestamp(target)]
        path.append(dict(target=target, availableAfter=end, close=math.fsum(closes)/len(closes) if closes else None,
                         validSamples=len(closes)))
    native['countPath'] = path
    first = path[0]['close']
    native['value'] = math.log(first/origin_close) if first is not None else None
    native['label'] = f'Next projected close: {first:.2f}' if first is not None else 'Next projected close unavailable'
    return any(step['close'] is not None for step in path)


def normalized_result(spec, native):
    value=native['value']
    if native['detail'].get('countEvidence'):
        return {'direction_sequence':value}
    if native.get('scoreKind') == 'jev-choice':
        detail = native['detail']
        return {'outcome': detail['choice'], **({'probabilities': detail['probabilities']} if detail['probabilities'] else {})}
    if spec.task == 'ohlc' and value is None:
        return {}
    if spec.task in ('return','ohlc','sequence'):
        return dict(predictedReturn=math.expm1(value), direction='BUY' if value>0 else 'SELL' if value<0 else 'NO_TRADE')
    if spec.task=='direction':
        index=int(np.argmax(value)) if isinstance(value,list) else int(value)
        return dict(direction=('SELL','NO_TRADE','BUY')[index])
    if spec.task=='variance': return dict(variance=value)
    if spec.task=='barrier': return dict(lowerFirst=value[0],upperFirst=value[1],neither=value[2])
    if spec.task=='tail': return dict(tailProbability=value[1])
    return {spec.task:value}


def score_observed_component(result,dataset,i,*,realized_days=None):
    """Score a retained native prediction against its exact observed target bars."""
    spec=COMPONENTS[result['component']]
    symbol,frame,h=(result[key] for key in ('symbol','timeframe','horizon'))
    native,actual,stamps=(result[key] for key in ('native','actual','targets'))
    recipe=result['modelRecipe']
    benchmark=recipe.get('marketQuestion',{}).get('benchmark','SPY')
    observations=dataset[f'{symbol}/{frame}']['rows']
    if spec.task=='direction_sequence' or recipe.get('countEvidence'):
        return
    if native.get('scoreKind') == 'jev-choice':
        from app.python_models.forecast_jev import market_label
        target_stamps = {_timestamp(t) for t in stamps}
        benchmark_future = [bar for bar in dataset.get(f'{benchmark}/{frame}', {}).get('rows', [])
                            if _timestamp(bar['timestamp']) in target_stamps]
        evaluated = market_label(spec.task, native['detail']['input'], actual, benchmark_future)
        truth = evaluated['actual']
        classes = recipe['marketQuestion']['classes']
        distribution = native['detail'].get('probabilities')
        result['questionOutcome'] = {**evaluated, 'label': classes[truth] if truth is not None else None}
        if truth is None:
            result['metrics'] = dict(label='Target unresolved at this origin', value=None)
        elif distribution:
            result['metrics'] = dict(label='Brier loss', actual=truth,
                value=sum((distribution[label] - int(index == truth)) ** 2 for index, label in enumerate(classes)))
        else:
            result['metrics'] = dict(label='Class matched', actual=truth, value=int(native['value'] == truth))
        return
    example=make_example(dataset,symbol,frame,i,h)
    observation=example['targets'] if example else None
    target='return_' if spec.task in ('return','sequence','ohlc') else spec.task
    truth=observation[target] if observation else None
    if truth is None:
        result['metrics']=dict(label='Target unresolved at this origin',value=None)
    elif native.get('scoreKind')=='class':
        if spec.method=='gaussiannb':
            truth=estimators.one_tick_direction(observations[i]['close'],actual[-1]['close'])+1
        result['metrics']=dict(label='Direction matched',value=int(native['value']==truth),actual=truth)
    elif spec.task=='variance' and native['detail'].get('stepVariance'):
        if spec.method=='har_rv':
            target_days = [_timestamp(bar['timestamp']).tz_convert('America/New_York').date() for bar in actual]
            if not realized_days or not all(day in realized_days for day in target_days):
                result['metrics'] = dict(label='Realized variance unavailable for incomplete target coverage',value=None)
                return
            realized = [realized_days[day] for day in target_days]
        elif spec.method=='garch':
            increments=np.diff(np.log([observations[i]['close']]+[b['close'] for b in actual]))
            realized=(increments-native['detail']['meanPercentReturn']/100)**2
        else:
            realized=observation['varianceSteps']
        result['realizedVarianceSteps']=list(map(float,realized))
        score=np.mean([loss('variance',v,y,1) for v,y in zip(native['detail']['stepVariance'],realized,strict=True)])
        result['metrics']=dict(label='Per-step QLIKE',value=float(score),actual=float(np.mean(realized)))
    else:
        label='Brier loss' if spec.task in estimators.CLASSES else {'quantiles':'Pinball loss','variance':'QLIKE',
            'time_event':'Survival Brier loss'}.get(spec.task,'Absolute log error')
        result['metrics']=dict(label=label,value=loss(spec.task,native['value'],truth,h),actual=truth)


def run_component(symbol,frame,h,component,phase,end=None,offset=1,*,decision_cutoff=None,benchmark='SPY',levels=None,position=None,
                  relative_basket=False,
                  frozen_market=None, lead_directions=False, count_path_horizon=None, sample_seed=443):
    from datetime import date
    from time import process_time
    symbol=symbol.strip().upper()
    if frame not in FRAMES or phase not in ('current','backtest') or not 1<=h<=64 or not 1<=offset<=24:
        raise ValueError('Unsupported timeframe, horizon, phase or historical window.')
    anchor = _timestamp(end or datetime.now(timezone.utc).isoformat())
    if anchor > datetime.now(timezone.utc): raise ValueError('Forecast cutoff is in the future.')
    spec = RELATIVE_BASKET if relative_basket and component==RELATIVE_BASKET.id else COMPONENTS[component]
    result = dict(component=component,family=spec.family,use=spec.use,task=spec.task,type='forecast',symbol=symbol,
                  timeframe=frame,horizon=h,phase=phase,profile=asdict(spec),status='error',cutoff=anchor.isoformat())
    started = perf_counter()
    cpu_started=process_time()
    try:
        if spec.reason: raise ValueError(spec.reason)
        benchmark = benchmark.strip().upper()
        if spec.task == 'relative' and (not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', benchmark) or symbol == benchmark):
            raise ValueError('Select a distinct US equity benchmark.')
        recipe = forecast_recipe(spec,frame,benchmark=benchmark,levels=levels,lead_directions=lead_directions)
        if sample_seed != 443:
            if component!='kronos-mini.ohlc' or h!=63 or decision_cutoff is None or sample_seed not in range(444,451):
                raise ValueError('Extra samples require a historical 63-session Kronos Mini cutoff.')
            recipe=dict(recipe,parameters=dict(recipe['parameters'],seed=sample_seed))
        if position is not None and spec.method == 'jev' and spec.task == 'barrier':
            recipe['marketQuestion']['usesHeldPosition'] = True
        symbols=required_symbols(spec,symbol,benchmark)
        count=max(640,601+offset*h) if spec.method=='garch' and frame!='1Week' and phase=='backtest' else 640
        if frozen_market is not None:
            if offset!=1 or (phase!='backtest' and decision_cutoff is None):
                raise ValueError('A frozen forecast needs its exact historical decision cutoff.')
            shared=frozen_market['series']
            absent=[s for s in symbols if s not in shared]
            if absent:
                raise ValueError('Missing aligned inputs: '+', '.join(absent))
            dataset={}
            for s in symbols:
                rows=shared[s]['rows']
                dataset[f'{s}/{frame}']=dict(rows=rows,slot=np.asarray(shared[s]['slot']),
                    available=np.asarray([_timestamp(row['availableAfter']).timestamp() for row in rows]),
                    **{name:np.asarray([row[name] for row in rows]) for name in ('open','high','low','close','volume')})
        else:
            dataset = {f'{s}/{frame}':series(s,frame,anchor.isoformat(),count) if count!=640 else series(s,frame,anchor.isoformat())
                       for s in symbols}
        key=f'{symbol}/{frame}'
        observations=dataset[key]['rows']
        i=len(observations)-1
        if decision_cutoff is not None:
            requested=_timestamp(decision_cutoff).timestamp()
            available=dataset[key]['available']
            i=int(np.searchsorted(available,requested,side='right'))-1
            if i<0 or available[i]!=requested:
                raise ValueError('Decision cutoff does not match a completed market bar.')
        if phase=='backtest':
            i-=offset*h
        if i<64: raise ValueError('Insufficient completed bars at this historical origin.')
        cutoff=observations[i]['availableAfter']
        if spec.method == 'jev' and spec.task == 'relative' and phase == 'current' and decision_cutoff is None:
            benchmark_history = dataset[f'{benchmark}/{frame}']['rows']
            if not benchmark_history or benchmark_history[-1]['availableAfter'] != cutoff:
                raise ValueError('The candidate lacks the latest completed benchmark cutoff.')
        result['cutoff'] = cutoff
        if spec.method == 'jev':
            result.update(origin=observations[i], history=observations[max(0,i-149):i+1],
                          marketData=dict(symbol=symbol,timeframe=frame,feed='iex',adjustment='raw'),
                          modelRecipe=recipe)
        stamps=[s.isoformat() for s in _future_timestamps(observations[i]['timestamp'],frame,h)]
        actual=observations[i+1:i+1+h] if phase=='backtest' else []
        if phase=='backtest' and [_timestamp(r['timestamp']) for r in actual] != [_timestamp(s) for s in stamps]:
            raise ValueError('Observed market history is missing a target exchange bar.')
        prefix=_prefix(dataset,_timestamp(cutoff).timestamp())
        if spec.method == 'har_rv':
            if frozen_market is not None and not frozen_market.get('realizedVariance'):
                raise ValueError('Matching completed five-minute sessions are unavailable for HAR-RV.')
            realized=({date.fromisoformat(day):variance for day,variance in frozen_market['realizedVariance'].items()}
                      if frozen_market is not None else None)
            variance, realized_days, sessions = _har_at_origin(symbol,frame,h,observations,i,anchor.isoformat(),
                                                               realized=realized)
            close = observations[i]['close']
            sigma = np.sqrt(variance)
            value = float(np.mean(variance))
            observed_days = {_timestamp(bar['timestamp']).tz_convert('America/New_York').date()
                             for bar in observations[i-sessions+1:i+1]}
            native = dict(value=value,label=f'{math.sqrt(value):.2%} modeled intraday volatility',
                detail=dict(stepVariance=variance.tolist(),source='IEX 5-minute regular-session bars',
                            trainingSessions=sessions,referencePrice=close,components=[1,5,22],
                            observedRealizedVariance=float(np.mean([realized_days[day] for day in observed_days]))),
                lines=[],bands=[_bands(stamps,close*np.exp(-sigma),close*np.exp(sigma))],levels=[])
        else:
            inference_stamps = stamps
            if count_path_horizon is not None:
                if (component!='kronos-mini.ohlc' or h!=1 or type(count_path_horizon) is not int
                        or not 1<=count_path_horizon<=64):
                    raise ValueError('Invalid Kronos Position Count path scope.')
                inference_stamps = [s.isoformat() for s in _future_timestamps(
                    observations[i]['timestamp'], frame, count_path_horizon)]
            native=_inference(spec,prefix,symbol,frame,len(inference_stamps),inference_stamps,anchor.isoformat(),
                              frozen=frozen_market is not None,
                              **({'sample_seed':sample_seed} if sample_seed!=443 else {}),
                              **({'recipe': recipe,'position': position} if 'marketQuestion' in recipe
                                 or spec.task=='direction_sequence' or recipe.get('countEvidence') else {}))
            if count_path_horizon is not None:
                path_times = dict(_bar_windows(_timestamp(inference_stamps[0]),
                                                _timestamp(inference_stamps[-1])+timedelta(days=8),frame))
                path_ends = [path_times[_timestamp(stamp)].isoformat() for stamp in inference_stamps]
                if not project_kronos_count(native, inference_stamps, path_ends, observations[i]['close']):
                    result['native'] = native
                    raise ValueError('No valid sampled candles on the Kronos target grid.')
            elif spec.method.startswith('kronos-') and native['candles']['chart']['status']!='available':
                result['native']=native
                raise ValueError(native['candles']['chart'].get('reason') or 'No coherent forecast paths.')
        normalized = normalized_result(spec,native)
        if native['detail'].get('filteredEndpoint'):
            normalized['regimeProbabilities'] = native['detail']['filteredEndpoint']
        reconstructed = phase == 'backtest' or decision_cutoff is not None
        target_windows = dict(_bar_windows(_timestamp(stamps[0]), _timestamp(stamps[-1]) + timedelta(days=8), frame))
        target_availability = [target_windows[_timestamp(stamp)].isoformat() for stamp in stamps]
        result.update(origin=observations[i],history=observations[max(0,i-149):i+1],
                      targets=stamps,actual=actual,native=native,normalized=normalized,status='complete',
                      marketData=dict(symbol=symbol,timeframe=frame,feed='iex',adjustment='raw'),
                      modelRecipe=recipe, targetAvailability=target_availability,
                      evidenceMode='reconstructed' if reconstructed else 'issued',
                      issuedAt=datetime.now(timezone.utc).isoformat())
        if actual and (count_path_horizon is None or native['value'] is not None):
            score_observed_component(result,dataset,i,realized_days=realized_days if spec.method=='har_rv' else None)
    except Exception as exc:
        result.update(status='unavailable' if isinstance(exc,(ValueError,ImportError,OSError))
                      and 'optimizer_not_converged' not in str(exc) else 'error',
                      reason=str(exc).splitlines()[0][:280] if str(exc) else type(exc).__name__)
    result['seconds']=round(perf_counter()-started,3)
    result['cpuSeconds']=round(process_time()-cpu_started,3)
    return result
