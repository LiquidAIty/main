# Entity: Trading
# Relationship: Calculates observed trend inputs and chart-only EMA, MACD, Bollinger, composite and swing-anchored VWAP series.
from collections import deque
from math import isfinite
from statistics import fmean, pstdev


CYCLES = {
    '1Min': (390,), '5Min': (78,), '15Min': (130,), '30Min': (65,),
    '1Hour': (126,), '65Min': (126,), '2Hour': (63,), '4Hour': (21,),
    '1Day': (5, 21, 63), '1Week': (52,), '1Month': (12,),
}


class TrendPair:
    def __init__(self, length: int):
        self.length = length
        self.count = 0
        self.seed = 0.
        self.ema = self.wilder = None

    def observe(self, close: float):
        if self.count < self.length:
            self.seed += close
            self.count += 1
            if self.count < self.length:
                return None
            self.ema = self.wilder = self.seed / self.length
            return self.ema, self.wilder, 0
        previous = self.wilder
        self.ema += 2 * (close - self.ema) / (self.length + 1)
        self.wilder += (close - previous) / self.length
        direction = (1 if self.ema > self.wilder > previous and close > self.wilder else
                     -1 if self.ema < self.wilder < previous and close < self.wilder else 0)
        return self.ema, self.wilder, direction


def observed_trend_series(history, timeframe):
    rows = [row for row in history if row.get('availableAfter') and row.get('valid') is not False
            and isinstance(row.get('close'), (float, int)) and isfinite(row['close'])]
    averages = []
    for length in CYCLES.get(timeframe, ()):
        trend = TrendPair(length)
        points = []
        for row in rows:
            reading = trend.observe(row['close'])
            if reading is not None:
                ema, wilder, direction = reading
                points.append(dict(timestamp=row['timestamp'], ema=ema, wilder=wilder, direction=direction))
        averages.append(dict(period=length, points=points))

    momentum, bollinger = [], []
    fast, slow = TrendPair(9), TrendPair(21)
    window = deque(maxlen=20)
    for row in rows:
        value = row['close']
        fast_reading, slow_reading = fast.observe(value), slow.observe(value)
        if fast_reading is not None and slow_reading is not None:
            momentum.append(dict(timestamp=row['timestamp'], fast=fast_reading[0], slow=slow_reading[0]))
        window.append(value)
        if len(window) == window.maxlen:
            center, width = fmean(window), 2 * pstdev(window)
            bollinger.append(dict(timestamp=row['timestamp'], center=center, upper=center + width, lower=center - width))
    return dict(averages=averages, momentum=momentum, bollinger=bollinger)


def price_chart_indicators(history, forecast=()):
    """Compute the same price-derived studies on observed bars and one Kronos path."""
    from app.python_models.trading_chart_context import _latest_confirmed_pivot
    from app.python_models.trading_forecast import _timestamp, _valid_bar

    if not history or any(not _valid_bar(row) or not row.get('availableAfter') for row in history):
        return []
    actual_times = [_timestamp(row['timestamp']) for row in history]
    if actual_times != sorted(set(actual_times)):
        return []
    projected = list(forecast)
    future_times = [_timestamp(row['timestamp']) for row in projected if _valid_bar(row)]
    if len(future_times) != len(projected) or future_times != sorted(set(future_times)) or (
            future_times and future_times[0] <= actual_times[-1]):
        projected = []

    # A pivot is anchored at its candle but is usable only after the confirming bars complete.
    pivots = [pivot for side in ('high', 'low') if (pivot := _latest_confirmed_pivot(history, side))]
    anchor = max(pivots, key=lambda item: _timestamp(item['availableAfter'])) if pivots else None
    anchor_time = _timestamp(anchor['pivotTimestamp']) if anchor else None
    confirmation = _timestamp(anchor['availableAfter']) if anchor else None
    fast = slow = macd_signal = ema9 = None
    volume = weighted = 0.
    closes = deque(maxlen=20)
    previous_width_percent = None
    result = []
    for index, row in enumerate([*history, *projected]):
        close = float(row['close'])
        ema9 = close if ema9 is None else ema9 + 2 / 10 * (close - ema9)
        fast = close if fast is None else fast + 2 / 13 * (close - fast)
        slow = close if slow is None else slow + 2 / 27 * (close - slow)
        macd = fast - slow
        macd_signal = macd if macd_signal is None else macd_signal + 2 / 10 * (macd - macd_signal)
        closes.append(close)
        center = fmean(closes) if len(closes) == 20 else None
        deviation = pstdev(closes) if center is not None else None
        width_percent = (400 * deviation / center) if center is not None and center > 0 and deviation is not None else None
        half_band = 2 * deviation if deviation is not None else None
        composite = None
        if index >= 33 and center is not None and half_band is not None and half_band > 0:
            position = max(-1., min(1., (close - center) / half_band))
            momentum = max(-1., min(1., (macd - macd_signal) / half_band))
            composite = (position + momentum) / 2
        width_change = (width_percent-previous_width_percent
                        if width_percent is not None and previous_width_percent is not None else None)
        previous_width_percent = width_percent
        stamp = _timestamp(row['timestamp'])
        qty = row.get('volume')
        if anchor_time is not None and stamp >= anchor_time and type(qty) in (float, int) and isfinite(qty) and qty >= 0:
            volume += qty
            weighted += qty * (row['high'] + row['low'] + close) / 3
        known = index >= len(history) or (row.get('availableAfter') and _timestamp(row['availableAfter']) >= confirmation) if anchor else False
        vwap = weighted / volume if known and volume > 0 else None
        result.append(dict(timestamp=row['timestamp'], projected=index >= len(history),
            ema9=ema9 if index >= 8 else None,
            macd=macd if index >= 33 else None, macdSignal=macd_signal if index >= 33 else None,
            macdHistogram=macd-macd_signal if index >= 33 else None,
            bollingerMiddle=center, bollingerUpper=center+2*deviation if center is not None and deviation is not None else None,
            bollingerLower=center-2*deviation if center is not None and deviation is not None else None,
            bollingerMacdMean=composite,
            bollingerMacdMeanPrice=center+composite*half_band if composite is not None and center is not None and half_band is not None else None,
            bollingerWidthPercent=width_percent, bollingerWidthChange=width_change,
            vwap=vwap, vwapAnchorTimestamp=anchor['pivotTimestamp'] if known else None))
    return result
