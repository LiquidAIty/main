# Entity: Trading
# Relationship: Computes bounded, read-only indicator series for supplied observed candles with the native bot indicator reader.
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.python_models.indicator_bot_rules import IndicatorRule, indicator_reader_for
from app.python_models.observed_trend import price_chart_indicators
from app.python_models.trading_forecast import _timestamp, _valid_bar


class ChartLine(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: Literal['volume', 'ema', 'sma', 'rma', 'wma', 'vwma', 'hma', 'dema', 'tema', 'rsi', 'stoch',
                'atr', 'donchian', 'mom', 'roc', 'stdev', 'adx', 'cci', 'obv', 'mfi', 'willr', 'supertrend', 'bands']
    length: int = Field(ge=2, le=120, default=20)
    multiplier: float = Field(gt=0, le=10, default=2, allow_inf_nan=False)


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    history: list[dict] = Field(min_length=1, max_length=2000)
    lines: list[ChartLine] = Field(max_length=24)


def chart_lines(request: ChartRequest):
    import pandas as pd
    from pandas_ta_classic import sma, stoch

    history = request.history
    if any(not _valid_bar(bar) or not isinstance(bar.get('timestamp'), str) or
           not isinstance(bar.get('availableAfter'), str) for bar in history):
        raise ValueError('Expected completed OHLCV bars.')
    times = [_timestamp(row['timestamp']) for row in history]
    if times != sorted(set(times)) or any(_timestamp(bar['availableAfter']) <= time
                                        for bar, time in zip(history, times, strict=True)):
        raise ValueError('Expected distinct ordered completed bars.')
    if len({line.id for line in request.lines}) != len(request.lines):
        raise ValueError('Duplicate indicator selection.')
    base = price_chart_indicators(history)
    bars = pd.DataFrame(history, index=pd.DatetimeIndex(times))
    lines = []
    readers = {}
    for line in request.lines:
        key = line.id
        if key == 'volume':
            output = sma(bars.volume.astype(float), length=line.length, talib=False)
            series = [('Volume SMA', output)]
        elif key == 'stoch':
            # The installed library drops the warmup prefix. Restore only its timestamp slots.
            frame = stoch(bars.high, bars.low, bars.close, k=line.length, talib=False)
            series = ([(str(column), frame[column].reindex(bars.index)) for column in frame]
                      if frame is not None else [('Stochastic', None)])
        elif key == 'supertrend':
            from app.python_models.trading_chart_context import supertrend
            points = supertrend(history, line.length, line.multiplier)['points']
            values_by_time = {p['timestamp']: p['value'] for p in points}
            series = [('Supertrend', pd.Series([values_by_time.get(b['timestamp']) for b in history]))]
        else:
            if line.multiplier not in readers:
                readers[line.multiplier] = indicator_reader_for(history, line.multiplier)
            values = readers[line.multiplier]
            series = []
            for index in range(2 if key in ('donchian', 'bands') else 1):
                rule = IndicatorRule(indicator=key, length=line.length, level=line.multiplier,
                                     comparison='below' if index else 'above')
                try:
                    _, _, output, label, _ = values(rule)
                except (ValueError, TypeError, IndexError, ArithmeticError):
                    output, label = None, key
                series.append((label, output))
        for label, output in series:
            samples = ([float(v) if pd.notna(v) and isfinite(v) else None for v in output]
                       if isinstance(output, pd.Series) and len(output) == len(history) else [])
            lines.append(dict(id=key, name=label, values=samples if any(v is not None for v in samples) else []))
    return dict(points=base, lines=lines)
