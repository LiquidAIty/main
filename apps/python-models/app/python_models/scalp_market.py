# Entity: Trading
# Relationship: Builds causal opening, reversal and rolling Market Memory readings from completed bars for paper assignments.
from collections import defaultdict, deque
from dataclasses import asdict
from datetime import datetime, timedelta
from functools import lru_cache
from math import isfinite
from statistics import fmean

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.managed_scalp import NY
from app.python_models.scalp_conviction import (add_outcome, calibrate, directional_calibration, epoch, managed_indicators, midday_path, opening_conviction,
                                               pullback_evidence, reversal_readings, scalp_statistics)


def _history(symbol, frame, start, end, feed):
    data=get_historical_bars(AlpacaInstrumentRef(symbol),frame,start=start.isoformat(),end=end.isoformat(),feed=feed,limit=1000)
    if data.status!='available' or data.truncated:
        raise ValueError(f'{frame} {data.status}: {data.diagnostics or "incomplete market history"}')
    return [asdict(bar) for bar in data.bars]


def _five_minute_days(symbol, bounds, feed):
    days={}
    dates=list(bounds.index)
    for first in range(0,len(dates),3):
        group=dates[first:first+3]
        raw=_history(symbol,'5Min',bounds.loc[group[0]].market_open,bounds.loc[group[-1]].market_close,feed)
        by_time={epoch(row['timestamp']):row for row in raw}
        for date in group:
            start=int(bounds.loc[date].market_open.timestamp())
            end=int(bounds.loc[date].market_close.timestamp())
            expected=range(start,end,300)
            if any(t not in by_time for t in expected):
                continue
            days[date.strftime('%Y-%m-%d')]=dict(bars=[dict(by_time[t],availableAfter=datetime.fromtimestamp(t+300,NY).isoformat())
                                                       for t in expected])
    return days


def _opening_source_votes(history, current, session, daily):
    """Evaluate available original opening signals using completed bars.

    Calibration targets the direction from the next opening price to the
    session close; it is not the original strategies' stop/target P&L.
    """
    if not current:
        return {}, {}
    direction = lambda bar: int(bar['close'] > bar['open']) - int(bar['close'] < bar['open'])
    def votes_for(day, bars):
        # Each tuple is (vote, index of completed signal candle, native minutes).
        result = {'Brusco Opening Bias': (direction(bars[0]), 0, 5)}
        if len(bars) >= 2:
            top, bottom = bars[0]['high'], bars[0]['low']
            before, latest = bars[-2]['close'], bars[-1]['close']
            result['Existing CountTrader'] = (int(before <= top < latest)
                                             - int(before >= bottom > latest), len(bars)-1, 5)
        prior = [row for row in daily if row['session'] < day]
        if prior:
            prior.sort(key=lambda row: row['session'])
            previous_bar = prior[-1]
            previous_high = previous_bar.get('high')
            previous_close = previous_bar.get('close')
            if (len(bars) >= 6 and isinstance(previous_close, (int, float))
                    and isfinite(previous_close)):
                # The research signal is known after the first half hour;
                # its native trading target is the final half hour, not 10:00.
                delta = bars[5]['close']-previous_close
                result['Opening Session Momentum'] = (int(delta > 0)-int(delta < 0), 5, 30)
            if isinstance(previous_high, (int, float)) and isfinite(previous_high):
                result['Gap Continuation'] = (int(bars[0]['open'] > previous_high), 0, 390)
            # Nupursol's default trend-fade mode uses yesterday's close versus
            # the previous 200-close SMA and its native range/gap thresholds.
            closes = [row.get('close') for row in prior[-200:]]
            previous_low = previous_bar.get('low')
            if (len(closes) == 200 and all(isinstance(value, (int, float)) and isfinite(value) for value in closes)
                    and isinstance(previous_high, (int, float)) and isfinite(previous_high)
                    and isinstance(previous_low, (int, float)) and isfinite(previous_low)
                    and isinstance(previous_close, (int, float)) and isfinite(previous_close) and previous_close > 0):
                trend_up = previous_close > fmean(closes)
                enough_range = (previous_high-previous_low)/previous_close >= .01
                gap_down = (previous_low-bars[0]['open'])/previous_close >= .005
                gap_up = (bars[0]['open']-previous_high)/previous_close >= .005
                result['Gap Fade'] = (int(enough_range and trend_up and gap_down)
                                      - int(enough_range and not trend_up and gap_up), 0, 390)
        # Saarva's default 15-minute opening range and first subsequent
        # completed 15-minute closing breakout, through the source cutoff.
        if len(bars) >= 6:
            high = max(b['high'] for b in bars[:3])
            low = min(b['low'] for b in bars[:3])
            result['Saarva ORB'] = (0, 5, 15)
            for index in range(3, len(bars) - 2, 3):
                opened = datetime.fromisoformat(bars[index]['timestamp']).astimezone(NY)
                if opened.hour * 60 + opened.minute > 11 * 60 + 30:
                    break
                close = bars[index + 2]['close']
                side = int(close > high) - int(close < low)
                if side:
                    result['Saarva ORB'] = (side, index + 2, 15)
                    break
        # Bateman's source uses a 30-minute opening range, at least ten bars,
        # a 0.3% minimum range, and 1.2x same-clock relative volume.
        if len(bars) >= 10:
            result['Bateman ORB'] = (0, 9, 5)
            top = max(row['high'] for row in bars[:6])
            bottom = min(row['low'] for row in bars[:6])
            midpoint = (top+bottom)/2
            if midpoint > 0 and (top-bottom)/midpoint*100 >= .3:
                for index in range(6, len(bars)):
                    opened = datetime.fromisoformat(bars[index]['timestamp']).astimezone(NY)
                    if opened.hour*60+opened.minute > 14*60+30:
                        break
                    same_clock = [history[d]['bars'][index]['volume'] for d in sorted(history)
                                  if d < day and len(history[d]['bars']) > index][-19:]
                    sample = [*same_clock, bars[index]['volume']]
                    if len(sample) < 5:
                        continue
                    relative_volume = bars[index]['volume']/(fmean(sample)+1)
                    side = int(bars[index]['close'] > top)-int(bars[index]['close'] < bottom)
                    if side and relative_volume >= 1.2:
                        result['Bateman ORB'] = (side, max(index, 9), 5)
                        break
        # Original VWAP pullback: completed bar after 10:00, wick through
        # session VWAP, close above it, quiet volume, at most one cross.
        earlier = [row for date in sorted(history) if date < day for row in history[date]['bars']]
        if len(bars) >= 7 and len(earlier) >= 19:
            result['VWAP Reclaim'] = (0, 6, 5)
            prior_volumes = deque((row['volume'] for row in earlier[-19:]), maxlen=20)
            weighted = volume = 0.
            previous_above = None
            crossings = 0
            for index, bar in enumerate(bars):
                prior_volumes.append(bar['volume'])
                volume += bar['volume']
                weighted += bar['volume']*(bar['high']+bar['low']+bar['close'])/3
                if volume <= 0:
                    continue
                vwap = weighted/volume
                above = bar['close'] >= vwap
                if previous_above is not None and above != previous_above:
                    crossings += 1
                previous_above = above
                opened = datetime.fromisoformat(bar['timestamp']).astimezone(NY)
                clock = opened.hour*60+opened.minute
                if (10*60 <= clock < 15*60+45 and len(prior_volumes) == 20
                        and bar['low'] < vwap < bar['close'] and crossings <= 1
                        and bar['volume'] < fmean(prior_volumes)):
                    result['VWAP Reclaim'] = (1, index, 5)
                    break
        # Ascendro's original five-minute scanner: opening-range break,
        # tight lower-volume retest, then a strong higher-volume ignition.
        if len(bars) >= 4:
            result['Ascendro Break and Retest'] = (0, 3, 5)
            scan = bars[:18]  # Source configuration scans the first 90 minutes.
            top, bottom = scan[0]['high'], scan[0]['low']
            for index in range(1, len(scan)-2):
                previous_bar, breakout, retest, ignition = scan[index-1:index+3]
                span = breakout['high']-breakout['low']
                if abs(breakout['close']-breakout['open']) < .6*span:
                    continue
                if breakout['volume'] <= 1.2*fmean(row['volume'] for row in scan[max(0,index-9):index+1]):
                    continue
                up = previous_bar['high'] <= top < breakout['high'] and breakout['close'] > top
                down = previous_bar['low'] >= bottom > breakout['low'] and breakout['close'] < bottom
                near = (up and abs(retest['low']-top) < .1) or (down and abs(retest['high']-bottom) < .1)
                tight = retest['high']-retest['low'] < .5*span and retest['volume'] < breakout['volume']
                strong = abs(ignition['close']-ignition['open']) >= .6*(ignition['high']-ignition['low'])
                renewed = (up and ignition['high'] > retest['high']) or (down and ignition['low'] < retest['low'])
                if near and tight and strong and renewed and ignition['volume'] > retest['volume']:
                    result['Ascendro Break and Retest'] = (1 if up else -1, index+2, 5)
                    break
        return result
    current_signals = votes_for(session, current)
    votes = {name: signal[0] for name, signal in current_signals.items()}
    previous = sorted(history)[-64:]
    if len(previous) != 64:
        return votes, {}
    import pandas_market_calendars as calendars
    schedule = calendars.get_calendar('NYSE').schedule(session, session)
    if schedule.empty or (schedule.iloc[0].market_close-schedule.iloc[0].market_open).total_seconds() != 390*60:
        return votes, {}
    dates = [*previous, session]
    outcomes = {day: {} for day in dates}
    requests = {day: set() for day in dates}
    def key(day, name, signal):
        _, index, timeframe = signal
        elapsed = (index + 1) * 5
        horizon = 30 if name == 'Opening Session Momentum' else 390-elapsed
        return ('opening', name, datetime.fromisoformat(day).weekday(), elapsed, timeframe, horizon)
    requests[session].update(key(session, name, signal) for name, signal in current_signals.items())
    for day in previous:
        bars = history[day]['bars']
        if len(bars) < 2:
            continue
        # Restrict calibration to the same full-session horizon; do not pool
        # a shortened exchange session into a normal-day bin.
        if len(bars) != 78:
            continue
        # Reconstruct each historical vote at the same decision clock. Later
        # bars are used only to resolve the already-issued prediction.
        for name, signal in votes_for(day, bars[:len(current)]).items():
            prediction, index, _ = signal
            if index + 1 >= len(bars):
                continue
            entry = bars[-6]['open'] if name == 'Opening Session Momentum' else bars[index+1]['open']
            actual = int(bars[-1]['close'] > entry) - int(bars[-1]['close'] < entry)
            if prediction and actual:
                add_outcome(outcomes[day], key(day, name, signal), int(prediction == actual))
    weights = calibrate(dates, outcomes, requests, {day: [] for day in dates}, 'boost64', False,
                        (session, session), edge=False).get(session, {})
    def has_comparable_outcome(current_key):
        return any(k[:2] == current_key[:2] and k[3:] == current_key[3:]
                   for day in previous for k in outcomes[day])
    return votes, {name: weights[key(session, name, signal)] for name, signal in current_signals.items()
                   if key(session, name, signal) in weights and has_comparable_outcome(key(session, name, signal))}




def _readings(days, current_memory=None):
    from app.python_models.observed_trend import TrendPair
    from app.python_models.trading_chart_context import opening_memory_levels
    pair, fast, slow=TrendPair(78), TrendPair(9), TrendPair(21)
    indicators=managed_indicators(days)
    readings={}
    rolling=deque(maxlen=30); typical=defaultdict(lambda:deque(maxlen=5))
    prior_day=None
    for day,info in sorted(days.items()):
        per={}
        anchor=None; anchor_notional=anchor_volume=0.
        memory=(current_memory or {}) if day==max(days) else {}
        if prior_day:
            memory=dict(memory,yesterdayHigh=max(b['high'] for b in prior_day),yesterdayLow=min(b['low'] for b in prior_day))
        for i,b in enumerate(info['bars']):
            t=epoch(b['availableAfter'])
            walls=opening_memory_levels(memory,tuple(rolling),(),b['open'],prior_day[-1]['close'] if prior_day else None)
            if anchor is None and len(typical[i])==5 and b['volume']>fmean(typical[i]):
                for side,edge in ((1,'high'),(-1,'low')):
                    wall=walls[edge]['price']
                    if wall is not None and side*(b['close']-wall)>0:
                        anchor=dict(time=t,direction=side,boundary=wall,source=walls[edge]['source'],basis='low' if side>0 else 'high')
                        break
            anchored=None
            if anchor:
                anchor_volume+=b['volume']; anchor_notional+=b[anchor['basis']]*b['volume']
                if anchor_volume:anchored=dict(anchor,value=anchor_notional/anchor_volume)
            trend=pair.observe(b['close'])
            a,z=fast.observe(b['close']), slow.observe(b['close'])
            recent=info['bars'][max(0,i-3):i+1]
            changes=[y['close']-x['close'] for x,y in zip(recent,recent[1:])]
            momentum=0
            if len(changes)==3 and all(x>0 for x in changes) and changes[-1]>fmean(changes[:-1]):momentum=1
            if len(changes)==3 and all(x<0 for x in changes) and changes[-1]<fmean(changes[:-1]):momentum=-1
            per[t]=dict(trendDirection=trend[2] if trend else None,macdDirection=(int(a[0]>z[0])-int(a[0]<z[0])) if a and z else 0,
                        momentumDirection=momentum,eventVwap=anchored,walls=walls,
                        priorClose=prior_day[-1]['close'] if prior_day else None,
                        priorHigh=memory.get('yesterdayHigh'),priorLow=memory.get('yesterdayLow'))
            rolling.append(b);typical[i].append(b['volume'])
        readings[day]=per
        prior_day=info['bars']
    return indicators,readings




@lru_cache(maxsize=12)
def _completed_history(symbol,session,feed):
    import pandas_market_calendars as calendars
    start=datetime.fromisoformat(session).replace(tzinfo=NY)
    schedule=calendars.get_calendar('NYSE').schedule((start-timedelta(days=145)).date(),(start-timedelta(days=1)).date())
    wanted=schedule.tail(80)
    days=_five_minute_days(symbol,wanted,feed)
    latest=[date.strftime('%Y-%m-%d') for date in wanted.index[-64:]]
    if len(latest)!=64 or any(day not in days for day in latest):
        raise ValueError('64 completed regular sessions of five-minute execution bars unavailable on selected feed')
    daily_rows=_history(symbol,'1Day',start-timedelta(days=420),start-timedelta(seconds=1),feed)
    daily=[dict(r,session=r['timestamp'][:10]) for r in daily_rows]
    return days,daily


@lru_cache(maxsize=24)
def _current_bars(symbol,session,slot,feed):
    start=datetime.fromisoformat(session).replace(hour=9,minute=30,tzinfo=NY)
    cutoff=start+timedelta(minutes=slot*5)
    raw=_history(symbol,'5Min',start,cutoff,feed)
    by_time={epoch(b['timestamp']):b for b in raw}
    return [dict(by_time[t],availableAfter=datetime.fromtimestamp(t+300,NY).isoformat()) for t in
            range(int(start.timestamp()),int(cutoff.timestamp()),300) if t in by_time]


@lru_cache(maxsize=12)
def _indicator_history(symbol,session,feed):
    import pandas_market_calendars as calendars
    day=datetime.fromisoformat(session).date()
    schedule=calendars.get_calendar('NYSE').schedule(day-timedelta(days=14),day-timedelta(days=1)).tail(2)
    return _five_minute_days(symbol,schedule,feed)




@lru_cache(maxsize=12)
def _memory(symbol, session, feed, slot=0):
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_chart_context import market_memory, _read_liquidity_source
    if feed!='iex':
        return dict(status='unavailable',reason='a matching structural source has not been supplied for this feed',regions=[])
    cutoff=(datetime.fromisoformat(session).replace(hour=9,minute=30,tzinfo=NY)+timedelta(minutes=5*slot)).isoformat()
    try:
        rows=[series(symbol,frame,cutoff,count=count)['rows'] for frame,count in (('1Day',40),('1Week',10),('1Hour',32))]
        refs=market_memory(*rows,[],cutoff)
        if not refs.get('measurementStart'):
            return refs
        tape=_read_liquidity_source(symbol,feed,refs['measurementStart'],cutoff)
        return market_memory(*rows,tape.get('rows',[]),cutoff)
    except (ValueError,RuntimeError) as exc:
        return dict(status='unavailable',reason=str(exc),regions=[])


def _pressure(memory,completed):
    from app.python_models.trading_chart_context import measure_liquidity_intervals
    regions=[dict(r,side='upper' if r['side']=='middle' else r['side']) for r in memory.get('regions',[])]
    read=measure_liquidity_intervals(completed[-6:],regions,include_visits=True)
    return {r['id']:dict(r,validDirectionalVolume=r['delta'] is not None,marketDirectionalPressure=r['delta']) for r in read['candles']}


def observed_paper_signal(assignment,symbol,now):
    inputs=assignment.get('forecastInputs') or {}
    if not inputs.get('openingKronos') or not inputs.get('directional') or len(inputs.get('envelopes',[]))!=2:
        return dict(openingConviction=dict(qualified=False,status='current native opening forecast vintages unavailable',
                    inputsRequired=['openingKronos','directional','envelopes','count','predictedClose','dailyCutoff']))
    session=now.astimezone(NY).date().isoformat()
    start=now.astimezone(NY).replace(hour=9,minute=30,second=0,microsecond=0)
    slot=min(78,int((now-start).total_seconds()//300))
    if slot<6:
        return dict(openingConviction=dict(qualified=False,status='opening discovery in progress'))
    feed=(inputs.get('feed') or 'iex')
    try:
        history,daily=_completed_history(symbol,session,feed)
        current=_current_bars(symbol,session,slot,feed)
        if len(current)!=slot:
            raise ValueError('current regular session has incomplete five-minute observations')
        packet=_market_packet(symbol,session,slot,feed)
    except (ValueError,ImportError) as failure:
        return dict(openingConviction=dict(qualified=False,status=str(failure)))
    stats,reading,votes,weights,reversals,opening_stats=packet
    memory=_memory(symbol,session,feed,slot)
    stats=scalp_statistics(current,stats,reading,memory,_pressure(memory,current))
    stats['marketMemoryStatus']=memory.get('status','unavailable')
    conviction=opening_conviction(start.timestamp(),epoch(current[-1]['availableAfter']),current,votes=votes,weights=weights,
        count=inputs.get('count'),predicted_close=inputs.get('predictedClose'),daily_cutoff=inputs.get('dailyCutoff'),
        directional=directional_calibration(inputs['directional'],inputs.get('directionalHistory',[]),sorted(history)[-64:],session,
                                            market=history,symbol=symbol),opening_kronos=inputs['openingKronos'],envelopes=inputs['envelopes'],
        statistics=stats,decision_at=now.timestamp())
    evidence=pullback_evidence(current,stats,reversals)
    primary_valid=(conviction['qualified'] and not (max(b['close'] for b in current[-2:])<min(b['low'] for b in current[:6])
                   and current[-1]['close']<stats['vwap'] and (stats.get('macdDirection') or 0)<0))
    return dict(openingConviction=conviction,pullbackEvidence=evidence,scalpStatistics=stats,primaryValid=primary_valid,
                asOf=current[-1]['availableAfter'],slot=slot-5)


def calibrated_session_directions(symbol,session,feed,current_rows,issued_history):
    if not current_rows or not issued_history:return current_rows
    history,_=_completed_history(symbol,session,feed)
    return directional_calibration(current_rows,issued_history,sorted(history)[-64:],session,market=history,symbol=symbol)


@lru_cache(maxsize=24)
def _market_packet(symbol,session,slot,feed):
    history,daily=_completed_history(symbol,session,feed)
    current=_current_bars(symbol,session,slot,feed)
    days={**history,session:dict(bars=current)}
    # Native intraday session context requires the trading date. Only prior-day rows supply prior context.
    daily=[*daily,dict(session=session,open=current[0]['open'],high=max(b['high'] for b in current),
                       low=min(b['low'] for b in current),close=current[-1]['close'],volume=sum(b['volume'] for b in current))]
    market={r['session']:r for r in daily}
    filtered={d:v for d,v in days.items() if d in market}
    indicators,readings=_readings(filtered,_memory(symbol,session,feed,slot))
    at=epoch(current[-1]['availableAfter'])
    opening=epoch(current[5]['availableAfter'])
    past=[(history[d]['bars'],readings[d]) for d in sorted(history)[-64:]]
    models=reversal_readings(past,current,readings[session],start=epoch(current[0]['timestamp']),symbol=symbol)
    opening_stats=scalp_statistics(current[:6],indicators[current[5]['timestamp']],readings[session][opening],{}, {})
    votes,weights=_opening_source_votes(history,current,session,daily)
    return indicators[current[-1]['timestamp']],readings[session][at],votes,weights,models.get(at,{}),opening_stats


def midday_long_signal(assignment,symbol,now):
    from app.python_models.native_intraday_rules import session_strategy_evidence
    inputs=assignment.get('forecastInputs') or {}
    paths=inputs.get('midday') or {}
    start=now.astimezone(NY).replace(hour=9,minute=30,second=0,microsecond=0)
    session=start.date().isoformat(); at=now.timestamp()
    base=dict(qualified=False,primarySide=1,session=session,observedAt=now.isoformat(),materialFailure=False)
    if now<start+timedelta(hours=1):
        return dict(base,status='10:30 half-hour Kronos issuance pending')
    runner=assignment.get('strategy')=='harvest_runner'
    path=midday_path(paths,start.timestamp(),at)
    if not path or inputs.get('scheduledMiddayBlocks',len(path))!=len(path):
        return dict(base,status='single exchange-scheduled half-hour Kronos vintage unavailable')
    window=15 if runner else 30
    source=inputs.get('runnerDirections' if runner else 'middayDirections',[])
    row=next((r for r in path if epoch(r['timestamp'])<=at<epoch(r['availableAfter'])),None)
    expected=(int(start.timestamp())+((int(at)-int(start.timestamp()))//(window*60)+1)*window*60)
    four=next((r for r in reversed(source) if epoch(r['timestamp'])<=at<epoch(r['target']) and
        epoch(r.get('originAt',r['timestamp']))==expected-window*60 and epoch(r['target'])==expected and
        set(r.get('signals',{}))=={'HMM','MLP','GaussianNB','Historical analogue'}),None)
    if runner:
        context=inputs.get('continuation') or {}
        # The 13:30 endpoint is resolved. Only a genuinely unexpired independent forecast can support a new runner.
        row=next((r for r in context.get('forecasts',[]) if context.get('cutoff') and epoch(context['cutoff'])<=at and
                  epoch(r['timestamp'])<=at<epoch(r['availableAfter'])),None)
        if row:
            context_clock='1Hour'
        elif inputs.get('predictedClose') is not None and inputs.get('dailyTarget') and epoch(inputs['dailyTarget'])>at:
            row=dict(close=inputs['predictedClose'],availableAfter=inputs['dailyTarget'])
            context_clock='1Day'
    else:
        context_clock='30Min'
    if not row or not four or not inputs.get('dailyCutoff') or epoch(inputs['dailyCutoff'])>start.timestamp():
        return dict(base,status='matching current native period directions, forecast, or Count unavailable')
    slot=int((now-start).total_seconds()//300)
    feed=inputs.get('feed') or 'iex'
    try:
        completed=_current_bars(symbol,session,slot,feed)
        history=_indicator_history(symbol,session,feed)
        if len(completed)!=slot:
            raise ValueError('genuine regular session bars missing')
        last=completed[-1]
        prior=list(history.values())[-2:]
        ind=managed_indicators({**{f'prior{i}':p for i,p in enumerate(prior)},'zzz':dict(bars=completed)})
        memory=_memory(symbol,session,feed,slot)
        s=scalp_statistics(completed,ind[last['timestamp']],{},memory,_pressure(memory,completed))
        previous=prior[-1]['bars'] if prior else None
        bots=session_strategy_evidence(completed,dict(high=max(b['high'] for b in previous),low=min(b['low'] for b in previous)) if previous else None)
    except (ValueError,ImportError) as exc:
        return dict(base,status=str(exc))
    length=window//5
    settled=slot//length*length
    candles=completed[settled-length:settled]
    if len(candles)!=length:
        return dict(base,status='completed review period unavailable')
    delta=candles[-1]['close']-candles[0]['open']
    support=[r.get('low') for r in memory.get('regions',[]) if r.get('side')=='lower']
    active={name:r for name,r in bots.items() if r['side'] and epoch(r['knownAt'])<=at and not r.get('exitKnownAt')}
    support.extend(r['stop'] for r in active.values() if r['side']==1 and r.get('stop') is not None)
    s['supportLevels']=[v for v in (s['vwap'],s.get('ema9'),s.get('lower'),min(b['low'] for b in candles),*support)
                        if v is not None and v<last['close']]
    count=inputs.get('count')
    close=last['close']; daily=inputs.get('predictedClose')
    weights={n:max(0.,2*a-1) for n,a in (four.get('trailing64Accuracy') or {}).items() if n in four['signals']}
    directional=sum(four['signals'][n]*w for n,w in weights.items()) if weights else sum(four['signals'].values())
    momentum=delta>0 and close>s['vwap'] and s.get('ema9') is not None and close>s['ema9']
    failed=count is not None and count<=0 or (directional<0 and delta<0 and close<s['vwap'])
    profit_room=row['close']-close-.0005*(row['close']+close)
    qualified=bool(count and count>0 and daily is not None and daily>close and profit_room>0 and directional>0 and momentum)
    signal=last; prior=completed[-2]
    if window==15:
        # The runner uses completed fifteen-minute candles between scheduled reviews.
        signal=dict(open=candles[0]['open'],close=candles[-1]['close'],high=max(b['high'] for b in candles),
                    availableAfter=candles[-1]['availableAfter'])
        previous=completed[settled-2*length:settled-length]
        prior=dict(high=max(b['high'] for b in previous))
    body=abs(signal['close']-signal['open'])
    rejection=(signal['high']-max(signal['close'],signal['open'])>max(body,.01) and signal['close']<signal['open'] and
               signal['high']>=prior['high'])
    exhaustion=rejection and (s['directionalVolume']<0 or s.get('liquidityPressure') is not None and s['liquidityPressure']<0
                              or any(r['side']<0 for r in active.values()))
    return dict(base,qualified=qualified,status='qualified' if qualified else 'period forecast and price do not confirm',
                materialFailure=bool(failed),target=datetime.fromtimestamp(expected,NY).isoformat(),reviewMinutes=window,
                forecastIssuedAt=(inputs.get('dailyCutoff') if context_clock=='1Day' else (inputs.get('continuation') or {}).get('cutoff') if runner else paths['cutoff']),
                forecastTimeframe=context_clock,forecastTarget=row['availableAfter'],middayCandleCount=len(path),
                forecastClose=row['close'],directionalVotes=four['signals'],directionalWeights=weights,
                directionalCalibrationSamples=four.get('calibrationSamples',{}),count=count,statistics=s,sessionStrategies=bots,
                exhaustion=dict(confirmed=bool(exhaustion and (profit_room<=0 or directional<=0)),candleRejected=bool(rejection),
                                negativePressure=bool(exhaustion),forecastRoom=profit_room,adverseTouches=int(rejection),
                                observedAt=signal['availableAfter']))
