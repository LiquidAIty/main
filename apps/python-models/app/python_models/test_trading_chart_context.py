"""Deterministic profile/reference-period contracts; not provider parity claims."""
# Entity: Trading
# Relationship: Tests profile allocation and reference periods, plus observed and projected Supertrend against the published recurrence on identical OHLC inputs.

from dataclasses import replace
import pytest
from app.python_models import trading_chart_context as context
from app.python_models import trading_forecast as forecast
from app.python_models.alpaca_market_data import HistoricalBars, MarketBar


def bar(timestamp="2026-11-13T14:30:00Z", **changes):
    return dict(timestamp=timestamp, open=10., high=11., low=9., close=10.5, volume=100., **{}) | changes


def test_tick_rows_match_documented_rounding_example():
    result = context.volume_profile([bar(low=10., high=11., open=10., close=11.)], row_count=30)
    assert result["ticksPerRow"] == 3
    assert result["rowCount"] == 34
    assert result["bins"][-1]["high"] == 11.02
    assert all(row['high'] - row['low'] == pytest.approx(.03) for row in result['bins'])
    assert result["totalVolume"] == pytest.approx(100)


def test_directional_volume_conservation_and_no_origin_price_dependency():
    rows = [bar(open=9., close=11., low=8., high=12., volume=100.),
            bar(open=11., close=9., low=8., high=12., volume=300.),
            bar(open=10., close=10., low=10., high=10., volume=40.)]
    result = context.volume_profile(rows, row_count=4)
    assert [(r["volume"], r["upVolume"], r["downVolume"]) for r in result["bins"]] == [
        (100., 25., 75.), (100., 25., 75.), (140., 65., 75.), (100., 25., 75.)]
    assert result["totalVolume"] == 440.
    assert result['sourceTotalVolume'] == 440. and result['allocationDifference'] == 0.
    assert sum(row['estimatedDelta'] for row in result['bins']) == -160.
    assert all(r["volume"] == pytest.approx(r["upVolume"] + r["downVolume"]) for r in result["bins"])
    # Adjacent equal-volume rows: above POC wins a same-distance tie. Stop before exceeding 70%.
    assert result["levels"] == [{"label": "POC", "price": 10.5}, {"label": "VAH 70%", "price": 12.}, {"label": "VAL 70%", "price": 10.}]


def test_invalid_data_is_unavailable_not_repaired():
    assert context.volume_profile([bar(high=8.)])["status"] == "unavailable"
    assert context.volume_profile([bar(volume=0.)])["status"] == "unavailable"


@pytest.mark.parametrize("chart_frame,source_frame", [
    ("5Min", "1Min"), ("15Min", "5Min"), ("1Hour", "15Min"),
    ("1Day", "1Hour"), ("1Week", "1Day"), ("1Month", "1Week"),
])
def test_profile_uses_fixed_lower_source_and_rejects_partial_provider_results(monkeypatch, chart_frame, source_frame):
    history = [bar("2026-11-09T05:00:00Z", availableAfter="2026-11-14T01:00:00Z")]
    stamp = "2026-11-09T05:00:00Z" if source_frame in {"1Day", "1Week"} else "2026-11-13T14:30:00Z"
    page = HistoricalBars(provider="alpaca", feed="iex", symbol="RDW", timeframe=source_frame, status="available",
                          fetchedAt="2026-11-14T12:00:00Z", bars=[MarketBar(**bar(stamp))])
    calls = []
    def read(instrument, timeframe, **kwargs):
        calls.append((instrument.symbol, timeframe, kwargs))
        return page
    monkeypatch.setattr(context, "get_historical_bars", read)
    result = context.read_volume_profile(history, "RDW", chart_frame, "iex")
    assert result["source"]["timeframe"] == source_frame
    assert result["source"]["barCount"] == 1
    assert calls[0][0:2] == ("RDW", source_frame)
    assert calls[0][2]["start"] == "2026-11-09T05:00:00+00:00"
    monkeypatch.setattr(context, "get_historical_bars", lambda *a, **k: replace(page, diagnostics="malformed"))
    assert context.read_volume_profile(history, "RDW", chart_frame, "iex")["status"] == "unavailable"


def test_profile_never_substitutes_a_coarser_resolution_when_its_window_is_too_large(monkeypatch):
    import pandas as pd
    start = forecast._timestamp("2024-01-01T00:00:00Z")
    history = [bar(start.isoformat(), availableAfter="2026-11-13T21:00:00Z")]
    calls = []
    def read(instrument, timeframe, **kwargs):
        calls.append(timeframe)
        cursor = forecast._timestamp(kwargs["start"])
        rows = [MarketBar(**bar((cursor + pd.Timedelta(hours=i)).isoformat())) for i in range(1000)]
        return HistoricalBars(provider="alpaca", feed="iex", symbol="RDW", timeframe=timeframe, status="available",
                              fetchedAt="2026-11-14T12:00:00Z", bars=rows, truncated=True)
    monkeypatch.setattr(context, "get_historical_bars", read)
    result = context.read_volume_profile(history, "RDW", "1Day", "iex")
    assert calls == ["1Hour"] * 10
    assert result["status"] == "unavailable"
    assert result["source"]["timeframe"] == "1Hour"
    assert "no substitute" in result["reason"]


def test_one_minute_profile_reports_missing_second_data_without_fallback(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("No supported finer source exists; do not fetch a substitute")
    monkeypatch.setattr(context, "get_historical_bars", unexpected)
    result = context.read_volume_profile([bar(availableAfter="2026-11-13T14:31:00Z")], "RDW", "1Min", "iex")
    assert result["status"] == "unavailable"
    assert "second-level" in result["reason"]


def test_monthly_profile_excludes_weekly_bars_crossing_either_window_boundary(monkeypatch):
    history = [bar("2026-09-01T04:00:00Z", availableAfter="2026-09-30T20:00:00-04:00")]
    rows = [MarketBar(**bar(f"2026-{day}T04:00:00Z")) for day in ["08-31", "09-07", "09-14", "09-21", "09-28"]]
    monkeypatch.setattr(context, "get_historical_bars", lambda *a, **k: HistoricalBars(provider="alpaca", feed="iex", symbol="RDW",
        timeframe="1Week", status="available", fetchedAt="2026-11-14T12:00:00Z", bars=rows))
    result = context.read_volume_profile(history, "RDW", "1Month", "iex")
    assert result["status"] == "available"
    assert result["source"]["barCount"] == 3
    assert result["source"]["excludedBoundaryBars"] == 2
    assert result["source"]["firstTimestamp"] == "2026-09-07T04:00:00Z"
    assert forecast._timestamp(result["source"]["lastAvailableAfter"]) == forecast._timestamp("2026-09-26T00:00:00Z")
    assert result["totalVolume"] == pytest.approx(300.)


@pytest.mark.parametrize("interval,last,next_label", [
    ("1Day", "2026-11-13T05:00:00Z", "2026-11-16T05:00:00Z"),
    ("1Week", "2026-11-09T05:00:00Z", "2026-11-16T05:00:00Z"),
    ("1Month", "2026-10-01T04:00:00Z", "2026-11-01T04:00:00Z"),
])
def test_future_calendar_periods_and_twenty_target_support(interval, last, next_label):
    result = forecast._future_timestamps(last, interval, 20)
    assert len(result) == 20
    assert result.iloc[0] == forecast._timestamp(next_label)
    assert result.is_monotonic_increasing


def test_month_and_week_close_at_last_scheduled_session_not_calendar_weekend():
    start, end = forecast._timestamp("2026-01-01T00:00:00Z"), forecast._timestamp("2026-02-01T00:00:00Z")
    windows = dict(forecast._bar_windows(start, end, "1Month"))
    assert windows[forecast._timestamp("2026-01-01T05:00:00Z")] == forecast._timestamp("2026-01-31T01:00:00Z")


def test_high_low_uses_observed_fields_and_the_higher_completed_period(monkeypatch):
    rows = [bar(availableAfter="2026-11-13T14:31:00Z", high=12., low=8.)]
    monkeypatch.setattr(context, "read_volume_profile", lambda *a: {"status": "unavailable"})
    received = []
    def higher(interval, cutoff):
        received.append((interval, cutoff))
        return {"history": [bar(high=14., low=7., availableAfter=cutoff)]}
    result = context.read_chart_context(rows, "RDW", "1Min", "iex", higher)
    assert received == [("5Min", "2026-11-13T14:31:00Z")]
    assert (result["current"]["high"], result["current"]["low"]) == (12., 8.)
    assert (result["higher"]["high"], result["higher"]["low"]) == (14., 7.)
    assert context.NEXT_TIMEFRAME["1Month"] == "3Month"


def test_supertrend_uses_wilder_atr_and_actual_prices_only():
    from app.python_models.trading_chart_context import supertrend
    rows = [{"timestamp": f"2026-11-{i+1:02d}T05:00:00Z", "availableAfter": f"2026-11-{i+1:02d}T21:00:00Z",
        "open": 100., "high": 102., "low": 98., "close": 100., "volume": 1000.} for i in range(10)]
    result = supertrend(rows)
    assert result["points"] == [{"timestamp": rows[-1]["timestamp"], "value": 112., "direction": "down", "atr": 4.}]
    rows.append({**rows[-1], "timestamp": "2026-11-11T05:00:00Z", "availableAfter": "2026-11-11T21:00:00Z",
                 "open": 100., "high": 121., "low": 100., "close": 120.})
    up = supertrend(rows)
    assert up["direction"] == "up"
    assert up["points"][-1]["atr"] == pytest.approx(5.7)
    assert up["points"][-1]["value"] == pytest.approx(93.4)
    assert up["points"][:-1] == result["points"]  # No future-data effect on prior indicator points.
    assert len(up["points"]) == len(rows) - 9
    assert supertrend(rows[:9])["status"] == "unavailable"


def test_projected_supertrend_continues_actual_atr_without_relabeling_forecasts_as_observed():
    from app.python_models.trading_chart_context import supertrend
    history = [{"timestamp": f"2026-11-{i+1:02d}T05:00:00Z", "availableAfter": f"2026-11-{i+1:02d}T21:00:00Z",
        "open": 100., "high": 102., "low": 98., "close": 100., "volume": 1000.} for i in range(10)]
    predicted = [{"timestamp": "2026-11-11T05:00:00Z", "open": 100., "high": 121., "low": 100., "close": 120., "volume": 1000.}]
    actual = supertrend(history)
    projected = supertrend(history, forecast_rows=predicted)
    assert projected["points"] == actual["points"]
    assert projected["direction"] == actual["direction"] == "down"
    assert projected["informationCutoff"] == history[-1]["availableAfter"]
    assert projected["projection"][0]["value"] == pytest.approx(93.4)
    assert projected["projection"][0]["atr"] == pytest.approx(5.7)
    assert projected["projection"][0]["direction"] == "up"
    invalid = supertrend(history, forecast_rows=[{**predicted[0], "high": 1.}])
    assert invalid["points"] == actual["points"] and invalid["projection"] == []
    assert invalid["projectionReason"]


def test_supertrend_matches_published_reference_recurrence_on_identical_ohlc():
    """Independent array reference for TradingView's published Supertrend equations; not TV engine execution."""
    import numpy as np
    import pandas as pd
    prices = [100. + 15*np.sin(i*.4) + .2*i for i in range(100)]
    rows = [dict(timestamp=(pd.Timestamp('2026-01-01',tz='UTC')+pd.Timedelta(days=i)).isoformat(),
        availableAfter=(pd.Timestamp('2026-01-01',tz='UTC')+pd.Timedelta(days=i,hours=21)).isoformat(),
        open=float(p),close=float(p),high=float(p+2),low=float(p-2),volume=100.) for i,p in enumerate(prices)]
    highs,lows,closes = [np.array([r[field] for r in rows]) for field in ('high','low','close')]
    tr = np.maximum(highs-lows, np.maximum(abs(highs-np.r_[closes[0],closes[:-1]]), abs(lows-np.r_[closes[0],closes[:-1]])))
    atr = np.full(len(rows), np.nan); atr[9] = np.mean(tr[:10])
    for i in range(10,len(rows)): atr[i] = atr[i-1] + (tr[i]-atr[i-1])/10
    upper,lower = (highs+lows)/2+3*atr, (highs+lows)/2-3*atr
    values = np.full(len(rows), np.nan); values[9] = upper[9]
    directions = ['down'] * len(rows)
    for i in range(10,len(rows)):
        if not (upper[i] < upper[i-1] or closes[i-1] > upper[i-1]): upper[i] = upper[i-1]
        if not (lower[i] > lower[i-1] or closes[i-1] < lower[i-1]): lower[i] = lower[i-1]
        if values[i-1] == upper[i-1]: directions[i] = 'up' if closes[i] > upper[i] else 'down'
        else: directions[i] = 'down' if closes[i] < lower[i] else 'up'
        values[i] = lower[i] if directions[i] == 'up' else upper[i]
    result = context.supertrend(rows[:80], forecast_rows=rows[80:])
    both = result['points'] + result['projection']
    assert [r['value'] for r in both] == pytest.approx(values[9:].tolist())
    assert [r['atr'] for r in both] == pytest.approx(atr[9:].tolist())
    assert [r['direction'] for r in both] == directions[9:]
    assert len(set(directions[9:])) == 2


@pytest.mark.parametrize('timeframe,day,hours,close', [
    ('2Hour','2026-10-30',[12,14,16,18],20), ('2Hour','2026-11-02',[14,16,18,20],22),
    ('4Hour','2026-10-30',[12,16],20), ('4Hour','2026-11-02',[12,16,20],22),
    ('4Hour','2026-11-27',[12,16],19),
])
def test_native_multi_hour_labels_follow_provider_utc_buckets_and_exchange_completion(timeframe,day,hours,close):
    windows=forecast._bar_windows(forecast._timestamp(day+'T12:00:00Z'),forecast._timestamp(day+'T23:59:59Z'),timeframe)
    assert [stamp.hour for stamp,_ in windows]==hours
    assert windows[-1][1].hour==close
    for stamp,finished in windows:
        assert stamp<finished
        assert (finished-stamp).total_seconds() <= (2 if timeframe=='2Hour' else 4)*3600


@pytest.mark.parametrize('timeframe,label,before,after', [
    ('2Hour','2026-11-13T20:00:00Z','2026-11-13T21:30:00Z','2026-11-13T22:00:00Z'),
    ('4Hour','2026-11-13T20:00:00Z','2026-11-13T21:30:00Z','2026-11-13T22:00:00Z'),
    ('4Hour','2026-11-27T16:00:00Z','2026-11-27T18:30:00Z','2026-11-27T19:00:00Z'),
])
def test_multi_hour_bucket_waits_for_actual_iex_session_end(timeframe,label,before,after):
    rows=[MarketBar(**bar(label))]
    history=HistoricalBars('alpaca','iex','SPY',timeframe,'available',after,bars=rows)
    with pytest.raises(forecast.TradingForecastError,match='insufficient_history'):
        forecast._prepare_history(history,forecast._timestamp(before),1)
    assert forecast._prepare_history(history,forecast._timestamp(after),1)[0][-1]['availableAfter']==forecast._timestamp(after).isoformat()


def test_four_hour_profile_accepts_complete_iex_premarket_source(monkeypatch):
    history=[bar('2026-11-13T12:00:00Z',availableAfter='2026-11-13T16:00:00Z')]
    rows=[MarketBar(**bar(f'2026-11-13T{hour}:00:00Z')) for hour in ('12','14')]
    monkeypatch.setattr(context,'get_historical_bars',lambda *a,**k:HistoricalBars(
        'alpaca','iex','RDW','2Hour','available','2026-11-14T01:00:00Z',bars=rows))
    result=context.read_volume_profile(history,'RDW','4Hour','iex')
    assert result['status']=='available'
    assert result['source']['barCount']==2
    assert result['totalVolume']==pytest.approx(200)
    assert result['allocationDifference']==pytest.approx(0,abs=1e-9)
