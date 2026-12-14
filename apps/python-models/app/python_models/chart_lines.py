# Entity: Trading
# Relationship: Computes observed indicator columns and extends selected bands and RSI through each supplied Kronos path.
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.python_models.indicator_bot_rules import IndicatorRule, indicator_reader_for
from app.python_models.observed_trend import price_chart_indicators
from app.python_models.trading_forecast import _timestamp, _valid_bar


class ChartLine(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    source: Literal['price', 'volume'] = 'price'
    id: Literal['volume', 'macd', 'ema', 'sma', 'rma', 'wma', 'vwma', 'hma', 'dema', 'tema', 'rsi', 'stoch',
                'atr', 'donchian', 'mom', 'roc', 'stdev', 'adx', 'cci', 'obv', 'mfi', 'willr', 'supertrend', 'bands']
    length: int = Field(ge=2, le=120, default=20)
    multiplier: float = Field(gt=0, le=10, default=2, allow_inf_nan=False)


class ChartRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    heikinAshi: bool = False
    projectId: str
    deckId: str
    cardId: str
    history: list[dict] = Field(min_length=1, max_length=2000)
    lines: list[ChartLine] = Field(max_length=24)
    paths: list[dict] = Field(default_factory=list,max_length=512)


def chart_lines(request: ChartRequest):
    import pandas as pd
    from pandas_ta_classic import sma, stoch, ha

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
        if key == 'macd':
            # Same 12/26/9 EMA convention and warmup as the saved chart MACD.
            if line.source == 'price':
                series = [('MACD', pd.Series([p['macd'] for p in base])),
                          ('Signal', pd.Series([p['macdSignal'] for p in base]))]
            else:
                volume = bars.volume.astype(float)
                difference = volume.ewm(span=12, adjust=False).mean() - volume.ewm(span=26, adjust=False).mean()
                signal = difference.ewm(span=9, adjust=False).mean()
                difference.iloc[:33] = signal.iloc[:33] = float('nan')
                series = [('MACD', difference), ('Signal', signal)]
        elif line.source == 'volume':
            # Only single-input studies accept a share count. High/low/close studies
            # must never receive an invented volume OHLC bar.
            if key not in {'sma','ema','rma','wma','hma','dema','tema','rsi','roc','mom','stdev','bands'}:
                raise ValueError('Indicator requires price candles.')
            import pandas_ta_classic as ta
            volume = bars.volume.astype(float)
            if key == 'bands':
                frame = ta.bbands(volume, length=line.length, std=line.multiplier, ddof=0, mamode='sma', talib=False)
                series = [('Upper', frame.iloc[:,2] if frame is not None else None),
                          ('Lower', frame.iloc[:,0] if frame is not None else None)]
            else:
                series = [(key.upper(), getattr(ta, key)(volume, length=line.length, talib=False))]
        elif key == 'volume':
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
            lines.append(dict(id=key, name=label, source=line.source, values=samples if any(v is not None for v in samples) else []))
    result = dict(points=base, lines=lines)
    selected={line.id:line for line in request.lines if line.source=='price'}
    if request.paths and ('bands' in selected or 'rsi' in selected):
        from app.python_models.option_signals import projections
        if any(len(p.get('points',[]))>64 for p in request.paths):
            raise ValueError('Forecast horizon exceeds 64 observations.')
        bands=selected.get('bands',ChartLine(id='bands'))
        result['projected']=projections(history,request.paths,length=bands.length,deviation=bands.multiplier,
            period=selected.get('rsi',ChartLine(id='rsi',length=14)).length)['ranges']
    if request.heikinAshi:
        display = ha(bars.open, bars.high, bars.low, bars.close)
        result['displayCandles'] = [
            dict(timestamp=row['timestamp'], open=o, high=h, low=l, close=c)
            for row,(o,h,l,c) in zip(history, display[['HA_open','HA_high','HA_low','HA_close']].itertuples(
                index=False, name=None), strict=True)]
    return result
