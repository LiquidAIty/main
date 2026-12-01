# Entity: Trading
# Relationship: Defines what each supported native forecast predicts and matches it to the realized investment outcome.

from math import fsum, isfinite

import numpy as np

from app.python_models.forecast_components import COMPONENTS
from app.python_models.forecast_features import forecast_category, make_example
from app.python_models.trading_forecast import _timestamp

SCORING_VERSION = 'position-count.resolved-answer.v2'
POSITION_HORIZON = 1
FIT_RESULTS = 30
FIT_HALF_LIFE = 15


def sign(value):
    return int(value > 0) - int(value < 0)


def answer(row):
    """Return the underlying signed answer and the native outcome it claims."""
    spec = COMPONENTS[row['component']]
    task = spec.task
    native = row['native']
    value = native['value']
    if (row.get('modelRecipe') or {}).get('countEvidence'):
        return None
    closes = [float(bar['close']) for bar in row['history']]
    if not closes or any(not isfinite(p) or p <= 0 for p in closes):
        return None
    if task == 'ohlc' and value is None:
        return None
    if task in ('return', 'sequence', 'ohlc', 'quantiles'):
        movement = float(value[1] if task == 'quantiles' else value)
        return (sign(movement), sign(movement)) if isfinite(movement) else None
    if task == 'direction_sequence':
        if (type(value) is not list or len(value) != POSITION_HORIZON
                or type(value[0]) is not int or value[0] not in (-1, 0, 1)):
            return None
        return value[0], value[0]
    if task in ('direction', 'reversal'):
        label = forecast_category(native, task)
        if label is None:
            return None
        if task == 'direction':
            return label - 1, label
        if label != 1:
            return None
        trend = sign(closes[-1] - closes[-9]) if len(closes) >= 9 else 0
        return (-trend, label) if trend else None
    return None


def resolved_answer(row):
    """Score only a forecast whose entire native target interval is observable."""
    prediction = answer(row)
    actual = row.get('actual', ())
    h = row['horizon']
    if h != POSITION_HORIZON or prediction is None or not (
        h == len(actual) == len(row['targets']) == len(row['targetAvailability'])
        and all(_timestamp(bar['timestamp']) == _timestamp(start)
                and _timestamp(bar['availableAfter']) == _timestamp(end)
                for bar, start, end in zip(actual, row['targets'], row['targetAvailability'], strict=True))
    ):
        return None
    spec = COMPONENTS[row['component']]
    task = spec.task
    history = row['history']
    start, end = history[-1]['close'], actual[-1]['close']
    if not isfinite(end) or end <= 0:
        return None
    vote, expected = prediction
    if spec.method == 'gaussiannb':
        from app.python_models.forecast_estimators import one_tick_direction
        observed = one_tick_direction(start, end) + 1
    elif task in ('direction', 'reversal'):
        rows = [*history, *actual]
        market = dict(rows=rows, slot=np.arange(len(rows)),
                      available=np.asarray([_timestamp(bar['availableAfter']).timestamp() for bar in rows]),
                      **{name:np.asarray([bar[name] for bar in rows]) for name in ('open','high','low','close','volume')})
        example = make_example({f"{row['symbol']}/{row['timeframe']}":market},
                               row['symbol'], row['timeframe'], len(history)-1, h)
        observed = (example.get('targets') or {}).get(task) if example else None
    else:
        observed = sign(end-start)
    if observed is None:
        return None
    return dict(scoringVersion=SCORING_VERSION, vote=vote, prediction=expected,
                actual=observed, through=row['targetAvailability'][-1])


def fit_parameters_valid(window, half_life):
    return (type(window) is int and window > 0
            and type(half_life) in (int,float) and isfinite(half_life) and half_life > 0)


def fit_criterion_valid(criterion):
    return (isinstance(criterion, dict) and criterion.get('scoringVersion') == SCORING_VERSION
            and criterion.get('component') in COMPONENTS and bool(criterion.get('symbol'))
            and type(criterion.get('horizon')) is int and criterion['horizon'] == POSITION_HORIZON
            and isinstance(criterion.get('frame'), str) and bool(criterion['frame'])
            and fit_parameters_valid(criterion.get('fitWindow', FIT_RESULTS),
                                     criterion.get('fitHalfLife', FIT_HALF_LIFE)))


def kronos_count_path(row, expected):
    """Read the pinned Kronos close grid, including explicitly unavailable leads."""
    if row['component'] != 'kronos-mini.ohlc':
        return ()
    path = (row.get('native') or {}).get('countPath') or ()
    if not path or len(path) != expected:
        return ()
    starts = [_timestamp(step['target']) for step in path]
    ends = [_timestamp(step['availableAfter']) for step in path]
    if (starts != sorted(set(starts)) or ends != sorted(set(ends))
            or starts[0] != _timestamp(row['targets'][0])
            or ends[0] != _timestamp(row['targetAvailability'][0])
            or any(start >= end for start, end in zip(starts, ends, strict=True))
            or any(step['close'] is not None and (not isfinite(step['close']) or step['close'] <= 0) for step in path)
            or not any(step['close'] is not None for step in path)):
        return ()
    return path


def kronos_future_directions(path):
    """Yield original leads with consecutive valid closes, never a move across a gap."""
    for lead, (previous, step) in enumerate(zip(path, path[1:]), 2):
        if previous['close'] is not None and step['close'] is not None:
            yield lead, previous, step, sign(step['close'] - previous['close'])


def measured_fit(initial, receipts, criterion, *, as_of=None, lead=1):
    """Count the last 30 resolved answers within the pinned evaluation and forecast lead."""
    empty = dict(fitFactor=None, correct=0, incorrect=0, resolved=0, correctWeight=0.0, incorrectWeight=0.0, evidenceIds=[])
    if not fit_criterion_valid(criterion) or not as_of:
        return empty
    at = _timestamp(as_of)
    initial = initial or {}
    seed = initial.get('fitnessReceipts', ()) if initial.get('criterion') == criterion else ()
    samples = {}
    for receipt in (*seed, *receipts):
        if (receipt.get('scoringVersion') != SCORING_VERSION or receipt.get('symbol') != criterion['symbol']
                or receipt.get('component') != criterion['component']
                or initial.get('modelRecipe') and receipt.get('modelRecipe') != initial['modelRecipe']):
            continue
        for outcome in receipt.get('outcomes', ()):
            if outcome.get('criterion') != criterion:
                continue
            result = outcome['measurement']
            if result.get('scoringVersion') != SCORING_VERSION or result.get('lead',1)!=lead:
                continue
            issued, target = _timestamp(receipt['issuedAt']), _timestamp(result['through'])
            if _timestamp(receipt['cutoff']) <= issued < target <= at:
                previous = samples.get(target)
                if previous is None or issued > previous[0]:
                    samples[target] = (issued, dict(forecastId=receipt['forecastId'], target=target.isoformat(),
                        correct=result['prediction'] == result['actual']))
    window = criterion.get('fitWindow', FIT_RESULTS)
    half_life = criterion.get('fitHalfLife', FIT_HALF_LIFE)
    evidence = [samples[target][1] for target in sorted(samples)[-window:]]
    if len(evidence)<2:
        correct = sum(result['correct'] for result in evidence)
        return dict(empty,correct=correct,incorrect=len(evidence)-correct,resolved=len(evidence),evidenceIds=evidence)
    weights = [2**(-age/half_life) for age in range(len(evidence)-1,-1,-1)]
    total = fsum(weights)
    correct_weight = fsum(weight for weight,result in zip(weights,evidence,strict=True) if result['correct']) / total
    incorrect_weight = fsum(weight for weight,result in zip(weights,evidence,strict=True) if not result['correct']) / total
    correct = sum(result['correct'] for result in evidence)
    return dict(fitFactor=correct_weight, correct=correct, incorrect=len(evidence)-correct,
                resolved=len(evidence),correctWeight=correct_weight,incorrectWeight=incorrect_weight,evidenceIds=evidence)
