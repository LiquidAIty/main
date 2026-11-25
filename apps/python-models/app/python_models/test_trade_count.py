# Entity: Trading
# Relationship: Verifies additive Trade Count arithmetic, provenance alignment, and measurement-specific normalization.

from datetime import datetime, timedelta, timezone
from math import log
from statistics import mean

import pytest

from app.python_models.trade_count import TradeCountConfiguration, TradeTerms, calculate_trade_count


TRADE = TradeTerms(tradeId='dip', symbol='SPY', instrument='SPY', side='long', timeframe='1Day',
                   horizon=2, strategy='testable entry and exit')
DAY = datetime(2026, 11, 20, tzinfo=timezone.utc)
HISTORY = [{'close': float(90 + i), 'availableAfter': (DAY - timedelta(days=6-i)).isoformat()} for i in range(7)]


def receipt(model, value, identity=None, **changes):
    return dict(component=model, native={'value': value}, forecastId=model, nativeExecutionId=identity,
                status='complete', symbol='SPY', timeframe='1Day', horizon=2, cutoff=DAY.isoformat(),
                origin=HISTORY[-1], targets=['t1', 't2'], history=HISTORY) | changes


def configuration(*models):
    return TradeCountConfiguration.model_validate({'models': [dict(modelId=model) if isinstance(model, str)
                                                               else model for model in models]})


def test_single_sum_with_real_zero_and_missing_distinct():
    configured = configuration(
        {'modelId': 'logistic.direction', 'relevanceWeight': 2.},
        {'modelId': 'ridge.return', 'normalization': {'method': 'difference', 'pointsPerUnit': 100.,
             'referenceValue': 0., 'referenceUnits': 'decimal log return', 'referenceTimeBasis': 'full-horizon terminal'}},
        'mlp.direction', 'catboost.direction', 'bolt.sequence')
    forecasts = {row['component']: row for row in (
        receipt('logistic.direction', [0., 0., 1.], 'one-inference'),
        receipt('ridge.return', -.01),
        receipt('mlp.direction', [0., 1., 0.]),
        receipt('catboost.direction', [0., 0., 1.], 'one-inference'),
    )}
    result = calculate_trade_count(TRADE, configured, forecasts, DAY.isoformat(), previous=0)
    assert [row['weightedContribution'] for row in result['contributors']] == [2, -1, 0]
    assert result['count'] == result['countChange'] == 1
    assert [row['applicability'] for row in result['unavailableModels']] == ['excluded', 'unavailable']
    assert calculate_trade_count(TRADE, configured, {}, DAY.isoformat())['count'] is None


def test_movement_compares_square_root_of_like_for_like_variance():
    trade = TRADE.model_copy(update={'objective': 'movement'})
    observed = mean(log(b['close']/a['close'])**2 for a, b in zip(HISTORY, HISTORY[1:]))
    models = {'garch.variance': receipt('garch.variance', 4*observed)}
    configured = configuration('garch.variance')
    value = calculate_trade_count(trade, configured, models, DAY.isoformat())
    assert value['count'] == pytest.approx(1)
    row, = value['contributors']
    assert row['nativeOutput'] == 4*observed
    assert row['nativeUnits'].startswith('squared')
    assert row['referenceMeasurement']['value'] == pytest.approx(observed**.5)
    assert calculate_trade_count(TRADE, configured, models, DAY.isoformat())['count'] is None


def test_reference_units_and_horizon_are_validated_before_contribution():
    configured = configuration({'modelId': 'ridge.return', 'normalization': {'referenceValue': 50.,
                                  'referenceUnits': 'price', 'referenceTimeBasis': 'per bar'}}, 'bolt.sequence')
    models = {'ridge.return': receipt('ridge.return', .03), 'bolt.sequence': receipt('bolt.sequence', .01, horizon=5)}
    result = calculate_trade_count(TRADE, configured, models, DAY.isoformat())
    assert result['count'] is None
    assert 'Reference units' in result['unavailableModels'][0]['reason']
    assert 'horizon is incompatible' in result['unavailableModels'][1]['reason']


def test_option_payoff_requires_actual_terminal_expiry():
    trade = TRADE.model_validate(TRADE.model_dump() | {
        'structure': 'option', 'legs': [{'right': 'call', 'strike': 98., 'quantity': 1}],
        'expiryCutoff': (DAY + timedelta(days=2)).isoformat(), 'netDebit': 1.,
    })
    forecast = receipt('ridge.return', log(102/96), targetAvailability=[
        (DAY + timedelta(days=1)).isoformat(), trade.expiryCutoff])
    configured = configuration('ridge.return')
    result = calculate_trade_count(trade, configured, {'ridge.return': forecast}, DAY.isoformat())
    assert result['count'] == pytest.approx(4)
    forecast['targetAvailability'][-1] = (DAY + timedelta(hours=42)).isoformat()
    assert calculate_trade_count(trade, configured, {'ridge.return': forecast}, DAY.isoformat())['count'] is None
