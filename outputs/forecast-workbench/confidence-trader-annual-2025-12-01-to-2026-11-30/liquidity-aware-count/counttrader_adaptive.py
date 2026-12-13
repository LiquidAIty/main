# Entity: Trading
# Relationship: Binds observed opening votes, their prior-session calibration, native forecast vintages and the saved Count to LumiBot replay.
import csv
import json
import sys
from collections import Counter, defaultdict, deque
from datetime import date, datetime, time
from math import fsum
from pathlib import Path
from statistics import fmean, pstdev
from zoneinfo import ZoneInfo

from app.python_models.observed_trend import TrendPair
from app.python_models.scalp_conviction import add_outcome, calibrate, directional_calibration, midday_path, opening_conviction, pullback_evidence, reversal_readings, scalp_statistics


ROOT = Path(__file__).resolve().parents[3]
RESEARCH = ROOT / 'reports/spreadsheets/adaptive-counttrader-parametric-2026-12-10'
VALIDATORS = {'analogue.direction', 'gaussiannb.direction', 'hmm.direction', 'mlp.direction'}
NY = ZoneInfo('America/New_York')
EVENTS = ('Opening drive', 'Volume-supported EMA/Wilder crossover', 'Market Memory rejection',
          'Event-anchored VWAP crossover', 'Volume-supported EMA9/21 crossover', 'Momentum pickup')
NATIVE_CLOCK = {'Saarva ORB': (15, 15), 'Noise Area Momentum': (30, 30),
                'Opening Session Momentum': (30, 30)}


def rows(name, symbol):
    with (RESEARCH / name).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            if row.get('ticker', row.get('symbol')) == symbol:
                yield row


def bucket(group, source, session, timestamp, clock_minutes=30):
    local = datetime.fromisoformat(timestamp).astimezone(NY) if isinstance(timestamp, str) else datetime.fromtimestamp(timestamp, NY)
    if group == 'opening':
        native, horizon = NATIVE_CLOCK.get(source, (5, 5))
    else:
        native, horizon = (5, 15) if group == 'event' else (1440, 1440)
    return group, source, date.fromisoformat(session).weekday(), (local.hour * 60 + local.minute) // clock_minutes, native, horizon




def read_calibration(symbol, days, references=None, clock_minutes=30):
    outcomes = defaultdict(dict)
    quotes = {day: {int(datetime.fromisoformat(bar['timestamp']).timestamp()): bar['open']
                    for bar in evidence['bars']} for day, evidence in days.items()}
    for day, lookup in quotes.items():
        lookup[max(lookup) + 300] = days[day]['bars'][-1]['close']
        for at, reading in (references or {}).get(day, {}).items():
            if at not in lookup or at+900 not in lookup:
                continue
            move = lookup[at+900] - lookup[at]
            if move:
                for event, direction in reading['votes'].items():
                    add_outcome(outcomes[day], bucket('event', event, day, at,clock_minutes), int(direction * move > 0))
    seen = set()
    for row in rows('unified-opening-running-vote-events.csv', symbol):
        day, source = row['session'], row['source']
        if day not in quotes or row['newConfirmation'] != 'True':
            continue
        vote, origin = int(row['vote']), int(datetime.fromisoformat(row['time']).timestamp())
        until = origin + 60 * NATIVE_CLOCK.get(source, (5, 5))[1]
        if source == 'Opening Session Momentum' and origin != min(quotes[day]) + 1800:
            continue
        identity = day, source, origin
        if not vote or identity in seen or origin not in quotes[day] or until not in quotes[day]:
            continue
        seen.add(identity)
        move = quotes[day][until] - quotes[day][origin]
        if move:
            add_outcome(outcomes[day], bucket('opening', source, day, origin,clock_minutes), int(vote * move > 0))
    return outcomes


def archived_direction_checks(symbol, days):
    readings = defaultdict(dict)
    for row in rows('individual-model-forecast-observations.csv', symbol):
        day, model = row['session'], row['model']
        if (day in days and model in VALIDATORS and row['forecastAvailableByReplayCutoff']=='True'
                and row['predictionDirection'] and row['forecastCutoff']):
            if datetime.fromisoformat(row['forecastCutoff']) <= datetime.fromisoformat(days[day]['cutoff']):
                readings[day][model] = int(float(row['predictionDirection']))
    return readings


def saved_overnight(symbol):
    """Read only the saved five-minute source, keeping actual completed overnight bars."""
    sessions = defaultdict(dict)
    folder = Path(__file__).parent
    paths = sorted(folder.glob(f'{symbol}-five-minute-liquidity-observations*.json'))
    premarket = folder / f'{symbol}-five-minute-premarket.json'
    if premarket.is_file():
        paths.append(premarket)
    for path in paths:
        archive = json.loads(path.read_text(encoding='utf8'))
        if (archive.get('symbol'), archive.get('feed'), archive.get('sourceTimeframe'), archive.get('adjustment')) != (
                symbol, 'sip', '5Min', 'raw'):
            continue
        for day, bars in archive.get('sessions', {}).items():
            for bar in bars:
                start = datetime.fromisoformat(bar['timestamp']).astimezone(NY)
                end = datetime.fromisoformat(bar['availableAfter']).astimezone(NY)
                if start.date().isoformat() == day and start.time() < time(9,30) and end.time() <= time(9,30):
                    sessions[day][start] = bar
    return {day: [rows[k] for k in sorted(rows)] for day, rows in sessions.items()}


def rejection(side, bars, at, wall, vwap, expected_volume):
    if wall is None or at < 6 or vwap is None or not expected_volume:
        return False
    local = bars[at-6:at-3]
    sweep, first, second = bars[at-3:at]
    edge, opposite, extreme = ('high','low',max) if side > 0 else ('low','high',min)
    reference = extreme(bar[edge] for bar in local)
    span = max(b['high'] for b in local) - min(b['low'] for b in local)
    return (span > 0 and sweep['low'] <= wall <= sweep['high']
            and side*(sweep[edge] - vwap) >= span
            and side*(sweep[edge] - reference)>0 and side*(sweep['close'] - reference)<=0
            and side*(first['close'] - sweep[opposite])<0 and side*(second['close'] - first['close'])<0
            and second['volume'] > expected_volume)


def five_minute_events(symbol, days):
    from app.python_models.trading_chart_context import opening_memory_levels

    overnight = saved_overnight(symbol)
    same_slot = defaultdict(lambda: deque(maxlen=5))
    history = deque(maxlen=30)
    trend = TrendPair(78)
    fast, slow = TrendPair(9), TrendPair(21)
    last_spread = 0
    last_macd = 0
    previous_session = None
    result = {}
    for day, saved in sorted(days.items()):
        bars = saved['bars']
        memory = saved['memory']
        extended = overnight.get(day, [])
        prior_high = memory.get('yesterdayHigh')
        prior_close = previous_session[-1]['close'] if previous_session else None
        gap = prior_high is not None and prior_close is not None and bars[0]['open'] > max(prior_high, prior_close)
        drive = None
        previous_momentum = 0
        anchor = None
        anchor_volume = anchor_notional = 0.
        previous_vwap_side = 0
        total = weighted = 0.
        result[day] = readings = {}
        for i, bar in enumerate(bars):
            at = int(datetime.fromisoformat(bar['availableAfter']).timestamp())
            walls = opening_memory_levels(memory, tuple(history), extended, bar['open'], prior_close)
            prior_volume = same_slot[i]
            typical = fmean(prior_volume) if len(prior_volume) == 5 else None
            upper = walls['high']['price']
            votes = {}
            if gap and drive is None and i < 12 and upper is not None and typical is not None:
                body = bar['close'] - bar['open']
                spread = pstdev(prior_volume)
                if (body>0 and bar['close']>upper and bar['high']-bar['close']<=body/2 and spread>0
                        and (score:=(bar['volume']-typical)/spread)>=3):
                    drive = dict(time=at, reference=upper, source=walls['high']['source'],
                                 relativeVolumeZ=score, invalidationLow=bar['low'])
                    votes[EVENTS[0]] = 1
            if drive and bar['close'] < drive['reference']:
                drive = None
            reading = trend.observe(bar['close'])
            trend_direction = reading[2] if reading else None
            fast_reading, slow_reading = fast.observe(bar['close']), slow.observe(bar['close'])
            macd_direction = 0
            if fast_reading and slow_reading:
                difference = fast_reading[0]-slow_reading[0]
                macd_direction = int(difference>0)-int(difference<0)
                if (macd_direction and last_macd and macd_direction!=last_macd
                        and i and bar['volume']>bars[i-1]['volume']):
                    votes[EVENTS[4]] = macd_direction
                if macd_direction:
                    last_macd = macd_direction
            momentum = 0
            if i >= 3:
                closes = [row['close'] for row in bars[i-3:i+1]]
                moves = [new-old for old,new in zip(closes,closes[1:])]
                side = int(moves[-1]>0)-int(moves[-1]<0)
                if side and all(side*move>0 for move in moves) and abs(moves[-1]) > fmean(abs(move) for move in moves[:-1]):
                    momentum = side
            if momentum and momentum!=previous_momentum:
                votes[EVENTS[5]] = momentum
            previous_momentum = momentum
            if reading:
                spread_side = int(reading[0]>reading[1]) - int(reading[0]<reading[1])
                if spread_side and last_spread and spread_side != last_spread and i and bar['volume']>bars[i-1]['volume']:
                    votes[EVENTS[1]] = spread_side
                if spread_side:
                    last_spread = spread_side
            vwap = weighted / total if total else None
            if anchor is None and typical is not None and bar['volume'] > typical:
                for side, edge in ((1,'high'),(-1,'low')):
                    wall = walls[edge]['price']
                    if wall is not None and side*(bar['close']-wall)>0:
                        anchor = dict(time=at, source=walls[edge]['source'], boundary=wall, direction=side,
                                      basis='low' if side>0 else 'high')
                        break
            anchored = None
            if anchor:
                anchor_volume += bar['volume']
                anchor_notional += bar[anchor['basis']] * bar['volume']
                if anchor_volume:
                    value = anchor_notional / anchor_volume
                    anchored = dict(anchor,value=value)
                    current_vwap_side = int(bar['close']>value)-int(bar['close']<value)
                    if previous_vwap_side and current_vwap_side and current_vwap_side != previous_vwap_side:
                        votes[EVENTS[3]] = current_vwap_side
                    if current_vwap_side:
                        previous_vwap_side = current_vwap_side
            offside = {side: rejection(side, bars, i+1, walls[edge]['price'], vwap, typical)
                       for side, edge in ((1,'high'),(-1,'low'))}
            for side, reject in offside.items():
                if reject:
                    votes[EVENTS[2]] = -side
            readings[at] = dict(walls=walls, qualifiedOpeningGap=gap and upper is not None,
                premarketBars=len(extended), premarketFeed='sip' if extended else None,
                fallbackReference=prior_close if not extended else None, confirmedDrive=drive,
                offside=offside, eventVwap=anchored, votes=votes, trendDirection=trend_direction,
                macdDirection=macd_direction,momentumDirection=momentum)
            total += bar['volume']
            weighted += bar['volume'] * (bar['high'] + bar['low'] + bar['close'])/3
            prior_volume.append(bar['volume'])
            history.append(bar)
        previous_session = bars
    return result


def daily_context(days, config):
    import pandas_market_calendars as calendars

    dates = sorted(days)
    expirations = config['witchingCalendar']['dates']
    calendar = list(calendars.get_calendar('NYSE').schedule(min(expirations), max(expirations)).index.strftime('%Y-%m-%d'))
    index = {day: i for i, day in enumerate(calendar)}
    events = [index[day] for day in expirations]
    context = {}
    realized = []
    pair = TrendPair(21)
    trend = 0
    previous = None
    for day in dates:
        now = index[day]
        since = now - max(i for i in events if i <= now)
        until = min(i for i in events if i >= now) - now
        twenties = [v for _, v in realized[-20:]]
        recent = [v for _, v in realized[-5:]]
        baseline = fmean(x * x for x in twenties) if len(twenties) == 20 else 0.
        regime = fmean(x * x for x in recent) / baseline if baseline and len(recent) == 5 else float('nan')
        pre = fsum(recent) if until <= 5 and len(recent) == 5 else float('nan')
        last_event = now - since
        post_moves = [v for i, v in realized[-5:] if last_event < i < now]
        post = fsum(post_moves) if since <= 5 and post_moves else float('nan')
        context[day] = [regime, trend, since, until, int(since == 0), pre, post]
        close = days[day]['bars'][-1]['close']
        if previous:
            realized.append((now, close / previous - 1))
        result = pair.observe(close)
        if result:
            trend = result[2]
        previous = close
    return context




def scalp_forecast_inputs(symbol):
    folder=Path(__file__).resolve().parent.parent/'counttrader'/'intraday-models'/symbol
    def read(name):
        path=folder/name
        return json.loads(path.read_text(encoding='utf8')) if path.is_file() else {}
    opening=read('kronos-opening-hour.json')
    opening_hours=opening.get('readings',{}) if opening.get('timeframe')=='5Min' and opening.get('horizon')==12 else {}
    continuation=read('kronos-continuation-1030.json')
    hourly=continuation.get('readings',{}) if continuation.get('timeframe')=='1Hour' and continuation.get('horizon')==5 else {}
    middle=read('kronos-midday-1030.json')
    midday=middle.get('readings',{}) if middle.get('timeframe')=='30Min' and middle.get('horizon')==6 else {}
    rows=defaultdict(list)
    expected={'HMM','MLP','GaussianNB','Historical analogue'}
    for name in ('morning70-direction.json','granular-direction.json'):
        for slot in read(name).get('slots',{}).values():
            for row in slot['readings']:
                if set(row['signals'])==expected:
                    rows[row['day']].append(row)
    envelopes = [read(name).get('readings', {}) for name in ('bolt-opening.json', 'chronos2-opening.json')]
    hourly_checks=defaultdict(list)
    for slot in read('continuation-direction.json').get('slots',{}).values():
        for row in slot['readings']:
            if set(row['signals'])==expected:
                hourly_checks[row['day']].append({k:row[k] for k in ('timestamp','target','signals','origin')})
    return opening_hours, rows, envelopes, hourly, hourly_checks, midday




def prepare_adaptive(symbol, days, settings, period=None):
    if str(RESEARCH) not in sys.path:
        sys.path.insert(0, str(RESEARCH))
    from study_inputs import NATIVE, stamp
    from unified_opening import MarketSession, POLICIES, decision_stream, validate_count

    spec = json.loads((RESEARCH / 'adaptive-weighting-study.json').read_text(encoding='utf8'))
    scalp = settings.short_opening_scalp
    references = five_minute_events(symbol, days) if scalp or getattr(settings,'five_minute_references',False) else {}
    if scalp:
        from app.python_models.scalp_conviction import managed_indicators
        indicators = managed_indicators(days)
    forecasts,directional,envelopes,hourly,hourly_checks,midday = scalp_forecast_inputs(symbol) if scalp else ({},{},[],{},{},{})
    clock_minutes = settings.opening_bin_minutes
    outcomes = read_calibration(symbol,days,references,clock_minutes) if settings.weighting!='equal' else None
    validation_votes = archived_direction_checks(symbol, days)
    dates = sorted(days)
    context = daily_context(days, spec)
    requests = defaultdict(set)
    for day in dates:
        requests[day].update(bucket('event',event,day,at,clock_minutes)
                             for at, reading in references.get(day,{}).items() for event in reading['votes'])
        weekday = date.fromisoformat(day).weekday()
        requests[day].update(('opening', source, weekday, slot, *NATIVE_CLOCK.get(source, (5, 5)))
                             for source in NATIVE for slot in range(570//clock_minutes,960//clock_minutes))
    weights = (calibrate(dates, outcomes, requests, context, settings.weighting, settings.witching_context, period,edge=scalp)
               if outcomes is not None else {})
    observed_sources = defaultdict(list)
    for row in rows('opening-signal-paths.csv', symbol):
        if row['session'] in days and row['family'] != 'Existing CountTrader':
            observed_sources[row['session']].append((int(row['time']), row['family'], int(row['side'])))
    names = ('Opening continuation 30m occupancy', 'Opening reversal 30m occupancy')
    policies = tuple(p for p in POLICIES if p.name in names)
    opening_volumes = []
    result = {}
    for i, day in enumerate(dates):
        saved = days[day]
        bars = {stamp(b['timestamp']): b for b in saved['bars']}
        start, end = min(bars), max(bars) + 300
        prior = opening_volumes[-14:]
        opening_volumes.append(bars[start]['volume'])
        key_weights = weights.get(day)
        if not i or period and not period[0]<=day<=period[1]:
            continue
        def weight(group, name, at):
            if settings.weighting=='equal':
                return 1.
            default = 0. if scalp else .5
            return key_weights.get(bucket(group,name,day,at,clock_minutes),default) if key_weights is not None else 0.
        count = saved['count']
        final = sum(validation_votes[day].values())
        result[day] = dict(count=count, finalValidation=final, forecastWeighting='saved',
                           validationVotes=validation_votes[day], opening=None, volatility=saved.get('vol', {}))
        if references:
            event_rows = references.get(day, {})
            for at, reading in event_rows.items():
                active = dict(reading['votes'])
                when = {name: at for name in active}
                drive = reading['confirmedDrive']
                if drive:
                    active[EVENTS[0]] = 1
                    when[EVENTS[0]] = drive['time']
                vote_weights = {name: weight('event',name,when[name]) for name in active}
                reading['eventWeights'] = vote_weights
                reading['eventCount'] = fsum(active[name]*weight for name,weight in vote_weights.items())
            result[day]['fiveMinute'] = event_rows
        market = MarketSession(start, end, bars, saved['memory'], days[dates[i-1]]['bars'][-1]['close'],
                               bars[start]['volume'] / fmean(prior) if len(prior) == 14 and fmean(prior) else None,
                               tuple(sorted(set(observed_sources[day]))))
        decisions, ledger, _ = decision_stream(market, policies,
                                                opening_weights=lambda source, at: weight('opening',source,at),
                                                minimum_sources=settings.minimum_opening_sources,
                                                entry_deadline=start+settings.opening_window_minutes*60,
                                                decision_minutes=10 if clock_minutes==10 else None)
        if scalp:
            discovery = start + 1800
            bins = [row for row in ledger if row['state']=='MEASURED_OPENING_BIN' and row['time']<=discovery]
            latest = bins[-1] if bins and bins[-1]['time']==discovery else {}
            prior_sessions = [(days[d]['bars'],references.get(d,{})) for d in dates[max(0,i-64):i]]
            local_bars = saved['bars']
            guide = references.get(day,{})
            reversals = reversal_readings(prior_sessions, local_bars[:12], guide,start=start,symbol=symbol)
            stats_by_time, pullbacks = {}, {}
            for slot in range(6,min(12,len(local_bars))):
                completed = local_bars[:slot]
                last = completed[-1]
                at = stamp(last['availableAfter'])
                prior_bars=days[dates[i-1]]['bars']
                reading=dict(guide.get(at,{}),priorHigh=max(b['high'] for b in prior_bars),
                             priorLow=min(b['low'] for b in prior_bars),priorClose=prior_bars[-1]['close'])
                stats = scalp_statistics(completed, indicators.get(last['timestamp'],{}),reading,
                    saved['memory'],saved.get('pressure',{}).get(last['availableAfter'],{}))
                stats_by_time[at] = stats
                pullbacks[at] = pullback_evidence(completed,stats,reversals.get(at,{}))
            past_dates=dates[max(0,i-64):i]
            checked_directions=directional_calibration(directional.get(day,[]),[r for earlier in past_dates
                for r in directional.get(earlier,[])],past_dates,day)
            conviction = opening_conviction(start,discovery,local_bars,votes=latest.get('votes',{}),
                weights=latest.get('weights',{}),count=count,predicted_close=saved.get('median'),daily_cutoff=saved.get('cutoff'),
                directional=checked_directions,opening_kronos=forecasts.get(day,{}),
                envelopes=[r.get(day) for r in envelopes],statistics=stats_by_time.get(discovery,{}),
                minimum_sources=settings.minimum_opening_sources)
            packet=hourly.get(day,{})
            hourly_path = []
            if packet and stamp(packet['cutoff'])==start+3600 and stamp(packet['contextEnd'])<=start+3600:
                proposed=packet['forecasts']
                if len(proposed)==5 and all(stamp(r['timestamp'])==start+3600+j*3600 and
                    stamp(r['availableAfter'])==start+3600+(j+1)*3600 for j,r in enumerate(proposed)):
                    hourly_path=proposed
            result[day].update(openingBins=bins,openingConviction=conviction,scalpStatistics=stats_by_time,
                pullbackEvidence=pullbacks,completeKronosOpening=conviction.get('kronosOpeningBars')==12,
                middayPath=midday_path(midday.get(day),start,start+3600),middayIssuedAt=(midday.get(day) or {}).get('cutoff'),
                middayChecks=[{k:r[k] for k in ('timestamp','target','signals','origin','trailing64Accuracy','calibrationSamples') if k in r} for r in checked_directions
                              if stamp(r['target'])-stamp(r['timestamp'])==1800 and start+3600<=stamp(r['timestamp'])
                              and stamp(r['target'])<=min(end,start+14400)],
                hourlyPath=hourly_path,hourlyChecks=hourly_checks.get(day,[]))
            continue
        if clock_minutes==10:
            result[day]['openingBins'] = [row for row in ledger if row['state']=='MEASURED_OPENING_BIN']
        if not decisions:
            continue
        candidates = sorted(decisions.values(),key=lambda decision:decision.time)
        checked = [(candidate,validate_count(candidate,(saved['cutoff'],count,saved['median']),start)[0]) for candidate in candidates]
        direction,validation = next((pair for pair in checked if pair[1]=='validated'),checked[0])
        evidence = next(r for r in ledger if r['state'] == 'EDGE_WEIGHTED_OPENING' and r['time'] == direction.time
                        and r['side'] == direction.side)
        result[day]['opening'] = dict(time=direction.time, side=direction.side, boundary=direction.reference,
            checks=direction.checks, score=evidence['score'], votes=evidence['votes'], weights=evidence['weights'],
            confidenceCount=validation, finalForecastAgrees=direction.side * final > 0)
        result[day]['openingCandidates'] = [dict(time=candidate.time,side=candidate.side,checks=candidate.checks,
                                                  confirmation=status) for candidate,status in checked]
    return result
