# Entity: Trading
# Relationship: Defines source-attributed single-instrument daily signal rules for the shared indicator bot evaluator.

from functools import lru_cache
from math import isfinite

import numpy as np
import pandas as pd


# Parameters here are rule inputs. Trade sizing, fees, orders and stops belong to the existing simulator.
DAILY_RULES = {
    'double_seven_pullback': ('Double Seven pullback','Mean reversion',7,0,
        'Buy a closing low above the 200-day SMA. Exit at the rolling closing high.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/double-7s'),
    'displaced_ma_ribbon': ('Displaced moving-average ribbon','Trend',15,5,
        'Six successively delayed SMA readings must be strictly rising to enter and falling to exit.',
        'https://github.com/QuantConnect/Lean/blob/master/Algorithm.Python/DisplacedMovingAverageRibbon.py'),
    'monthly_sma_timing': ('Month-end moving-average timing','Trend',10,0,
        'At the final exchange session of the month compare its close with the average of completed monthly closes.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/monthly-sma'),
    'percentage_reversal_filter': ('Percentage reversal filter','Price action',20,2,
        'Enter on a percentage recovery from the running low. Exit on a percentage decline from the subsequent running high.',
        'https://eprints.lse.ac.uk/119144/1/dp303.pdf'),
    'wave_trend_turn': ('WaveTrend oscillator turn','Mean reversion',21,20,
        'Trade a WaveTrend 10/length oscillator crossing its four-bar signal at opposing extremes; long/cash closing-signal adaptation.',
        'https://github.com/casoon/pine-scripts/tree/main/strategies/wavetrend'),
    'chandelier_close_flip': ('Chandelier close flip','Volatility',30,4.5,
        'Use ratcheting closing-extreme ATR bands. Enter or exit when the close breaks the prior opposing band; long/cash adaptation.',
        'https://github.com/casoon/pine-scripts/tree/main/strategies/chandelier_flip_radar'),
    'compressed_channel_break': ('Compressed channel breakout','Breakout',20,5,
        'Require a narrow prior closing-price channel, then a higher closing breakout. Exit below the previous channel low.',
        'https://eprints.lse.ac.uk/119144/1/dp303.pdf'),
    'rsi_pivot_divergence': ('Confirmed RSI pivot divergence','Reversal',14,7,
        'Enter on a confirmed lower price pivot with higher RSI. Exit on the corresponding bearish divergence.',
        'https://github.com/casoon/pine-scripts/blob/main/strategies/oscillator_divergence_zones/oscillator_divergence_zones_strategy.pine'),
    'negative_volume_regime': ('Negative Volume Index regime','Volume',20,0,
        'Compound price returns on lower-volume sessions. Hold when the index is above its exponential average.',
        'https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/nvi'),
    'ease_of_movement_zero': ('Ease of Movement zero crossing','Volume',14,0,
        'Enter when the smoothed volume-adjusted midpoint movement crosses above zero. Exit on a crossing below zero.',
        'https://ta-lib.org/functions/emv'),
    'two_day_false_break': ('Two-day false-break reversal','Price action',2,0,
        'After closing below a previous low, enter on a close above the breakdown bar’s high. Exit on the symmetric failed upside break.',
        'https://tradingmarkets.com/recent/Predicting_Stock_Direction_with_the_False_Break_Buy_and_Sell_Pattern-678213'),
    'confirmed_hikkake': ('Confirmed Hikkake','Price action',3,0,
        'After an inside bar breaks one way, require a close through the opposite inside-bar boundary within the confirmation window.',
        'https://www.chesler.us/resources/articles/TechAnalyst_Nov04.pdf'),
    'anchored_volume_reclaim': ('Anchored volume-weighted price reclaim','Volume',20,0,
        'Anchor the daily volume-weighted typical price to the highest-volume completed session in the lookback and trade crossings of the same anchor.',
        'https://www.tradingview.com/support/solutions/43000652199-vwap-auto-anchored/'),
    'full_gap_persistence': ('Full-gap persistence','Price action',5,0,
        'Enter after a bullish gap above the previous high survives the full session. Exit when the close fills the gap or the holding window expires.',
        'https://pmc.ncbi.nlm.nih.gov/articles/PMC10017064/'),
    'daily_weekly_rsi_agreement': ('Daily and weekly RSI agreement','Momentum',30,70,
        'Require completed weekly RSI above daily RSI, both above threshold, with the moving averages aligned. Exit below 98% of SMA(10).',
        'https://github.com/kernc/backtesting.py/blob/master/doc/examples/Multiple%20Time%20Frames.py'),
    'preholiday_exposure': ('Preholiday session exposure','Seasonal',2,0,
        'Schedule ownership from the open before a known weekday exchange holiday until the next available open.',
        'https://doi.org/10.1111/j.1540-6261.1990.tb03731.x'),
    'november_may_seasonal': ('November to May exposure','Seasonal',2,0,
        'Enter at the first regular November open and exit at the first regular May open.',
        'https://github.com/fja05680/pinkfish/tree/master/examples/strategies/sell-in-may'),
    'mass_index_reversal': ('Mass Index reversal','Volatility',25,27,
        'Arm on a high range-ratio reading. On its contraction below the release level, trade a reversal of the prevailing price trend.',
        'https://store.traders.com/v10939tradti.html'),
    'synthetic_volatility_recovery': ('Synthetic volatility recovery','Volatility',22,95,
        'After a peak-to-low volatility spike, enter when the measure falls through the prior trailing percentile and exit after five sessions.',
        'https://www.x-trader.net/wp-content/uploads/2022/01/VIXFix.pdf'),
}

FIXED_LOOKBACK_RULES = frozenset({'percentage_reversal_filter','negative_volume_regime','two_day_false_break',
                                  'preholiday_exposure','november_may_seasonal'})


@lru_cache(maxsize=24)
def _month_ends(year):
    from pandas_market_calendars import get_calendar
    days=get_calendar('NYSE').valid_days(f'{year}-01-01',f'{year}-12-31').tz_localize(None)
    return set(pd.Series(days,index=days).groupby(days.month).last().dt.date)


@lru_cache(maxsize=24)
def _week_ends(year):
    from pandas_market_calendars import get_calendar
    days=get_calendar('NYSE').valid_days(f'{year-1}-12-26',f'{year+1}-01-07').tz_localize(None)
    return set(pd.Series(days,index=days).groupby(days.to_period('W-FRI')).last().dt.date)


@lru_cache(maxsize=24)
def _scheduled_sessions(year):
    from pandas_market_calendars import get_calendar
    calendar=get_calendar('NYSE')
    start,end=f'{year-1}-12-15',f'{year+1}-01-15'
    days=calendar.valid_days(start,end).tz_localize(None)
    next_session=dict(zip(days[:-1],days[1:]))
    closures=set(calendar.regular_holidays.holidays(start,end))
    preholiday={day for day,following in next_session.items()
                if any(closed in closures for closed in pd.bdate_range(day,following,inclusive='neither'))}
    return {
        'preholiday_exposure':({day.date() for day,next_day in next_session.items() if next_day in preholiday},
                               {day.date() for day in preholiday}),
        'november_may_seasonal':({day.date() for day,next_day in next_session.items() if day.month!=11 and next_day.month==11},
                                 {day.date() for day,next_day in next_session.items() if day.month!=5 and next_day.month==5}),
    }


def daily_signal(bars,rule):
    name,length=rule.indicator,rule.length
    close=bars['close'].astype(float)
    neutral=pd.Series(0,index=close.index,dtype='int8')
    if name=='double_seven_pullback':
        entry=(close>close.rolling(200).mean()) & (close==close.rolling(length).min())
        exit=close==close.rolling(length).max()
    elif name=='displaced_ma_ribbon':
        delay=int(rule.level)
        if delay<1 or delay!=rule.level:return neutral
        mean=close.rolling(length).mean()
        steps=pd.concat([mean.shift(delay*i) for i in range(1,7)],axis=1)
        differences=steps.diff(axis=1).iloc[:,1:]
        entry=differences.lt(0).all(axis=1)
        exit=differences.gt(0).all(axis=1)
    elif name=='monthly_sma_timing':
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        last=close[[d.date() in _month_ends(d.year) for d in dates]]
        average=last.rolling(length).mean()
        entry=(last>average).reindex(close.index,fill_value=False)
        exit=(last<average).reindex(close.index,fill_value=False)
    elif name=='percentage_reversal_filter':
        threshold=rule.level/100
        if not 0<threshold<1 or close.empty:return neutral
        active=False
        extreme=close.iloc[0]
        for i,price in enumerate(close):
            extreme=max(extreme,price) if active else min(extreme,price)
            if (active and price<=extreme*(1-threshold)) or (not active and price>=extreme*(1+threshold)):
                active=not active
                extreme=price
            neutral.iat[i]=1 if active else -1
        return neutral
    elif name=='wave_trend_turn':
        typical=(bars.high+bars.low+close)/3
        mean=typical.ewm(span=10,adjust=False,min_periods=10).mean()
        deviation=(typical-mean).abs().ewm(span=10,adjust=False,min_periods=10).mean()
        osc=((typical-mean)/(.015*deviation.replace(0,np.nan))).ewm(span=length,adjust=False,min_periods=length).mean()
        signal=osc.rolling(4).mean()
        entry=(osc.shift(1)<=signal.shift(1)) & (osc>signal) & (osc<-rule.level)
        exit=(osc.shift(1)>=signal.shift(1)) & (osc<signal) & (osc>rule.level)
    elif name=='chandelier_close_flip':
        from pandas_ta_classic import atr
        spread=atr(bars.high,bars.low,close,length=length,talib=False)
        if spread is None:return neutral
        floor=close.rolling(length).max()-rule.level*spread
        ceiling=close.rolling(length).min()+rule.level*spread
        last_low=last_high=None
        active=False
        previous=None
        for i,(price,low,high) in enumerate(zip(close,floor,ceiling)):
            if not isfinite(low) or not isfinite(high):continue
            if last_low is not None:
                if price>last_high:active=True
                elif price<last_low:active=False
                if previous>last_low:low=max(low,last_low)
                if previous<last_high:high=min(high,last_high)
            last_low,last_high,previous=low,high,price
            neutral.iat[i]=1 if active else -1
        return neutral
    elif name=='compressed_channel_break':
        high=close.rolling(length).max().shift(1)
        low=close.rolling(length).min().shift(1)
        entry=((high/low-1)*100<=rule.level) & (close>high)
        exit=close<low
    elif name=='rsi_pivot_divergence':
        from pandas_ta_classic import rsi
        width=int(rule.level)
        if width<1 or width!=rule.level or len(close)<max(2*width+1,length+1):
            return neutral
        osc=rsi(close,length=length,talib=False)
        if osc is None:return neutral
        previous_low=previous_high=None
        low,high=bars.low.to_numpy(),bars.high.to_numpy()
        for i in range(2*width,len(close)):
            pivot=i-width
            reading=osc.iloc[pivot]
            if not isfinite(reading):continue
            if low[pivot]<min(low[i-2*width:pivot].min(),low[pivot+1:i+1].min()):
                if previous_low:
                    earlier,price,previous_rsi=previous_low
                    if 10<=pivot-earlier<=100 and low[pivot]<price and reading>previous_rsi:neutral.iat[i]=1
                previous_low=pivot,low[pivot],reading
            if high[pivot]>max(high[i-2*width:pivot].max(),high[pivot+1:i+1].max()):
                if previous_high:
                    earlier,price,previous_rsi=previous_high
                    if 10<=pivot-earlier<=100 and high[pivot]>price and reading<previous_rsi:neutral.iat[i]=-1
                previous_high=pivot,high[pivot],reading
        return neutral
    elif name=='negative_volume_regime':
        # The typed lookback is 2–120. Pin the reference's long default inside
        # this rule rather than advertising the unrelated generic length field.
        change=close.pct_change(fill_method=None).where(bars.volume<bars.volume.shift(1),0.)
        nvi=(1+change).cumprod()
        average=nvi.ewm(span=255,adjust=False,min_periods=255).mean()
        entry=nvi>average
        exit=nvi<average
    elif name=='ease_of_movement_zero':
        midpoint=(bars.high+bars.low)/2
        ease=(midpoint.diff()*(bars.high-bars.low)/bars.volume.replace(0,np.nan)).rolling(length).mean()
        entry=(ease.shift(1)<=0)&(ease>0)
        exit=(ease.shift(1)>=0)&(ease<0)
    elif name=='two_day_false_break':
        prior_close=close.shift(1)
        entry=(prior_close<bars.low.shift(2))&(close>bars.high.shift(1))
        exit=(prior_close>bars.high.shift(2))&(close<bars.low.shift(1))
    elif name=='confirmed_hikkake':
        pending=None
        high,low=bars.high.to_numpy(),bars.low.to_numpy()
        for i in range(2,len(close)):
            if pending:
                expires,side,bound=pending
                if i>expires:
                    pending=None
                elif side*(close.iat[i]-bound)>0:
                    neutral.iat[i]=side
                    pending=None
            if high[i-1]<high[i-2] and low[i-1]>low[i-2]:
                if high[i]<high[i-1] and low[i]<low[i-1]:
                    pending=i+length,1,high[i-1]
                elif high[i]>high[i-1] and low[i]>low[i-1]:
                    pending=i+length,-1,low[i-1]
        return neutral
    elif name=='anchored_volume_reclaim':
        volume=bars.volume.to_numpy(dtype=float)
        typical=(bars.high+bars.low+close).to_numpy(dtype=float)/3
        weight=np.r_[0.,np.cumsum(volume)]
        turnover=np.r_[0.,np.cumsum(typical*volume)]
        previous=None
        for i in range(length-1,len(close)):
            start=i-length+1
            anchor=start+int(np.argmax(volume[start:i+1]))
            total=weight[i+1]-weight[anchor]
            if total<=0:
                previous=None
                continue
            distance=close.iat[i]-(turnover[i+1]-turnover[anchor])/total
            if previous and previous[0]==anchor:
                if previous[1]<=0<distance:neutral.iat[i]=1
                elif previous[1]>=0>distance:neutral.iat[i]=-1
            previous=anchor,distance
        return neutral
    elif name=='full_gap_persistence':
        prior=bars.high.shift(1)
        opens=(bars.open>prior)&(bars.low>prior)&(close>bars.open)
        gap=None
        for i,price in enumerate(close):
            if gap:
                started,level=gap
                if price<=level or i-started>=length:
                    neutral.iat[i]=-1
                    gap=None
            elif opens.iat[i]:
                gap=i,prior.iat[i]
                neutral.iat[i]=1
        return neutral
    elif name=='daily_weekly_rsi_agreement':
        from pandas_ta_classic import rsi
        if not isinstance(close.index,pd.DatetimeIndex):
            return neutral
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        weekly=close[[d.date() in _week_ends(d.year) for d in dates]]
        if len(weekly)<=length:
            return neutral
        weekly_rsi=rsi(weekly,length=length,talib=False).reindex(close.index).ffill()
        daily_rsi=rsi(close,length=length,talib=False)
        short,medium,long,slow=(close.rolling(n).mean() for n in (10,20,50,100))
        entry=(weekly_rsi>daily_rsi)&(daily_rsi>rule.level)&(close>short)&(short>medium)&(medium>long)&(long>slow)
        exit=close<.98*short
    elif name in ('preholiday_exposure','november_may_seasonal'):
        if not isinstance(close.index,pd.DatetimeIndex):
            return neutral
        dates=close.index.tz_convert('America/New_York') if close.index.tz is not None else close.index
        entry=np.array([day.date() in _scheduled_sessions(day.year)[name][0] for day in dates])
        exit=np.array([day.date() in _scheduled_sessions(day.year)[name][1] for day in dates])
        return pd.Series(np.select([exit,entry],[-1,1],default=0),index=close.index)
    elif name=='mass_index_reversal':
        height=(bars.high-bars.low).ewm(span=9,adjust=False,min_periods=9).mean()
        ratio=height/height.ewm(span=9,adjust=False,min_periods=9).mean().replace(0,np.nan)
        mass=ratio.rolling(length).sum()
        trend=close.ewm(span=9,adjust=False,min_periods=9).mean()
        armed=False
        for i,value in enumerate(mass):
            if value>=rule.level:
                armed=True
            elif armed and value<rule.level-.5:
                neutral.iat[i]=1 if close.iat[i]<trend.iat[i] else -1
                armed=False
        return neutral
    elif name=='synthetic_volatility_recovery':
        if not 0<rule.level<100:
            return neutral
        maximum=close.rolling(length).max()
        volatility=100*(maximum-bars.low)/maximum
        ceiling=volatility.rolling(100).quantile(rule.level/100).shift(1)
        recovery=(volatility.shift(1)>=ceiling.shift(1))&(volatility<ceiling)
        close_after=None
        for i,signal in enumerate(recovery):
            if i==close_after:
                neutral.iat[i]=-1
                close_after=None
            elif close_after is None and signal:
                neutral.iat[i]=1
                close_after=i+5
        return neutral
    else:
        raise ValueError('Unknown daily strategy rule: '+name)
    return pd.Series(np.select([exit.fillna(False),entry.fillna(False)],[-1,1],default=0),index=close.index)
