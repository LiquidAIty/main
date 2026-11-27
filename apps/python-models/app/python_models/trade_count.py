# Entity: Trading
# Relationship: Calculates measured Trade Count evidence and separates the pinned forward directional votes from Size evidence.

from datetime import datetime
from hashlib import sha256
import json
from math import fsum, isfinite, log, log2, sqrt
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.python_models.forecast_components import COMPONENTS, directional_family


FORMULA_VERSION = 'trade-count.math.v1'
Frame = Literal['1Hour', '2Hour', '4Hour', '1Day', '1Week']


class CountContract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)


class PayoffLeg(CountContract):
    right: Literal['call', 'put']
    strike: float = Field(gt=0)
    quantity: int


class TradeTerms(CountContract):
    tradeId: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r'^[A-Z][A-Z0-9.\-]{0,15}$')
    instrument: str = Field(min_length=1, max_length=90)
    structure: Literal['equity', 'option'] = 'equity'
    side: Literal['long', 'short']
    timeframe: Frame
    horizon: int = Field(ge=1, le=64)
    strategy: str = Field(min_length=1, max_length=100)
    entryConditions: str | None = Field(default=None, max_length=2000)
    exitConditions: str | None = Field(default=None, max_length=2000)
    objective: Literal['direction', 'movement', 'breakout', 'relative'] = 'direction'
    entryPrice: float | None = Field(default=None, gt=0)
    stop: float | None = Field(default=None, gt=0)
    target: float | None = Field(default=None, gt=0)
    availableCapital: float | None = Field(default=None, ge=0)
    benchmark: str | None = None
    legs: list[PayoffLeg] = Field(default_factory=list, max_length=4)
    netDebit: float | None = None
    expiryCutoff: str | None = None


class Normalization(CountContract):
    method: Literal['native', 'difference', 'relative_difference', 'log2_ratio'] = 'native'
    measurement: Literal['default', 'path_first_hit'] = 'default'
    pointsPerUnit: float = Field(default=1, gt=0)
    # A reference override is explicit and retains its unit and time basis.
    referenceValue: float | None = None
    referenceUnits: str | None = None
    referenceTimeBasis: str | None = None
    quantile: Literal['p10', 'p50', 'p90'] = 'p50'


class ModelUse(CountContract):
    modelId: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    relevanceWeight: float = Field(default=1, ge=0)
    structures: list[Literal['equity', 'option']] = Field(default_factory=list, max_length=2)
    timeframes: list[Frame] = Field(default_factory=list, max_length=5)
    horizons: list[int] = Field(default_factory=list, max_length=64)
    normalization: Normalization = Field(default_factory=Normalization)


class TradeCountConfiguration(CountContract):
    models: list[ModelUse] = Field(default_factory=list, max_length=len(COMPONENTS))


def configuration_version(configuration):
    return sha256(json.dumps([FORMULA_VERSION, configuration.model_dump(mode='json')],
                             sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def timestamp(value):
    value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        raise ValueError('A completed observation timestamp needs a timezone.')
    return value


def _positive_ratio(value, reference):
    if value <= 0 or reference <= 0:
        raise ValueError('This formula requires positive measured and reference values.')
    return value / reference


def _probabilities(values, size):
    if (not isinstance(values, list) or len(values) != size
            or any(type(value) not in (int, float) or not isfinite(value) or not 0 <= value <= 1 for value in values)
            or abs(fsum(values) - 1) > .025):
        raise ValueError('Native probabilities are unavailable or invalid.')
    return values


def _reference_moves(history, horizon):
    if len(history) <= horizon:
        raise ValueError('Insufficient observed moves at the forecast horizon.')
    closes = [bar['close'] for bar in history]
    return [log(last / first) for first, last in zip(closes, closes[horizon:])]


def _payoff(trade, price):
    return fsum(leg.quantity * max(0, (price - leg.strike) * (1 if leg.right == 'call' else -1))
                for leg in trade.legs) - trade.netDebit


def _native_metadata(observation):
    spec = COMPONENTS[observation['component']]
    if spec.task in ('return', 'sequence', 'ohlc', 'quantiles'):
        return 'decimal log return', 'terminal summary'
    if spec.task == 'variance':
        units = 'squared decimal intraday return per session' if spec.method == 'har_rv' else 'squared decimal log return per bar'
        return units, 'horizon average of per-bar moments'
    if spec.task == 'time_event':
        return 'survival probability', 'per-bar survival curve'
    if spec.task in ('range', 'mfe', 'mae', 'excess'):
        return 'decimal log return', 'full-horizon measurement'
    if spec.method in ('jev', 'gaussiannb'):
        return 'categorical class index', 'event over the requested horizon'
    return 'class probabilities', 'event over the requested horizon'


def _event_signal(source, labels, good, bad):
    detail = source['native'].get('detail') or {}
    if 'choice' in detail or source['component'] == 'jev.direction':
        choice = detail.get('choice')
        if choice not in labels:
            raise ValueError('Native event choice is unavailable.')
        probabilities = detail.get('probabilities') if source['component'] != 'jev.direction' else None
        if probabilities is None:
            return (1 if choice == good else -1 if choice == bad else 0), 'categorical event points'
        values = _probabilities([probabilities[key] for key in labels], len(labels))
    else:
        values = _probabilities(source['native']['value'], len(labels))
    return values[labels.index(good)] - values[labels.index(bad)], 'probability difference'


def _measure(trade, observation, use):
    spec = COMPONENTS[use.modelId]
    native = observation['native']
    value, detail = native['value'], native.get('detail') or {}
    history, origin = observation['history'], observation['origin']['close']
    h, sign = trade.horizon, 1 if trade.side == 'long' else -1
    style = trade.objective
    terminal = 'full-horizon terminal'
    task = spec.task
    if trade.structure == 'option':
        if (not trade.legs or trade.netDebit is None or not trade.expiryCutoff or not observation.get('targetAvailability')
                or timestamp(observation['targetAvailability'][-1]) != timestamp(trade.expiryCutoff)):
            raise ValueError('Option evidence needs exact legs, premium and a forecast terminal cutoff aligned with expiry.')
        movement_payoff = (len(trade.legs) == 2 and {leg.right for leg in trade.legs} == {'call', 'put'}
                           and all(leg.quantity > 0 for leg in trade.legs)
                           and len({leg.quantity for leg in trade.legs}) == 1 and trade.netDebit > 0
                           and min(leg.strike for leg in trade.legs) <= origin <= max(leg.strike for leg in trade.legs))
        if task in ('variance', 'range') and style == 'movement' and movement_payoff:
            # Compare the per-bar or range measurement itself, not an invented option-price distribution.
            return _measure(trade.model_copy(update={'structure': 'equity'}), observation, use)
        if task not in ('return', 'sequence', 'ohlc', 'quantiles'):
            raise ValueError('This native output does not establish a payoff scenario for these option legs.')
        if task == 'quantiles':
            value = value[{'p10': 0, 'p50': 1, 'p90': 2}[use.normalization.quantile]]
        from math import exp
        return (_payoff(trade, origin * exp(value)), _payoff(trade, origin), 'price per payoff unit',
                terminal, 'difference', 'Payoff at the forecast terminal scenario less payoff at unchanged underlying.')
    if use.normalization.measurement == 'path_first_hit':
        if task != 'ohlc' or trade.stop is None or trade.target is None or (trade.target > trade.stop) != (sign > 0):
            raise ValueError('Path first hit requires sampled OHLC and exact oriented stop and target prices.')
        from app.python_models.trading_forecast import _valid_bar
        from app.python_models.trading_forecast_qualification import barrier_hit

        lower, upper = sorted((trade.stop, trade.target))
        if not lower < origin < upper:
            raise ValueError('The barriers must bracket the completed origin close.')
        outcomes = []
        for path in (native.get('candles') or {}).get('samplePaths', []):
            points = path.get('points') or []
            if (path.get('valid') and len(points) == h and all(_valid_bar(point) for point in points)
                    and [timestamp(point['timestamp']) for point in points] ==
                    [timestamp(target) for target in observation['targets']]):
                event, _ = barrier_hit(points, lower, upper)
                if event is not None:
                    outcomes.append(event)
        if not outcomes:
            raise ValueError('No ordered, valid sampled paths resolve first hit.')
        favorable, adverse = ((1, 0) if sign > 0 else (0, 1))
        good, bad = outcomes.count(favorable), outcomes.count(adverse)
        return ((good-bad)/len(outcomes), 0., 'sampled first-hit frequency difference', 'first event by horizon',
                'difference', f'{good} target-first and {bad} stop-first outcomes among {len(outcomes)} resolved paths.')
    if task in ('return', 'sequence', 'ohlc', 'quantiles'):
        if style != 'direction':
            raise ValueError('Terminal direction is inapplicable to this trade objective.')
        if task == 'quantiles':
            if len(value) != 3 or value != sorted(value):
                raise ValueError('Native terminal quantiles must be ordered.')
            value = value[{'p10': 0, 'p50': 1, 'p90': 2}[use.normalization.quantile]]
        moves = _reference_moves(history, h)
        return sign * value, sqrt(mean(move ** 2 for move in moves)), 'decimal log return', terminal, 'scale', 'Root mean square of observed equal-horizon moves.'
    if task in ('variance', 'range'):
        if style != 'movement':
            raise ValueError('This measurement estimates movement rather than the direction of this trade.')
        if task == 'variance':
            if spec.method == 'har_rv':
                reference = detail.get('observedRealizedVariance')
                if reference is None:
                    raise ValueError('Same-basis observed intraday realized variance is absent from this receipt.')
            else:
                center = detail.get('meanPercentReturn', 0) / 100 if spec.method == 'garch' else 0
                reference = mean((log(b['close'] / a['close']) - center) ** 2 for a, b in zip(history, history[1:]))
            return sqrt(value), sqrt(reference), 'decimal log-return volatility per bar', 'per-bar moment', 'log2_ratio', 'Square roots of comparable per-bar moments.'
        ranges = [log(max(bar['high'] for bar in history[i:i+h]) / min(bar['low'] for bar in history[i:i+h]))
                  for i in range(len(history) - h + 1)]
        return value, mean(ranges), 'decimal log price range', 'full-horizon range', 'log2_ratio', 'Average observed high-low range over equal-length windows.'
    if task in ('mfe', 'mae'):
        if style != 'direction' or (task == 'mfe' and value < 0) or (task == 'mae' and value > 0):
            raise ValueError('Native excursion sign or trade objective is incompatible.')
        extrema = [max(0, log(max(bar['high'] for bar in history[i+1:i+h+1]) / history[i]['close']))
                   if task == 'mfe' else min(0, log(min(bar['low'] for bar in history[i+1:i+h+1]) / history[i]['close']))
                   for i in range(len(history) - h)]
        reference = mean(extrema)
        return sign * value, sign * reference, 'decimal log excursion', 'full-horizon extreme', 'difference', 'Mean observed excursion of the same target and horizon.'
    if task == 'direction':
        if style != 'direction':
            raise ValueError('A terminal class cannot represent this trade payoff.')
        if spec.method == 'gaussiannb':
            measurement, units = sign * (value - 1), 'categorical event points'
        else:
            measurement, units = _event_signal(observation, ('SELL', 'NO_TRADE', 'BUY'),
                                                 'BUY' if sign > 0 else 'SELL', 'SELL' if sign > 0 else 'BUY')
    elif task == 'barrier':
        if style != 'direction' or trade.stop is None or trade.target is None:
            raise ValueError('A first-hit score requires the actual trade stop and target.')
        levels = tuple(sorted((trade.stop, trade.target)))
        native_levels = native.get('levels') or []
        if (len(native_levels) != 2 or not all(abs(a-b) <= 1e-8 for a, b in zip(sorted(native_levels), levels))
                or (trade.target > trade.stop) != (sign > 0)):
            raise ValueError('Forecast barrier prices differ from the trade stop and target.')
        lower, upper = 'LOWER_FIRST', 'UPPER_FIRST'
        measurement, units = _event_signal(observation, (lower, upper, 'NEITHER'),
                                             upper if sign > 0 else lower, lower if sign > 0 else upper)
    elif task in ('continuation', 'reversal', 'breakout'):
        if style not in ('direction', 'breakout') or (task == 'breakout' and style != 'breakout'):
            raise ValueError('Trend or breakout evidence is inapplicable to this trade.')
        if task == 'continuation':
            trend = detail.get('input', {}).get('trend')
            if trend not in ('up', 'down'):
                raise ValueError('The native trend is missing.')
            agrees = (trend == 'up') == (sign > 0)
            measurement, units = _event_signal(observation, ('CONTINUE', 'REVERSE', 'NEITHER'),
                                                 'CONTINUE' if agrees else 'REVERSE', 'REVERSE' if agrees else 'CONTINUE')
        elif task == 'reversal':
            if len(history) < 9 or origin == history[-9]['close']:
                raise ValueError('An established observed trend is necessary.')
            # The complement also includes flat outcomes. Do not assign it a continuation probability.
            p = _probabilities(value, 2)[1]
            measurement, units = -p if (origin > history[-9]['close']) == (sign > 0) else p, 'reversal probability'
        else:
            if len(history) < 21 or not (origin > max(bar['high'] for bar in history[-21:-1]) if sign > 0
                                         else origin < min(bar['low'] for bar in history[-21:-1])):
                raise ValueError('No observed breakout matching the trade.')
            probs = _probabilities(value, 2)
            measurement, units = probs[1] - probs[0], 'breakout probability difference'
    elif task in ('excess', 'relative'):
        benchmark = (observation.get('modelRecipe') or {}).get('marketQuestion', {}).get('benchmark', 'SPY')
        if style != 'relative' or trade.benchmark != benchmark:
            raise ValueError('Relative evidence requires the same benchmark and paired-trade objective.')
        if task == 'excess':
            return sign * value, 0., 'decimal excess log return', terminal, 'difference', 'Flat excess return.'
        measurement, units = _event_signal(observation, ('UNDERPERFORM', 'NEITHER', 'OUTPERFORM'),
                                             'OUTPERFORM' if sign > 0 else 'UNDERPERFORM',
                                             'UNDERPERFORM' if sign > 0 else 'OUTPERFORM')
    elif task in ('tail', 'time_event'):
        if (task == 'tail' and style != 'direction') or (task == 'time_event' and style != 'movement'):
            raise ValueError('The event is inapplicable to this payoff objective.')
        from statistics import stdev
        closes = [bar['close'] for bar in history]
        steps = [log(b/a) for a, b in zip(closes, closes[1:])][-64:]
        if len(steps) < 64 or len(closes) <= h:
            raise ValueError('Insufficient observations for a matched historical event reference.')
        band = max(.004, max(stdev(steps), 1e-6) * sqrt(h))
        if task == 'tail':
            probability = _probabilities(value, 2)[1]
            rate = mean(move < -band for move in _reference_moves(history, h))
            return -sign * probability, -sign * rate, 'lower-tail event probability', terminal, 'difference', 'Observed same-horizon tail frequency at the native band.'
        if len(value) != h or any(not 0 <= p <= 1 for p in value) or any(a < b for a, b in zip(value, value[1:])):
            raise ValueError('Invalid native survival curve.')
        rate = mean(any(abs(log(x/closes[i])) >= band for x in closes[i+1:i+h+1]) for i in range(len(closes)-h))
        return 1-value[-1], rate, 'crossing event probability', 'event by horizon', 'difference', 'Observed first-close crossing frequency across equal-length windows.'
    else:
        raise ValueError('There is no trade measurement for this catalog use.')
    return measurement, 0., units, terminal if task != 'barrier' else 'first event by horizon', 'difference', 'Neutral comparative event support.'


def calculate_trade_count(trade, configuration, forecasts, cutoff, previous=None):
    """This calculation neither selects nor authorizes an order."""
    origin = timestamp(cutoff)
    version = configuration_version(configuration)
    contributors, unavailable, seen, selected = [], [], set(), set()
    for use in configuration.models:
        if use.modelId in selected:
            raise ValueError('Configure each model only once.')
        selected.add(use.modelId)
        if not use.enabled:
            continue
        if ((use.structures and trade.structure not in use.structures)
                or (use.timeframes and trade.timeframe not in use.timeframes)
                or (use.horizons and trade.horizon not in use.horizons)):
            unavailable.append(dict(modelId=use.modelId, applicability='excluded', reason='Outside the configured trade scope.'))
            continue
        observation = forecasts.get(use.modelId)
        try:
            if use.modelId not in COMPONENTS or COMPONENTS[use.modelId].reason:
                raise ValueError('Model use is unavailable in the current Workbench.')
            if not observation or observation.get('status') != 'complete':
                raise ValueError('A complete native forecast at this cutoff is unavailable.')
            if ((observation['symbol'], observation['timeframe'], observation['horizon'], timestamp(observation['cutoff']))
                    != (trade.symbol, trade.timeframe, trade.horizon, origin)
                    or timestamp(observation['origin']['availableAfter']) != origin
                    or len(observation['targets']) != trade.horizon):
                raise ValueError('Forecast instrument, cutoff, or horizon is incompatible.')
            history = observation['history']
            observed_at = [timestamp(row['availableAfter']) for row in history]
            if not observed_at or observed_at != sorted(set(observed_at)) or observed_at[-1] != origin:
                raise ValueError('Observed reference history does not end at the completed forecast origin.')
            forecast_id = observation['forecastId']
            execution = observation.get('nativeExecutionId') or forecast_id
            if execution in seen:
                unavailable.append(dict(modelId=use.modelId, applicability='excluded', reason='This native execution already contributed.'))
                continue
            measured, reference, units, basis, method, source = _measure(trade, observation, use)
            formula = use.normalization
            if formula.referenceValue is not None:
                if (formula.referenceUnits, formula.referenceTimeBasis) != (units, basis):
                    raise ValueError('Reference units and time basis must match the measured quantity.')
                reference, source = formula.referenceValue, 'Explicit reference in the versioned configuration.'
            method = method if formula.method == 'native' else formula.method
            if method == 'scale':
                expression, normalized = 'measurement / reference', measured / reference
            elif method == 'difference':
                expression, normalized = 'measurement − reference', measured - reference
            elif method == 'relative_difference':
                if reference == 0:
                    raise ValueError('Relative difference needs a nonzero reference.')
                expression, normalized = '(measurement − reference) / abs(reference)', (measured-reference)/abs(reference)
            else:
                expression, normalized = 'log2(measurement / reference)', log2(_positive_ratio(measured, reference))
            points = normalized * formula.pointsPerUnit
            weighted = points * use.relevanceWeight
            if not all(isfinite(v) for v in (measured, reference, normalized, points, weighted)):
                raise ValueError('The measured inputs or contribution are nonfinite.')
            seen.add(execution)
            native_units, native_basis = _native_metadata(observation)
            contributors.append(dict(modelId=use.modelId, forecastId=forecast_id, nativeExecutionId=execution,
                nativeOutput=observation['native']['value'], nativeUnits=native_units, nativeTimeBasis=native_basis,
                referenceMeasurement=dict(value=reference, units=units, timeBasis=basis, source=source),
                measurement=measured, normalizationFormula=expression, normalizationVersion=FORMULA_VERSION,
                formulaInputs=dict(measurement=measured, reference=reference, pointsPerUnit=formula.pointsPerUnit),
                normalizedValue=normalized, basePoints=points, relevanceWeight=use.relevanceWeight,
                weightedContribution=weighted, applicability='applicable'))
        except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, OverflowError) as error:
            unavailable.append(dict(modelId=use.modelId, applicability='unavailable', reason=str(error)))
    count = fsum(row['weightedContribution'] for row in contributors) if contributors else None
    return dict(tradeId=trade.tradeId, count=count, countChange=count-previous if count is not None and previous is not None else None,
                cutoff=origin.isoformat(), timeframe=trade.timeframe, horizon=trade.horizon, configurationVersion=version,
                contributors=contributors, unavailableModels=unavailable)


def _forward_vote(row,use,levels,relative):
    from statistics import stdev
    from app.python_models.forecast_features import forecast_category

    native=row['native']; value=native['value']; task=COMPONENTS[row['component']].task
    if use in ('return','direction') and task!='direction':
        closes=[bar['close'] for bar in row['history'][-65:]]
        if len(closes)<65:
            return None
        band=max(.002,.25*max(stdev(log(b/a) for a,b in zip(closes,closes[1:])),1e-6)*sqrt(row['horizon']))
        prediction=value[1] if task=='quantiles' else value
        if not isfinite(prediction):
            raise ValueError('Invalid terminal forecast.')
        return int(prediction>band)-int(prediction< -band)
    winner=forecast_category(native,task) if use in ('direction','barrier','continuation','reversal','breakout','relative') else None
    if use=='direction':
        return winner-1 if winner is not None else 0
    if use=='barrier':
        observed=native.get('levels') or []
        if not levels or len(observed)!=2 or any(abs(x-y)>1e-8 for x,y in zip(sorted(observed),sorted(levels))):
            return None
        return {0:-1,1:1,2:0}.get(winner,0)
    if use=='continuation':
        trend=native.get('detail',{}).get('input',{}).get('trend')
        if trend not in ('up','down'):
            return None
        sign=1 if trend=='up' else -1
        return sign if winner==0 else -sign if winner==1 else 0
    if use in ('reversal','breakout'):
        history=row['history']
        if len(history)<9:
            return None
        close,older=history[-1]['close'],history[-9]['close']
        direction=int(close>older)-int(close<older)
        if use=='reversal':
            return -direction if winner==1 else 0
        if len(history)<21:
            return None
        prior=history[-21:-1]
        if not (direction>0 and close>max(x['high'] for x in prior)
                or direction<0 and close<min(x['low'] for x in prior)):
            return None
        return direction if winner==1 else 0
    if relative and use=='relative':
        return winner-1 if winner is not None else 0
    if relative and use=='excess':
        return int(value>0)-int(value<0)
    return None


def _payoff_vote(row,use,objective,side):
    native=row['native']; value=native['value']
    levels=objective.get('levels')
    if use in ('mfe','mae','quantiles') and isinstance(levels,list) and len(levels)==2:
        origin=row['origin']['close']
        lower,upper=sorted(levels)
        moves=value if use=='quantiles' else [value]
        if not moves or not all(isfinite(move) for move in moves):
            raise ValueError('Invalid excursion or interval forecast.')
        prices=[origin*exp(move) for move in moves]
        vote=1 if min(prices)>=upper else -1 if max(prices)<=lower else 0
        return vote if side in ('buy','long') else -vote
    threshold=objective.get('minimumLogMovement')
    preference=objective.get('movementPreference')
    if type(threshold) in (int,float) and threshold>0 and preference in ('above','below'):
        measurement=objective.get('movementMeasurement')
        if use=='variance' and measurement=='horizon_volatility':
            if not isfinite(value) or value<0:
                raise ValueError('Invalid forecast variance.')
            amount=sqrt(value*row['horizon'])
        elif use=='range' and measurement=='log_range':
            if not isfinite(value) or value<0:
                raise ValueError('Invalid forecast range.')
            amount=value
        else:
            return None
        vote=int(amount>threshold)-int(amount<threshold)
        return vote if preference=='above' else -vote
    if use=='tail' and objective.get('downsideTail') in ('seek','avoid'):
        from app.python_models.forecast_features import forecast_category

        winner=forecast_category(native,'tail')
        vote=0 if winner is None else 1 if winner==1 else -1
        return vote if objective['downsideTail']=='seek' else -vote
    deadline=objective.get('adaptiveCrossingDeadlineBars')
    if use=='time_event' and type(deadline) is int and 1<=deadline<=row['horizon']:
        if (len(value)!=row['horizon'] or any(not isfinite(p) or not 0<=p<=1 for p in value)
                or any(a<b for a,b in zip(value,value[1:]))):
            raise ValueError('Invalid forecast survival curve.')
        median=next((index for index,probability in enumerate(value,1) if probability<=.5),row['horizon']+1)
        return int(median<deadline)-int(median>deadline)
    return None


def qualified_trade_evidence(configurations, observations, side, *, reconstructed=False, levels=None, relative=False,
                             payoff=None):
    """Votes express support or opposition to this trade, with separate native risk measurements."""
    expected_mode='reconstructed' if reconstructed else 'issued'
    objective=payoff or {}
    levels=levels or objective.get('levels')
    relative=relative or objective.get('relativeObjective') is True
    orientation=-1 if side in ('sell','short') else 1
    observations={row['configurationId']:row for row in observations if row.get('evidenceMode')==expected_mode}
    groups={}
    for config in configurations:
        if config.get('qualifiedUses'):
            key=(config['timeframe'],config['horizon'])
            groups.setdefault(key,[]).append((config,observations.get(config['configurationId'])))
    evidence=[]
    for (frame,horizon), pairs in groups.items():
        cutoff=max((timestamp(row['cutoff']) for _,row in pairs if row),default=None)
        result=dict(timeframe=frame,horizon=horizon,cutoff=cutoff.isoformat() if cutoff else None,
                    count=None,votes=[],sizeEvidence=[],managementEvidence=[],unavailableModels=[])
        families={}
        seen=set()
        passing=0
        for config,row in pairs:
            model=config['component']
            uses=[item['use'] for item in config['qualifiedUses'] if item['status']=='PASS']
            passing+=len(uses)
            if (not row or row.get('status')!='complete' or timestamp(row['cutoff'])!=cutoff
                    or any(row.get(key)!=config.get(key) for key in ('component','symbol','timeframe','horizon','marketData','modelRecipe'))):
                result['unavailableModels'].append(model)
                continue
            entry=dict(component=model,configurationId=config['configurationId'],forecastId=row['forecastId'])
            family=directional_family(COMPONENTS[model])
            execution=(family,row.get('nativeExecutionId') or row['forecastId'])
            for use in dict.fromkeys(uses):
                value=row['native']['value']
                try:
                    raw_vote=_forward_vote(row,use,levels,relative)
                    vote=orientation*raw_vote if raw_vote is not None else _payoff_vote(row,use,objective,side)
                except (KeyError,ValueError,TypeError,IndexError,OverflowError):
                    if model not in result['unavailableModels']:
                        result['unavailableModels'].append(model)
                    continue
                if vote is not None and execution not in seen:
                    families.setdefault(family,[]).append(dict(entry,use=use,vote=vote))
                    seen.add(execution)
                if use in ('variance','range','tail','quantiles','mfe','mae'):
                    result['sizeEvidence'].append(dict(entry,use=use,value=value,units=_native_metadata(row)[0]))
                elif use not in ('direction','return'):
                    result['managementEvidence'].append(dict(entry,use=use,value=value))
        for family, rows in families.items():
            total=sum(row['vote'] for row in rows)
            result['votes'].append(dict(rows[0],family=family,vote=int(total>0)-int(total<0),outputs=rows))
        if result['votes']:
            result['count']=sum(item['vote'] for item in result['votes'])
        result.update(supporting=sum(item['vote']>0 for item in result['votes']),
                      opposing=sum(item['vote']<0 for item in result['votes']),
                      neutral=sum(item['vote']==0 for item in result['votes']),
                      participating=len(result['votes']),passingUses=passing)
        evidence.append(result)
    return evidence


def confidence_quantity(base, maximum, count, participating, side):
    maximum=max(base,maximum)
    supporting=count if count is not None else 0
    fraction=max(0,min(1,supporting/participating)) if participating else 0
    quantity=base+(max(0,supporting)*(maximum-base)//participating if participating else 0)
    return dict(baseQuantity=base,maximumQuantity=maximum,count=count,participating=participating,
                side=side,agreementFraction=fraction,quantity=min(maximum,quantity))


def confidence_management(count, *, held, can_manage, strategy_allows_add):
    if not held:
        return None
    if count is not None and can_manage:
        if count<0:
            return 'EXIT'
        if count>0 and strategy_allows_add:
            return 'PYRAMID'
    return 'STAY'
