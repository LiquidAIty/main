"""Exact archived research receipts and reusable fixed current inference adapters."""
# Entity: Trading
# Relationship: Reads matching study outputs by immutable recipe and adapts installed studied models to the current completed market context.

from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
import math

import numpy as np

from app.python_models.trading_forecast import _timestamp
from app.python_models.frogtrader_registry import LIVE_STUDY_PROFILES
from app.python_models.trading_forecast_qualification import STUDY, direction, read, market_outcomes, outcome_baseline

DISCOVERY = 'broad-discovery-2026-11-16'
BOLT_REF = 'amazon/chronos-bolt-tiny'
BOLT_REVISION = 'a0e552de83495b5c28c14c71c374f3e33280b340'
CHRONOS2_REF = 'autogluon/chronos-2-small'
CHRONOS2_REVISION = 'ddec01313e50b6bc58ebaa92ede81bc24a3d9f9a'


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _same_times(left, right):
    return [_timestamp(t) for t in left] == [_timestamp(t) for t in right]


@lru_cache(maxsize=2)
def _discovery_index(root, modified):
    groups = defaultdict(list)
    for path in (root / 'raw').glob('*.json'):
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
            if row['version'] != 'offline-discovery-v4' or row['seed'] != 443 or row['ablation'] is not None:
                continue
            identity = {key: row[key] for key in ('version', 'recipeHash', 'candidate', 'tf', 'symbol', 'window', 'h', 'seed', 'ablation')}
            if _digest(identity) == path.stem:
                groups[(row['symbol'], row['tf'], row['h'], row['candidate'])].append((path.stem, row))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return groups


def discovery_cases(record, *, root=STUDY):
    folder = root / DISCOVERY
    try:
        manifest = read(folder / 'manifest-v4.json')
    except (OSError, ValueError):
        return [], {}
    market = record['marketData']
    symbol, timeframe, h = market['symbol'], market['timeframe'], record['horizon']
    try:
        source = read(root / 'data' / f'{symbol}-{timeframe}.json')
        if market.get('feed') != source['snapshot']['feed'] or market.get('adjustment') != 'raw':
            return manifest['candidates'], {}
        if _digest(source) != manifest['sourceHashes'][f'{symbol}/{timeframe}']:
            return manifest['candidates'], {}
        windows = {w['id']: w for w in read(folder / 'windows.json')[timeframe]}
        cached = _discovery_index(folder, (folder / 'raw').stat().st_mtime_ns)
    except (OSError, KeyError, ValueError):
        return manifest['candidates'], {}
    cutoff = _timestamp(record['history'][-1]['availableAfter'] if record.get('history') else record['cutoff'])
    result = {}
    for candidate in manifest['candidates']:
        identifier, task = candidate['id'], candidate['task']
        receipts = cached.get((symbol, timeframe, h, identifier), [])
        recipes = {row['recipeHash'] for _, row in receipts if row['status'] == 'ok'}
        if len(recipes) > 1:
            result[identifier] = ([], len(receipts), 'Conflicting saved recipe hashes for this profile.')
            continue
        cases = []
        scheduled = 0
        used = set()
        for key, row in sorted(receipts, key=lambda item: _timestamp(item[1]['cutoff'])):
            try:
                window = windows[row['window']]
                label_end = _timestamp(window['targetAvailability'][-1])
                origin = _timestamp(window['cutoff'])
                if label_end > cutoff or origin != _timestamp(row['cutoff']) or row['window'] in used:
                    continue
                used.add(row['window'])
                scheduled += 1
                if (row['status'] != 'ok' or row['task'] != task or row['method'] != candidate['method']
                        or row['inputs'] != candidate['inputs'] or row['policy'] != candidate['policy']
                        or float(row['labelEnd']) != label_end.timestamp() or row['latestTrainingTarget'] > origin.timestamp()
                        or not _same_times(row['targetTimestamps'], window['targets'])):
                    continue
                case = dict(receipt=key, recipeHash=row['recipeHash'], source='discovery', cutoff=window['cutoff'],
                            targetEnd=window['targetAvailability'][-1], actual=row['actual'], prediction=row['prediction'],
                            baseline=row['baseline'])
                if task == 'return':
                    threshold = row['threshold']
                    classify = lambda x: 1 if x > threshold else -1 if x < -threshold else 0
                    case.update(actual=classify(row['actual']), prediction=classify(row['prediction']))
                elif task == 'variance':
                    case.update(score=row['loss'], baselineScore=row['baselineLoss'])
                cases.append(case)
            except (KeyError, TypeError, ValueError):
                continue
        if task == 'return':
            cases = outcome_baseline(cases, 'thresholdDirection', market_outcomes(symbol, timeframe, h, root), (-1, 0, 1))
        reason = None
        if not cases:
            failed = sorted({str(r.get('reason') or r['status']) for _, r in receipts
                             if r['status'] != 'ok' and _timestamp(r['cutoff']) < cutoff})
            reason = ('Archived execution: ' + ' / '.join(failed)) if failed else 'No scored historical pair for this market and profile.'
        result[identifier] = cases, scheduled, reason
    return manifest['candidates'], result


def comparator_cases(record, profile, *, root=STUDY):
    market = record['marketData']
    symbol, timeframe, h = market['symbol'], market['timeframe'], record['horizon']
    cutoff = _timestamp(record['history'][-1]['availableAfter'] if record.get('history') else record['cutoff'])
    try:
        windows = read(root / 'windows.json')[timeframe]
        snapshot = read(root / 'data' / f'{symbol}-{timeframe}.json')
        if snapshot['snapshot']['feed'] != market.get('feed') or market.get('adjustment') != 'raw':
            return {}, 0
    except (OSError, KeyError, ValueError):
        return {}, 0
    output = {'bolt': [], 'pattern': []}
    scheduled = 0
    for window in windows:
        origin, end = _timestamp(window['cutoff']), _timestamp(window['targetAvailability'][-1])
        if end > cutoff or len(window['targets']) != h:
            continue
        scheduled += 1
        key = f'{symbol}-{window["id"]}.json'
        for name in output:
            try:
                row = read(root / name / key)
                if (row['status'] != 'available' or row['symbol'] != symbol or row['timeframe'] != timeframe
                        or _timestamp(row['cutoff']) != origin or len(row['actual']) != h
                        or not _same_times([r['timestamp'] for r in row['actual']], window['targets'])
                        or not _same_times([r['availableAfter'] for r in row['actual']], window['targetAvailability'])):
                    continue
                if name == 'bolt':
                    if (row['model'] != BOLT_REF or row['revision'] != BOLT_REVISION or row['horizon'] != h
                            or row['snapshot'] != snapshot['snapshotHash'] or len(row['history']) != profile['history_limit']
                            or len(row['median']) != h or any(_timestamp(r['availableAfter']) > origin for r in row['history'])):
                        continue
                    price = row['history'][-1]['close']
                    actual, predicted = direction(row['actual'][-1]['close'], price), direction(row['median'][-1], price)
                    baseline = None
                else:
                    query = row['queryHistory']
                    if len(query) != 20 or any(_timestamp(r['availableAfter']) > origin for r in query) or any(
                            _timestamp(r['availableAfter']) > _timestamp(query[0]['timestamp']) for r in row['trainingOrigins']):
                        continue
                    actual, predicted = row['actualDirection'], row['predictedDirection']
                    baseline = max((-1, 0, 1), key=lambda c: row['classCounts'].get(str(c), 0))
                output[name].append(dict(receipt=f'{name}/{key}', cutoff=window['cutoff'], targetEnd=window['targetAvailability'][-1],
                                         actual=actual, prediction=predicted, baseline=baseline))
            except (OSError, KeyError, TypeError, ValueError, IndexError):
                continue
    outcomes = market_outcomes(symbol, timeframe, h, root)
    by_origin = {_timestamp(w['cutoff']): w['labels'].get('thresholdDirection') for w in outcomes}
    for name, cases in output.items():
        matched = [{**r, 'actual': by_origin[_timestamp(r['cutoff'])]} for r in cases if by_origin.get(_timestamp(r['cutoff'])) is not None]
        output[name] = outcome_baseline(matched, 'thresholdDirection', outcomes, (-1, 0, 1))
    return output, scheduled


def observed_history(record):
    rows = {_timestamp(r['timestamp']): r for r in record.get('volatilityComparison', {}).get('inputHistory', [])}
    rows.update({_timestamp(r['timestamp']): r for r in record.get('history', [])})
    market = record['marketData']
    if rows and market.get('adjustment') == 'raw':
        try:
            frozen = read(STUDY / 'data' / f'{market["symbol"]}-{market["timeframe"]}.json')
            if frozen['snapshot']['feed'] == market.get('feed'):
                first = min(rows)
                rows.update({_timestamp(r['timestamp']): r for r in frozen['rows'] if _timestamp(r['timestamp']) < first})
        except (OSError, ValueError, KeyError):
            pass
    cutoff = _timestamp(record['cutoff'])
    return sorted((r for r in rows.values() if _timestamp(r['availableAfter']) <= cutoff), key=lambda r: _timestamp(r['timestamp']))


@lru_cache(maxsize=3)
def _chronos(name):
    import torch
    if name == 'bolt':
        from chronos import ChronosBoltPipeline as cls
        ref, revision = BOLT_REF, BOLT_REVISION
    else:
        from chronos import Chronos2Pipeline as cls
        ref, revision = CHRONOS2_REF, CHRONOS2_REVISION
    pipeline = cls.from_pretrained(ref, revision=revision, device_map='cpu', dtype=torch.float32,
                                   use_safetensors=True, local_files_only=True)
    pipeline.model.eval()
    return pipeline


def chronos_current(name, rows, h, count):
    import torch
    minimum = count if name == 'bolt' else min(64, count)
    if len(rows) < minimum:
        raise ValueError(f'Needs {minimum} completed same-frame observations.')
    values = [r['close'] for r in rows[-count:]]
    pipeline = _chronos(name)
    with torch.inference_mode():
        if name == 'bolt':
            output = pipeline.predict(inputs=torch.tensor(values, dtype=torch.float32), prediction_length=h, limit_prediction_length=True)[0]
            path = output[pipeline.quantiles.index(.5)].cpu().tolist()
        else:
            output = pipeline.predict(inputs=[{'target': np.asarray(values)}], prediction_length=h,
                                      context_length=len(values), batch_size=1, cross_learning=False, limit_prediction_length=True)
            config = pipeline.model.config.chronos_config
            quantiles = config.quantiles if hasattr(config, 'quantiles') else config['quantiles']
            path = output[0][0, quantiles.index(.5)].cpu().tolist()
    if len(path) != h or not all(math.isfinite(x) and x > 0 for x in path):
        raise ValueError('No aligned, positive median path.')
    return path


from app.python_models.forecast_estimators import pattern_current


def contiguous_completed(rows, timeframe):
    from app.python_models.trading_forecast import _bar_windows
    if not rows:
        return []
    labels = _bar_windows(_timestamp(rows[0]['timestamp']), _timestamp(rows[-1]['availableAfter']), timeframe)
    positions = {stamp: index for index, (stamp, _) in enumerate(labels)}
    indices = [positions.get(_timestamp(r['timestamp'])) for r in rows]
    start = 0
    for i in range(1, len(rows)):
        if indices[i] is None or indices[i - 1] is None or indices[i] != indices[i - 1] + 1:
            start = i
    return rows[start:] if indices[-1] is not None else []


def _sigma(closes):
    return max(float(np.diff(np.log(closes[-65:])).std(ddof=1)), 1e-6)


def broad_direction(price_ratio, rows, h):
    if len(rows) < 65:
        raise ValueError('The direction target needs 65 completed observations.')
    threshold = max(.002, .25 * _sigma([r['close'] for r in rows]) * math.sqrt(h))
    move = math.log(price_ratio)
    return 1 if move > threshold else -1 if move < -threshold else 0


def discovery_inference_reason(candidate):
    method, inputs = candidate['method'], candidate['inputs']
    package = {'lightgbm': 'lightgbm', 'catboost': 'catboost', 'timesfm': 'timesfm', 'ar': 'statsmodels',
               'arima': 'statsmodels', 'ets': 'statsmodels', 'markov': 'statsmodels', 'garch': 'arch',
               'gjr': 'arch', 'egarch': 'arch', 'hmm': 'hmmlearn', 'matrixprofile': 'stumpy'}.get(method)
    if package:
        from importlib.util import find_spec
        if find_spec(package) is None:
            return f'{package} is absent from the application environment; the saved research output is still evaluated.'
    if method.startswith('kronos') or candidate['id'] == 'bolt-return-levels-zero_shot':
        return 'Archive projection of the same forecast family. The canonical live forecast is shown separately.'
    if inputs == 'market':
        return 'The fixed recipe requires a time-aligned current SPY covariate series.'
    return 'The exact recipe has saved study evidence; it does not have a current application adapter.'


def _features(rows, inputs):
    """The frozen discovery return and candle features, evaluated on a completed prefix."""
    c = np.array([r['close'] for r in rows], dtype=float)
    scale = _sigma(c)
    ret = [math.log(c[-1] / c[-1-lag]) / scale for lag in (1, 2, 4, 8, 16, 32, 64)]
    vol = [np.diff(np.log(c[-lag-1:])).std() / scale for lag in (4, 8, 16, 32)]
    if inputs == 'returns':
        return np.r_[ret, vol]
    candle_rows, last = rows[-20:], rows[-1]
    hi = np.array([r['high'] for r in rows[-14:]])
    lo = np.array([r['low'] for r in rows[-14:]])
    atr = float(np.maximum(hi - lo, np.maximum(abs(hi - c[-15:-1]), abs(lo - c[-15:-1]))).mean())
    denominator = max(atr, 1e-8)
    band_low, band_high = min(r['low'] for r in candle_rows), max(r['high'] for r in candle_rows)
    candle = [(c[-1] - last['open']) / denominator, (last['high'] - max(c[-1], last['open'])) / denominator,
        (min(c[-1], last['open']) - last['low']) / denominator, atr / c[-1],
        (c[-1] - band_low) / max(band_high - band_low, 1e-8),
        np.log1p(last['volume']) - np.log1p(np.median([r['volume'] for r in rows[-64:]]))]
    dt = _timestamp(last['availableAfter']).tz_convert('America/New_York')
    return np.r_[ret, vol, candle, math.sin(2 * math.pi * dt.weekday() / 5), math.cos(2 * math.pi * dt.weekday() / 5), dt.hour / 24]


@lru_cache(maxsize=8)
def _fixed_training(timeframe, symbol, inputs, policy, task, h, cutoff):
    from app.python_models.trading_forecast_qualification import barrier_class
    path = STUDY / DISCOVERY / 'data.json'
    pool = read(path)
    x, y = [], []
    for key, source in pool.items():
        ticker, tf = key.split('/')
        if tf != timeframe or (policy == 'single' and ticker != symbol):
            continue
        rows = [r for r in source if _timestamp(r['availableAfter']) <= cutoff]
        training = []
        for i in range(64, len(rows) - h):
            if rows[i+h]['slot'] - rows[i-64]['slot'] != 64 + h:
                continue
            prefix, future = rows[i-64:i+1], rows[i+1:i+h+1]
            price = prefix[-1]['close']
            if task == 'barrier':
                distance = max(.004, _sigma([r['close'] for r in prefix]) * math.sqrt(h))
                label = barrier_class(future, price * math.exp(-distance), price * math.exp(distance))
                if label is None:
                    continue
            elif task == 'mfe':
                label = max(0., math.log(max(r['high'] for r in future) / price))
            elif task == 'mae':
                label = min(0., math.log(min(r['low'] for r in future) / price))
            else:
                label = math.log(future[-1]['close'] / price)
            training.append((_features(prefix, inputs), label))
        for features, label in training[-1000:]:
            x.append(features)
            y.append(label)
    if len(y) < 80:
        raise ValueError(f'The fixed study recipe requires 80 labeled origins; {len(y)} are available.')
    return np.asarray(x), np.asarray(y)


def current_study_prediction(candidate, record, completed):
    method, task, inputs = candidate['method'], candidate['task'], candidate['inputs']
    market, h = record['marketData'], record['horizon']
    frame = market['timeframe']
    contiguous = contiguous_completed(completed, frame)
    if method in ('historical', 'ewma'):
        returns = np.diff(np.log([r['close'] for r in contiguous[-601:]]))
        if len(returns) < 200:
            raise ValueError('Needs 200 calendar-contiguous observed returns for this fixed recipe.')
        if method == 'historical':
            value = float(np.mean(returns[-64:] ** 2))
        else:
            value = float(np.mean(returns[:20] ** 2))
            for ret in returns[20:]:
                value = .94 * value + .06 * float(ret ** 2)
        baseline = float(np.mean(returns ** 2))
        sign = 0 if math.isclose(value, baseline) else (1 if value < baseline else -1)
        return {'perBarVariance': [value] * h, 'constantVariance': baseline, 'observedReturns': len(returns)}, sign
    if method == 'lightgbm':
        import lightgbm as lgb
    elif method == 'catboost':
        from catboost import CatBoostClassifier
    if len(contiguous) < 65:
        raise ValueError('Needs 65 calendar-contiguous completed bars.')
    cutoff = _timestamp(completed[-1]['availableAfter'])
    x, y = _fixed_training(frame, market['symbol'], inputs, candidate['policy'], task, h, cutoff)
    scale = x.std(axis=0)
    scale[scale < 1e-12] = 1
    mean = x.mean(axis=0)
    query = (_features(contiguous[-65:], inputs) - mean)[None, :] / scale
    design = (x - mean) / scale
    if method == 'ridge':
        from sklearn.linear_model import Ridge
        fit = Ridge(alpha=1, solver='svd').fit(design, y)
        value = float(fit.predict(query)[0])
        signal = broad_direction(math.exp(value), contiguous, h) if task == 'return' else None
        return {'forecastLogReturn' if task == 'return' else 'forecastLogExcursion': value, 'trainingCases': len(y)}, signal
    classes, counts = np.unique(y.astype(int), return_counts=True)
    if len(classes) < 2 or min(counts) < 5:
        raise ValueError('Insufficient pre-origin class examples for the fixed barrier classifier.')
    if method == 'lightgbm':
        fit = lgb.train(dict(num_threads=1, num_leaves=7, min_data_in_leaf=20, learning_rate=.05, seed=443,
                             deterministic=True, force_col_wise=True, verbosity=-1, objective='multiclass', num_class=3),
                        lgb.Dataset(design, label=y.astype(int)), num_boost_round=64)
        probabilities = np.asarray(fit.predict(query))[0]
    else:
        if method == 'catboost':
            fit = CatBoostClassifier(loss_function='MultiClass', iterations=64, depth=4, learning_rate=.05,
                    thread_count=1, random_seed=443, verbose=False, allow_writing_files=False)
        else:
            from sklearn.linear_model import LogisticRegression
            fit = LogisticRegression(C=1, solver='lbfgs', max_iter=300, random_state=443)
        fit.fit(design, y.astype(int))
        probabilities = np.zeros(3)
        probabilities[fit.classes_.astype(int)] = fit.predict_proba(query)[0]
    return {'classProbabilities': probabilities.tolist(), 'trainingCases': len(y)}, int(np.argmax(probabilities))
