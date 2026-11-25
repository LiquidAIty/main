"""Real calendar/validation contracts; these are not broker or live-Card proofs."""
# Entity: Trading
# Relationship: Exercises forecast cutoff, exchange-calendar, raw-output validity, and timestamp integrity against the production computation owners.
from dataclasses import replace

import pytest
from app.python_models import trading_forecast as forecast
from app.python_models.alpaca_market_data import HistoricalBars, MarketBar


def test_daily_forecast_skips_thanksgiving_and_weekend():
    stamps = forecast._future_timestamps("2026-11-25T05:00:00Z", "1Day", 3)
    assert [stamp.date().isoformat() for stamp in stamps] == ["2026-11-27", "2026-11-30", "2026-12-01"]


def test_hourly_forecast_skips_early_close_and_preserves_provider_hour_labels():
    stamps = forecast._future_timestamps("2026-11-27T17:00:00Z", "1Hour", 2)
    assert [stamp.isoformat() for stamp in stamps] == ["2026-11-30T14:00:00+00:00", "2026-11-30T15:00:00+00:00"]


def test_weekly_provider_periods_exclude_partial_weeks_and_handle_holidays():
    start, finish = forecast._timestamp('2026-11-23T00:00:00Z'), forecast._timestamp('2026-12-02T23:00:00Z')
    windows = forecast._bar_windows(start, finish, '1Week')
    weeks = [(label, complete) for label, complete in windows if label >= forecast._timestamp('2026-11-23T05:00:00Z') and complete <= finish]
    assert len(weeks) == 1  # Thanksgiving week complete; following Wednesday is not a full week.
    assert weeks[0][0].isoformat() == '2026-11-23T05:00:00+00:00'
    assert weeks[0][1] == forecast._timestamp('2026-11-28T01:00:00+00:00')
    assert weeks[0][1] > forecast._timestamp('2026-11-27T20:00:00Z')


def test_daily_cutoff_does_not_read_later_extended_hours_prices():
    windows = forecast._bar_windows(forecast._timestamp("2026-10-01T00:00:00Z"), forecast._timestamp("2026-10-23T23:00:00Z"), "1Day")
    rows = [MarketBar(label.isoformat(), 100, 102, 99, 101, 1000) for label, _ in windows]
    bars = HistoricalBars("alpaca", "iex", "SPY", "1Day", "available", "2026-11-09T00:00:00Z", bars=rows)
    history, _ = forecast._prepare_history(bars, forecast._timestamp("2026-10-23T20:00:00Z"), 16)
    assert history[-1]["timestamp"].startswith("2026-10-22")
    with pytest.raises(forecast.TradingForecastError, match="duplicate_observed"):
        forecast._prepare_history(replace(bars, bars=rows + rows[-1:]), forecast._timestamp("2026-10-24T01:00:00Z"), 16)
    with pytest.raises(forecast.TradingForecastError, match="insufficient_history"):
        forecast._prepare_history(replace(bars, bars=rows[:3]), forecast._timestamp("2026-10-24T01:00:00Z"), 16)


def test_invalid_raw_model_candle_is_not_accepted():
    # Values from the actual mini-model diagnostic, not a substitute predictor.
    assert not forecast._valid_bar({"open":190.569, "low":190.589, "high":191.359, "close":191.427, "volume":542833})
    assert not forecast._valid_bar({"open":1, "low":0, "high":2, "close":1, "volume":10})
    assert not forecast._valid_bar({"open":1, "low":1, "high":2, "close":float('nan'), "volume":10})


@pytest.mark.parametrize('timeframe,last,cutoff,count,first,last_day', [
    ('15Min', '2026-11-13T20:45:00Z', '2026-11-15T12:00:00Z', 26, '2026-11-16T14:30:00+00:00', '2026-11-16'),
    ('15Min', '2026-11-25T20:45:00Z', '2026-11-26T12:00:00Z', 14, '2026-11-27T14:30:00+00:00', '2026-11-27'),
    ('1Hour', '2026-11-13T20:00:00Z', '2026-11-15T12:00:00Z', 7, '2026-11-16T14:00:00+00:00', '2026-11-16'),
    ('1Day', '2026-11-13T05:00:00Z', '2026-11-15T12:00:00Z', 5, '2026-11-16T05:00:00+00:00', '2026-11-20'),
    ('1Week', '2026-11-09T05:00:00Z', '2026-11-15T12:00:00Z', 5, '2026-11-16T05:00:00+00:00', '2026-12-14'),
    ('1Week', '2027-02-01T05:00:00Z', '2027-02-06T12:00:00Z', 4, '2027-02-08T05:00:00+00:00', '2027-03-01'),
    ('1Day', '2026-11-20T05:00:00Z', '2026-11-21T12:00:00Z', 4, '2026-11-23T05:00:00+00:00', '2026-11-27'),
    ('1Hour', '2026-11-25T20:00:00Z', '2026-11-26T12:00:00Z', 4, '2026-11-27T14:00:00+00:00', '2026-11-27'),
])
def test_adaptive_windows_use_actual_calendar_and_provider_labels(timeframe, last, cutoff, count, first, last_day):
    future, bridge, window = forecast._forecast_window(last, timeframe, forecast._timestamp(cutoff), 10, 'adaptive')
    assert bridge == 0 and len(future) == count == window['targetBars']
    assert future.iloc[0].isoformat() == first and future.iloc[-1].date().isoformat() == last_day
    assert future.is_unique and future.is_monotonic_increasing


def test_active_hourly_session_keeps_intervening_steps_before_next_full_session():
    future, bridge, window = forecast._forecast_window('2026-11-13T15:00:00Z', '1Hour',
        forecast._timestamp('2026-11-13T16:15:00Z'), 10, 'adaptive')
    assert bridge == 5 and window['targetBars'] == 7 and len(future) == 12
    assert future.iloc[0] == forecast._timestamp('2026-11-13T16:00:00Z')
    assert future.iloc[bridge] == forecast._timestamp('2026-11-16T14:00:00Z')


@pytest.mark.parametrize('horizon', [8, 26, 64])
def test_manual_horizon_stays_supported_without_fabricating_bars(horizon):
    future, bridge, window = forecast._forecast_window('2026-11-13T20:45:00Z', '15Min',
        forecast._timestamp('2026-11-15T12:00:00Z'), horizon, 'manual')
    assert len(future) == horizon and bridge == 0 and window['mode'] == 'manual'
    assert all(model[-1] >= 400 + horizon for model in forecast._MODELS.values())


def presentation_record(closes=((90., 110.), (100., 90.), (110., 130.))):
    times = ['2026-11-16T05:00:00Z', '2026-11-17T05:00:00Z']
    def point(value, stamp):
        return dict(timestamp=stamp, open=value, close=value, high=value + 1, low=value - 1, volume=100., valid=True)
    paths = [dict(sampleIndex=index + 1, valid=True, points=[point(value, stamp) for value, stamp in zip(values, times)]) for index, values in enumerate(closes)]
    return dict(history=[point(100., '2026-11-13T05:00:00Z')], points=[point(102., stamp) for stamp in times],
        samplePaths=paths, parameters={'sampleCount': len(paths)}, marketData={'timeframe': '1Day'})


def test_presentation_uses_valid_coherent_paths_and_keeps_extreme_values_and_raw_record():
    import copy
    import numpy as np
    record = presentation_record(((90., 110.), (100., 90.), (110., 130.), (10000., 20000.)))
    bad = copy.deepcopy(record['samplePaths'][0]); bad['sampleIndex'] = 5; bad['points'][0]['high'] = 1.
    record['samplePaths'].append(bad); record['parameters']['sampleCount'] = 5
    before = copy.deepcopy(record)
    chart = forecast.forecast_presentation(record)['chart']
    assert record == before
    assert chart['validPaths'] == 4 and chart['excludedPaths'] == 1
    assert chart['trajectories'][-1]['points'][-1]['close'] == 20000.
    assert chart['rejectedPaths'] == [{'sampleIndex': 5, 'reasons': ['model step 1: high below open/close']}]
    values = np.asarray([[90., 110.], [100., 90.], [110., 130.], [10000., 20000.]])
    for index, step in enumerate(chart['steps']):
        assert step['mean'] == np.mean(values[:, index])
        assert step['median'] == np.median(values[:, index])
        assert step['p10'] == np.quantile(values[:, index], .1, method='linear')
        assert step['meanMedianPercent'] == pytest.approx(100 * abs(step['mean'] - step['median']) / step['median'])
    assert chart['summary']['pathsAbove'] == 3 and chart['summary']['pathsBelow'] == 1


@pytest.mark.parametrize('failure', ['missing', 'timestamp', 'nonfinite', 'negative', 'volume', 'bridge'])
def test_presentation_rejects_objectively_invalid_paths_with_reasons(failure):
    record = presentation_record(((100., 110.),))
    rows = record['samplePaths'][0]['points']
    if failure == 'missing': rows.pop()
    elif failure == 'timestamp': rows[0]['timestamp'] = '2026-11-18T05:00:00Z'
    elif failure == 'nonfinite': rows[0]['close'] = None
    elif failure == 'negative': rows[0]['low'] = -1.
    elif failure == 'volume': rows[0]['volume'] = -1.
    else: record['bridge'] = {'points': [{'timestamp': '2026-11-15T05:00:00Z'}], 'samplePaths': []}
    chart = forecast.forecast_presentation(record)['chart']
    assert chart['status'] == chart['quality'] == 'unavailable'
    assert chart['contributingPaths'] == 0 and chart['rejectedPaths'][0]['reasons']
    assert chart['steps'] == [] and chart['trajectories'] == []


def test_haze_uses_each_variance_and_the_ensemble_mean_without_cumulative_width():
    import math
    record = presentation_record()
    record['volatilityComparison'] = dict(status='available', timeframe='1Day',
        varianceUnits='squared percent log returns per bar', lastObservedAt=record['history'][-1]['timestamp'], varianceForecast=[16., 1.])
    chart = forecast.forecast_presentation(record)['chart']
    assert chart['haze']['status'] == 'available'
    for step, variance, point in zip(chart['steps'], [16., 1.], chart['haze']['points']):
        assert point['center'] == step['mean']
        assert point['low'] == pytest.approx(step['mean'] * math.exp(-math.sqrt(variance) / 100))
        assert point['high'] == pytest.approx(step['mean'] * math.exp(math.sqrt(variance) / 100))
    assert chart['haze']['points'][1]['high'] - chart['haze']['points'][1]['low'] < chart['haze']['points'][0]['high'] - chart['haze']['points'][0]['low']


def test_retained_mean_is_used_directly_without_reaveraging_or_substituting_median():
    import copy
    record = presentation_record(((90., 80.), (100., 90.), (140., 160.)))
    record['aggregation'] = 'arithmetic_mean_of_samples'
    for row, value in zip(record['points'], (110., 110.)):
        row.update(close=value, high=value + 1)
    before = copy.deepcopy(record)
    chart = forecast.forecast_presentation(record)['chart']
    assert chart['meanSource'] == 'retained_model_ensemble_mean'
    assert [step['mean'] for step in chart['steps']] == [row['close'] for row in record['points']]
    assert [step['median'] for step in chart['steps']] == [100., 90.]
    assert [path['terminalDirection'] for path in chart['trajectories']] == ['down', 'down', 'up']
    assert chart['summary']['terminalMean'] == 110. and chart['summary']['meanReturnPercent'] == pytest.approx(10.)
    record['samplePaths'][-1]['points'][0]['low'] = 150.  # impossible OHLC; no return-size filter
    filtered = forecast.forecast_presentation(record)['chart']
    assert filtered['meanSource'] == 'arithmetic_mean_of_valid_kronos_paths'
    assert [step['mean'] for step in filtered['steps']] == [95., 85.]
    assert record['points'] == before['points']


@pytest.mark.parametrize('available,include_volatility', [(220, True), (80, True), (220, False)])
def test_one_forecast_preserves_48_kronos_bars_and_uses_independent_200_garch_returns(monkeypatch, available, include_volatility):
    from unittest.mock import Mock
    from app.python_models import trading_statistics
    windows = forecast._bar_windows(forecast._timestamp('2026-01-01T00:00:00Z'),
        forecast._timestamp('2026-11-14T02:00:00Z'), '1Day')[-available:]
    bars = HistoricalBars('alpaca', 'iex', 'RDW', '1Day', 'available', '2026-11-14T02:00:00Z',
        bars=[MarketBar(label.isoformat(), 100, 103, 99, 101 + index % 2, 1000) for index, (label, _) in enumerate(windows)])
    fetch = Mock(return_value=bars)
    monkeypatch.setattr(forecast, 'get_historical_bars', fetch)
    predict = Mock(side_effect=lambda history, future, *args, **kwargs: {
        'points': [{'timestamp': timestamp.isoformat(), 'valid': True, 'close': 100.} for timestamp in future],
        'samplePaths': [], 'distribution': {}})
    monkeypatch.setattr(forecast, '_predict_history', predict)
    compare = Mock(return_value={'status': 'available'})
    monkeypatch.setattr(trading_statistics, 'volatility_comparison', compare)
    result = forecast._forecast_market_bars('RDW', '1Day', history_limit=48, horizon=5,
        end='2026-11-14T02:00:00Z', include_volatility=include_volatility)
    fetch.assert_called_once()
    predict.assert_called_once()
    assert len(predict.call_args.args[0]) == 48
    assert len(result['history']) == 48 and result['status'] == 'available'
    if include_volatility and available >= 201:
        compare.assert_called_once()
        garch_history = compare.call_args.args[0]
        assert len(garch_history) == 201
        assert garch_history[-48:] == result['history']
        assert compare.call_args.args[1:] == (5, '1Day')
        assert result['volatilityComparison']['targetTimestamps'] == [point['timestamp'] for point in result['points']]
        assert result['parameters']['volatilityHistoryLimit'] == 201
        assert 'volatilityLookbackMultiplier' not in result['parameters']
    else:
        compare.assert_not_called()
        if include_volatility:
            assert result['volatilityComparison']['status'] == 'unavailable'
            assert 'insufficient_history:80/201' in result['volatilityComparison']['reason']
        else:
            assert 'volatilityComparison' not in result


@pytest.mark.parametrize("arguments", [
    {"horizon": 65}, {"seed": True}, {"sample_count": 0}, {"model_variant": "missing"},
    {"garch_returns": 99}, {"garch_returns": 1000}, {"garch_returns": True}, {"horizon_mode": "unknown"},
    {"end": "2026-10-23"}, {"end": "2099-01-01T00:00:00Z"},
    {"temperature": 0}, {"temperature": -1}, {"temperature": True}, {"temperature": float('nan')},
    {"temperature": float('inf')}, {"top_p": 0}, {"top_p": 1.01}, {"top_p": True},
    {"top_p": float('nan')}, {"top_k": -1}, {"top_k": 1.5}, {"top_k": True},
    {"sample_count": 65}, {"model_variant": "small", "sample_count": 17},
    {"model_variant": "base", "sample_count": 17},
])
def test_invalid_request_rejected_before_provider_or_model(arguments):
    with pytest.raises(forecast.TradingForecastError):
        forecast._forecast_market_bars("SPY", "1Day", **arguments)


@pytest.mark.parametrize('available', [220, 50])
def test_equal_horizon_replay_uses_the_existing_forecast_owner_without_target_leakage(monkeypatch, available):
    from unittest.mock import Mock
    from app.python_models import trading_statistics
    windows = forecast._bar_windows(forecast._timestamp('2026-01-01T00:00:00Z'),
        forecast._timestamp('2026-11-14T02:00:00Z'), '1Day')[-available:]
    bars = HistoricalBars('alpaca', 'iex', 'RDW', '1Day', 'available', '2026-11-14T02:00:00Z',
        bars=[MarketBar(label.isoformat(), 100, 104, 99, 101 + index % 3, 1000) for index, (label, _) in enumerate(windows)])
    fetch = Mock(return_value=bars)
    monkeypatch.setattr(forecast, 'get_historical_bars', fetch)
    predict = Mock(side_effect=lambda history, future, *args, **kwargs: {
        'points': [dict(timestamp=timestamp.isoformat(), valid=True, open=100., high=103., low=99., close=102., volume=1000.) for timestamp in future],
        'samplePaths': [], 'distribution': {}})
    monkeypatch.setattr(forecast, '_predict_history', predict)
    compare = Mock(return_value={'status': 'available'})
    monkeypatch.setattr(trading_statistics, 'volatility_comparison', compare)
    result = forecast._forecast_market_bars('RDW', '1Day', history_limit=48, horizon=5,
        end='2026-11-14T02:00:00Z', include_volatility=True, include_replay=True)
    assert result['status'] == 'available' and len(result['points']) == 5
    assert len(result['history']) == 48
    assert fetch.call_count == 2
    replay = result['recentReplay']
    if available == 50:
        assert replay['status'] == 'unavailable' and 'insufficient_history' in replay['reason']
        assert predict.call_count == 1
        return
    past, actual = replay['forecast'], replay['actual']
    assert replay['status'] == 'available'
    assert len(past['points']) == len(actual) == result['horizon']
    assert forecast._timestamp(past['history'][-1]['availableAfter']) == forecast._timestamp(past['cutoff'])
    assert actual == result['history'][-5:]
    assert [forecast._timestamp(point['timestamp']) for point in past['points']] == [forecast._timestamp(bar['timestamp']) for bar in actual]
    assert 'recentReplay' not in past
    assert predict.call_count == compare.call_count == 2
    for model in (predict, compare):
        history = model.call_args_list[1].args[0]
        assert len(history) == (48 if model is predict else 201)
        assert all(forecast._timestamp(bar['availableAfter']) <= forecast._timestamp(past['cutoff']) for bar in history)
        assert all(bar['timestamp'] not in {bar['timestamp'] for bar in actual} for bar in history)
    assert predict.call_args_list[1].args[2:] == predict.call_args_list[0].args[2:]
    assert compare.call_args_list[1].args[1:] == (5, '1Day')
    assert past['parameters']['garchReturns'] == result['parameters']['garchReturns'] == 200


def test_mcp_forecast_reports_future_cutoff_without_fetching_running_or_saving(monkeypatch):
    import asyncio
    from unittest.mock import Mock
    from app import mcp_auth, mcp_request_dispatch
    from app.python_models import trading_forecast_store

    monkeypatch.setattr(trading_forecast_store, "require_forecast_card", lambda *_, **kwargs: {"current_revision_id": "revision"})
    fetch, predict, save = Mock(), Mock(), Mock()
    monkeypatch.setattr(forecast, "get_historical_bars", fetch)
    monkeypatch.setattr(forecast, "_predict_history", predict)
    monkeypatch.setattr(trading_forecast_store, "save_forecast", save)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: None)
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: {
        "projectId": "project", "deckId": "deck", "callerCardId": "trader",
    })
    monkeypatch.setattr(mcp_request_dispatch, "request_tool_is_allowed", lambda *_: True)
    result = asyncio.run(mcp_request_dispatch.dispatch_tool("trading.forecast_return", {
        "symbol": "RKLB", "timeframe": "1Day", "model": "ridge.return", "end": "2099-01-01T23:59:00-05:00",
    })).model_dump(by_alias=True)
    assert result["isError"] is True
    text = str(result)
    assert "trading_forecast_cutoff_in_future" in text and "omit end" in text
    assert "internal_failure" not in text
    fetch.assert_not_called()
    predict.assert_not_called()
    save.assert_not_called()


def test_sample_summary_uses_exact_paths_and_excludes_invalid_whole_paths():
    paths = [{"valid": True, "points": [{"timestamp": "2026-11-10", "close": value}]} for value in (90., 100., 110.)]
    paths.append({"valid": False, "points": [{"timestamp": "2026-11-10", "close": 5000.}]})
    summary = forecast._summarize_paths(paths, 100.)
    assert summary["sampleCount"] == 4
    assert summary["validPathCount"] == 3 and summary["invalidPathCount"] == 1
    assert (summary["terminalAbove"], summary["terminalBelow"], summary["terminalUnchanged"]) == (1, 1, 1)
    assert summary["steps"] == [{"timestamp": "2026-11-10", "min": 90., "max": 110., "p10": 92., "median": 100., "p90": 108.}]
    assert forecast._summarize_paths([paths[-1]], 100.)["steps"] == []
    assert paths[-1]["points"][0]["close"] == 5000.  # Kept, not corrected or discarded.


def test_completed_forecast_survives_optional_retention_failure_without_claiming_saved(monkeypatch):
    import asyncio
    import psycopg
    from unittest.mock import Mock
    from app.python_models import trading_forecast_store
    from app.python_models.trading_contract import TradingBoundaryError

    from app.python_models import forecast_workbench

    calculated = {'status': 'complete', 'history': [], 'points': [{'close': 100.}], 'warnings': []}
    monkeypatch.setattr(trading_forecast_store, 'require_forecast_card', lambda *_, **kwargs: {'current_revision_id': 'revision'})
    monkeypatch.setattr(forecast_workbench, 'run_component', lambda *args, **kwargs: dict(calculated))
    save = Mock(side_effect=psycopg.OperationalError('commit acknowledgement unavailable'))
    monkeypatch.setattr(trading_forecast_store, 'save_forecast', save)

    def run():
        return asyncio.run(forecast.forecast_market_bars('RDW', '1Day', projectId='project', deckId='deck', _callerCardId='quant'))

    result = run()
    assert result['points'] == calculated['points'] and result['status'] == 'complete'
    assert 'forecastId' not in result
    assert result['persistence']['status'] == 'unconfirmed'
    assert result['persistence']['reference'] == save.call_args.args[3]['forecastId']
    save.side_effect = None
    assert run()['persistence']['status'] == 'saved'
    save.side_effect = TradingBoundaryError('forecast_saved_card_grant_required')
    with pytest.raises(TradingBoundaryError, match='grant_required'):
        run()  # Genuine authorization refusal is not a logging failure.


def test_raw_path_serialization_retains_amount_and_invalidity_without_clamping():
    import json
    import pandas as pd
    raw = pd.DataFrame([dict(open=100., high=99., low=98., close=101., volume=20., amount=2000.),
                        dict(open=100., high=102., low=99., close=float('nan'), volume=20., amount=2000.)])
    stamps = pd.Series(pd.to_datetime(["2026-11-10T14:00:00Z", "2026-11-10T15:00:00Z"]))
    points = forecast._serialize_prediction(raw, stamps)
    assert not points[0]["valid"] and points[0]["high"] == 99. and points[0]["amount"] == 2000.
    assert not points[1]["valid"] and points[1]["close"] is None
    json.dumps(points, allow_nan=False)


def test_predict_boundary_requests_distinct_draws_and_means_the_retained_outputs(monkeypatch):
    # This checks adapter math/arguments, not real model acceptance (exercised in Preview).
    import pandas as pd
    import torch
    from unittest.mock import Mock
    frames = [pd.DataFrame([dict(open=100., high=high, low=low, close=close, volume=20., amount=2000.)])
              for high, low, close in [(102., 99., 101.), (101., 97., 98.)]]
    predictor = Mock()
    predictor.predict_batch.return_value = frames
    # Real Torch RNG: model initialization must not shift the forecast seed.
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(443)
        expected_rng = torch.random.get_rng_state().clone()
    before_rng = torch.random.get_rng_state().clone()
    def load_predictor(variant):
        torch.rand(100)
        return predictor
    def predict(**kwargs):
        assert torch.equal(torch.random.get_rng_state(), expected_rng)
        return frames
    predictor.predict_batch.side_effect = predict
    monkeypatch.setattr(forecast, "_kronos_predictor", load_predictor)
    history = [dict(timestamp="2026-11-09T14:00:00Z", open=100., high=101., low=99., close=100., volume=20.)]
    future = pd.Series(pd.to_datetime(["2026-11-10T14:00:00Z"]))
    result = forecast._predict_history(history, future, "mini", 2, 443, temperature=.7, top_p=.85, top_k=7)
    arguments = predictor.predict_batch.call_args.kwargs
    assert arguments["sample_count"] == 1 and len(arguments["df_list"]) == 2
    assert (arguments["T"], arguments["top_p"], arguments["top_k"]) == (.7, .85, 7)
    assert arguments["df_list"][0].equals(arguments["df_list"][1])
    assert [path["points"][0]["close"] for path in result["samplePaths"]] == [101., 98.]
    assert result["points"][0]["close"] == 99.5 and result["points"][0]["volume"] == 20.
    assert result["distribution"]["terminalAbove"] == result["distribution"]["terminalBelow"] == 1
    assert torch.equal(torch.random.get_rng_state(), before_rng)


def test_forecast_uses_saved_grant_not_trader_configuration_and_preserves_read_only_history():
    from unittest.mock import Mock
    from app.python_models.trading_forecast_store import _require_forecast_card
    from app.python_models.trading_contract import TradingBoundaryError
    cursor = Mock()
    row = {"current_revision_id": "revision", "runtime_kind": "hermes", "runtime_mode": "delegate",
           "runtime_profile": "quant-analyst", "enabled": True, "can_forecast": True}
    cursor.fetchone.return_value = row
    assert _require_forecast_card(cursor, "project", "deck", "quant") == row
    grants, *scope = cursor.execute.call_args.args[1]
    assert scope == ["project", "deck", "quant"]
    assert "trading.forecast_return" in grants and "forecast_market_bars" not in grants
    row["can_forecast"] = False
    with pytest.raises(TradingBoundaryError, match="grant_required"):
        _require_forecast_card(cursor, "project", "deck", "quant")
    assert _require_forecast_card(cursor, "project", "deck", "prior-owner", write=False) == row
    cursor.fetchone.return_value = None
    with pytest.raises(TradingBoundaryError, match="not_found"):
        _require_forecast_card(cursor, "wrong-project", "deck", "quant", write=False)


def test_current_chart_context_includes_actual_supertrend_without_saved_forecast(monkeypatch):
    from app.python_models import trading_chart_context as context
    from app.python_models import trading_forecast_store as store
    monkeypatch.setattr(store, "require_forecast_card", lambda *args: {})
    history = [{"timestamp": f"2026-11-{i+1:02d}T05:00:00Z", "availableAfter": f"2026-11-{i+1:02d}T21:00:00Z",
                "open": 100., "high": 102., "low": 98., "close": 100., "volume": 1000.} for i in range(10)]
    from types import SimpleNamespace
    monkeypatch.setattr(forecast, "get_historical_bars", lambda *args, **kwargs:
        SimpleNamespace(status="available", symbol="RDW", fetchedAt="now", feed="iex", diagnostics=None, truncated=False, bars=[]))
    monkeypatch.setattr(forecast, "_prepare_history", lambda *args, **kwargs: (history, []))
    monkeypatch.setattr(context, "read_chart_context", lambda *args, **kwargs: {"profile": {"status": "available"}})
    result = forecast.read_forecast_history("p", "d", "c", "RDW", "1Day", context=True)
    assert result["chartContext"]["profile"]["status"] == "available"
    assert result["chartContext"]["supertrend"]["points"][-1]["timestamp"] == history[-1]["timestamp"]


def test_history_reader_pages_below_provider_aggregate_cap_without_shortening_required_history(monkeypatch):
    from app.python_models.alpaca_market_data import HistoricalBars, MarketBar
    begin=forecast._timestamp('2023-01-01T00:00:00Z')
    cutoff=forecast._timestamp('2026-11-14T02:00:00Z')
    rows=[MarketBar(stamp.isoformat(),100.,102.,99.,101.,1000.) for stamp,_ in forecast._bar_windows(begin,cutoff,'4Hour')]
    calls=[]
    def read(instrument,timeframe,**kwargs):
        calls.append(kwargs)
        assert kwargs['limit']<=400
        selected=[row for row in rows if forecast._timestamp(row.timestamp)<=forecast._timestamp(kwargs['end'])]
        return HistoricalBars('alpaca','iex','RDW',timeframe,'available','now',
            bars=list(reversed(selected))[:kwargs['limit']],truncated=len(selected)>kwargs['limit'])
    monkeypatch.setattr(forecast,'get_historical_bars',read)
    pool=forecast._read_completed_pool('RDW','4Hour',begin,cutoff,601)
    actual,_=forecast._prepare_history(pool,cutoff,601)
    assert len(actual)==601 and len(calls)==2
    assert len({row.timestamp for row in pool.bars})==len(pool.bars)


def test_forward_candles_share_the_line_cohort_and_preserve_kronos_ohlc_mean():
    import copy
    import numpy as np
    raw = presentation_record()
    raw["samplePaths"][0]["points"][0]["high"] = 1.
    original = copy.deepcopy(raw)
    chart = forecast.forecast_presentation(raw)["chart"]
    for index, candle in enumerate(chart["candles"]):
        for field in ("open", "high", "low", "close", "volume"):
            assert candle[field] == np.mean([path["points"][index][field] for path in raw["samplePaths"][1:]])
        assert candle["close"] == chart["steps"][index]["mean"]
        assert candle["timestamp"] == chart["steps"][index]["timestamp"]
        assert candle["low"] <= min(candle["open"], candle["close"]) <= max(candle["open"], candle["close"]) <= candle["high"]
    assert raw == original


@pytest.mark.parametrize("operation", ["comparison", "context"])
def test_failed_fit_audit_remains_readable_but_has_no_forward_comparison(monkeypatch, operation):
    from app.python_models import trading_forecast_store as store
    from app.python_models.trading_contract import TradingBoundaryError
    failed={"status":"recent_fit_unavailable","history":[],"points":[],
            "marketData":{"symbol":"RDW","timeframe":"1Day"}}
    monkeypatch.setattr(store,"require_forecast_card",lambda *args:{})
    monkeypatch.setattr(store,"read_forecasts",lambda *args,**kwargs:failed)
    monkeypatch.setattr(forecast,"get_historical_bars",lambda *args,**kwargs:pytest.fail("No forward result to compare"))
    with pytest.raises((TradingBoundaryError,forecast.TradingForecastError),match="no_forward_output"):
        if operation=="comparison": store.compare_forecast("p","d","c","failed")
        else: forecast.read_forecast_history("p","d","c","RDW","1Day",context=True,forecast_id="failed")
