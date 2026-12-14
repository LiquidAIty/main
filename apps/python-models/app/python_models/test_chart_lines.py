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


def test_volume_input_and_display_candles_do_not_change_the_price_series():
    bars=list(candles())
    original=[dict(b) for b in bars]
    price=chart_lines(request(bars, ['sma']))
    selection=request(bars,['sma','bands'])
    selection.heikinAshi=True
    for line in selection.lines:
        line.source='volume'
    volume=chart_lines(selection)
    assert volume['points']==price['points'] and bars==original
    assert volume['lines'][0]['values'][-1]==pytest.approx(sum(b['volume'] for b in bars[-14:])/14)
    assert volume['lines'][0]['values'][-1]!=price['lines'][0]['values'][-1]
    assert volume['lines'][1]['values'][-1]>volume['lines'][2]['values'][-1]
    assert volume['displayCandles'][1]['timestamp']==bars[1]['timestamp']
    assert volume['displayCandles'][0]['open']==(bars[0]['open']+bars[0]['close'])/2
    assert 'displayCandles' not in price
    invalid=request(bars,['atr'])
    invalid.lines[0].source='volume'
    with pytest.raises(ValueError,match='requires price'):
        chart_lines(invalid)


def test_macd_volume_only_uses_volume_and_never_changes_the_existing_price_reading():
    bars = list(candles())
    selected = request(bars, ['macd'])
    original = chart_lines(selected)
    selected.lines[0].source = 'volume'
    volume = chart_lines(selected)
    assert original['points'] == volume['points']
    assert volume['lines'][0]['values'][:33] == [None] * 33
    assert volume['lines'][1]['values'][:33] == [None] * 33
    assert volume['lines'][0]['values'][-1] != original['lines'][0]['values'][-1]
    # With identical values as both inputs, the same smoothing convention must agree.
    for bar in selected.history:
        bar['volume'] = bar['close']
    same = chart_lines(selected)
    for index in (0, 1):
        assert same['lines'][index]['values'][33:] == pytest.approx(original['lines'][index]['values'][33:])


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
