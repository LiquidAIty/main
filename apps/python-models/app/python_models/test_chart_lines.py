# Entity: Trading
# Relationship: Checks chart-only readings against shared native formulas and the liquidity volume budget.
from datetime import datetime, timedelta, timezone
from math import fsum

import pandas as pd
import pytest

from app.python_models.chart_lines import ChartRequest, chart_lines
from app.python_models.trading_chart_context import volume_profile


def candles():
    origin = datetime(2026, 1, 2, 14, 30, tzinfo=timezone.utc)
    for i in range(96):
        time = origin + timedelta(minutes=5*i)
        price = 120 + i % 13 - (i % 3)
        yield dict(timestamp=time.isoformat(), availableAfter=(time+timedelta(minutes=5)).isoformat(),
                   open=price-1, high=price+1, low=price-2, close=price, volume=200+i)


def request(bars, names):
    return ChartRequest(projectId='p', deckId='d', cardId='c', history=bars,
                        lines=[dict(id=name, length=14) for name in names])


def test_chart_indicators_use_completed_candles_and_lagged_donchian():
    bars = list(candles())
    result = chart_lines(request(bars, ['sma','rma','volume','donchian','stoch','rsi','atr','bands','mom','stdev']))
    lines = result['lines']
    assert len(lines) == 13 and all(len(s['values']) == len(bars) for s in lines)
    assert lines[0]['values'][-1] == pytest.approx(pd.Series([b['close'] for b in bars]).tail(14).mean())
    assert lines[2]['values'][-1] == pytest.approx(fsum(b['volume'] for b in bars[-14:])/14)
    assert lines[3]['values'][-1] == max(b['high'] for b in bars[-15:-1])
    assert lines[4]['values'][-1] == min(b['low'] for b in bars[-15:-1])
    assert result['points'][-1]['vwapAnchorTimestamp'] in {b['timestamp'] for b in bars}
    assert all(not point['projected'] for point in result['points'])


def test_duplicate_times_are_rejected():
    rows=list(candles())
    with pytest.raises(ValueError):
        chart_lines(request(rows + rows[-1:], ['volume']))


def test_profile_conserves_share_volume_even_with_a_flat_bar():
    rows=list(candles())
    rows[-1].update(open=120, high=120, low=120, close=120)
    bins = volume_profile(rows, include_wave=True)['bins']
    assert fsum(row['volume'] for row in bins) == pytest.approx(fsum(row['volume'] for row in rows))
    assert all(row['volume'] == pytest.approx(row['upVolume']+row['downVolume']) for row in bins)
