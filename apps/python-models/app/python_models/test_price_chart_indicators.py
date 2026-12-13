# Entity: Trading
# Relationship: Verifies EMA, MACD, confirmed VWAP anchoring, and separation of observed and forecast candles.
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.python_models.observed_trend import price_chart_indicators


def test_ema_macd_and_anchored_vwap_continue_on_forecast():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    closes = [100 + i * .4 for i in range(36)] + [116, 118, 116, 114, 113]
    history = [dict(timestamp=(start + timedelta(days=i)).isoformat(),
                    availableAfter=(start + timedelta(days=i, hours=6)).isoformat(),
                    open=value, high=value+1, low=value-1, close=value, volume=100+i)
               for i, value in enumerate(closes)]
    projected = [dict(timestamp=(start + timedelta(days=len(history)+i)).isoformat(),
                      open=112-i, high=113-i, low=111-i, close=112-i, volume=200)
                 for i in range(3)]
    result = price_chart_indicators(history, projected)
    values = pd.Series(closes + [112,111,110], dtype=float)
    fast = values.ewm(span=12, adjust=False).mean()
    ema9 = values.ewm(span=9, adjust=False).mean()
    slow = values.ewm(span=26, adjust=False).mean()
    signal = (fast-slow).ewm(span=9, adjust=False).mean()
    assert len(result) == len(history) + 3
    for index in range(33, len(result)):
        assert result[index]['ema9'] == pytest.approx(ema9[index])
        assert result[index]['macd'] == pytest.approx(fast[index] - slow[index])
        assert result[index]['macdSignal'] == pytest.approx(signal[index])
    assert result[37]['vwap'] is None
    expected = sum(row['close']*row['volume'] for row in history[37:]) / sum(row['volume'] for row in history[37:])
    assert result[len(history)-1]['vwap'] == pytest.approx(expected)
    assert all(row['projected'] for row in result[len(history):])
    assert result[:len(history)] == price_chart_indicators(history)
    assert result[len(history)]['vwap'] is not None


def test_invalid_forecast_does_not_contaminate_observed_series():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    history = [dict(timestamp=(start + timedelta(days=i)).isoformat(),
                    availableAfter=(start + timedelta(days=i, hours=6)).isoformat(),
                    open=100, high=101, low=99, close=100, volume=100) for i in range(40)]
    bad = dict(timestamp=history[-1]['timestamp'], open=100, high=101, low=99, close=100, volume=100)
    assert price_chart_indicators(history, [bad]) == price_chart_indicators(history)
