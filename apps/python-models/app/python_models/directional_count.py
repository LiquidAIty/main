# Entity: Trading
# Relationship: Turns retained native forecasts into signed directional votes under a versioned Workbench setup.

from datetime import datetime, timezone
from math import isfinite, log, sqrt
from statistics import stdev
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.python_models.forecast_components import COMPONENTS, directional_adapter, directional_family, forecast_recipe
from app.python_models.trading_forecast import _timestamp


class CountUse(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    component: str
    weight: float | None = Field(default=None, gt=0)


class DirectionalCountSetup(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    version: Literal[1] = 1
    enabled: bool = False
    models: list[CountUse] = Field(default_factory=list, max_length=100)
    fixedLogReturnBand: float | None = Field(default=None, ge=0)
    qualification: Literal['show', 'qualified-only'] = 'qualified-only'
    selection: Literal['all', 'selected'] = 'all'
    familyPolicy: Literal['all', 'one-per-family'] = 'one-per-family'
    representatives: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def selected_components(self):
        uses = {use.component for use in self.models}
        if len(uses) != len(self.models) or not uses.issubset(COMPONENTS):
            raise ValueError('Select distinct forecast components for Count.')
        if self.enabled and not isfinite(sum(use.weight or 1 for use in self.models)):
            raise ValueError('The total Count weight must be finite.')
        if self.enabled and self.familyPolicy == 'one-per-family':
            if any(
                key not in COMPONENTS or (self.selection == 'selected' and key not in uses)
                or not directional_adapter(COMPONENTS[key]) or directional_family(COMPONENTS[key]) != family
                for family, key in self.representatives.items()
            ):
                raise ValueError('Choose one selected directional representative for each family.')
        return self


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


def return_vote(value, band):
    return 1 if value > band else -1 if value < -band else 0


def _band(setup, forecast, cutoff, horizon):
    if setup.fixedLogReturnBand is not None:
        return setup.fixedLogReturnBand
    history = forecast.get('history', [])[-65:]
    if len(history) != 65:
        return None
    closes = [bar.get('close') for bar in history]
    if not all(_finite(close) and close > 0 for close in closes):
        return None
    availability = [_timestamp(bar['availableAfter']) for bar in history]
    if availability != sorted(set(availability)) or availability[-1] != cutoff:
        return None
    sigma = max(1e-6, stdev(log(b / a) for a, b in zip(closes, closes[1:])))
    return max(.002, .25 * sigma * sqrt(horizon))


def _native_vote(setup, forecast, spec, cutoff, horizon):
    native = forecast.get('native') or {}
    value = native.get('value')
    adapter = directional_adapter(spec)
    if adapter in ('continuation-direction', 'barrier-direction'):
        detail = native.get('detail') or {}
        choice = detail.get('choice')
        if adapter == 'continuation-direction':
            trend = {'up': 1, 'down': -1}.get(detail.get('input', {}).get('trend'))
            vote = trend if choice == 'CONTINUE' else -trend if trend and choice == 'REVERSE' else None
        else:
            vote = {'UPPER_FIRST': 1, 'LOWER_FIRST': -1}.get(choice)
        return vote, {'field': 'native.detail.choice', 'choice': choice}, None if vote is not None else 'Native model abstained.'
    if adapter == 'direction-class':
        if spec.method == 'jev' and native.get('label') == 'NO_TRADE':
            return None, {}, 'Native model abstained.'
        if isinstance(value, list):
            if (len(value) != 3 or not all(_finite(p) and 0 <= p <= 1 for p in value)
                    or abs(sum(value) - 1) > 1e-5 or value.count(max(value)) != 1):
                return None, {}, 'No valid unique directional class.'
            index = value.index(max(value))
        elif type(value) is int and value in (0, 1, 2) and spec.method in ('gaussiannb', 'jev'):
            index = value
        else:
            return None, {}, 'No valid native directional class.'
        return index - 1, {'field': 'native.value', 'classOrder': ['SELL', 'NEUTRAL', 'BUY'], 'value': value}, None
    origin = (forecast.get('origin') or {}).get('close')
    if not _finite(value) or not _finite(origin) or origin <= 0:
        return None, {}, 'No valid terminal log return and completed origin price.'
    if spec.task == 'ohlc':
        steps = (native.get('candles') or {}).get('chart', {}).get('steps', [])
        if not steps or _timestamp(steps[-1]['timestamp']) != _timestamp(forecast['targets'][-1]):
            return None, {}, 'No coherent OHLC statistic at the requested target.'
    band = _band(setup, forecast, cutoff, horizon)
    if band is None:
        return None, {}, 'No completed history for the adaptive neutral band.'
    detail = {'field': 'native.value', 'statistic': (native.get('detail') or {}).get('statistic') or
              ('terminal log return' if spec.task == 'return' else 'native terminal price relative to origin'),
              'terminalLogReturn': value, 'neutralBandLogReturn': band, 'referenceClose': origin}
    return return_vote(value, band), detail, None


def matching_qualification(evidence, component, symbol, timeframe, horizon, cutoff, as_of, fixed_band):
    from app.python_models.trading_forecast_qualification import QUALIFICATION_RULE
    spec = COMPONENTS[component]
    market_question = spec.method == 'jev' and spec.task != 'direction'
    rule = 'jev-question-holdout-v1' if market_question else QUALIFICATION_RULE
    try:
        if (evidence and cutoff is not None and evidence.get('rule') == rule
                and evidence.get('status') in ('PASS', 'FAIL', 'INSUFFICIENT_DATA', 'UNAVAILABLE')
                and (evidence.get('symbol'), evidence.get('timeframe'), evidence.get('horizon')) == (symbol, timeframe, horizon)
                and evidence.get('marketData') == dict(symbol=symbol, timeframe=timeframe, feed='iex', adjustment='raw')
                and evidence.get('modelRecipe') == forecast_recipe(spec, timeframe)
                and evidence.get('interpretation') == directional_adapter(spec)
                and (market_question or evidence.get('fixedLogReturnBand') == fixed_band)
                and _timestamp(evidence['availableAt']) <= as_of
                and (not evidence.get('latestLabelAt') or _timestamp(evidence['latestLabelAt']) <= cutoff)
                and (evidence['status'] != 'PASS' or evidence.get('latestLabelAt'))):
            return evidence
    except (KeyError, TypeError, ValueError):
        pass
    return None


def count_representatives(setup, qualifications):
    """Use a saved override or the strongest existing matched result per family."""
    if setup.familyPolicy == 'all':
        return {}
    selected = {use.component for use in setup.models}
    choices = dict(setup.representatives)
    ranked = sorted(qualifications.items(),
                    key=lambda pair: (-(pair[1].get('skill') or 0), -(pair[1].get('coverage') or 0), pair[0]))
    for key, report in ranked:
        if report['status'] == 'PASS' and (setup.selection == 'all' or key in selected):
            choices.setdefault(directional_family(COMPONENTS[key]), key)
    return choices


def directional_count(setup, forecasts, *, symbol, timeframe, horizon, cutoff, qualifications=None, live_at=None):
    origin = _timestamp(cutoff) if cutoff else None
    as_of = _timestamp(live_at) if live_at else origin
    rows, admitted_sources = [], set()
    jev_admitted = False
    configured = {use.component:use for use in setup.models}
    qualifications = {
        key: evidence for key, supplied in (qualifications or {}).items()
        if key in COMPONENTS and directional_adapter(COMPONENTS[key])
        and (evidence := matching_qualification(supplied, key, symbol, timeframe, horizon,
                                               origin, as_of, setup.fixedLogReturnBand))
    }
    representatives = count_representatives(setup, qualifications)
    keys = sorted(set(configured) | set(forecasts) | set(qualifications))
    for component in keys if setup.enabled else ():
        if component not in COMPONENTS:
            continue
        use = configured.get(component)
        spec = COMPONENTS[component]
        family, adapter = directional_family(spec), directional_adapter(spec)
        forecast = forecasts.get(component) or {}
        qualification = qualifications.get(component)
        row = dict(component=component, family=family, interpretation=adapter, weight=(use.weight or 1) if use else 1,
                   vote=None, admitted=False, qualification=qualification, forecastId=forecast.get('forecastId'),
                   mode=forecast.get('evidenceMode'), issuedAt=forecast.get('issuedAt'),
                   marketData=forecast.get('marketData'), recipe=forecast.get('modelRecipe'),
                   targets=forecast.get('targets'), targetAvailability=forecast.get('targetAvailability'), native=None)
        try:
            reason = None
            if not adapter:
                reason = 'This native task does not predict absolute direction.'
            elif not qualification:
                reason = 'No matching forecast qualification for this recipe and cutoff.'
            elif qualification['status'] != 'PASS':
                reason = 'Forecast qualification: ' + qualification['status'].replace('_', ' ').lower()
            elif setup.selection == 'selected' and not use:
                reason = 'Excluded by the saved model selection.'
            elif setup.familyPolicy == 'one-per-family' and representatives.get(family) != component:
                reason = 'Family representative: ' + (representatives.get(family) or 'none')
            elif forecast.get('status') != 'complete' or origin is None:
                reason = 'Qualified; awaiting a forecast at this cutoff.'
            elif ((forecast.get('symbol'), forecast.get('timeframe'), forecast.get('horizon')) != (symbol, timeframe, horizon)
                    or _timestamp(forecast['cutoff']) != origin or len(forecast.get('targets', [])) != horizon
                    or _timestamp(forecast['targets'][0]) < origin or len(forecast.get('targetAvailability', [])) != horizon):
                reason = 'Forecast origin, instrument, timeframe or target horizon differs.'
            elif (not row['forecastId'] or row['recipe'] != qualification['modelRecipe']
                    or row['marketData'] != qualification['marketData']
                    or row['mode'] not in ('issued', 'reconstructed') or not row['issuedAt']
                    or _timestamp(row['issuedAt']) < origin
                    or (live_at and (row['mode'] != 'issued' or _timestamp(row['issuedAt']) > as_of
                                     or as_of >= _timestamp(forecast['targetAvailability'][0])))
                    or (not live_at and row['mode'] == 'issued' and _timestamp(row['issuedAt']) > as_of)):
                reason = 'Forecast provenance or availability is incomplete, stale, or expired.'
            elif (label_end := (forecast.get('native') or {}).get('detail', {}).get('latestTrainingOutcome')) is not None and (
                    datetime.fromtimestamp(label_end, timezone.utc) > origin):
                reason = 'A training outcome was unavailable at this cutoff.'
            elif ('marketQuestion' in row['recipe'] and qualification.get('resolvedModel')
                  != (forecast.get('native') or {}).get('detail', {}).get('resolvedModel')):
                reason = 'The forecast used a different resolved Jev revision.'
            else:
                row['vote'], row['native'], reason = _native_vote(setup, forecast, spec, origin, horizon)
        except (KeyError, TypeError, ValueError, OverflowError):
            reason = 'Invalid native forecast or provenance.'
        if row['vote'] is not None and not reason:
            source = forecast.get('nativeExecutionId') or row['forecastId']
            if source in admitted_sources:
                reason = 'This native execution already voted.'
            elif family == 'jev' and jev_admitted:
                reason = 'One qualified forecast per Jev family.'
            else:
                admitted_sources.add(source)
                row['admitted'] = True
                jev_admitted |= family == 'jev'
        row['reason'] = reason
        rows.append(row)
    admitted = [row for row in rows if row['admitted']]
    buy = sum(row['vote'] == 1 for row in admitted)
    sell = sum(row['vote'] == -1 for row in admitted)
    score = buy - sell if admitted else None
    published = [row['issuedAt'] for row in admitted]
    return dict(version=1, symbol=symbol, timeframe=timeframe, horizon=horizon, cutoff=cutoff, signedCount=score,
                asOf=as_of.isoformat() if as_of else None, latestForecastAt=max(published, key=_timestamp) if published else None,
                zeroKind=('balanced' if buy else 'neutral') if score == 0 else None, buyVotes=buy, sellVotes=sell,
                neutralVotes=len(admitted)-buy-sell, admittedVotes=len(admitted), selectedVotes=len(rows),
                qualifiedVotes=len(admitted), qualifiedModels=sum((row['qualification'] or {}).get('status') == 'PASS' for row in rows),
                distinctFamilies=len({row['family'] for row in admitted}), votes=rows,
                representatives=representatives,
                weightedCount=(sum(row['vote'] * row['weight'] for row in admitted)
                               if admitted and any(use.weight is not None for use in setup.models) else None))
