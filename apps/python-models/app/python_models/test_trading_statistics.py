"""Numerical and optional-retention contracts; synthetic arrays are not market evidence."""
# Entity: Trading
# Relationship: Verifies conditional-variance math, held-out boundaries and calculation survival when optional retention fails, without models, orders or paid data calls.

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import psycopg
import pytest

from app.python_models import trading_statistics as stats


def test_workbench_rejects_invalid_intermediate_prices_and_crossed_intervals():
    from app.python_models import forecast_workbench as workbench
    with pytest.raises(ValueError,match='finite positive'):
        workbench._line(['first','last'],[float('nan'),100])
    with pytest.raises(ValueError,match='ordered bounds'):
        workbench._bands(['first','last'],[101,99],[100,102])
    assert workbench._bands(['a'],[99],[100])==[dict(timestamp='a',low=99,high=100)]


def test_decision_cutoff_does_not_fall_back_to_an_earlier_bar(monkeypatch):
    from app.python_models import forecast_workbench as workbench
    dates=pd.date_range('2025-01-01',periods=80,tz='UTC')
    source=dict(rows=[dict(availableAfter=d.isoformat()) for d in dates],available=np.asarray([d.timestamp() for d in dates]))
    monkeypatch.setattr(workbench,'series',lambda *_:source)
    infer=Mock()
    monkeypatch.setattr(workbench,'_inference',infer)
    result=workbench.run_component('SPY','1Day',5,'ewma.variance','current',dates[-1].isoformat(),
                                   decision_cutoff=(dates[-2]+pd.Timedelta(minutes=1)).isoformat())
    assert result['status']=='unavailable'
    assert result['reason']=='Decision cutoff does not match a completed market bar.'
    infer.assert_not_called()


def test_long_garch_replay_requests_the_fit_window_plus_held_out_bars(monkeypatch):
    from app.python_models import forecast_workbench as workbench
    load=Mock(side_effect=ValueError('source unavailable'))
    monkeypatch.setattr(workbench,'series',load)
    result=workbench.run_component('SPY','1Day',64,'garch.variance','backtest','2025-04-18T00:00:00Z',3)
    assert result['status']=='unavailable'
    assert load.call_args.args[-1]==601+3*64


def test_har_uses_only_completed_realized_variance_at_forecast_origin(monkeypatch):
    from app.python_models import forecast_workbench as workbench
    days = pd.bdate_range('2025-01-01', periods=65, tz='America/New_York')
    rows = [dict(timestamp=day.isoformat()) for day in days]
    realized = {day.date(): float(i + 1) for i, day in enumerate(days)}
    monkeypatch.setattr(workbench, '_daily_realized_variance', lambda symbol, end: realized)
    fit = Mock(return_value=np.asarray([.1, .2]))
    monkeypatch.setattr(workbench.estimators, 'har_realized_variance', fit)
    steps, actuals, samples = workbench._har_at_origin('SPY', '1Day', 2, rows, 59, '2025-04-18T00:00:00Z')
    assert fit.call_args.args == (list(range(1, 61)), 2)
    assert samples == 60 and actuals[days[60].date()] == 61
    assert steps.tolist() == [.1, .2]
    del realized[days[42].date()]
    with pytest.raises(ValueError, match='17 consecutive complete'):
        workbench._har_at_origin('SPY', '1Day', 2, rows, 59, '2025-04-18T00:00:00Z')


def test_price_errors_preserve_terminal_direction_and_flat_baseline():
    metrics = stats.price_prediction_metrics([12., 14.], [11., 15.], 10.)
    assert metrics['priceMae'] == 1 and metrics['terminalReturnError'] == pytest.approx(10)
    assert metrics['terminalDirectionCorrect'] is True
    flat = stats.price_prediction_metrics([10., 10.], [11., 15.], 10.)
    assert flat['priceMae'] == 3 and flat['terminalDirectionCorrect'] is False


def test_garch_accepts_600_returns_without_changing_variance_recursion(monkeypatch):
    fit = {'mean': 0., 'omega': .1, 'alpha': .1, 'beta': .8,
        'lastVariance': 1., 'lastResidual': 1., 'iterations': 3, 'negativeLogLikelihood': 2.}
    monkeypatch.setattr(stats, '_fit_garch', lambda values: fit)
    history = [{'timestamp': str(i), 'close': 100. + i / 100} for i in range(601)]
    result = stats.volatility_comparison(history, 13, '15Min')
    assert result['observations'] == 600 and result['inputCloses'] == 601
    assert result['varianceForecast'] == stats._variance_forecast(fit, 13)


def test_variance_recursion_uses_squared_residual_and_then_expected_variance():
    fit = {'omega': 1., 'alpha': .1, 'beta': .8, 'lastVariance': 4., 'lastResidual': 2.}
    assert stats._variance_forecast(fit, 3) == pytest.approx([4.6, 5.14, 5.626])


def test_garch_held_out_fit_does_not_receive_future_observations(monkeypatch):
    seen = []
    def fit(values):
        seen.append(values.copy())
        return {'mean': 0., 'omega': .1, 'alpha': .1, 'beta': .8,
                'lastVariance': 1., 'lastResidual': 1., 'iterations': 3, 'negativeLogLikelihood': 2.}
    monkeypatch.setattr(stats, '_fit_garch', fit)
    history = [{'timestamp': str(i), 'availableAfter': str(i + 1), 'close': 100. + i + (i % 3)} for i in range(128)]
    result = stats.volatility_comparison(history, 5, '1Day')
    assert result['status'] == 'available'
    assert len(seen[0]) == 107 and len(seen[1]) == 127
    assert np.array_equal(seen[0], seen[1][:-20])
    assert result['heldOut']['trainingLastObservedAt'] == '107'
    assert len(result['volatilityPercentPerBar']) == 5
    assert result['executionAuthorized'] is False


def test_garch_has_no_fabricated_result_for_short_or_constant_history():
    assert stats.volatility_comparison([{'close': 100.}] * 100, 5, '1Day')['status'] == 'unavailable'
    assert stats.volatility_comparison([{'close': 100.}] * 128, 5, '1Day')['status'] == 'unavailable'


def test_garch_shadow_uses_each_steps_variance_without_accumulation_and_kronos_only_as_display_center():
    result = stats._garch_price_shadow({'timestamp': 'origin', 'close': 100.}, ['first', 'second'], [4., 9.], [110., 90.])
    assert result['status'] == 'available'
    assert result['mode'] == 'per_step'
    first, second = result['points']
    assert first['center'] == 110.
    assert first['low'] == pytest.approx(110 * np.exp(-.02))
    assert first['high'] == pytest.approx(110 * np.exp(.02))
    assert second['volatilityPercentPerBar'] == 3.
    assert second['low'] == pytest.approx(90 * np.exp(-.03))
    assert second['high'] == pytest.approx(90 * np.exp(.03))
    assert 'reference' not in second
    assert second['timestamp'] == 'second'
    assert 'cumulativeVolatilityPercent' not in second


def test_per_step_shadows_can_shrink_and_constant_variance_does_not_expand_them():
    origin = {'timestamp': 'origin', 'close': 100.}
    points = stats._garch_price_shadow(origin, ['a', 'b', 'c'], [9., 4., 4.], [100.] * 3)['points']
    assert points[1]['high'] < points[0]['high']
    assert points[1]['low'] > points[0]['low']
    assert points[2]['high'] == points[1]['high'] and points[2]['low'] == points[1]['low']


@pytest.mark.parametrize('variances,timestamps', [([float('nan')], ['x']), ([-1.], ['x']),
    ([1e18], ['x']), ([1.], [])])
def test_garch_shadow_refuses_nonfinite_or_misaligned_values(variances, timestamps):
    assert stats._garch_price_shadow({'timestamp': 'origin', 'close': 100.}, timestamps, variances, [100.])['status'] == 'unavailable'


def test_portfolio_calculation_survives_failed_optional_assessment_store(monkeypatch):
    from app.python_models import alpaca_market_data as market, trading_evidence as evidence
    from app.python_models import postgres, trading_jobs, trading_forecast
    cursor = Mock()
    cursor.fetchone.return_value = None
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    monkeypatch.setattr(postgres, 'connect_postgres', lambda **kwargs: nullcontext(connection))
    monkeypatch.setattr(evidence, 'require_evidence_card', lambda *args: {'runtime_profile': 'quant'})
    save = Mock(side_effect=psycopg.OperationalError('isolated unavailable retention'))
    monkeypatch.setattr(evidence, 'record_assessment', save)
    policy = {'maximumPositionLossPercent': None, 'maximumPositionWeightPercent': 100,
        'permittedInstrumentTypes': ['equity'], 'positionCategories': {}, 'minimumLiquidReservePercent': 0,
        'categories': [{'id': 'core', 'minimumPercent': 0, 'maximumPercent': 100, 'targetPercent': 80, 'maximumRiskPercent': None},
                       {'id': 'cash', 'minimumPercent': 0, 'maximumPercent': 100, 'targetPercent': 20, 'maximumRiskPercent': None}]}
    monkeypatch.setattr(trading_jobs, 'read_portfolio_context', lambda **kwargs: {
        'cardRevisionId': 'fixture-revision', 'observedAt': '2026-10-30T20:00:00Z', 'positions': [],
        'allocation': {'allocationComplete': True, 'policySaved': True, 'policy': policy, 'policyHash': 'fixture',
                      'portfolioValueUsd': 10000., 'reportedCashUsd': 10000., 'reservedCapitalUsd': 0.}})
    begin, end = pd.Timestamp('2026-07-01', tz='America/New_York'), pd.Timestamp('2026-10-30', tz='America/New_York')
    times = [stamp for stamp, complete in trading_forecast._bar_windows(begin, end, '1Day') if begin <= stamp < end and complete <= end]
    bars = [market.MarketBar(timestamp=stamp.isoformat(), open=100 + i, high=103 + i,
        low=99 + i, close=101 + i + (i % 2), volume=100) for i, stamp in enumerate(times)]
    monkeypatch.setattr(market, 'get_historical_bars', lambda *args, **kwargs: SimpleNamespace(
        status='available', truncated=False, diagnostics=None, bars=bars, provider='synthetic-test-fixture',
        feed='fixture', fetchedAt='2026-10-30T20:00:00Z'))
    result = stats.optimize_portfolio(project_id='project', deck_id='deck', card_id='quant',
        source_execution={'runtime': 'hermes', 'profile': 'quant', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'},
        portfolio_card_id='trader', symbols=['FIXTURE'], allocation_lanes={'FIXTURE': 'core'},
        start='2026-07-01', end='2026-10-30', maximum_turnover_percent=100, cost_bps=0, idempotency_key='test')
    assert result['status'] == 'available'
    assert result['executionAuthorized'] is False
    assert result['persistence']['status'] == 'unconfirmed'
    assert 'assessmentId' not in result
    save.assert_called_once()
