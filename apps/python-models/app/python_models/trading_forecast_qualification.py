"""Evaluate fixed model uses against aligned, completed study windows."""
# Entity: Trading
# Relationship: Scores each exact model and primitive once against its registered target and pre-origin baseline.

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from uuid import NAMESPACE_URL, uuid5
import numpy as np

from app.python_models.trading_forecast import _timestamp, _valid_bar

STUDY = Path(__file__).resolve().parents[4] / 'outputs' / 'trader-kronos-study-2026-11-15'
SIDES = ('BULL', 'BEAR')


def read(path):
    info = path.stat()
    return _read_version(path, info.st_mtime_ns, info.st_size)


@lru_cache(maxsize=96)
def _read_version(path, modified, size):
    # Cache exact file versions, not a trading eligibility decision across cutoffs.
    return json.loads(path.read_text(encoding='utf-8'))


def direction(value, origin):
    tick = .01 if origin >= 1 else .0001
    move = value - origin
    if abs(move) <= tick or math.isclose(abs(move), tick, abs_tol=1e-12):
        return 0
    return 1 if move > 0 else -1


# Rule version is independent from the immutable model profile and native cache IDs.
QUALIFICATION_RULE = 'primitive-skill-v3'


@dataclass(frozen=True)
class PrimitiveTest:
    target: str
    metric: str
    baseline: str
    measure: str


PRIMITIVE_TESTS = MappingProxyType({
    'DIRECTION': PrimitiveTest('Bullish / bearish / neutral terminal outcome', 'Balanced accuracy',
                              'Pre-origin historical direction base rate', 'balanced'),
    'BARRIER': PrimitiveTest('Lower first / upper first / neither', 'Multiclass Brier loss',
                            'Pre-origin barrier class probabilities', 'brier'),
    'CONTINUATION': PrimitiveTest('Continuation / reversal or failure', 'Balanced accuracy',
                                 'Pre-origin continuation base rate', 'balanced'),
    'VOLATILITY_SIZE': PrimitiveTest('Realized variance proxy per target bar', 'QLIKE',
                                   'Pre-origin constant variance', 'qlike'),
    'EXCURSION_SIZE': PrimitiveTest('Favorable or adverse log excursion', 'Mean absolute error',
                                  'Pre-origin mean excursion', 'absolute'),
    'TAIL_SIZE': PrimitiveTest('Tail / no-tail event', 'Balanced accuracy',
                              'Pre-origin tail-event base rate', 'balanced'),
    'TIMING': PrimitiveTest('Time to event, including censored cases', 'Integrated survival Brier loss',
                           'Pre-origin empirical survival curve', 'survival'),
})


def _class(value):
    return int(np.argmax(value)) if isinstance(value, (list, tuple, np.ndarray)) else int(value)


def _metrics(test, rows):
    truth = [r['actual'] for r in rows]
    diagnostics = {}
    if test.measure in ('balanced', 'brier'):
        counts = Counter(truth)
        labels = range(3) if test.measure == 'brier' else sorted(counts)
        recall = {field: {label: (sum(_class(r[field]) == label for r in rows if r['actual'] == label) / counts[label]
                                  if counts[label] else None) for label in labels} for field in ('prediction', 'baseline')}
        diagnostics = {'classCases': {label: counts[label] for label in labels}, 'classRecall': recall['prediction'],
                       'baselineClassRecall': recall['baseline']}
    if test.measure == 'balanced':
        if len(counts) < 2:
            raise ValueError('Only one outcome class was observed; balanced skill is unavailable.')
        return np.mean(list(recall['prediction'].values())), np.mean(list(recall['baseline'].values())), diagnostics

    def loss(r, field):
        pred, target = np.asarray(r[field], dtype=float), r['actual']
        if test.measure == 'qlike':
            # Existing Gaussian GARCH receipt already compares identical per-step residuals.
            return r['score' if field == 'prediction' else 'baselineScore']
        if test.measure == 'brier':
            return np.square(pred - np.eye(len(pred))[int(target)]).sum()
        if test.measure == 'survival':
            return np.square(pred - (np.arange(1, len(pred) + 1) < target)).mean()
        return np.abs(pred - np.asarray(target, dtype=float)).mean()

    return (np.mean([loss(r, 'prediction') for r in rows]), np.mean([loss(r, 'baseline') for r in rows]),
            diagnostics)


def qualify_primitive(primitive, rows, scheduled):
    """Exactly one positive-skill test per native prediction task."""
    test = PRIMITIVE_TESTS[primitive]
    report = dict(rule=QUALIFICATION_RULE, status='INSUFFICIENT_DATA', metric=test.metric, target=test.target,
                  baseline=test.baseline, coverage=len(rows), scheduled=scheduled)
    if not rows:
        return {**report, 'reason': 'No completed matching forecast and baseline pairs.'}
    if test.measure == 'balanced' and len({r['actual'] for r in rows}) < 2:
        return {**report, 'reason': 'Balanced accuracy needs observations in more than one outcome class.'}
    try:
        score, baseline, diagnostics = _metrics(test, rows)
        if not all(math.isfinite(x) for x in (score, baseline)):
            raise ValueError('The matched scores are not finite.')
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError) as exc:
        return {**report, 'status': 'UNAVAILABLE', 'reason': str(exc)}
    skill = score - baseline if test.measure == 'balanced' else baseline - score
    passed = skill > 1e-12
    status = 'PASS' if passed else 'FAIL'
    return {**report, **diagnostics, 'status': status, 'score': float(score),
            'baselineScore': float(baseline), 'skill': float(skill),
            'reason': None if passed else 'The primary metric showed no positive skill over its baseline.'}


def with_preorigin_baseline(rows, classes=None, observations=None):
    """For archives without a base rate, learn only from outcomes completed by each forecast origin."""
    rated = []
    for row in rows:
        pool = rows if observations is None else observations
        available = [x['actual'] for x in pool if _timestamp(x['targetEnd']) <= _timestamp(row['cutoff'])]
        if available:
            if classes is None:
                baseline = np.asarray(available, dtype=float).mean(axis=0).tolist()
            else:
                counts = Counter(available)
                baseline = [(counts[label] + .5) / (len(available) + .5 * len(classes)) for label in classes]
                if classes == (-1, 0, 1):
                    baseline = classes[int(np.argmax(baseline))]
            rated.append({**row, 'baseline': baseline, 'baselineCases': len(available)})
    return rated


def non_overlapping_cases(rows):
    kept = []
    for row in sorted(rows, key=lambda item: _timestamp(item['cutoff'])):
        if not kept or _timestamp(row['cutoff']) >= _timestamp(kept[-1]['targetEnd']):
            kept.append(row)
    return kept


def _qualify_jev_questions(forecasts, available_at):
    """Score exact Jev question recipes on pre-origin baselines and independent outcomes."""
    from collections import defaultdict
    from app.python_models.jev_validation import validate_rounded_probability_distribution

    groups = defaultdict(list)
    for row in forecasts:
        recipe = row.get('modelRecipe') or {}
        if 'marketQuestion' in recipe:
            resolved = row.get('native', {}).get('detail', {}).get('resolvedModel')
            groups[json.dumps([row['symbol'], row['timeframe'], row['horizon'], row.get('marketData'), recipe, resolved],
                              sort_keys=True)].append(row)
    reports = []
    for group in groups.values():
        sample = group[0]
        recipe = sample['modelRecipe']['marketQuestion']
        classes = recipe['classes']
        cases = []
        for row in group:
            try:
                actual = row['actual']
                truth = row['questionOutcome']['actual']
                result = row['native']
                if (row['status'] != 'complete' or row['phase'] != 'backtest' or row['evidenceMode'] != 'reconstructed'
                        or truth not in range(len(classes)) or result['value'] not in range(len(classes))
                        or len(actual) != row['horizon'] or not all(_valid_bar(bar) for bar in actual)
                        or [_timestamp(bar['timestamp']) for bar in actual] != [_timestamp(t) for t in row['targets']]
                        or [_timestamp(bar['availableAfter']) for bar in actual] != [_timestamp(t) for t in row['targetAvailability']]
                        or not _timestamp(row['cutoff']) < _timestamp(actual[-1]['availableAfter']) <= _timestamp(available_at)):
                    continue
                raw = result['detail']['probabilities']
                distribution = validate_rounded_probability_distribution(raw, classes) if raw is not None else None
                cases.append({'cutoff': row['cutoff'], 'targetEnd': actual[-1]['availableAfter'], 'actual': truth,
                              'prediction': result['value'], 'probabilities': distribution, 'forecastId': row['forecastId']})
            except (KeyError, TypeError, ValueError, IndexError):
                continue
        independent = non_overlapping_cases(cases)
        rated = with_preorigin_baseline(independent, tuple(range(len(classes))))
        report = {
            **{field: sample[field] for field in ('component','symbol','timeframe','horizon','marketData','modelRecipe')},
            'rule': 'jev-question-holdout-v1', 'availableAt': available_at, 'status': 'INSUFFICIENT_DATA',
            'resolvedModel': sample.get('native', {}).get('detail', {}).get('resolvedModel'),
            'coverage': len(rated), 'scheduled': len(group), 'independentCases': len(independent),
            'baseline': 'Pre-origin class frequencies', 'classes': classes,
            'interpretation': recipe['question'],
            'sourceForecastIds': [row['forecastId'] for row in rated],
        }
        if not rated:
            report['reason'] = 'No independent forecast window has both a completed outcome and a pre-origin baseline.'
            reports.append(report)
            continue
        fit_size = max(4, len(rated) // 3) if len(rated) >= 12 else 0
        fit, held = rated[:fit_size], rated[fit_size:]
        report.update(fitCases=len(fit), latestLabelAt=held[-1]['targetEnd'])
        if fit:
            report['heldOutCases'] = len(held)
        has_probabilities = all(row['probabilities'] is not None for row in rated)
        if not has_probabilities and len({row['actual'] for row in held}) < 2:
            report['reason'] = 'Balanced accuracy needs observations in more than one outcome class.'
            reports.append(report)
            continue
        report['confusion'] = [[sum(row['actual'] == i and row['prediction'] == j for row in held)
                                for j in range(len(classes))] for i in range(len(classes))]
        if has_probabilities:
            def brier(rows, weight):
                return sum(sum((weight * row['probabilities'][label] + (1 - weight) * row['baseline'][i]
                                - int(row['actual'] == i)) ** 2 for i, label in enumerate(classes))
                           for row in rows) / len(rows)

            weight = min((i / 20 for i in range(21)), key=lambda w: brier(fit, w)) if fit else 1
            score, baseline = brier(held, weight), brier(held, 0)
            skill = baseline - score
            report.update(metric='Held-out Brier loss' if fit else 'Observed Brier loss', rawScore=brier(held, 1))
            if fit:
                report['calibrationWeight'] = weight
        else:
            classified = [{**row, 'baseline': int(np.argmax(row['baseline']))} for row in held]
            score, baseline, diagnostics = _metrics(PRIMITIVE_TESTS['DIRECTION'], classified)
            skill = score - baseline
            report.update(metric='Held-out balanced accuracy' if fit else 'Observed balanced accuracy', **diagnostics)
        report.update(score=float(score), baselineScore=float(baseline), skill=float(skill))
        if fit:
            report.update(status='PASS' if skill > 1e-12 else 'FAIL',
                          reason=None if skill > 1e-12 else 'The measured score did not beat the baseline.')
        else:
            report['reason'] = 'Observed scores are available. Formal qualification requires a held-out window set.'
        reports.append(report)
    return reports


def qualify_workbench_forecasts(forecasts, available_at):
    """Score completed model-only Workbench replays using the existing directional backtest rule."""
    from app.python_models.forecast_components import COMPONENTS, forecast_recipe

    reports = []
    for component in sorted({row['component'] for row in forecasts}):
        if component not in COMPONENTS:
            continue
        spec = COMPONENTS[component]
        if spec.task not in ('direction', 'return', 'sequence', 'ohlc'):
            continue
        group = [row for row in forecasts if row['component'] == component]
        current = group[0]
        symbol, timeframe, horizon = (current[field] for field in ('symbol', 'timeframe', 'horizon'))
        recipe = forecast_recipe(spec, timeframe)
        market = dict(symbol=symbol, timeframe=timeframe, feed='iex', adjustment='raw')
        cases = []
        for row in group:
            try:
                origin = _timestamp(row['cutoff'])
                actual, targets = row['actual'], row['targets']
                if (row['modelRecipe'] != recipe or row['marketData'] != market
                        or row['evidenceMode'] != 'reconstructed' or row['horizon'] != horizon
                        or len(actual) != horizon or not all(_valid_bar(bar) for bar in actual)
                        or [_timestamp(bar['timestamp']) for bar in actual] != [_timestamp(t) for t in targets]
                        or [_timestamp(bar['availableAfter']) for bar in actual] != [_timestamp(t) for t in row['targetAvailability']]
                        or _timestamp(actual[-1]['availableAfter']) > _timestamp(available_at)):
                    continue
                move = math.log(actual[-1]['close'] / row['origin']['close'])
                changes = np.diff(np.log([bar['close'] for bar in row['history'][-65:]]))
                if len(changes) < 64 or not np.isfinite(changes).all():
                    continue
                band = max(.002, .25 * max(float(changes.std(ddof=1)), 1e-6) * math.sqrt(horizon))
                native = row['native']['value']
                if spec.task == 'direction':
                    predicted = _class(native) - 1
                    truth = direction(actual[-1]['close'], row['origin']['close']) if spec.method == 'gaussiannb' else (int(move > band) - int(move < -band))
                else:
                    predicted = int(native > band) - int(native < -band)
                    truth = int(move > band) - int(move < -band)
                cases.append(dict(cutoff=row['cutoff'], targetEnd=actual[-1]['availableAfter'],
                    actual=truth, prediction=predicted, forecastId=row['forecastId']))
            except (ValueError, KeyError, TypeError, IndexError, OverflowError):
                continue
        # Reuse pre-origin outcomes and label them with the same band as the evaluated forecast.
        archive = []
        try:
            snapshot = read(STUDY / 'data' / f'{symbol}-{timeframe}.json')
            if snapshot['snapshot']['feed'] == market['feed']:
                archive = market_outcomes(symbol, timeframe, horizon)
        except (OSError, ValueError, KeyError):
            pass
        if spec.method == 'jev':
            cases = non_overlapping_cases(cases)
        rated = outcome_baseline(cases, 'thresholdDirection', archive, (-1, 0, 1))
        report = qualify_primitive('DIRECTION', rated, len(group))
        reports.append(dict(report, component=component, symbol=symbol, timeframe=timeframe, horizon=horizon,
                     marketData=market, modelRecipe=recipe, interpretation=spec.task,
                     availableAt=available_at, latestLabelAt=max((r['targetEnd'] for r in rated), key=_timestamp, default=None),
                     sourceForecastIds=[r['forecastId'] for r in rated]))
    return reports + _qualify_jev_questions(forecasts, available_at)


def barrier_hit(bars, lower, upper):
    for index, bar in enumerate(bars, 1):
        if bar['open'] <= lower:
            return 0, index
        if bar['open'] >= upper:
            return 1, index
        hit_lower, hit_upper = bar['low'] <= lower, bar['high'] >= upper
        if hit_lower and hit_upper:
            return None, index  # OHLC cannot establish which touch came first.
        if hit_lower or hit_upper:
            return int(hit_upper), index
    return 2, None


def barrier_class(bars, lower, upper):
    return barrier_hit(bars, lower, upper)[0]


@lru_cache(maxsize=64)
def market_outcomes(symbol, timeframe, horizon, root=STUDY):
    """Realized labels on the frozen schedule, including dates without model output."""
    snapshot = read(root / 'data' / f'{symbol}-{timeframe}.json')
    bars = snapshot['rows']
    index = {_timestamp(bar['timestamp']): i for i, bar in enumerate(bars)}
    result = []
    for window in read(root / 'windows.json')[timeframe]:
        targets = [_timestamp(t) for t in window['targets']]
        origin = index.get(_timestamp(window['origin']))
        if origin is None or len(targets) != horizon or any(t not in index for t in targets):
            continue
        actual = [bars[index[t]] for t in targets]
        if not all(_valid_bar(b) for b in actual) or [_timestamp(b['availableAfter']) for b in actual] != [_timestamp(t) for t in window['targetAvailability']]:
            continue
        price = bars[origin]['close']
        end = actual[-1]['close']
        move = math.log(end / price)
        high = max(0., math.log(max(b['high'] for b in actual) / price))
        low = max(0., -math.log(min(b['low'] for b in actual) / price))
        labels = dict(DIRECTION=direction(end, price), EXCURSION_SIZE=[high, low])
        trend = None
        if origin >= 64:
            sigma = max(float(np.diff(np.log([b['close'] for b in bars[origin-64:origin+1]])).std(ddof=1)), 1e-6)
            width = max(.004, sigma * math.sqrt(horizon))
            labels['BARRIER'] = barrier_class(actual, price * math.exp(-width), price * math.exp(width))
            threshold = max(.002, .25 * sigma * math.sqrt(horizon))
            labels['thresholdDirection'] = 1 if move > threshold else -1 if move < -threshold else 0
            trend = direction(price, bars[origin-8]['close'])
            if trend:
                labels['CONTINUATION'] = int(trend * move < -threshold)
        result.append(dict(window=window['id'], cutoff=window['cutoff'], targetEnd=window['targetAvailability'][-1],
                           targets=window['targets'], originClose=price, terminalClose=end, trend=trend, labels=labels))
    return result


def outcome_baseline(rows, primitive, outcomes, classes):
    observations = [dict(targetEnd=row['targetEnd'], actual=row['labels'][primitive])
                    for row in outcomes if row['labels'].get(primitive) is not None]
    return with_preorigin_baseline(rows, classes, observations)


def rated_paths(archive, primitive, outcomes, classes):
    by_cutoff = {_timestamp(o['cutoff']): o['labels'] for o in outcomes}
    label = 'thresholdDirection' if primitive == 'DIRECTION' else primitive
    rows = []
    for entry in archive:
        prediction, _ = entry['outcomes'].get(primitive, (None, None))
        actual = by_cutoff.get(_timestamp(entry['cutoff']), {}).get(label)
        if prediction is not None and actual is not None:
            rows.append({k: v for k, v in entry.items() if k != 'outcomes'} | dict(prediction=prediction, actual=actual))
    return outcome_baseline(rows, label, outcomes, classes)


def path_primitives(record, warmup, actual=None):
    """Derive matched path tasks from coherent native OHLC and completed context."""
    expected = [point['timestamp'] for point in record.get('chart', {}).get('steps', [])]
    retained = {path['sampleIndex'] for path in record.get('chart', {}).get('trajectories', [])}
    paths = [path['points'] for path in record.get('samplePaths', []) if path['sampleIndex'] in retained
             and [bar['timestamp'] for bar in path['points']] == expected]
    if not paths or not warmup:
        return {}
    origin = warmup[-1]['close']
    h = len(expected)
    values = [path[-1]['close'] for path in paths]
    result = {'DIRECTION': (direction(sum(values) / len(values), origin),
                            direction(actual[-1]['close'], origin) if actual else None)}

    def excursions(bars):
        return (max(0., math.log(max(b['high'] for b in bars) / origin)),
                max(0., -math.log(min(b['low'] for b in bars) / origin)))

    predicted = np.mean([excursions(path) for path in paths], axis=0).tolist()
    result['EXCURSION_SIZE'] = (predicted, list(excursions(actual)) if actual else None)
    if len(warmup) < 65:
        return result
    sigma = max(float(np.diff(np.log([r['close'] for r in warmup[-65:]])).std(ddof=1)), 1e-6)
    distance = max(.004, sigma * math.sqrt(h))
    lower, upper = origin * math.exp(-distance), origin * math.exp(distance)
    outcomes = [barrier_class(path, lower, upper) for path in paths]
    observed = barrier_class(actual, lower, upper) if actual else None
    # Exclude unresolved path order rather than pretending it is 'neither'.
    if all(x is not None for x in outcomes):
        counts = Counter(outcomes)
        result['BARRIER'] = ([counts[i] / len(paths) for i in range(3)], observed)
    trend = direction(origin, warmup[-9]['close'])
    if trend:
        threshold = max(.002, .25 * sigma * math.sqrt(h))
        def reversal(close):
            return int(trend * math.log(close / origin) < -threshold)
        result['CONTINUATION'] = (int(sum(reversal(c) for c in values) > len(values) / 2),
                                  reversal(actual[-1]['close']) if actual else None)
    return result


def study_evidence(current, profile, returns, *, root=STUDY, cache=None):
    """Read exact fixed runs by their content identities; never train or select settings here."""
    market = current['marketData']
    symbol, timeframe = market['symbol'], market['timeframe']
    cutoff = _timestamp(current['history'][-1]['availableAfter'] if current.get('history') else current['cutoff'])
    direction_rows, variance_rows, scheduled = [], [], 0
    try:
        windows = read(root / 'windows.json')[timeframe]
        snapshot = read(root / 'data' / f'{symbol}-{timeframe}.json')
        if snapshot['snapshot']['feed'] != market.get('feed') or market.get('adjustment') != 'raw':
            return [], [], 0, 'Historical feed or adjustment does not match the current forecast.'
    except (OSError, ValueError, KeyError):
        return [], [], 0, 'No matching saved study for this symbol and timeframe.'

    last_target = None
    budget = 1
    for window in sorted(windows, key=lambda item: _timestamp(item['cutoff'])):
        origin, end = _timestamp(window['cutoff']), _timestamp(window['targetAvailability'][-1])
        if end > cutoff or (last_target is not None and origin < last_target) or len(window['targets']) != current['horizon']:
            continue
        scheduled += 1
        last_target = end
        identity = dict(symbol=symbol, timeframe=timeframe, window=window['id'], configuration=profile, snapshot=snapshot['snapshotHash'])
        key = hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
        try:
            path = root / 'trials' / f'{key}.json'
            if path.is_file():
                trial = read(path)
            elif cache:
                trial, computed = cached_kronos_window(cache, current, profile, snapshot, window, identity, key, budget > 0)
                budget -= int(computed)
                if trial is None:
                    raise FileNotFoundError(path)
            else:
                raise FileNotFoundError(path)
            record, actual = trial['record'], trial['actual']
            history, chart = record['history'], record['chart']
            aligned = [_timestamp(a['timestamp']) for a in actual] == [_timestamp(t) for t in window['targets']]
            completed = [_timestamp(a['availableAfter']) for a in actual] == [_timestamp(t) for t in window['targetAvailability']]
            origin_matches = _timestamp(history[-1]['timestamp']) == _timestamp(window['origin'])
            targets_match = [_timestamp(p['timestamp']) for p in chart['steps']] == [_timestamp(t) for t in window['targets']]
            input_hash = hashlib.sha256(json.dumps(history, sort_keys=True).encode()).hexdigest()
            revisions = ('modelRef', 'modelRevision', 'tokenizerRef', 'tokenizerRevision', 'sourceRevision')
            if (trial['arm'] == 'fixed' and trial['case'] == key and trial['configuration'] == profile
                    and trial['snapshot'] == snapshot['snapshotHash'] and _timestamp(record['cutoff']) == origin
                    and aligned and completed and origin_matches and targets_match and record['inputSha256'] == input_hash
                    and all(_valid_bar(a) for a in actual)
                    and all(_timestamp(r['availableAfter']) <= origin for r in history)
                    and all(record[k] == current[k] for k in revisions)):
                warmup = [r for r in snapshot['rows'] if _timestamp(r['availableAfter']) <= origin][-65:]
                if not warmup or _timestamp(warmup[-1]['timestamp']) != _timestamp(window['origin']):
                    warmup = history
                outcomes = path_primitives(record, warmup, actual)
                if outcomes:
                    direction_rows.append(dict(receipt=trial.get('forecastId', key), inputSnapshotHash=snapshot['snapshotHash'], inputHistoryHash=input_hash,
                        source=trial.get('kind', 'study'), window=window['id'], cutoff=window['cutoff'],
                        targetEnd=window['targetAvailability'][-1], outcomes=outcomes))
        except (OSError, TypeError, ValueError, KeyError, IndexError):
            pass
        try:
            variance = read(root / 'garch' / f'{symbol}-{window["id"]}.json')
            native = variance['forecast']
            score, baseline = variance['garchScore']['QLIKE'], variance['baselineScore']['QLIKE']
            if (variance['status'] == 'available' and variance['symbol'] == symbol and variance['timeframe'] == timeframe
                    and variance['historyReturns'] == returns and _timestamp(variance['cutoff']) == origin
                    and native['model'] == 'GARCH(1,1)' and native['targetTimestamps'] == window['targets']
                    and len(native['varianceForecast']) == current['horizon']
                    and _timestamp(native['informationCutoff']) <= origin
                    and all(math.isfinite(v) for v in (score, baseline))):
                variance_rows.append(dict(receipt=f'{symbol}-{window["id"]}.json', window=window['id'],
                    cutoff=window['cutoff'], targetEnd=window['targetAvailability'][-1], actual=None,
                    prediction=None, baseline=None, score=score, baselineScore=baseline))
        except (OSError, TypeError, ValueError, KeyError, IndexError):
            pass
    return direction_rows, variance_rows, scheduled, None


def cached_kronos_window(scope, current, profile, snapshot, window, identity, key, compute):
    """Reuse or fill an absent execution from the exact frozen market snapshot."""
    from app.python_models.alpaca_market_data import HistoricalBars, MarketBar
    from app.python_models.trading_forecast import _forecast_market_bars, _prepare_history
    from app.python_models.trading_forecast_store import read_qualification_forecast, save_forecast
    import psycopg

    project, deck, card, revision = scope
    revisions = [current.get(name) for name in ('modelRef', 'modelRevision', 'tokenizerRef', 'tokenizerRevision', 'sourceRevision')]
    if not all(revisions):
        return None, False
    cutoff = _timestamp(window['cutoff'])
    actual_by_time = {_timestamp(row['timestamp']): row for row in snapshot['rows']}
    actual = [actual_by_time.get(_timestamp(t)) for t in window['targets']]
    if any(a is None or not _valid_bar(a) for a in actual):
        return None, False
    raw = snapshot['snapshot']
    bars = HistoricalBars(**{**raw, 'bars': [MarketBar(**row) for row in raw['bars']]})
    history, _ = _prepare_history(bars, cutoff, profile['history_limit'])
    if _timestamp(history[-1]['timestamp']) != _timestamp(window['origin']):
        return None, False
    input_hash = hashlib.sha256(json.dumps(history, sort_keys=True).encode()).hexdigest()
    forecast_id = str(uuid5(NAMESPACE_URL, json.dumps([project, deck, key, input_hash, revisions])))
    try:
        retained = read_qualification_forecast(project, deck, forecast_id)
    except psycopg.Error:
        return None, False
    if retained or not compute:
        return retained, False
    record = _forecast_market_bars(identity['symbol'], identity['timeframe'], end=window['cutoff'], _bars=bars, **profile)
    # The receipt includes failures too. It is separate from all original study artifacts.
    receipt = {**identity, 'kind': 'qualification', 'case': key, 'arm': 'fixed', 'forecastId': forecast_id,
               'record': record, 'actual': actual, 'cutoff': window['cutoff'], 'inputHistoryHash': input_hash}
    try:
        save_forecast(project, deck, card, receipt, revision, immutable_cache=True)
        return read_qualification_forecast(project, deck, forecast_id), True
    except psycopg.Error:
        return None, True
