# Entity: Trading
# Relationship: Registers independent intraday research strategies and derives entry and exit decisions from completed market observations.
from collections import defaultdict, deque
from datetime import datetime
from decimal import Decimal
from statistics import fmean
from zoneinfo import ZoneInfo


NY = ZoneInfo('America/New_York')
NATIVE_INTRADAY_BOTS = {
    'noise_area_momentum': dict(name='Noise Area Momentum',
        source='https://github.com/PazSheimy/spy-intraday-momentum-oos/blob/main/src/zarattini_intraday_momentum.py',
        rules='Half-hour mandate outside the prior-14-session same-slot noise envelope and same-side VWAP.',
        openingMinutes=30, repeated=True,
        adaptation='Five-minute HLC3 VWAP, long-only cash sizing in place of bidirectional volatility targeting up to 4x.'),
    'vwap_trend': dict(name='VWAP Trend',
        source='https://concretumgroup.com/wp-content/uploads/2026/02/Volume-Weighted-Average-Price.pdf',
        rules='Hold on the price side of session VWAP, reevaluate after every completed candle, flatten at expiry.',
        openingMinutes=5, repeated=True,
        adaptation='Five-minute HLC3 VWAP, long-only exits to cash when below VWAP.'),
    'opening_gap_reversal': dict(name='Opening Gap Reversal',
        source='https://www.quantconnect.com/forum/discussion/19075/mind-the-gap-an-intraday-reversal-strategy-using-gap-downs-and-atr/',
        rules='Long after an observed drop of at least 1.2 times simple ATR(14) from the prior close when price exceeds $10 and SMA100. Exit at 09:45.',
        openingMinutes=5, repeated=False,
        adaptation='Fixed ETF accounts replace cross-sectional top-five selection. First completed five-minute quote and 09:35 fill replace the 09:32 evaluation and fill.'),
    'opening_gap_fade': dict(name='Opening Gap Fade',
        source='https://github.com/nupursol/spy-gap-fade/blob/592f06e6cb29d4fadbf321c03491d6014d1073aa/main.py',
        rules='Prior range at least 1% of close and an opening gap of at least 0.5% of close beyond prior extremes. Prior SMA200 qualifies side. Stop 0.5%, target 1.5%.',
        openingMinutes=5, repeated=False,
        adaptation='Independent rule implementation from public documentation. Five-minute orders, next bar entry, long-only, cash-sizing and common costs.'),
    'opening_gap_continuation': dict(name='Opening Gap Continuation',
        source='https://pmc.ncbi.nlm.nih.gov/articles/PMC10017064/#Sec3',
        rules='Long the full positive gap when the observed open exceeds the prior session high, then close at expiry.',
        openingMinutes=5, repeated=False,
        adaptation='The paper’s full positive-gap rule on ETFs, first subsequent five-minute open and common broker costs.'),
    'opening_session_momentum': dict(name='Opening Session Momentum',
        source='https://www.sciencedirect.com/science/article/pii/S0304405X18301351',
        rules='Trade the last half hour in the direction from the prior close to the end of the first half hour.',
        openingMinutes=30, repeated=False,
        adaptation='Long-only, five-minute bars, shortened sessions use the exchange close for the entry clock.')
}

REGISTERED_ORB_NAMES = {'bateman':'Bateman ORB', 'saarva':'Saarva ORB',
                        'ascendro':'Ascendro break and retest', 'pderer':'Pderer ORB',
                        'brusco':'Brusco opening bias'}

# Native source definitions remain discoverable when the required upstream runtime,
# watchlist or instrument observations are absent from the local execution library.
_ATO = 'https://github.com/Baseelsalah/atobot/blob/main/src/strategies/'
_LONDARTH = 'https://github.com/Londarth/scalp-bot/blob/d358ce7d378c7a0fad31decf78e6269dfa3324b9/scripts/'
SOURCE_NATIVE_SCALP_BOTS = {
    'atobot_vwap_scalp': dict(name='AtoBot VWAP Scalp', source=_ATO+'vwap_strategy.py',
        rules='Trade signed deviation from HLC3 volume-weighted VWAP after 35 five-minute bars and source confluence. Profitable VWAP return, configured target, ATR loss limit and optional trailing protection.',
        nativeTimeframe='5Min', holdingDuration='Intraday', license='MIT declared in pyproject.toml and README',
        status='unavailable', unavailableReason='Native AtoBot confluence, risk and exchange runtime is not installed.'),
    'atobot_ema_pullback': dict(name='AtoBot EMA Pullback', source=_ATO+'ema_pullback_strategy.py',
        rules='Long above EMA50 with EMA9 above EMA21, pullback into the fast-EMA band, RSI14 in the configured pullback range and confirming relative volume. Trail, loss limit, profit target and RSI exhaustion exit.',
        nativeTimeframe='5Min', holdingDuration='Intraday', license='MIT declared in pyproject.toml and README',
        status='unavailable', unavailableReason='Native AtoBot strategy settings, risk and exchange runtime are not installed.'),
    'atobot_momentum': dict(name='AtoBot Momentum', source=_ATO+'momentum_strategy.py',
        rules='RSI extreme or crossing back from it, relative volume and aligned MACD. Configured target, loss limit, trailing protection and opposite momentum exit.',
        nativeTimeframe='5Min', holdingDuration='Intraday', license='MIT declared in pyproject.toml and README',
        status='unavailable', unavailableReason='Native AtoBot strategy settings, risk and exchange runtime are not installed.'),
    'londarth_touch_turn': dict(name='Londarth Touch & Turn', source=_LONDARTH+'touch-turn-bot.js',
        rules='Scanner-selected opening range. Resting long limit at its low after a red range or short at its high after a green range. Default target 0.618 of range and stop half the target distance.',
        nativeTimeframe='5Min, first three candles for the 15-minute opening range', holdingDuration='Morning, hard exit 11:30 ET',
        license='MIT', status='unavailable', unavailableReason='Pinned pre-Helios native scanner, watchlist and execution runtime are not installed.'),
    'londarth_pivot_revert': dict(name='Londarth Pivot Revert', source=_LONDARTH+'pivot-revert-bot.js',
        rules='Trade a wick rejection at prior-session S1/R1, target the central pivot, protect beyond the rejected level by the configured daily ATR distance and require the source reward/risk.',
        nativeTimeframe='5Min and prior daily pivots', holdingDuration='Morning intraday',
        license='MIT', status='unavailable', unavailableReason='Pinned pre-Helios native scanner and execution runtime are not installed.'),
}

_SESSION_SOURCE = 'https://github.com/solste7en/strategy-research/blob/7dae4258cf1c7859ce11d0ae57b36e2bb70557b5/strategy/strategies/'
SESSION_RESEARCH_BOTS = {
    'session_sweep_fvg': dict(name='Prior-day sweep and fair-value-gap inversion',
        source='https://github.com/donatov/trading-strategy-backtester/blob/d13b20f2298239d7a841b62f42e13ba4d77644d3/engine.py',
        nativeTimeframe='30Min',holdingDuration='Intraday; prior-day range sweep and a 2R target, flat at session end',
        rules='A sweep of yesterday’s high/low and inversion of a three-candle fair-value gap formed in the preceding six bars. Stop 5 bp beyond the swept extreme. First eligible setup.',
        license='No repository license grant identified; independent rule implementation',status='source_rule_available'),
    'session_volume_surge': dict(name='Volume Surge Momentum',source=_SESSION_SOURCE+'volume_surge_momentum.py',
        nativeTimeframe='5Min',holdingDuration='30 minutes; source session hard limit 15:50 ET',
        rules='The first completed candle with volume at least 3 times the preceding six-bar mean and a move of at least 30 bp. Source symmetric configuration, entry at next open.',
        license='No repository license grant identified; independent rule implementation',status='source_rule_available'),
    'session_mfi_divergence': dict(name='Money Flow Index Divergence',source=_SESSION_SOURCE+'mfi_divergence.py',
        nativeTimeframe='5Min',holdingDuration='MFI crosses 50, 30 minutes, or source session hard limit 15:50 ET',
        rules='MFI14 diverges from a fresh 12-bar price extreme in the 20/80 zone. First symmetric source signal, next open entry.',
        license='No repository license grant identified; independent rule implementation',status='source_rule_available'),
}


def session_strategy_evidence(bars, previous=None):
    """Project the first attributable native event on each clock, using only completed regular bars."""
    from datetime import timedelta
    results={name:dict(status='no observed signal',side=0,nativeTimeframe=definition['nativeTimeframe'])
             for name,definition in SESSION_RESEARCH_BOTS.items()}
    mfi=[]; positive=deque(maxlen=14);negative=deque(maxlen=14); prior_typical=None
    half=[]
    for i,b in enumerate(bars):
        typical=(b['high']+b['low']+b['close'])/3
        money=typical*b['volume']
        positive.append(money if prior_typical is not None and typical>prior_typical else 0.)
        negative.append(money if prior_typical is not None and typical<prior_typical else 0.)
        prior_typical=typical
        total=sum(positive)+sum(negative)
        mfi.append(100*sum(positive)/total if i>=13 and total else None)
        known=datetime.fromisoformat(b['availableAfter']).astimezone(NY)
        if known.hour*60+known.minute>=950:continue
        vsm=results['session_volume_surge']
        if not vsm['side'] and i>=6:
            volume=fmean(r['volume'] for r in bars[i-6:i])
            # Compare decimal prices so an exact 30 bp body is not rounded below the threshold.
            opening=Decimal(str(b['open']))
            change=(Decimal(str(b['close']))-opening)*10000/opening
            if volume>0 and b['volume']>=3*volume and abs(change)>=30:
                vsm.update(status='signal',side=_sign(change),knownAt=known.isoformat(),holdMinutes=30,
                           relativeVolume=b['volume']/volume,bodyBps=float(change))
        divergence=results['session_mfi_divergence']
        if not divergence['side'] and i>=26 and mfi[i] is not None:
            for side,edge,choose,extreme in ((1,'low',min,mfi[i]<=20),(-1,'high',max,mfi[i]>=80)):
                index=choose(range(i-12,i),key=lambda j:bars[j][edge])
                if extreme and mfi[index] is not None and side*(b[edge]-bars[index][edge])<0 and side*(mfi[i]-mfi[index])>0:
                    divergence.update(status='signal',side=side,knownAt=known.isoformat(),holdMinutes=30,mfi=mfi[i],
                                      referenceMfi=mfi[index],referenceLevel=bars[index][edge])
        if (i+1)%6==0:
            subset=bars[i-5:i+1]
            stamps=[datetime.fromisoformat(r['timestamp']) for r in subset]
            if all(t==stamps[0]+timedelta(minutes=5*n) for n,t in enumerate(stamps)):
                half.append(dict(open=subset[0]['open'],high=max(r['high'] for r in subset),low=min(r['low'] for r in subset),
                                 close=b['close'],knownAt=known.isoformat(),timestamp=stamps[0]))
    signal=results['session_sweep_fvg']
    if previous:
        high,low=previous['high'],previous['low']
        swept_high,swept_low=None,None
        gaps=[]
        for i in range(2,len(half)):
            b=half[i]; two=half[i-2]
            if b['timestamp'].astimezone(NY).hour*60+b['timestamp'].astimezone(NY).minute>870:break
            if b['high']>high:swept_high=max(b['high'],swept_high or b['high'])
            if b['low']<low:swept_low=min(b['low'],swept_low or b['low'])
            if b['low']>two['high']:gaps.append((i,-1,two['high']))
            elif b['high']<two['low']:gaps.append((i,1,two['low']))
            for formed,side,level in gaps:
                extreme=swept_low if side>0 else swept_high
                if i-formed<=6 and extreme is not None and side*(b['close']-level)>0:
                    stop=extreme*(1-.0005*side)
                    risk=side*(b['close']-stop)
                    if risk>0:
                        signal.update(status='signal',side=side,knownAt=b['knownAt'],referenceLevel=level,
                                      signalClose=b['close'],stop=stop,target=b['close']+2*side*risk)
                        break
            if signal['side']:break
    for name,reading in results.items():
        if not reading['side']:continue
        known=datetime.fromisoformat(reading['knownAt'])
        side=reading['side']
        for index,bar in enumerate(bars):
            at=datetime.fromisoformat(bar['timestamp']).astimezone(NY)
            if at<known:continue
            reason=None
            if name=='session_sweep_fvg':
                if (bar['low']<=reading['stop'] if side>0 else bar['high']>=reading['stop']):reason='stop'
                elif (bar['high']>=reading['target'] if side>0 else bar['low']<=reading['target']):reason='target'
            else:
                if name=='session_mfi_divergence' and mfi[index] is not None and side*(mfi[index]-50)>=0:
                    reason='MFI midpoint'
                elif at>=known+timedelta(minutes=reading['holdMinutes']) or at.hour*60+at.minute>=950:
                    reason='native time exit'
            if reason:
                reading.update(exitKnownAt=bar['availableAfter'],exitCondition=reason)
                break
    return results


SCALP_RESEARCH_BOTS = {
    'scalp_vwap_ema_pullback': dict(name='Scalp · VWAP / EMA Pullback',
        source='https://github.com/amitaucs/trading_backtest_codex',
        rules='Rising EMA20 above session VWAP. Arm the first bullish pullback recovery and enter on a later confirmed break.',
        openingMinutes=30, repeated=False, adaptation='Five-minute US equities, long-only, pullback stop, 1.5R target and morning window.'),
    'scalp_orb_vwap_retest': dict(name='Scalp · ORB VWAP Retest',
        source='https://github.com/Millian32/TRADE-VWAP-ORB-Pullback',
        rules='Break the opening range, then retest session VWAP and close back above it and EMA9.',
        openingMinutes=30, repeated=False, adaptation='Five-minute US equities, long-only, one ATR stop and 1.5 ATR target.'),
    'scalp_bollinger_reversion': dict(name='Scalp · Bollinger Reversion',
        source='https://github.com/freqtrade/freqtrade-strategies/blob/main/user_data/strategies/berlinguyinca/ClucMay72018.py',
        rules='Deep lower-band dip below EMA50. The Bollinger midpoint is the mean-reversion exit.',
        openingMinutes=30, repeated=False, adaptation='Independent US-equities implementation with a five-minute ATR stop and fixed morning window.'),
    'scalp_macd_band_momentum': dict(name='Scalp · MACD Band Momentum',
        source='https://github.com/freqtrade/freqtrade-strategies/blob/main/user_data/strategies/berlinguyinca/Simple.py',
        rules='Positive MACD above signal, a rising upper Bollinger Band and RSI7 above 70. Exit on extreme RSI or momentum failure.',
        openingMinutes=30, repeated=False, adaptation='Independent US-equities implementation with an ATR bracket and fixed morning window.'),
}
NATIVE_INTRADAY_BOTS.update(SCALP_RESEARCH_BOTS)


def _sign(value):
    return (value > 0) - (value < 0)


def _daily_context(daily):
    closes = deque(maxlen=200)
    true_ranges = deque(maxlen=14)
    previous = None
    for candle in daily:
        yield candle['session'], previous, fmean(true_ranges) if len(true_ranges)==14 else None, \
            fmean(list(closes)[-100:]) if len(closes)>=100 else None, \
            fmean(closes) if len(closes)==200 else None
        tr = candle['high']-candle['low']
        if previous:
            tr=max(tr, abs(candle['high']-previous['close']), abs(candle['low']-previous['close']))
        true_ranges.append(tr)
        closes.append(candle['close'])
        previous=candle


def _market_entry(stamp, side, *, stop=None, target=None, **evidence):
    return dict(side=side, kind='market', stop=stop, target=target,
                knownAt=stamp.isoformat(), until=stamp.isoformat(), **evidence)


def _scalp_indicator_rows(days):
    import pandas as pd

    frame=pd.DataFrame([bar for _,info in sorted(days.items()) for bar in info['bars']])
    if not len(frame):
        return {}
    price=frame['close']
    shift=price.shift()
    delta=price.diff()
    gains=delta.clip(lower=0).ewm(alpha=1/7,adjust=False,min_periods=7).mean()
    losses=(-delta.clip(upper=0)).ewm(alpha=1/7,adjust=False,min_periods=7).mean()
    macd=price.ewm(span=12,adjust=False).mean()-price.ewm(span=26,adjust=False).mean()
    typical=(frame.high+frame.low+price)/3
    width=typical.rolling(20).std(ddof=0)
    high_band=price.rolling(12).mean()+2*price.rolling(12).std(ddof=0)
    tr=pd.concat([frame.high-frame.low,(frame.high-shift).abs(),(frame.low-shift).abs()],axis=1).max(axis=1)
    frame=frame.assign(ema9=price.ewm(span=9,adjust=False,min_periods=9).mean(),
        ema20=price.ewm(span=20,adjust=False,min_periods=20).mean(),
        ema50=price.ewm(span=50,adjust=False,min_periods=50).mean(),
        lower=typical.rolling(20).mean()-2*width,middle=typical.rolling(20).mean(),upper=high_band,
        macd=macd,signal=macd.ewm(span=9,adjust=False).mean(),rsi=100*gains/(gains+losses),
        volumeMean=frame.volume.shift().rolling(30).mean(),atr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean())
    return {row['timestamp']:row for row in frame.to_dict('records')}


def _scalp_orders(rows,times,indicators,entries,targets):
    opening_high=max(bar['high'] for bar in rows[:3])
    notional=volume=0.
    broke=False
    traded_above=False
    pullback_low=armed=None
    used=set()
    deadline=min(12,len(rows)-1)
    for i,bar in enumerate(rows[:deadline]):
        read=indicators[bar['timestamp']]
        prior=indicators[rows[i-1]['timestamp']] if i else read
        notional+=(bar['high']+bar['low']+bar['close'])/3*bar['volume']
        volume+=bar['volume']
        if not volume:
            continue
        vwap=notional/volume
        matching={}
        if i+1>=3 and bar['close']>opening_high:
            broke=True
        if broke and bar['low']<=vwap<bar['close'] and bar['close']>read['ema9']:
            matching['scalp_orb_vwap_retest']=None
        if read['ema20']>vwap and read['ema20']>prior['ema20']:
            if armed is not None and i>armed[0] and bar['high']>armed[1] and bar['close']>vwap:
                matching['scalp_vwap_ema_pullback']=armed[2]
            if traded_above and bar['low']<=read['ema20'] and armed is None:
                pullback_low=bar['low'] if pullback_low is None else min(pullback_low,bar['low'])
            if pullback_low is not None and bar['close']>max(bar['open'],read['ema20']) and armed is None:
                armed=(i,bar['high'],pullback_low)
            traded_above=traded_above or bar['close']>read['ema20']
        elif armed is None:
            traded_above=False
            pullback_low=None
        if (bar['close']<min(read['ema50'],.985*read['lower']) and bar['volume']<20*read['volumeMean']):
            matching['scalp_bollinger_reversion']=None
        if read['macd']>max(0.,read['signal']) and read['upper']>prior['upper'] and 70<read['rsi']<=80:
            matching['scalp_macd_band_momentum']=None
        if bar['close']>read['middle']:
            targets.setdefault(times[i+1],{})['scalp_bollinger_reversion']=0
        if read['rsi']>80 or read['macd']<read['signal']:
            targets.setdefault(times[i+1],{})['scalp_macd_band_momentum']=0
        if not 6<=i+1<deadline or not 0<read['atr']:
            continue
        entry=rows[i+1]['open']
        for bot,protection in matching.items():
            if bot in used:
                continue
            stop=entry-read['atr'] if protection is None else protection
            if not 0<stop<entry:
                continue
            target=entry+1.5*(entry-stop)
            entries[bot].append((times[i+1],_market_entry(times[i+1],1,stop=stop,target=target,reference=vwap)))
            targets.setdefault(times[min(i+7,deadline)],{})[bot]=0
            used.add(bot)


def intraday_research_signals(days, daily, first, last, *, include_scalpers=False):
    """Yield actual session bars with orders for the next tradable timestamp."""
    context = {d:(prior,atr,sma100,sma200) for d,prior,atr,sma100,sma200 in _daily_context(daily)}
    scalp_indicators = _scalp_indicator_rows(days) if include_scalpers else {}
    slot_returns = defaultdict(lambda:deque(maxlen=14))
    for day, info in sorted(days.items()):
        rows=info['bars']
        opening=rows[0]['open']
        times=[datetime.fromisoformat(row['timestamp']).astimezone(NY) for row in rows]
        moves=[abs(row['close']/opening-1) for row in rows]
        if first<=day<=last:
            prior,atr,sma100,sma200=context[day]
            entries=defaultdict(list)
            targets={}
            # Scheduled momentum mandates are known from the preceding completed bar.
            price_volume=volume=0.
            vwap_side=noise_side=0
            for i in range(1,len(rows)):
                bar=rows[i-1]
                price_volume+=(bar['high']+bar['low']+bar['close'])/3*bar['volume']
                volume+=bar['volume']
                if not volume:
                    continue
                vwap=price_volume/volume
                stamp=times[i]
                selected=_sign(bar['close']-vwap)
                targets.setdefault(stamp,{})['vwap_trend']=selected
                if selected and selected!=vwap_side:
                    entries['vwap_trend'].append((stamp,_market_entry(stamp,selected,reference=vwap)))
                vwap_side=selected
                slot=times[i-1].time()
                history=slot_returns[slot]
                if stamp.minute not in (0,30) or len(history)<13 or prior is None:
                    continue
                sigma=fmean(history)
                upper=max(opening,prior['close'])*(1+sigma)
                lower=min(opening,prior['close'])*(1-sigma)
                selected=(1 if bar['close']>max(upper,vwap) else -1 if bar['close']<min(lower,vwap) else 0)
                targets[stamp]['noise_area_momentum']=selected
                if selected and selected!=noise_side:
                    entries['noise_area_momentum'].append((stamp,_market_entry(stamp,selected,upper=upper,lower=lower,reference=vwap)))
                noise_side=selected

            if prior is not None:
                after_open=times[1]
                gap=opening-prior['close']
                quote=rows[0]['close']
                if atr and sma100 is not None and quote>max(10,sma100) and prior['close']-quote>=1.2*atr:
                    entries['opening_gap_reversal'].append((after_open,_market_entry(after_open,1,gap=quote-prior['close'],atr14=atr)))
                    targets.setdefault(times[3],{})['opening_gap_reversal']=0
                if sma200 is not None and (prior['high']-prior['low'])/prior['close']>=.01:
                    beyond_low=(prior['low']-opening)/prior['close']
                    beyond_high=(opening-prior['high'])/prior['close']
                    side=(1 if prior['close']>sma200 and beyond_low>=.005 else
                          -1 if prior['close']<=sma200 and beyond_high>=.005 else 0)
                    if side:
                        entries['opening_gap_fade'].append((after_open,_market_entry(after_open,side,
                            stopFraction=.005,targetFraction=.015,gap=gap)))
                if opening>prior['high']:
                    entries['opening_gap_continuation'].append((after_open,_market_entry(after_open,1,gap=gap)))
                side=_sign(rows[5]['close']-prior['close'])
                if side:
                    late=times[-6]
                    entries['opening_session_momentum'].append((late,_market_entry(late,side,
                        earlyReturn=rows[5]['close']/prior['close']-1)))
            if scalp_indicators:
                _scalp_orders(rows,times,scalp_indicators,entries,targets)
            yield day, rows, times, entries, targets, dict(sma100Available=sma100 is not None,sma200Available=sma200 is not None)
        for stamp,move in zip(times,moves,strict=True):
            slot_returns[stamp.time()].append(move)
