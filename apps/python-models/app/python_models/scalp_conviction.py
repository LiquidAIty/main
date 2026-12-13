# Entity: Trading
# Relationship: Qualifies the bullish opening and bearish pullback using native-clock forecast vintages, measured tape and prior-session calibration.
from collections import deque
from datetime import datetime
from math import isfinite, log
from statistics import fmean, pstdev

WINDOW = 64
RECENT_SESSIONS = 7
BOOST_SHARE = .25
OPENING_FAMILIES = {
    'range': ('Stocks in Play', 'Pderer ORB', 'Bateman ORB', 'Saarva ORB', 'Existing CountTrader'),
    'retest': ('Ascendro Break and Retest',), 'bias': ('Brusco Opening Bias',),
    'gap': ('Gap Fade', 'Gap Continuation', 'Opening Gap Reversal'),
    'momentum': ('Noise Area Momentum', 'Opening Session Momentum'), 'vwap': ('VWAP Trend', 'VWAP Reclaim')}
DIRECTIONS = ('HMM', 'MLP', 'GaussianNB', 'Historical analogue')
REVERSALS = ('CatBoost', 'Extra Trees', 'Random Forest', 'Logistic Regression')


def add_outcome(target, key, correct, total=1):
    wins, calls = target.get(key, (0, 0))
    target[key] = wins + correct, calls + total


def comparable(key):
    group, name, _, slot, native, horizon = key
    return group, name, -1, slot, native, horizon


def bin_stats(bins, key, previous=None, recent=None, source=None):
    exact_hits, exact_n = bins.get(key, (0, 0))
    nearby_hits, nearby_n = bins.get(comparable(key), (0, 0))
    exact = exact_hits / exact_n if exact_n else float('nan')
    broader = nearby_hits / nearby_n if nearby_n else float('nan')
    # Shrink sparse weekday bins toward the matching clock and horizon, with a neutral prior.
    other_n, other_hits = nearby_n - exact_n, nearby_hits - exact_hits
    borrowed = min(other_n, 5)
    borrowed_hits = borrowed * other_hits / other_n if other_n else 0.
    source_hits, source_n = (source or {}).get(key[:2], (0, 0))
    reference = (source_hits + 1)/(source_n + 2)
    accuracy = (exact_hits + borrowed_hits + 2*reference) / (exact_n + borrowed + 2)
    previous_hits, previous_n = (previous or {}).get(comparable(key), (0, 0))
    previous_accuracy = previous_hits / previous_n if previous_n else float('nan')
    recent_hits, recent_n = (recent or {}).get(comparable(key), (0, 0))
    recent_accuracy = recent_hits / recent_n if recent_n else float('nan')
    baseline = (recent_hits + 2*accuracy)/(recent_n + 2)
    return exact_n, exact, nearby_n, broader, previous_n, previous_accuracy, recent_n, recent_accuracy, baseline


def calibrate(dates, outcomes, requested, context, method, include_witching, period=None, *, edge=False):
    identities = sorted({key[:2] for day in dates for key in (*outcomes[day], *requested[day])})
    source_index = {key: i for i, key in enumerate(identities)}
    tracks = {}
    if method == 'boost64':
        import numpy as np
        from sklearn.ensemble import HistGradientBoostingClassifier
        from threadpoolctl import threadpool_limits

    for i, day in enumerate(dates):
        if i < WINDOW or period and not period[0] <= day <= period[1]:
            continue
        prior = dates[i - WINDOW:i]
        bins = {}
        previous = {}
        recent = {}
        recent_history = deque()
        source = {}
        features, labels, volumes = [], [], []
        for earlier in prior:
            state = context[earlier] if include_witching else context[earlier][:2]
            for key, (correct, total) in outcomes[earlier].items():
                if method == 'boost64':
                    for result, n in ((0, total - correct), (1, correct)):
                        if n:
                            features.append([source_index[key[:2]], *key[2:], *bin_stats(bins, key, previous, recent, source), *state])
                            labels.append(result)
                            volumes.append(n)
            # Insert only after constructing every feature for this completed session.
            previous = {}
            for key, (correct, total) in outcomes[earlier].items():
                add_outcome(bins, key, correct, total)
                add_outcome(bins, comparable(key), correct, total)
                add_outcome(previous, comparable(key), correct, total)
                add_outcome(source, key[:2], correct, total)
            for key,(correct,total) in previous.items():
                add_outcome(recent,key,correct,total)
            recent_history.append(previous)
            if len(recent_history)>RECENT_SESSIONS:
                for key,(correct,total) in recent_history.popleft().items():
                    add_outcome(recent,key,-correct,-total)
        statistics = {key: bin_stats(bins, key, previous, recent, source) for key in sorted(requested[day])}
        accuracy = {key: values[-1] for key, values in statistics.items()}
        def directional_weights(values):
            return {key:max(0.,2*a-1) if bins.get(comparable(key),(0,0))[1]>0 else 0.
                    for key,a in values.items()} if edge else values
        if method == 'boost64':
            if len(set(labels)) != 2 or not accuracy:
                tracks[day] = directional_weights(accuracy)
                continue
            state = context[day] if include_witching else context[day][:2]
            training = np.asarray(features, dtype=float)
            available = [column for column in range(training.shape[1])
                         if np.unique(training[np.isfinite(training[:, column]), column]).size > 1]
            if not available:
                tracks[day] = directional_weights(accuracy)
                continue
            model = HistGradientBoostingClassifier(max_iter=20, max_leaf_nodes=7, min_samples_leaf=12,
                categorical_features=[0] if available[0] == 0 else None, early_stopping=False, random_state=0)
            with threadpool_limits(limits=1):
                model.fit(training[:, available], labels, sample_weight=volumes)
                current = np.asarray([[source_index[key[:2]], *key[2:], *statistics[key], *state]
                                      for key in accuracy], dtype=float)
                probabilities = model.predict_proba(current[:, available])
            accuracy = {key: (1.-BOOST_SHARE)*accuracy[key]+BOOST_SHARE*float(p[1])
                        for key,p in zip(accuracy,probabilities,strict=True)}
        tracks[day] = directional_weights(accuracy)
    return tracks


def epoch(value):
    return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()) if isinstance(value, str) else int(value)


def midday_path(packet, session_open, known_at):
    """Return a single six-candle 30-minute Kronos vintage on the real exchange grid."""
    if not packet or not packet.get('cutoff') or not packet.get('contextEnd'):
        return []
    origin=epoch(session_open)+3600
    issued=epoch(packet['cutoff'])
    path=packet.get('forecasts') or []
    if not path or issued>epoch(known_at) or epoch(packet['contextEnd'])!=origin or not origin<=issued<origin+1800:
        return []
    import pandas as pd
    from app.python_models.trading_forecast import _bar_windows
    start=pd.Timestamp(origin,unit='s',tz='UTC')
    expected=[(int(t.timestamp()),int(end.timestamp())) for t,end in _bar_windows(start,start,'30Min')
              if origin<=int(t.timestamp())<origin+10800]
    if (not expected or len(path)!=len(expected) or expected[0][0]!=origin or any((epoch(r['timestamp']),epoch(r['availableAfter']))!=pair or
            not isinstance(r.get('close'),(int,float)) or not isfinite(r['close']) or r['close']<=0
            for r,pair in zip(path,expected,strict=True))):
        return []
    return path


def directional_calibration(current, prior, sessions, session, *, market=None, symbol=None):
    """Score only resolved forecasts in the preceding 64 exchange sessions at their original model target."""
    from collections import defaultdict
    from zoneinfo import ZoneInfo
    if not current or len(sessions)!=WINDOW:
        return current
    ny=ZoneInfo('America/New_York')
    first=datetime.fromisoformat(session).replace(tzinfo=ny).timestamp()
    dates=[*sessions,session]
    requests=defaultdict(set); outcomes=defaultdict(dict); counts=defaultdict(int)
    book={}
    def bin_key(row,name):
        origin=epoch(row.get('originAt',row['timestamp']))
        stamp=datetime.fromtimestamp(origin,ny)
        native={'5Min':5,'15Min':15,'30Min':30,'1Hour':60}[row.get('timeframe','5Min')]
        steps=max(1,round((epoch(row['target'])-origin)/(60*native)))
        return 'directional',name,stamp.weekday(),(stamp.hour*60+stamp.minute)//native,native,steps
    for row in prior:
        origin=epoch(row.get('originAt',row['timestamp']))
        day=datetime.fromtimestamp(origin,ny).date().isoformat()
        if day not in sessions or epoch(row['timestamp'])>=epoch(row['target']) or epoch(row['target'])>first:
            continue
        for name,vote in row.get('signals',{}).items():
            if name in DIRECTIONS and vote in (-1,0,1):
                key=(name,row.get('timeframe','5Min'),origin,epoch(row['target']))
                if key not in book or epoch(row['timestamp'])>epoch(book[key][0]['timestamp']):
                    book[key]=(row,vote,day)
    datasets={}
    if market and symbol and book:
        bars=[b for day,info in sorted(market.items()) for b in info['bars']]
        frames={r.get('timeframe','5Min') for r in current}
        for frame in ('5Min','15Min','30Min'):
            if frame not in frames:continue
            data=_native_bar_dataset(bars,symbol,frame)
            native_bars=data[symbol+'/'+frame]['rows']
            datasets[frame]=(data,native_bars,{epoch(b['availableAfter']):i for i,b in enumerate(native_bars)})
    for (name,frame,origin,target),(row,vote,day) in book.items():
        actual=(row.get('actualByModel') or {}).get(name,row.get('actual'))
        if actual is None and frame in datasets:
            from app.python_models.forecast_estimators import one_tick_direction
            from app.python_models.forecast_features import make_example
            data,bars,indexes=datasets[frame]
            if origin not in indexes or target not in indexes:continue
            i,j=indexes[origin],indexes[target]
            if j<=i:continue
            if name=='GaussianNB':
                actual=one_tick_direction(bars[i]['close'],bars[j]['close'])
            else:
                example=make_example(data,symbol,frame,i,j-i)
                if example and example['targets']:
                    actual=example['targets']['direction']-1
        if actual not in (-1,0,1):continue
        key=bin_key(row,name)
        add_outcome(outcomes[day],key,int(vote==actual))
        counts[comparable(key)]+=1
    for row in current:
        for name in row.get('signals',{}):
            requests[session].add(bin_key(row,name))
    measured=calibrate(dates,outcomes,requests,{d:[] for d in dates},'boost64',False,(session,session)).get(session,{})
    output=[]
    for row in current:
        keys={n:bin_key(row,n) for n in row.get('signals',{})}
        output.append(dict(row,trailing64Accuracy={n:measured[k] for n,k in keys.items() if k in measured and counts[comparable(k)]},
            calibrationSamples={n:counts[comparable(k)] for n,k in keys.items()},trainingSessions=[sessions[0],sessions[-1]]))
    return output


def opening_conviction(start, at, bars, *, votes, weights, count, predicted_close, daily_cutoff,
                       directional, opening_kronos, envelopes, statistics, minimum_sources=2, decision_at=None):
    """Evaluate one previously published opening forecast and the completed discovery candles."""
    start, at = epoch(start), epoch(at)
    complete = [b for b in bars if epoch(b['timestamp']) >= start and epoch(b['availableAfter']) <= at]
    anchor = start + 1800
    if (len(complete) < 6 or at < anchor or at != start+len(complete)*300 or any(epoch(b['timestamp']) != start+i*300 or
            epoch(b['availableAfter']) != start+(i+1)*300 for i,b in enumerate(complete))):
        return dict(qualified=False, status='continuous completed opening candles required', observedAt=at)
    price = complete[-1]['close']
    names = tuple(n for group in OPENING_FAMILIES.values() for n in group)
    native = {n: votes[n] for n in names if n in votes and votes[n] in (-1, 0, 1)}
    unavailable = [n for n in names if n not in native]
    grouped = {}
    for group, names in OPENING_FAMILIES.items():
        active = [native[n] * weights[n] for n in names if n in native and native[n] and weights.get(n, 0.) > 0]
        grouped[group] = fmean(active) if active else 0.
    score = sum(vote * weights.get(name, 0.) for name, vote in native.items() if weights.get(name, 0.) > 0)
    side = int(score > 0) - int(score < 0)
    issues = []
    if unavailable:
        issues.append('original opening sources not yet connected')
    if sum(side * v > 0 for v in grouped.values()) < minimum_sources or not side:
        issues.append('insufficient independent measured opening families')
    if (not daily_cutoff or epoch(daily_cutoff) > start or not count or not isfinite(count)
            or not predicted_close or not isfinite(predicted_close) or side * count <= 0 or side * (predicted_close - price) <= 0):
        issues.append('prior daily Count and predicted close do not support opening')
    decision=at if decision_at is None else epoch(decision_at)
    current = [r for r in directional if set(r['signals']) == set(DIRECTIONS) and start <= epoch(r['timestamp']) <= decision < epoch(r['target'])]
    record = min(current, key=lambda r: (epoch(r['target']),-epoch(r['timestamp'])), default={})
    model_votes = record.get('signals', {})
    accuracies=record.get('trailing64Accuracy',{})
    model_weights={n:accuracies[n] for n in model_votes if n in accuracies and
                   isinstance(accuracies[n],(int,float)) and 0<=accuracies[n]<=1}
    consensus=sum(model_votes[n]*w for n,w in model_weights.items()) if model_weights else sum(model_votes.values())
    if not model_votes or side * consensus <= 0:
        issues.append('published granular directional consensus unavailable or opposing')
    path = opening_kronos.get('forecasts') or []
    complete_kronos = (len(path) == 12 and opening_kronos.get('cutoff') and epoch(opening_kronos['cutoff']) <= start
                       and epoch(opening_kronos['contextEnd']) <= start
                       and all(epoch(r['timestamp']) == start + i*300 and epoch(r['availableAfter']) == start + (i+1)*300
                               for i, r in enumerate(path)))
    if not complete_kronos:
        issues.append('12 pre-open Kronos five-minute forecasts unavailable')
    bands = {}
    for label, expected, item in zip(('Chronos-Bolt','Chronos-2'), (1,-1), envelopes):
        if not item or not item.get('cutoff') or epoch(item['cutoff']) > at or item.get('side') != expected:
            continue
        points = [(t,p) for t,p in zip(item['targets'], item['pricePath']) if epoch(t) > at]
        if points:
            bands[label] = dict(cutoff=item['cutoff'], target=points[0][0], price=points[0][1], side=expected)
    if len(bands) != 2:
        issues.append('one-sided Chronos opening paths unavailable')
    trend = statistics.get('trendDirection',0) or statistics.get('macdDirection',0)
    flow = statistics.get('directionalVolume',0)
    measured = side * (price - complete[0]['open']) > 0 and (side * (trend or 0) > 0 or side * flow > 0)
    if not measured:
        issues.append('opening price momentum did not validate Count')
    # These are different forecast targets. Neither one-sided band is a separate trend vote.
    kronos_support = side * (path[-1]['close'] - price) if complete_kronos else None
    envelope_support = None
    if len(bands) == 2:
        upper = max(0., bands['Chronos-Bolt']['price']-price)
        lower = max(0., price-bands['Chronos-2']['price'])
        envelope_support = side*(upper-lower)
    if kronos_support is not None and kronos_support < 0 and envelope_support is not None and envelope_support < 0:
        issues.append('both compatible opening path products oppose the primary move')
    return dict(qualified=not issues, status='qualified' if not issues else 'unqualified', reasons=issues,
                observedAt=decision, discoveryThrough=at, primarySide=side, side=side, dailyCount=count, dailyClose=predicted_close,
                dailyCutoff=daily_cutoff, votes=native, weights={n:weights.get(n,0.) for n in native},
                openingScore=score, unavailableSources=unavailable, familyEvidence=grouped,
                statisticalEvidence=statistics, directionalVotes=model_votes, directionalWeights=model_weights,
                directionalCalibrationSamples=record.get('calibrationSamples',{}),directionalTrainingSessions=record.get('trainingSessions'),
                directionalBasis='prior-64 predictive edges' if model_weights else 'native consensus only; measured predictive weight unavailable',
                directionalIssued=record.get('timestamp'),
                directionalTarget=record.get('target'), kronosOpeningBars=len(path) if complete_kronos else 0,
                kronosTarget=path[-1]['availableAfter'] if complete_kronos else None, kronosSignedRoom=kronos_support,
                chronosBounds=bands, continuationStatus='scheduled 10:30 ET')


def reversal_features(completed, reading):
    if len(completed)<6:
        raise ValueError('Six completed opening bars required')
    moves = [10000*log(b['close']/a['close']) for a,b in zip(completed,completed[1:])]
    prior_volume = fmean(b['volume'] for b in completed[:-1])
    last = completed[-1]
    price = last['close']
    anchor = (reading.get('eventVwap') or {}).get('value')
    return [*moves[-3:],pstdev(moves),len(completed),(last['volume']-prior_volume)/max(1.,prior_volume),
            10000*(max(b['high'] for b in completed)-price)/price, reading.get('macdDirection') or 0,
            reading.get('trendDirection') or 0,reading.get('momentumDirection') or 0,
            int(anchor is not None),10000*(price-anchor)/price if anchor is not None else 0.]


def _native_bar_dataset(rows,symbol,frame='5Min'):
    import numpy as np
    import pandas as pd
    from app.python_models.trading_forecast import _bar_windows
    key=symbol+'/'+frame
    # Use the same exchange-calendar slots as the Workbench so a missing observation is never bridged.
    windows=_bar_windows(pd.Timestamp(rows[0]['timestamp']),pd.Timestamp(rows[-1]['availableAfter']),frame)
    calendar={int(stamp.timestamp()):i for i,(stamp,_) in enumerate(windows)}
    if frame!='5Min':
        observed={epoch(r['timestamp']):r for r in rows}; rows=[]
        for stamp,end in windows:
            needed=range(int(stamp.timestamp()),int(end.timestamp()),300)
            if not needed or any(t not in observed or epoch(observed[t]['availableAfter'])!=t+300 for t in needed):continue
            group=[observed[t] for t in needed]
            rows.append(dict(timestamp=stamp.isoformat(),availableAfter=end.isoformat(),open=group[0]['open'],
                high=max(b['high'] for b in group),low=min(b['low'] for b in group),close=group[-1]['close'],volume=sum(b['volume'] for b in group)))
    return {key:dict(rows=rows,slot=np.asarray([calendar.get(epoch(b['timestamp']),-1) for b in rows]),
                      available=np.asarray([epoch(b['availableAfter']) for b in rows]),
                      **{f:np.asarray([b[f] for b in rows],dtype=float) for f in ('open','high','low','close','volume')})}


def _native_reversals(prior_sessions, target_bars, symbol):
    """Use the original terminal reversal label separately from the opening first-move target."""
    from app.python_models.forecast_estimators import analogue, supervised
    from app.python_models.forecast_features import make_example
    rows=[b for bars,_ in prior_sessions for b in bars]+list(target_bars)
    key=symbol+'/5Min'
    dataset=_native_bar_dataset(rows,symbol)
    current=len(rows)-len(target_bars)
    indexes=[]
    offset=0
    for bars,_ in prior_sessions:
        indexes.extend(offset+i for i in range(5,min(11,len(bars)-1)))
        offset+=len(bars)
    past=[r for i in indexes if (r:=make_example(dataset,symbol,'5Min',i,1)) and r.get('targets') and r['targets']['reversal'] is not None]
    results={}
    for j in range(5,min(11,len(target_bars))):
        i=current+j
        at=epoch(rows[i]['availableAfter'])
        prefix={key:{field:series[:i+1] for field,series in dataset[key].items()}}
        q=make_example(prefix,symbol,'5Min',i,1)
        if not q:continue
        results[at]={}
        for name,method,inputs,owner in (('Matrix Profile','matrixprofile','shape',analogue),('LightGBM','lightgbm','candle',supervised)):
            cfg=dict(id=method+'.reversal',method=method,inputs=inputs,task='reversal')
            try:
                pred,detail=(owner(cfg,past,q,1) if method=='matrixprofile' else owner(cfg,past,q,1,443,None))
                results[at][name]=dict(probability=float(pred[1]),nativeTarget='next completed 5m close reverses prior eight-bar direction beyond volatility threshold',
                    priorDirection=int(rows[i]['close']>rows[i-8]['close'])-int(rows[i]['close']<rows[i-8]['close']),
                    timeframe='5Min',horizon=1,trainingSessions=64,trainingScope='same symbol',
                    implementation=detail['implementation'])
            except (ImportError,ValueError) as err:
                results[at][name]=dict(status='unavailable',reason=str(err))
    return results


def reversal_readings(prior_sessions, target_bars, readings, *, start, symbol=None):
    """Train the four original granular classifiers on the previous 64 completed sessions only."""
    from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    if len(prior_sessions) != WINDOW:
        return {}
    X, labels = [], []
    for bars, states in prior_sessions:
        if len(bars)<12 or epoch(bars[-1]['availableAfter']) > start:
            return {}
        for i in range(6,12):
            row = bars[i-1]
            origin = row['close']
            moves = [(b['close']/origin-1)*10000 for b in bars[i:min(i+3,12)]]
            labels.append(next((m < 0 for m in moves if abs(m)>=10), False))
            X.append(reversal_features(bars[:i],states.get(epoch(row['availableAfter']), {})))
    queries = {epoch(target_bars[i-1]['availableAfter']):reversal_features(target_bars[:i],
               readings.get(epoch(target_bars[i-1]['availableAfter']),{})) for i in range(6,min(12,len(target_bars)+1))}
    if not queries:
        return {}
    scale = StandardScaler().fit(X)
    train, test = scale.transform(X), scale.transform(list(queries.values()))
    models={'Extra Trees':ExtraTreesClassifier(n_estimators=80,max_depth=4,min_samples_leaf=10,random_state=443,n_jobs=1),
            'Random Forest':RandomForestClassifier(n_estimators=80,max_depth=4,min_samples_leaf=10,random_state=443,n_jobs=1),
            'Logistic Regression':LogisticRegression(random_state=443)}
    errors={}
    try:
        from catboost import CatBoostClassifier
        models['CatBoost']=CatBoostClassifier(iterations=70,depth=3,thread_count=1,verbose=False,allow_writing_files=False,random_seed=443)
    except ImportError as exc:
        errors['CatBoost']=str(exc)
    scores={t:{} for t in queries}
    for name,model in models.items():
        if len(set(labels))<2:
            errors[name]='previous 64 sessions contain only one observed outcome class'
            continue
        try:
            predicted=model.fit(train,labels).predict_proba(test)[:,1]
        except (ValueError,RuntimeError) as exc:
            errors[name]=str(exc)
            continue
        for t,score in zip(queries,predicted,strict=True):scores[t][name]=float(score)
    if errors:
        for score in scores.values():score['unavailableReasons']=errors
    if symbol:
        for at,models in _native_reversals(prior_sessions,target_bars,symbol).items():
            if at in scores:
                scores[at]['nativeTerminalReversals']=models
    return scores


def managed_indicators(days):
    import pandas as pd
    from app.python_models.native_intraday_rules import _scalp_indicator_rows
    from app.python_models.observed_trend import observed_trend_series
    rows=[b for day in sorted(days) for b in days[day]['bars']]
    result=_scalp_indicator_rows(days)
    series=observed_trend_series(rows,'5Min')
    for b in series['bollinger']:
        result[b['timestamp']].update(lower=b['lower'],middle=b['center'],upper=b['upper'])
    for m in series['momentum']:
        result[m['timestamp']].update(emaFast=m['fast'],emaSlow=m['slow'])
    for curve in series['averages']:
        for point in curve['points']:
            result[point['timestamp']].update(observedEma=point['ema'],wilder=point['wilder'],trendDirection=point['direction'])
    close=pd.Series([b['close'] for b in rows],dtype=float)
    d=close.diff()
    up=d.clip(lower=0).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    down=(-d.clip(upper=0)).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    rsi=100*up/(up+down)
    previous=None
    for i,b in enumerate(rows):
        ind=result[b['timestamp']]
        if pd.notna(rsi.iat[i]):
            ind['rsi14']=float(rsi.iat[i])
        if all(isfinite(ind[k]) for k in ('upper','lower','atr')) and ind['atr']>0:
            width=(ind['upper']-ind['lower'])/(3*ind['atr'])
            ind['volatilityState']='expansion' if previous is not None and width>previous else 'contraction' if previous is not None and width<previous else 'steady'
            previous=width
    return result


def scalp_statistics(completed, indicator, reading, memory, pressure):
    """Use measured native indicators and qualified liquidity regions from completed bars."""
    bar = completed[-1]
    volume = sum(b['volume'] for b in completed)
    vwap = sum((b['high']+b['low']+b['close'])*b['volume']/3 for b in completed)/volume if volume else None
    signed = sum((1 if b['close']>b['open'] else -1 if b['close']<b['open'] else 0)*b['volume'] for b in completed[-3:])
    active_pressure = [r['marketDirectionalPressure'] for r in (pressure or {}).values() if r.get('validDirectionalVolume')
                       and r.get('low',float('inf'))<=bar['close']<=r.get('high',0.) and r.get('marketDirectionalPressure') is not None]
    levels = [r.get('rawLevel',r.get('high')) for r in (memory or {}).get('regions',[]) if r.get('side')=='upper']
    wall = (reading.get('walls',{}).get('high') or {}).get('price')
    prior=[reading.get(k) for k in ('priorHigh','priorLow','priorClose')]
    pivot=2*fmean(prior)-prior[1] if all(v is not None and isfinite(v) for v in prior) else None
    anchor = (reading.get('eventVwap') or {}).get('value')
    values = {k:(float(v) if v is not None and isfinite(v) else None) for k,v in indicator.items()
              if k in ('atr','ema9','ema20','rsi14','macd','signal','upper','middle','lower','emaFast','emaSlow','observedEma','wilder')}
    values['volatilityState']=indicator.get('volatilityState')
    prior_volume=indicator.get('volumeMean')
    values['relativeVolume']=bar['volume']/prior_volume if prior_volume and isfinite(prior_volume) and prior_volume>0 else None
    values.update(reference=bar['close'], vwap=vwap,pivotResistance=pivot,structuralResistance=wall,anchoredVwap=anchor,
                  directionalVolume=signed,liquidityPressure=fmean(active_pressure) if active_pressure else None,
                  trendDirection=reading.get('trendDirection',indicator.get('trendDirection')),macdDirection=reading.get('macdDirection'),
                  momentumDirection=reading.get('momentumDirection'))
    values['levels'] = [v for v in (vwap,anchor,pivot,wall,bar['high'],values.get('ema9'),values.get('upper'),*levels)
                        if v is not None and isfinite(v)]
    return values


def pullback_evidence(completed, indicators, scores):
    """Inspect completed candle structure once. The three mechanisms can support different stages of one pullback."""
    if len(completed)<6:
        return dict(qualified=False, reason='missing completed five-minute observations')
    bar, prior = completed[-1], completed[-2]
    c,o,h,l = (bar[k] for k in ('close','open','high','low'))
    body, span = abs(c-o), h-l
    opening_high, opening_low = completed[0]['high'],completed[0]['low']
    turn_high=max(b['high'] for b in completed[:3]) if completed[2]['close']>completed[0]['open'] else None
    atr = indicators.get('atr') or span
    ema = indicators.get('ema9')
    vwap = indicators.get('vwap')
    volume = fmean(b['volume'] for b in completed[-11:-1])
    pivot = indicators.get('pivotResistance')
    resistance = [v for v in (opening_high,turn_high,pivot,vwap,ema) if v is not None and isfinite(v)]
    wick = h-max(o,c) > .5*body and any(h >= level > c for level in resistance)
    rejection=any(level is not None and h>=level>c and h-max(o,c)>.5*body for level in (pivot,turn_high))
    engulf = c < o and prior['close'] > prior['open'] and o >= prior['close'] and c <= prior['open']
    lower_close = c < prior['close'] and c < o
    break_down = c < opening_low <= prior['low'] and span > 0 and body >= .6*span and bar['volume'] > 1.2*volume
    br,rt=completed[-3:-1]
    bearish_retest=(br['close']<opening_low and br['volume']>1.2*volume and
        abs(br['close']-br['open'])>=.6*(br['high']-br['low']) and abs(rt['high']-opening_low)<.1 and
        rt['high']-rt['low']<.5*(br['high']-br['low']) and rt['volume']<br['volume'] and
        l<rt['low'] and body>=.6*span and bar['volume']>rt['volume'])
    orb_fail = prior['close'] >= opening_high and c < opening_high or c < opening_low
    rsi=indicators.get('rsi14')
    upper=indicators.get('upper')
    stretched=vwap is not None and h>=vwap*1.0015 or upper is not None and h>=upper
    mechanisms = {'AtoBot VWAP/EMA': lower_close and (any(prior['close'] >= v > c for v in (vwap,ema) if v is not None)
                   or stretched and (rsi is None or rsi>=55) and bar['volume']>=volume),
                  'Londarth Touch & Turn / pivot': rejection, 'Ascendro volume break': break_down or bearish_retest,
                  'Stocks in Play / CountTrader 5m ORB': orb_fail}
    usable = {n:scores[n] for n in REVERSALS if n in scores and 0<=scores[n]<=1}
    native=scores.get('nativeTerminalReversals',{})
    comparable=[r['probability'] for r in native.values() if r.get('priorDirection')==1 and 'probability' in r]
    classifier = fmean(usable.values()) if usable else None
    terminal_probability=fmean(comparable) if comparable else None
    pressure = indicators.get('liquidityPressure')
    bearish_flow = (indicators.get('momentumDirection') == -1 or pressure is not None and pressure<0
                    or indicators.get('directionalVolume',0) < 0)
    candle = wick or engulf or lower_close and (c-l <= .35*span if span else False)
    model_support=classifier is not None and classifier>=.5 or terminal_probability is not None and terminal_probability>=.5
    supports = sum((any(mechanisms.values()) or candle, bearish_flow, model_support))
    qualified=(candle or lower_close) and supports>=2 and (any(mechanisms.values()) or candle and model_support)
    return dict(qualified=qualified, mechanisms=mechanisms, candleReversal=candle,
                bearishFlow=bearish_flow, reversalModels=usable, nativeTerminalReversals={name:native.get(name,dict(status='unavailable',reason='no matching five-minute model output')) for name in ('Matrix Profile','LightGBM')}, reversalConsensus=classifier,
                reversalTarget='first 10 bp adverse completed close over next up to three five-minute bars, by 10:30',
                terminalReversalConsensus=terminal_probability,volumeRetestIgnition=bearish_retest,
                reversalUnavailable={name:scores.get('unavailableReasons',{}).get(name,'no completed compatible forecast')
                                     for name in REVERSALS if name not in usable}, atr=atr,
                structuralInvalidation=min((r for r in [h,*resistance] if r>c),default=h))
