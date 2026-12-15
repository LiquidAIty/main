# Entity: Trading
# Relationship: Plans forecast cutoffs from pinned native Quant decisions and acquires exact Profit 16 receipts from pinned market inputs.

from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from math import log
from uuid import NAMESPACE_URL, UUID, uuid5

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.forecast_components import COMPONENTS, forecast_recipe
from app.python_models.frogtrader_agreement import answer, kronos_count_path, kronos_future_directions
from app.python_models.quant_count_studies import digest
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _insert_forecast
from app.python_models.trading_trade_qualification import count_outcomes, qualification_plan
from app.python_models.volatility_count import volatility_vote


def daily_bars(ticker, first, last, feed):
    from pandas import Timestamp
    from app.python_models.trading_forecast import _bar_windows, _timestamp

    start = Timestamp(first, tz='America/New_York').tz_convert('UTC')
    end = Timestamp(last, tz='America/New_York').tz_convert('UTC')
    now = Timestamp.now(tz='UTC')
    finished = {label: available for label, available in _bar_windows(start, end, '1Day')
                if start <= label < end and available <= now}
    if not finished:
        raise TradingBoundaryError(f'Complete daily candle coverage is unavailable for {ticker}.')
    # Alpaca's inclusive end compares bar labels. Query the last completed label
    # so an overnight boundary cannot extend the SIP request into real-time data.
    provider_end = max(finished)
    source = get_historical_bars(AlpacaInstrumentRef(symbol=ticker), timeframe='1Day', feed=feed,
                                 start=start.isoformat(), end=provider_end.isoformat(), limit=1000)
    if source.status != 'available' or source.truncated or not source.bars:
        raise TradingBoundaryError(f'Complete daily candle coverage is unavailable for {ticker}.')
    return [dict(timestamp=bar.timestamp, session=_timestamp(bar.timestamp).tz_convert('America/New_York').date().isoformat(),
                 availableAfter=finished[_timestamp(bar.timestamp)].isoformat(),
                 open=bar.open, high=bar.high, low=bar.low, close=bar.close, volume=bar.volume)
            for bar in source.bars if _timestamp(bar.timestamp) in finished]


def forecast_dataset(ticker, target, first, last, feed, models):
    import pandas_market_calendars as calendars
    from app.python_models.forecast_workbench import required_symbols

    symbols = dict.fromkeys(symbol for model in models for symbol in required_symbols(COMPONENTS[model],ticker))
    start = date.fromisoformat(first)-timedelta(days=1000)
    end = date.fromisoformat(last)+timedelta(days=1)
    oldest=date.fromisoformat(target[0]['session'])
    if sum(bar['session']<first for bar in target)<640 and start<oldest:
        older=daily_bars(ticker,start,oldest,feed)
        target=[*[bar for bar in older if bar['session']<target[0]['session']],*target]
    schedule=calendars.get_calendar('NYSE').valid_days(start_date=min(start,date.fromisoformat(target[0]['session'])),end_date=end)
    slots={stamp.date().isoformat():i for i,stamp in enumerate(schedule)}
    markets={ticker:target}
    markets.update({symbol:daily_bars(symbol,start,end,feed) for symbol in symbols if symbol!=ticker})
    return {symbol:dict(rows=bars,slot=[slots[bar['session']] for bar in bars]) for symbol,bars in markets.items()}


def strategy_forecast_schedule(bars, originals, *, starting_capital, evaluation_first, evaluation_last):
    """Plan the native seed demand from decisions and equity known by the development cutoff."""
    from pandas_market_calendars import get_calendar
    from app.python_models.trading_forecast import _timestamp

    closes = [_timestamp(bar['availableAfter']) for bar in bars]
    positions = {close:i for i,close in enumerate(closes)}
    sessions = [bar['session'] for bar in bars]
    if closes != sorted(positions) or len(closes) != len(positions):
        raise ValueError('Expected unique chronological market closes')
    calendar_days = get_calendar('NYSE').valid_days(sessions[0],date.fromisoformat(sessions[-1])+timedelta(days=7))
    if [str(d.date()) for d in calendar_days if str(d.date())<=sessions[-1]] != sessions:
        raise ValueError('A demand schedule requires contiguous NYSE sessions')
    session_closes = dict(zip(sessions,closes,strict=True))
    week_ends = {day.date().isocalendar()[:2]:str(day.date()) for day in calendar_days}
    month_ends = {(day.year,day.month):str(day.date()) for day in calendar_days}
    weekly = [close for close,session in zip(closes,sessions,strict=True) if
              week_ends[date.fromisoformat(session).isocalendar()[:2]]==session]
    frames = {'1Day':closes,'1Week':weekly}
    demand = {frame:defaultdict(set) for frame in frames}
    requests = defaultdict(int)
    qualified = []
    for original in originals:
        if original['status']!='completed' or original['genome']['category']!='original':
            continue
        strategy = original['genome']['strategy']
        before = [row for row in original['equity'] if row['session']<evaluation_first]
        if not before or before[-1]['equity'] <= starting_capital:
            continue
        qualified.append(original['id'])
        frame = '1Week' if strategy['bot']=='weinstein_weekly_breakout' else '1Day'
        available = frames[frame]
        eligible = set(available)
        for decision in original['decisions']:
            if not evaluation_first<=decision['session']<=evaluation_last:
                continue
            cutoff = _timestamp(decision['cutoff'])
            observed = session_closes.get(str(cutoff.tz_convert('America/New_York').date()))
            if observed is None or observed > cutoff:
                raise ValueError('Pinned market was unavailable at the decision cutoff')
            cutoff = observed
            if cutoff not in eligible:
                continue
            local = cutoff.tz_convert('America/New_York').date()
            if strategy['bot']=='monthly_sma_timing' and month_ends[local.year,local.month]!=str(local):
                continue
            if decision.get('action') or decision['signal'].get('entry') or decision['positionDirection']!='flat':
                demand[frame][cutoff].add(original['id'])
                requests[frame]+=1
    result = {}
    for frame, decisions in demand.items():
        available = frames[frame]
        prior = set()
        for cutoff in decisions:
            index = bisect_right(available,cutoff)-1
            prior.update(available[max(0,index-7):index])
        result[frame] = dict(decisionCutoffs=[t.isoformat() for t in sorted(decisions)],
                             calibrationCutoffs=[t.isoformat() for t in sorted(prior)],
                             forecastCutoffs=[t.isoformat() for t in sorted(prior|decisions.keys())],
                             originalRequests=requests[frame],duplicateDecisions=requests[frame]-len(decisions))
    return dict(qualified=qualified,frames=result)


def retain_receipts(cur, scope, study_id, revision, plan, markets, checkpoint, *, horizon=1,
                    retry_unavailable=False, cutoffs=None):
    from app.python_models.forecast_workbench import required_symbols, run_component
    from app.python_models.trading_forecast import _timestamp

    definition=plan['definition']; ticker=definition['ticker']
    profile=plan['studiedProfile']; bars=markets[ticker]['rows']
    models=(*profile['directional'],*profile['volatility'])
    for model in models:
        if forecast_recipe(COMPONENTS[model],'1Day')!=profile['recipes'][model]:
            raise TradingBoundaryError(f'The installed forecast recipe for {model} differs from the frozen Profit 16 recipe.')
    keys={model:required_symbols(COMPONENTS[model],ticker) for model in models}
    timestamps={symbol:[_timestamp(bar['availableAfter']) for bar in market['rows']] for symbol,market in markets.items()}
    resolved={_timestamp(bar['timestamp']):bar['availableAfter'] for bar in bars}
    rows={}; total=plan['coverage']['newForecasts']; done=0; reused=0; unavailable=0; elapsed=0.
    first=plan.get('forecastFirst',definition['first'])
    fitness_first=plan.get('fitnessFirst',first)
    selected = None if cutoffs is None else {_timestamp(cutoff) for cutoff in cutoffs}
    if selected is not None and selected.difference(timestamps[ticker][:-1]):
        raise TradingBoundaryError('A forecast cutoff does not have a pinned origin and next trading session.')

    def progress():
        return dict(phase='forecasting',completed=done,total=total,reused=reused,computed=done-reused,
                    unavailable=unavailable,inferenceSeconds=round(elapsed,3))

    for index,(origin,target) in enumerate(zip(bars,bars[1:])):
        cutoff=_timestamp(origin['availableAfter'])
        if (selected is None and not first<=target['session']<=definition['last']) or (
                selected is not None and cutoff not in selected):
            continue
        if index<639:
            raise TradingBoundaryError(f'{ticker} lacks 640 completed daily candles for the Profit 16 input window.')
        frozen={}
        for symbol,market in markets.items():
            end=bisect_right(timestamps[symbol],cutoff)
            start=max(0,end-640)
            frozen[symbol]={key:values[start:end] for key,values in market.items()}
            frozen[symbol]['slot']=[slot-markets[ticker]['slot'][index] for slot in frozen[symbol]['slot']]
        rows[origin['availableAfter']]={}
        requested=('kronos-mini.ohlc',) if target['session']<fitness_first else models
        for model in requested:
            if not checkpoint(progress()):
                return None
            inputs={symbol:frozen[symbol] for symbol in keys[model]}
            recipe=profile['recipes'][model]
            cache_version='profit16-history-v1' if horizon==1 else f'profit16-history-h{horizon}-v1'
            key=str(uuid5(NAMESPACE_URL,digest([*map(str,scope),cache_version,ticker,plan['marketFeed'],model,recipe,
                                               cutoff.isoformat(),inputs,target['timestamp'],target['availableAfter']])))
            with cur.connection.transaction():
                cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(key,))
                lookup='SELECT payload FROM ag_catalog.trading_forecasts WHERE forecast_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s'
                cur.execute(lookup,(key,*scope))
                saved=cur.fetchone()
                # Preserve pinned failures. Under the original lock, only a successful
                # reconstruction can occupy the corresponding recovery key.
                failed_id=None
                if saved and saved['payload']['status']!='complete':
                    failed_id=key
                    key=str(uuid5(UUID(failed_id),'complete'))
                    cur.execute(lookup,(key,*scope))
                    recovered=cur.fetchone()
                    reason=saved['payload'].get('reason') or ''
                    retry=retry_unavailable and not reason.endswith('_optimizer_not_converged')
                    saved=recovered or (None if retry else saved)
                if saved:
                    row=saved['payload']
                    if row.get('studyId')==str(study_id):
                        elapsed+=row.get('seconds',0.)
                    else:
                        reused+=1
                else:
                    row=run_component(ticker,'1Day',horizon,model,'current',cutoff.isoformat(),decision_cutoff=cutoff.isoformat(),
                        frozen_market={'series':inputs},count_path_horizon=7 if model=='kronos-mini.ohlc' and horizon==1 else None)
                    if row['status']=='complete':
                        if (_timestamp(row['cutoff'])!=cutoff or _timestamp(row['targets'][0])!=_timestamp(target['timestamp'])
                                or row['modelRecipe']!=recipe):
                            raise ValueError(f'{model} returned an incompatible forecast target or recipe.')
                        row['targetAvailability']=[resolved.get(_timestamp(stamp),end)
                            for stamp,end in zip(row['targets'],row['targetAvailability'],strict=True)]
                        for candle in row['native'].get('countPath',()):
                            stamp=_timestamp(candle['target'])
                            if stamp in resolved: candle['availableAfter']=resolved[stamp]
                        row['marketData']['feed']=plan['marketFeed']
                    row.update(forecastId=key,kind='workbench',evidenceMode='reconstructed',studyId=str(study_id))
                    if failed_id:
                        if row['status']!='complete':
                            # Keep the original receipt immutable and report this
                            # attempt to the caller without occupying the recovery key.
                            row['forecastId']=failed_id
                        else:
                            row['recoveredFrom']=failed_id
                    if not failed_id or row['status']=='complete':
                        _insert_forecast(cur,*scope,row,revision,immutable_cache=True)
                    elapsed+=row.get('seconds',0.)
            rows[origin['availableAfter']][model]=row
            done+=1
            unavailable+=row['status']!='complete'
    return rows if checkpoint(progress()) else None


def saved_study_market(cur, scope, plan):
    ticker=plan['definition']['ticker']
    ids=plan['forecastReceiptIds']
    unique=list({UUID(key) for models in ids.values() for key in models.values()})
    cur.execute('SELECT forecast_id,payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s AND forecast_id=ANY(%s)',
                (*scope,unique))
    saved={str(row['forecast_id']):row['payload'] for row in cur.fetchall()}
    if len(saved)!=len(unique):
        raise TradingBoundaryError('The pinned Profit 16 forecast evidence is incomplete.')
    bars=plan['forecastMarket'][ticker]['rows']
    profile=plan['studiedProfile']
    rows={at:{model:saved[key] for model,key in models.items()} for at,models in ids.items()}
    evidence=causal_evidence(ticker,bars,rows,profile)
    evidence['fitFirstSession']=plan.get('forecastFirst',plan['definition']['first'])
    return dict(bars=bars,sessions=[bar['session'] for bar in bars if plan['definition']['first']<=bar['session']<=plan['definition']['last']],
                evidence=evidence,volatility_models=profile['volatility'])


def causal_evidence(ticker, bars, receipts, profile, *, require_direction=True):
    from app.python_models.trading_forecast import _timestamp

    events={}; grades=defaultdict(dict); covered=defaultdict(list); targets={}
    direction=qualification_plan('Profit 16','long','1Day',symbol=ticker,model_ids=profile['directional'])['models']
    moves=[0.]+[log(b['close']/a['close']) for a,b in zip(bars,bars[1:])]
    for index,(origin,target) in enumerate(zip(bars,bars[1:])):
        issued=receipts.get(origin['availableAfter'])
        if not issued: continue
        at=_timestamp(origin['availableAfter']).isoformat(); until=_timestamp(target['availableAfter']).isoformat()
        targets[at]=target['session']
        event=events[at]=dict(votes={},risk={})
        for model,row in issued.items():
            if row['status']!='complete': continue
            covered[model].append(target['session'])
            if model in direction:
                option=direction[model]; use,=option['uses']; criterion=option['criteria'][use]
                first=answer(row); votes={1:first[0]} if first is not None else {}
                paths=kronos_count_path(row,criterion.get('countPathHorizon'))
                votes.update((lead,vote) for lead,_,_,vote in kronos_future_directions(paths))
                event['votes'][model]=votes
                for settled in count_outcomes(row,criterion,use,bars[index+1:index+1+criterion.get('countPathHorizon',1)]):
                    answer_row=settled['measurement']; resolved=_timestamp(answer_row['through']).isoformat()
                    grades[f"{model}@{answer_row.get('lead',1)}"][resolved]=(resolved,answer_row['prediction']==answer_row['actual'],at)
            else:
                detail=row['native']['detail']; predicted=detail['stepVariance'][0]
                mean=detail.get('meanPercentReturn',0)/100
                recent=[(move-mean)**2 for move in moves[index-39:index+1]]
                actual=(moves[index+1]-mean)**2
                projected=volatility_vote(recent,predicted)
                event['risk'][model]=dict(change=projected['vote'],level=None,forecast=predicted,reference=projected['referenceVariance'])
                grades[f'{model}@change'][until]=(until,projected['vote']==volatility_vote(recent,actual)['vote'],at)
    if require_direction and (not events or not any(event['votes'] for event in events.values())):
        raise TradingBoundaryError(f'No usable directional forecasts were retained for {ticker}.')
    return dict(events=events,grades={key:sorted(values.values()) for key,values in grades.items()},
                coverage=dict(covered),targets=targets,days=[bar['session'] for bar in bars])
