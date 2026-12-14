# Entity: Trading
# Relationship: Tests Volume Surge Momentum signal eligibility, first-signal retention, and the session cutoff.
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.python_models.native_intraday_rules import session_strategy_evidence


def _bars(*candles, hour=9, minute=30):
    start = datetime(2026, 12, 11, hour, minute, tzinfo=ZoneInfo('America/New_York'))
    rows = []
    for i, (close, volume) in enumerate(candles):
        stamp = start + timedelta(minutes=5 * i)
        rows.append(dict(timestamp=stamp.isoformat(), availableAfter=(stamp + timedelta(minutes=5)).isoformat(),
                         open=100.0, close=close, high=max(100.0, close), low=min(100.0, close), volume=volume))
    return rows


def _signal(bars):
    return session_strategy_evidence(bars)['session_volume_surge']


@pytest.mark.parametrize('close,side,bps', [(100.40, 1, 40), (99.60, -1, -40),
                                             (100.30, 1, 30), (99.70, -1, -30)])
def test_seventh_bar_can_trigger(close, side, bps):
    bars = _bars(*[(100.0, 100)] * 6, (close, 300))
    signal = _signal(bars)
    assert signal['status'] == 'signal'
    assert signal['side'] == side
    assert signal['knownAt'] == bars[6]['availableAfter']
    assert signal['relativeVolume'] == 3
    assert signal['bodyBps'] == pytest.approx(bps)


@pytest.mark.parametrize('close,side', [(100.30, 1), (99.70, -1)])
def test_exact_price_threshold_after_seventh_bar(close, side):
    bars = _bars(*[(100.0, 100)] * 7, (close, 300))
    assert _signal(bars)['side'] == side


@pytest.mark.parametrize('close,volume', [(100.2999999999999, 300), (99.7000000000001, 300), (100.40, 299)])
def test_below_threshold_does_not_trigger(close, volume):
    bars = _bars(*[(100.0, 100)] * 7, (close, volume))
    assert _signal(bars)['side'] == 0


def test_requires_six_preceding_bars():
    bars = _bars(*[(100.0, 100)] * 5, (100.40, 300))
    assert _signal(bars)['side'] == 0


def test_retains_first_qualifying_signal():
    bars = _bars(*[(100.0, 100)] * 7, (100.40, 300), (99.60, 500))
    signal = _signal(bars)
    assert signal['side'] == 1
    assert signal['knownAt'] == bars[7]['availableAfter']


@pytest.mark.parametrize('minute,side', [(5, 1), (10, 0)])
def test_signal_cutoff_uses_candle_completion_time(minute, side):
    bars = _bars(*[(100.0, 100)] * 7, (100.40, 300), hour=15, minute=minute)
    assert _signal(bars)['side'] == side
