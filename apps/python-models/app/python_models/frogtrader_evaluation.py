"""One fixed-profile evaluation, independent of any bot or Card lifecycle."""
# Entity: Trading
# Relationship: Assembles studied forecasts, primitive qualifications, and integer contributions for the Forecast tool and the daily replay entry filter.

from typing import Literal
import math
import os

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.python_models.trading_forecast import TradingForecastError, _forecast_market_bars, _predict_history, _MODELS, forecast_presentation, _timestamp
from app.python_models.frogtrader_registry import PROFILES, PROFILE_VERSION, PRIMITIVE_SLOTS, study_use
from app.python_models.trading_forecast_qualification import (
    SIDES, QUALIFICATION_RULE, PRIMITIVE_TESTS, direction, qualify_primitive, study_evidence, path_primitives, market_outcomes, rated_paths,
)
from app.python_models.frogtrader_study import (discovery_cases, comparator_cases, observed_history, chronos_current,
    pattern_current, contiguous_completed, broad_direction, LIVE_STUDY_PROFILES, current_study_prediction, discovery_inference_reason)
import numpy as np

Primitive = Literal['DIRECTION', 'BARRIER', 'CONTINUATION', 'VOLATILITY_SIZE', 'EXCURSION_SIZE', 'TAIL_SIZE', 'TIMING']
Side = Literal['BULL', 'BEAR']
QualificationStatus = Literal['PASS', 'FAIL', 'INSUFFICIENT_DATA', 'UNAVAILABLE']
SLOTS = {('BULL', 'count'): 'bullCount', ('BULL', 'size'): 'bullSize',
         ('BEAR', 'count'): 'bearCount', ('BEAR', 'size'): 'bearSize'}


class BlindForecast(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    primitive: Primitive
    bull: StrictInt | None = Field(default=None, ge=-1, le=1)
    bear: StrictInt | None = Field(default=None, ge=-1, le=1)
    bullSize: StrictInt | None = Field(default=None, ge=-1, le=1)
    bearSize: StrictInt | None = Field(default=None, ge=-1, le=1)
    horizonBars: StrictInt = Field(ge=1)
    reason: str = Field(min_length=1, max_length=600)

    @model_validator(mode='after')
    def match_primitive(self):
        slot = PRIMITIVE_SLOTS.get(self.primitive)
        direction = self.bull is not None or self.bear is not None
        size = self.bullSize is not None or self.bearSize is not None
        if (direction and slot != 'count') or (size and slot != 'size'):
            raise ValueError('blind forecast slots must match the primitive')
        return self


def barrier_signal(event):
    return {'UPPER_BARRIER': (1, -1), 'LOWER_BARRIER': (-1, 1), 'NEITHER': (0, 0)}[event]


def primitive_votes(primitive, signal, reference=None, trend=None):
    """Convert a native forecast into signed integers, independently of historical scores."""
    if primitive == 'DIRECTION':
        return signal, -signal
    if primitive == 'BARRIER':
        return barrier_signal(('LOWER_BARRIER', 'UPPER_BARRIER', 'NEITHER')[int(np.argmax(signal))])
    if primitive == 'CONTINUATION' and trend:
        sign = -trend if signal else trend
        return sign, -sign
    if primitive == 'VOLATILITY_SIZE' and reference is not None:
        sign = 0 if math.isclose(signal, reference) else (1 if signal < reference else -1)
        return sign, sign
    if primitive == 'EXCURSION_SIZE' and reference is not None:
        if isinstance(signal, (list, tuple)):
            signal, reference = signal[0] - signal[1], reference[0] - reference[1]
        sign = 0 if math.isclose(signal, reference, abs_tol=1e-12) else (1 if signal > reference else -1)
        return sign, -sign
    return None


def blind_forecasts(market, bars, horizon, primitives, transport=None):
    """Give the existing decisions provider only observed bars and the unique task questions."""
    from app.python_models.knowgraph_jev import JEV_ENDPOINT, JEV_MODEL, JEV_PROVIDER_TIMEOUT_SECONDS
    import httpx
    import json
    if not bars or not primitives:
        return {}, 'No observed market window or active primitive.'
    state = dict(symbol=market['symbol'], timeframe=market['timeframe'], horizonBars=horizon,
                 observed=[{k: b[k] for k in ('timestamp','availableAfter','open','high','low','close','volume') if k in b}
                           for b in bars[-65:]])
    closes = [b['close'] for b in bars[-65:]]
    if len(closes) >= 65:
        sigma = max(float(np.diff(np.log(closes)).std(ddof=1)), 1e-6)
        width = max(.004, sigma * math.sqrt(horizon))
        state.update(upperBarrier=closes[-1]*math.exp(width), lowerBarrier=closes[-1]*math.exp(-width),
                     neutralLogReturn=max(.002,.25*sigma*math.sqrt(horizon)),
                     precedingDirection=direction(closes[-1],closes[-9]), observedLogVariance=sigma*sigma)
    questions = {}
    for primitive in sorted(set(primitives)):
        if primitive == 'TIMING':
            criteria = {'EARLY': 'An event in the first half of the horizon.', 'LATE': 'An event in the second half.', 'NONE': 'No event.'}
        elif primitive == 'VOLATILITY_SIZE':
            criteria = {'LOWER':'Lower per-step variance than observed variance.', 'SIMILAR':'Similar variance.', 'HIGHER':'Higher variance.'}
        elif primitive == 'BARRIER':
            criteria = {'BULL':'Upper barrier touched first.', 'BEAR':'Lower barrier touched first.', 'NEUTRAL':'Neither touched.'}
        elif primitive == 'CONTINUATION':
            criteria = {'CONTINUE':'The preceding direction continues.', 'REVERSE':'Price reverses from the preceding direction.', 'NEUTRAL':'No directional move.'}
        elif primitive == 'TAIL_SIZE':
            criteria = {'TAIL':'Terminal close below the lower barrier.', 'NO_TAIL':'Terminal close at or above the lower barrier.'}
        else:
            criteria = {'BULL':'The projected outcome favors long exposure.', 'BEAR':'The projected outcome favors short exposure.', 'NEUTRAL':'Neither side favored.'}
        questions[primitive] = dict(type='choice', instructions='Using only completed observations, assess ' +
                                    PRIMITIVE_TESTS[primitive].target + ' over the specified horizon.', criteria=criteria)
    payload = dict(model=JEV_MODEL, state=state, questions=questions)
    try:
        from app.python_models.forecast_jev import observed_decisions
        response = observed_decisions(payload, transport)
        answers = {}
        for primitive, question in questions.items():
            answer = response['answers'].get(primitive, {})
            choice = answer.get('choice')
            if answer.get('type') != 'choice' or choice not in question['criteria']:
                continue
            fields = {}
            if primitive == 'VOLATILITY_SIZE':
                sign = {'LOWER':1, 'HIGHER':-1, 'SIMILAR':0}[choice]
                fields = dict(bullSize=sign, bearSize=sign)
            elif primitive == 'CONTINUATION':
                trend = state.get('precedingDirection',0)
                sign = {'CONTINUE':trend,'REVERSE':-trend,'NEUTRAL':0}[choice]
                fields = dict(bull=sign,bear=-sign)
            elif primitive == 'TAIL_SIZE':
                fields = dict(bullSize=-1 if choice == 'TAIL' else 0, bearSize=0)
            elif primitive != 'TIMING':
                sign = {'BULL':1,'BEAR':-1,'NEUTRAL':0}[choice]
                fields = dict(bullSize=sign,bearSize=-sign) if primitive.endswith('_SIZE') else dict(bull=sign,bear=-sign)
            answers[primitive] = BlindForecast(primitive=primitive, horizonBars=horizon, reason=choice, **fields).model_dump()
        return answers, 'No valid choice for this primitive.'
    except (httpx.HTTPError, json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as exc:
        return {}, f'Blind Jev provider unavailable ({type(exc).__name__}).'


def count_effect(primitive, qualifier, available, applicable, votes, native_id, admitted):
    slot = PRIMITIVE_SLOTS.get(primitive)
    if not applicable:
        return None, 'Not applicable'
    if qualifier != 'PASS':
        return None, 'Historical qualification ' + qualifier.lower().replace('_', ' ')
    if not available:
        return None, 'Current inference unavailable'
    if slot is None or votes is None:
        return None, 'Supporting evidence'
    key = (native_id, slot)
    if key in admitted:
        return None, 'The native forecast already contributes to this slot'
    admitted.add(key)
    return list(votes), None


def contribution_totals(rows):
    totals = {key: 0 for name in SLOTS.values() for key in (name, f'{name}Coverage')}
    admitted = set()
    for row in rows:
        slot = PRIMITIVE_SLOTS.get(row['primitive'])
        votes = row['votes']
        if votes is None:
            continue
        if not slot or not row['applicable'] or row['currentInference'] != 'AVAILABLE' or row['qualification']['status'] != 'PASS':
            raise ValueError('an ineligible use cannot contribute')
        native_slot = (row['nativeSourceId'], slot)
        if native_slot in admitted:
            raise ValueError('the same native execution cannot vote twice in a slot')
        admitted.add(native_slot)
        for side, vote in zip(SIDES, votes, strict=True):
            if type(vote) is not int or vote not in {-1, 0, 1}:
                raise ValueError('forecast contribution must be -1, 0 or +1')
            name = SLOTS[(side, slot)]
            totals[name] += vote
            totals[f'{name}Coverage'] += 1
    return totals


def _path_evidence(record):
    from app.python_models.trading_chart_context import supertrend

    history = record.get('history', [])
    origin = record.get('chart', {}).get('anchorPrice')
    rejected = {row['sampleIndex'] for row in record.get('chart', {}).get('rejectedPaths', [])}
    if not origin:
        return []
    evidence = []
    for path in record.get('samplePaths', []):
        bars = path['points']
        if path['sampleIndex'] in rejected or not bars:
            continue
        trend = supertrend(history, forecast_rows=bars)
        previous = trend.get('direction')
        flips = []
        for point in trend.get('projection', []):
            if point['direction'] != previous:
                flips.append({'timestamp': point['timestamp'], 'direction': point['direction']})
                previous = point['direction']
        evidence.append(dict(sampleIndex=path['sampleIndex'],
            highReturn=max(0., max(bar['high'] / origin - 1 for bar in bars)),
            lowReturn=min(0., min(bar['low'] / origin - 1 for bar in bars)),
            observedSupertrend=trend.get('direction'), projectedSupertrendFlips=flips,
            trendProjectionAvailable=bool(trend.get('projection'))))
    return evidence


def evaluate_record(record, profile, returns, *, cache=None, entry_only=False):
    historical, variances, scheduled, missing = study_evidence(record, profile, returns, cache=cache)
    market, horizon = record['marketData'], record['horizon']
    timeframe = market['timeframe']
    candle_profile = f'kronos/{profile["model_variant"]}/{timeframe}/{PROFILE_VERSION}'
    variance_profile = f'garch/gaussian-1-1/{timeframe}/{returns}-returns/{PROFILE_VERSION}'
    completed = observed_history(record)
    try:
        outcomes = market_outcomes(market['symbol'], timeframe, horizon)
    except (OSError, KeyError, ValueError):
        outcomes = []
    current_path = path_primitives(record, contiguous_completed(completed, timeframe) or record.get('history', []))
    rows, native = [], []
    admitted = set()

    def add(model, profile_id, primitive, cases, total, *, applicable=True, prediction=None, votes=None,
            native_id=None, reason=None, output=None, data=None):
        native_id = native_id or profile_id
        qualifier = qualify_primitive(primitive, cases, total) if primitive in PRIMITIVE_TESTS and applicable else {
            'status': 'UNAVAILABLE', 'coverage': 0, 'reason': 'This native output does not answer a Count primitive.'}
        if output is not None:
            native.append(dict(model=model, nativeSourceId=native_id, output=output))
        inference = 'AVAILABLE' if prediction is not None else 'UNAVAILABLE'
        effect, exclusion = count_effect(primitive, qualifier['status'], inference == 'AVAILABLE',
                                        applicable, votes, native_id, admitted)
        rows.append(dict(model=model, profileId=profile_id, nativeSourceId=native_id, primitive=primitive,
                         symbol=market['symbol'], timeframe=timeframe, cutoff=record['cutoff'], horizonBars=horizon,
                         applicable=applicable, qualification={**qualifier, 'receipts': cases}, currentInference=inference,
                         currentPrediction=prediction, inferenceReason=reason, votes=effect, exclusion=exclusion,
                         nativeOutput=data))

    def direction_text(signal):
        return {-1: 'BEARISH', 0: 'NEUTRAL', 1: 'BULLISH'}[signal]

    def add_path_model(model, profile_id, archive, active, total, native_id, unavailable, output=None):
        for primitive, labels in (('DIRECTION', (-1, 0, 1)), ('BARRIER', (0, 1, 2)),
                                  ('CONTINUATION', (0, 1)), ('EXCURSION_SIZE', None)):
            if entry_only and labels is None:
                continue
            cases = rated_paths(archive, primitive, outcomes, labels)
            signal, _ = active.get(primitive, (None, None))
            prediction, votes = None, None
            if signal is not None:
                if primitive == 'DIRECTION':
                    prediction, votes = direction_text(signal), primitive_votes(primitive, signal)
                elif primitive == 'BARRIER':
                    name = ('LOWER_BARRIER', 'UPPER_BARRIER', 'NEITHER')[int(np.argmax(signal))]
                    prediction, votes = name, primitive_votes(primitive, signal)
                elif primitive == 'CONTINUATION':
                    prediction = 'REVERSAL' if signal else 'CONTINUATION'
                    trend = direction(completed[-1]['close'], completed[-9]['close'])
                    votes = primitive_votes(primitive, signal, trend=trend)
                else:
                    prediction = f'Up log excursion {signal[0]:.4f} · Down {signal[1]:.4f}'
                    past = [r['labels'][primitive] for r in outcomes if _timestamp(r['targetEnd']) <= _timestamp(record['cutoff'])]
                    if past:
                        average = np.mean(past, axis=0)
                        votes = primitive_votes(primitive, signal, reference=average)
            add(model, profile_id, primitive, cases, total, prediction=prediction, votes=votes, native_id=native_id,
                reason=unavailable if prediction is None else None,
                output=output if primitive == 'DIRECTION' else None,
                data='Sampled OHLC and ensemble path')

    add_path_model('Kronos Small', candle_profile, historical, current_path, scheduled, 'kronos',
                   'The current path or completed context cannot resolve this primitive.',
                   None if entry_only else {'points': 'points', 'paths': 'samplePaths', 'pathEvidence': _path_evidence(record)})

    volatility = record.get('volatilityComparison', {})
    forecast_variance = volatility.get('varianceForecast', [])
    constant = volatility.get('constantVariance')
    garch_vote = None
    if (volatility.get('status') == 'available' and constant is not None and math.isfinite(constant) and constant > 0
            and len(forecast_variance) == horizon and all(math.isfinite(v) and v > 0 for v in forecast_variance)):
        mean_variance = sum(forecast_variance) / len(forecast_variance)
        garch_vote = primitive_votes('VOLATILITY_SIZE', mean_variance, constant)[0]
    size_text = {-1: 'Unfavorable both sides', 0: 'Near constant variance', 1: 'Favorable both sides'}
    if not entry_only:
        add('GARCH', variance_profile, 'VOLATILITY_SIZE', variances, scheduled, native_id='garch',
            prediction=size_text.get(garch_vote), votes=(garch_vote, garch_vote) if garch_vote is not None else None,
            reason=volatility.get('reason') if garch_vote is None else None, data='Per-target conditional variance')

    mini_profile = {**profile, 'model_variant': 'mini'}
    model_ref, model_rev, tokenizer_ref, tokenizer_rev, _ = _MODELS['mini']
    mini_identity = {**record, 'modelRef': model_ref, 'modelRevision': model_rev, 'tokenizerRef': tokenizer_ref, 'tokenizerRevision': tokenizer_rev}
    mini_rows, _, mini_scheduled, _ = study_evidence(mini_identity, mini_profile, returns)
    mini_live, mini_output, mini_reason = {}, None, 'The fixed Mini profile needs complete inputs and forecast target timestamps.'
    if (not entry_only or mini_rows) and record.get('points') and len(record.get('history', [])) == profile['history_limit']:
        try:
            import pandas as pd
            future = pd.Series([_timestamp(r['timestamp']) for r in record['points']])
            values = _predict_history(record['history'], future, 'mini', profile['sample_count'], profile['seed'],
                                      temperature=profile['temperature'], top_p=profile['top_p'], top_k=profile['top_k'])
            mini_record = forecast_presentation({**mini_identity, **values, 'volatilityComparison': {}})
            mini_live = path_primitives(mini_record, completed)
            mini_output = {'points': mini_record['points'], 'retainedPaths': mini_record['chart']['trajectories']}
            mini_reason = 'This native Mini path cannot resolve the current primitive.'
        except (ValueError, KeyError, RuntimeError, ImportError, OSError) as exc:
            mini_reason = f'Mini inference unavailable ({type(exc).__name__}).'
    add_path_model('Kronos Mini', f'kronos/mini/{timeframe}/{PROFILE_VERSION}', mini_rows, mini_live,
                   mini_scheduled, 'kronos-mini', mini_reason, mini_output)

    comparators, comparator_total = comparator_cases(record, profile)
    for name, model, data in (('bolt', 'Chronos-Bolt', 'Marginal median close path'), ('pattern', 'GaussianNB', 'Direction class')):
        if entry_only and not comparators.get(name):
            continue
        signal, value = None, None
        reason = None
        try:
            if name == 'bolt':
                value = chronos_current(name, completed, horizon, profile['history_limit'])
                signal = direction(value[-1], completed[-1]['close'])
            else:
                signal, value = pattern_current(completed, timeframe, horizon)
        except (ValueError, KeyError, RuntimeError, ImportError, OSError, AttributeError, IndexError) as exc:
            reason = '{} fixed runtime unavailable ({}): {}'.format(model, type(exc).__name__, str(exc).split('\n', 1)[0][:160])
        add(model, f'original-study/{name}', 'DIRECTION', comparators.get(name, []), comparator_total,
            prediction=direction_text(signal) if signal is not None else None, native_id=name,
            votes=(signal, -signal) if signal is not None else None, reason=reason, output=value, data=data)

    candidates, archived = discovery_cases(record)
    for candidate in candidates:
        identifier, method = candidate['id'], candidate['method']
        role = study_use(candidate)
        primitive = next(iter(role['supportedPrimitives']), 'EVIDENCE')
        cases, total, archive_reason = archived.get(identifier, ([], 0, 'No exact saved outcomes for this market.'))
        if entry_only and (PRIMITIVE_SLOTS.get(primitive) != 'count' or not cases):
            continue
        prediction, effect, raw = None, None, None
        reason = discovery_inference_reason(candidate)
        # The frozen broad Bolt level arm reused the original median forecast.
        # The original identity above already carries that native output and vote.
        if identifier == 'chronos2-return-levels-zero_shot':
            try:
                raw = chronos_current('chronos2', contiguous_completed(completed, timeframe), horizon, 256)
                signal = broad_direction(raw[-1] / completed[-1]['close'], completed, horizon)
                prediction, effect = direction_text(signal), (signal, -signal)
                reason = None
            except (ValueError, KeyError, RuntimeError, ImportError, OSError, AttributeError, IndexError) as exc:
                reason = 'Chronos-2 fixed runtime unavailable ({}): {}'.format(type(exc).__name__, str(exc).split('\n', 1)[0][:160])
        elif identifier in LIVE_STUDY_PROFILES:
            try:
                raw, signal = current_study_prediction(candidate, record, completed)
                if primitive == 'DIRECTION':
                    prediction, effect = direction_text(signal), (signal, -signal)
                elif primitive == 'BARRIER':
                    prediction = ('LOWER_BARRIER', 'UPPER_BARRIER', 'NEITHER')[signal]
                    effect = barrier_signal(prediction)
                elif primitive == 'VOLATILITY_SIZE':
                    prediction, effect = size_text[signal], (signal, signal)
                elif primitive == 'EXCURSION_SIZE':
                    value = raw['forecastLogExcursion']
                    prediction = f'Expected log excursion {value:.4f}'
                    if cases:
                        comparator = float(np.mean([r['actual'] for r in cases]))
                        effect = primitive_votes(primitive, value, comparator)
                reason = None
            except (ValueError, KeyError, RuntimeError, ImportError, OSError, AttributeError, IndexError) as exc:
                reason = 'Fixed runtime unavailable ({}): {}'.format(type(exc).__name__, str(exc).split('\n', 1)[0][:160])
        add(role['modelFamily'], identifier, primitive, cases, total, applicable=bool(role['supportedPrimitives']),
            prediction=prediction, votes=effect, reason=reason, output=raw, data=role['nativeOutput'])
        if archive_reason and not cases and rows[-1]['applicable']:
            rows[-1]['qualification']['reason'] = archive_reason
            if archive_reason.startswith('Archived execution:'):
                rows[-1]['qualification']['status'] = 'UNAVAILABLE'
    if entry_only:
        return {**contribution_totals(rows), 'contributions': rows, 'qualificationRule': QUALIFICATION_RULE,
                'profileVersion': PROFILE_VERSION}
    add('LightGBM LambdaRank', 'lightgbm-ranking-market-pooled', 'EVIDENCE', [], 0, applicable=False,
        reason='Research-only relative ranking model.', data='Relative ranking score')
    eligible = sorted({row['primitive'] for row in rows if row['applicable'] and row['currentInference'] == 'AVAILABLE'})
    answers, blind_reason = blind_forecasts(market, completed, horizon, eligible)
    for primitive in eligible:
        answer = answers.get(primitive)
        add('Blind Jev', 'blind-jev', primitive, [], 0, native_id='blind-jev/'+primitive,
            prediction=answer['reason'] if answer else None, output=answer, reason=None if answer else blind_reason)
    return {**contribution_totals(rows), 'contributions': rows, 'qualificationRule': QUALIFICATION_RULE,
            'nativeForecasts': native, 'evidenceAvailability': missing, 'blindPrimitives': eligible,
            'profileVersion': PROFILE_VERSION, 'historicalStudy': 'trader-kronos-study-2026-11-15'}


def evaluate(symbol, timeframe, end=None, *, cache=None):
    if timeframe not in PROFILES:
        raise TradingForecastError('trading_forecast_timeframe_unsupported')
    profile = dict(PROFILES[timeframe])
    returns = 200 if timeframe == '1Week' else 600
    record = _forecast_market_bars(symbol, timeframe, end=end, **profile, include_volatility=True, garch_returns=returns)
    return {**record, 'evaluation': evaluate_record(record, profile, returns, cache=cache)}


def daily_entry_count(symbol, cutoff):
    """Apply the existing directional Count qualifications to one completed daily origin."""
    profile = dict(PROFILES['1Day'])
    record = _forecast_market_bars(symbol, '1Day', end=cutoff, **profile)
    history = record['history']
    if not history or _timestamp(history[-1]['availableAfter']) != _timestamp(cutoff):
        return dict(status='unavailable', normalized=dict(reason='No completed Count origin at the decision cutoff.'))
    evaluation = evaluate_record(record, profile, 600, entry_only=True)
    bull, bear = evaluation['bullCount'], evaluation['bearCount']
    covered = bool(evaluation['bullCountCoverage'] and evaluation['bearCountCoverage'])
    signal = 'NO_TRADE'
    if covered and bull > max(0, bear):
        signal = 'BUY'
    elif covered and bear > max(0, bull):
        signal = 'SELL'
    evidence = {key: evaluation[key] for key in ('bullCount', 'bearCount', 'bullCountCoverage', 'bearCountCoverage',
                                                 'qualificationRule', 'profileVersion')}
    evidence.update(direction=signal, horizonBars=record['horizon'], cutoff=record['cutoff'],
                    sources=[{key: row[key] for key in ('nativeSourceId', 'primitive', 'votes')}
                             for row in evaluation['contributions'] if row['votes'] is not None])
    if signal == 'NO_TRADE':
        evidence['reason'] = ('Qualified Count has no positive leading side.' if covered
                              else 'No qualified directional Count coverage.')
    return dict(status='complete', normalized=evidence)
