# Entity: Trading
# Relationship: Issues session-timed forecast vintages for registered tickers and feeds saved Quant qualification and native model outputs into their paper assignments.

import asyncio
from datetime import datetime,timedelta,timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError


NY=ZoneInfo('America/New_York')
DIRECTIONS={'hmm.direction':'HMM','mlp.direction':'MLP','gaussiannb.direction':'GaussianNB','analogue.direction':'Historical analogue'}
KRONOS='kronos-mini.ohlc'


def _time(value):
    return datetime.fromisoformat(value.replace('Z','+00:00'))


@lru_cache(maxsize=96)
def _session_times(session):
    from app.python_models.trading_forecast import _bar_windows,_timestamp
    midnight=datetime.fromisoformat(session).replace(tzinfo=NY)
    bars=_bar_windows(_timestamp(midnight),_timestamp(midnight+timedelta(days=1)),'5Min')
    today=[(s.to_pydatetime(),e.to_pydatetime()) for s,e in bars if s.astimezone(NY).date()==midnight.date()]
    return (today[0][0],today[-1][1]) if today else None


def _midday_blocks(start,close):
    return max(0,min(6,int((close-start-timedelta(hours=1)).total_seconds()//1800)))


def _path(record):
    if not record:
        return {}
    candles=record.get('native',{}).get('candles',{})
    points=candles.get('points',[])
    ends=record.get('targetAvailability',[])
    if len(points)!=record['horizon'] or len(ends)!=len(points) or any(not p.get('valid',True) for p in points):
        return {}
    return dict(cutoff=record['issuedAt'],contextEnd=record['cutoff'],forecastId=record['forecastId'],
                forecasts=[dict(timestamp=p['timestamp'],availableAfter=t,close=p['close']) for p,t in zip(points,ends)])


def forecast_inputs(cursor,project,deck,assignment,symbol,now):
    from app.python_models.trade_count import qualified_trade_evidence
    from app.python_models.trading_workbench_runs import forecast_configuration

    cursor.execute('''SELECT payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s
        AND payload->>'symbol'=%s AND payload->>'phase'='current' AND payload->>'status'='complete'
        AND payload->>'evidenceMode'='issued' AND created_at>=%s
        AND (payload->>'issuedAt')::timestamptz<=%s ORDER BY created_at''',
        (project,deck,assignment['qualifiedBy'],symbol,now-timedelta(days=10),now))
    rows=[r['payload'] for r in cursor.fetchall()]
    start=now.astimezone(NY).replace(hour=9,minute=30,second=0,microsecond=0)
    anchor=start+timedelta(minutes=30)
    hourly=start+timedelta(hours=1)
    window=_session_times(start.date().isoformat())
    midday=_midday_blocks(*window) if window else 0
    def pick(component,frame,horizon,*,before=None,first=None):
        return next((r for r in reversed(rows) if (r['component'],r['timeframe'],r['horizon'])==(component,frame,horizon)
                     and (not before or _time(r['issuedAt'])<=before)
                     and (first is None or r.get('targets') and _time(r['targets'][0])==first)),None)
    def directional(frame):
        groups={}
        for r in rows:
            if (r['component'] not in DIRECTIONS or r['timeframe']!=frame or r['horizon']!=1
                    or _time(r['issuedAt']).astimezone(NY).date()!=now.astimezone(NY).date()
                    or not r.get('targetAvailability') or _time(r['targetAvailability'][0])<=_time(r['issuedAt'])):
                continue
            key=(r['cutoff'],r['targetAvailability'][0])
            item=groups.setdefault(key,dict(timeframe=frame,originAt=key[0],timestamp=r['issuedAt'],target=key[1],signals={},forecastIds={}))
            decision=r.get('normalized',{}).get('direction')
            if decision not in {'BUY','SELL','NO_TRADE'}:
                continue
            item['signals'][DIRECTIONS[r['component']]]={'BUY':1,'SELL':-1,'NO_TRADE':0}[decision]
            item['forecastIds'][r['component']]=r['forecastId']
            item['timestamp']=max(item['timestamp'],r['issuedAt'])
        return list(groups.values())
    daily=next((r for r in reversed(rows) if r['timeframe']=='1Day' and r['component']==KRONOS and
                _time(r['issuedAt'])<=start and r.get('targets') and _time(r['targets'][0]).astimezone(NY).date()==start.date()),None)
    daily_path=_path(daily).get('forecasts',[])
    handoff=assignment.get('forecastHandoff') or {}
    configs=handoff.get('forecastConfigurations',[])
    observations=[]
    for record in rows:
        if record.get('timeframe')!='1Day' or _time(record['issuedAt'])>start:
            continue
        match=forecast_configuration(record)
        if match:
            observations.append({**record,'configurationId':match['configurationId']})
    evidence=qualified_trade_evidence(configs,observations,'buy') if configs else []
    count=next((r.get('directionalCount') for r in reversed(evidence) if r.get('availableAfter') and
                _time(r['availableAfter'])>start),None)
    envelopes=[]
    for name,sign,q in [('bolt.sequence',1,'0.9'),('chronos2.sequence',-1,'0.1')]:
        item=pick(name,'5Min',12,before=anchor)
        native=(item or {}).get('native',{}).get('detail',{}).get('nativeOutput',{})
        values=native.get('quantiles',{}).get(q,[])
        envelopes.append(dict(cutoff=item['issuedAt'],side=sign,targets=item['targetAvailability'],pricePath=values,
                              forecastId=item['forecastId']) if item and len(values)==len(item['targets']) else {})
    return dict(count=count,countEvidence=evidence[-1] if evidence else {},
                predictedClose=daily_path[0]['close'] if daily_path else None,dailyTarget=daily_path[0]['availableAfter'] if daily_path else None,
                dailyCutoff=(daily or {}).get('issuedAt'),
                openingKronos=_path(pick(KRONOS,'5Min',12,before=start,first=start)),directional=directional('5Min'),
                envelopes=envelopes,midday=_path(pick(KRONOS,'30Min',midday,first=hourly)) if midday else {},
                middayDirections=directional('30Min'),scheduledMiddayBlocks=midday,
                runnerDirections=directional('15Min'),
                continuation=_path(pick(KRONOS,'1Hour',5)),hourlyDirections=directional('1Hour'))


def _slots(now):
    """Use the regular exchange calendar, including holidays and shortened sessions."""
    local=now.astimezone(NY)
    date=local.date().isoformat()
    slots=[(KRONOS,'1Day',64,date), (KRONOS,'1Day',1,date)]
    session=_session_times(date)
    if not session:
        return []
    start,close=session
    if start-timedelta(hours=3)<=now<=start:
        slots += [(KRONOS,'5Min',12,date),('bolt.sequence','5Min',12,date),('chronos2.sequence','5Min',12,date)]
    if start<=now<min(close,start+timedelta(hours=1)):
        bucket=int((now-start).total_seconds()//300)
        slots += [(k,'5Min',1,date+'/'+str(bucket)) for k in DIRECTIONS]
    if start+timedelta(hours=1)<=now<close:
        bucket=int((now-start).total_seconds()//3600)
        half_hour=int((now-start).total_seconds()//1800)
        slots += [(KRONOS,'30Min',_midday_blocks(start,close),date),(KRONOS,'1Hour',5,date)]+[(k,'1Hour',1,date+'/'+str(bucket)) for k in DIRECTIONS]
        if now<start+timedelta(hours=5):
            slots += [(k,'30Min',1,date+'/'+str(half_hour)) for k in DIRECTIONS]
        if start+timedelta(hours=4)<=now<min(close,start+timedelta(hours=5)):
            quarter=int((now-start).total_seconds()//900)
            slots += [(k,'15Min',1,date+'/'+str(quarter)) for k in DIRECTIONS]
    return slots


def _issue(project,deck,quant,symbol,component,frame,horizon):
    from app.python_models.trading_forecast import forecast_market_bars
    return asyncio.run(forecast_market_bars(symbol,frame,projectId=project,deckId=deck,_callerCardId=quant,
                                            component=component,horizon=horizon))


def _save_pipeline(project,deck,symbol,updates):
    from app.python_models.trading_ticker_lifecycle import _lock,_row,_save
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        _lock(cur,project)
        row=_row(cur,project,deck,symbol)
        if row and row['status']=='monitoring':
            pipeline=row['mandate']['pipeline']
            if 'forecastReceipts' in updates:
                pipeline.setdefault('forecastReceipts',{}).update(updates['forecastReceipts'])
            pipeline.update({k:v for k,v in updates.items() if k!='forecastReceipts'})
            _save(cur,row)


def _count_assignment(project,deck,quant,row,policy,source,now):
    from app.python_models.trading_market_evidence import option_underlying
    from app.python_models.trading_forecast import forecast_market_bars
    from app.python_models.trading_workbench_runs import begin_trade_qualification,read_run,refresh_execution_forecast
    from app.python_models.trading_ticker_lifecycle import _lock,_row,_save,_qualify

    symbol=row['symbol']
    side='long' if row['mandate']['direction']=='long' else 'short'
    origin,_=option_underlying(symbol)
    if not origin:
        return
    as_of=origin['availableAfter']
    prior=row['mandate']['pipeline'].get('countFit') or {}
    run_id=prior.get('runId') if prior.get('asOf')==as_of else None
    if not run_id:
        run=begin_trade_qualification(project,deck,quant,symbol=symbol,frame='1Day',end=as_of,
            opportunity='Ticker direction '+symbol,side=side,fitness={'window':64},
            model_ids=['hmm.direction','mlp.direction','gaussiannb.direction','bolt.sequence','chronos2.sequence',KRONOS])
        run_id=run['workbenchRunId']
        _save_pipeline(project,deck,symbol,dict(countFit=dict(runId=run_id,asOf=as_of,status='running')))
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cursor:
        run=read_run(cursor,project,deck,run_id,producer_card_id=quant)
    if run['unresolvedSlots']:
        slot=run['unresolvedSlots'][0].split('@',1)[0]
        asyncio.run(forecast_market_bars(symbol,'1Day',end=as_of,projectId=project,deckId=deck,_callerCardId=quant,
            component=slot,operation='backtest',horizon=run['configuration']['horizon'],workbenchRunId=run_id))
        return
    if not run.get('forecastFits'):
        _save_pipeline(project,deck,symbol,dict(countFit=dict(runId=run_id,asOf=as_of,status='unavailable',
                                                            reason='No completed fitted forecast configuration.')))
        return
    for fit in run['forecastFits']:
        refresh_execution_forecast(project,deck,quant,None,fit['configurationId'],qualification_run_id=run_id,quant_preview=True)
    _save_pipeline(project,deck,symbol,dict(countFit=dict(runId=run_id,asOf=as_of,status='complete')))
    if side!='long':
        return
    with connect_postgres(autocommit=False) as db,db.cursor(row_factory=dict_row) as cur:
        _lock(cur,project)
        current=_row(cur,project,deck,symbol)
        if current['status']!='monitoring':
            return
        session=now.astimezone(NY).date().isoformat()
        if not any(a['strategy']=='managed_scalp' and a.get('session')==session for a in current['assignments']):
            configured=policy.get('strategyParameters',{}).get('scalp_budget',10000)
            _qualify(cur,project,deck,quant,source,current,'managed_scalp',run_id,configured,
                     {'kind':'protective_or_time','cutoff':'10:30','maximumEntries':2},None)
            _save(cur,current)
        params=policy.get('strategyParameters',{})
        day_budget=params.get('primary_intraday_budget')
        if day_budget is None:
            from app.python_models.portfolio_policy import normalize_allocation_policy
            category=next(x for x in normalize_allocation_policy(policy.get('allocationPolicy'))['categories'] if x['id']=='day_trading')
            day_budget=(policy.get('paperBudgetUsd') or 0)*category['targetPercent']/100
        if day_budget and not any(a['strategy']=='count_intraday' and a.get('session')==session for a in current['assignments']):
            _qualify(cur,project,deck,quant,source,current,'count_intraday',run_id,day_budget,
                     {'kind':'hourly_harvest','harvest':'13:30','runnerCutoff':'14:30'},None)
            _save(cur,current)


def _prepare_observations(project,deck,symbol,now):
    from app.python_models.trading_ticker_lifecycle import _row
    from app.python_models.scalp_market import observed_paper_signal
    local=now.astimezone(NY)
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        row=_row(cur,project,deck,symbol)
        assignment=next((a for a in row['assignments'] if a['strategy']=='managed_scalp' and a.get('session')==local.date().isoformat()),None)
        if not assignment:
            return
        inputs=forecast_inputs(cur,project,deck,assignment,symbol,now)
    updates={'forecastInputs':inputs}
    slot=local.replace(minute=local.minute//5*5,second=0,microsecond=0).isoformat()
    prior=row['mandate']['pipeline'].get('scalpObservation') or {}
    published=row['mandate']['pipeline'].get('forecastInputs') or {}
    refresh_groups={}
    for field in ('middayDirections','runnerDirections'):
        current=[item for item in inputs[field] if _time(item['target'])>now]
        ids=sorted(id_ for item in current for id_ in item['forecastIds'].values())
        inputs[field]=current
        inputs[field+'Ids']=ids
        if ids and published.get(field+'Ids')==ids and all(r.get('calibrationStatus')!='unavailable' for r in published.get(field,[])):
            inputs[field]=published[field]
        elif ids:
            refresh_groups[field]=current
    vintages=sorted({r for item in inputs['directional'] if _time(item['target'])>now for r in item['forecastIds'].values()}
                    | {r['forecastId'] for r in inputs['envelopes'] if r.get('forecastId')}
                    | ({inputs['openingKronos']['forecastId']} if inputs['openingKronos'].get('forecastId') else set()))
    morning=(local.hour==10 and local.minute<30 and (prior.get('slot')!=slot or not prior.get('payload',{}).get('asOf')
            or prior.get('forecastIds')!=vintages))
    if morning or refresh_groups:
        with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT payload->>'component' AS model, payload->>'timeframe' AS frame,
                payload->>'cutoff' AS origin, payload->>'issuedAt' AS issued,
                payload#>>'{targetAvailability,0}' AS target,payload#>>'{normalized,direction}' AS direction
                FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND payload->>'symbol'=%s AND payload->>'phase'='current' AND payload->>'status'='complete'
                AND payload->>'evidenceMode'='issued' AND payload->>'horizon'='1'
                AND payload->>'component'=ANY(%s) AND payload->>'timeframe' IN ('5Min','15Min','30Min','1Hour')
                AND created_at>=%s AND (payload->>'issuedAt')::timestamptz<%s ORDER BY created_at""",
                (project,deck,assignment['qualifiedBy'],symbol,list(DIRECTIONS),now-timedelta(days=105),local.replace(hour=0,minute=0,second=0,microsecond=0)))
            history={}
            for r in cur.fetchall():
                if not r['target'] or not r['issued'] or _time(r['target'])<=_time(r['issued']) or r['direction'] not in ('BUY','SELL','NO_TRADE'):
                    continue
                key=(r['frame'],r['origin'],r['target'])
                item=history.setdefault(key,dict(timeframe=r['frame'],originAt=r['origin'],timestamp=r['issued'],target=r['target'],signals={}))
                item['timestamp']=max(item['timestamp'],r['issued'])
                item['signals'][DIRECTIONS[r['model']]]={'BUY':1,'SELL':-1,'NO_TRADE':0}[r['direction']]
        past=list(history.values())
        if refresh_groups:
            from app.python_models.scalp_market import calibrated_session_directions
            for key,current in refresh_groups.items():
                try:
                    inputs[key]=calibrated_session_directions(symbol,local.date().isoformat(),'iex',current,past)
                except (ValueError,RuntimeError,OSError) as error:
                    inputs[key]=[{**r,'calibrationStatus':'unavailable','calibrationReason':str(error)[:300]} for r in current]
    if morning:
        observed=observed_paper_signal({'forecastInputs':{**inputs,'directionalHistory':past},
                                       'session':local.date().isoformat()},symbol,now)
        updates['scalpObservation']=dict(symbol=symbol,session=local.date().isoformat(),slot=slot,forecastIds=vintages,
                                         knownAt=datetime.now(timezone.utc).isoformat(),payload=observed)
    _save_pipeline(project,deck,symbol,updates)


def _option_candidates(project,deck,quant,row,forecast_id,now):
    from app.python_models.count_condor import strategy_library
    from app.python_models.option_vintages import attach_saved_cloud
    from app.python_models.trading_forecast_store import read_forecasts
    from app.python_models.trading_market_evidence import option_chain,option_underlying
    from app.python_models.trading_ticker_lifecycle import _holdings
    from app.python_models.trading_paper_orders import _observer

    symbol=row['symbol']
    prior=row['mandate']['pipeline'].get('optionsCandidates') or {}
    if (prior.get('forecastId')==forecast_id and prior.get('observedAt')
            and now-_time(prior['observedAt'])<timedelta(minutes=15)):
        return
    bar,_=option_underlying(symbol)
    if not bar:
        raise TradingBoundaryError('ticker_option_underlying_unavailable')
    session=now.astimezone(NY).date()
    chain=option_chain(symbol,bar['close'],session)
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        holdings=_holdings(cur,project,row,_observer().broker.api)
    cloud=attach_saved_cloud(project,deck,quant,read_forecasts(project,deck,quant,forecast_id)) if forecast_id else None
    candidates=strategy_library(chain,session,cloud,holdings=holdings)
    _save_pipeline(project,deck,symbol,dict(optionsCandidates=dict(status=chain['status'],forecastId=forecast_id,
        observedAt=now.isoformat(),expiry=chain.get('expiry'),quoteFeed=chain.get('quoteFeed'),candidates=candidates)))


def research_tickers(project,*,intraday=False):
    from app.python_models.trading_ticker_lifecycle import ADVANCE,_lock,_qualify,_row,_save
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_portfolio_plans import _portfolio_settings
    from app.python_models.trading_paper_orders import _observer,_account
    from app.python_models.portfolio_policy import normalize_allocation_policy
    import logging

    now=datetime.now(timezone.utc)
    with connect_postgres() as db,db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS claimed""",(f'ticker-research/{project}/{intraday}',))
        if not cur.fetchone()['claimed']:
            return
        cur.execute("""SELECT m.* FROM ag_catalog.trading_ticker_mandates m WHERE project_id=%s AND status='monitoring'
                        ORDER BY updated_at""",(project,))
        rows=cur.fetchall()
        for row in rows:
            deck,symbol=row['deck_id'],row['symbol']
            try:
                cur.execute("""SELECT c.card_id FROM ag_catalog.agent_cards c JOIN ag_catalog.agent_card_revisions r
                    ON r.revision_id=c.current_revision_id JOIN ag_catalog.deck_card_memberships m
                    ON (m.project_id,m.deck_id,m.card_id)=(c.project_id,c.deck_id,c.card_id)
                    WHERE c.project_id=%s AND c.deck_id=%s AND r.enabled AND r.runtime_profile='quant-analyst'""",(project,deck))
                quants=cur.fetchall()
                if len(quants)!=1:
                    raise TradingBoundaryError('ticker_quant_unavailable')
                quant=quants[0]['card_id']
                require_evidence_card(cur,project,deck,quant,ADVANCE)
                source=dict(runtime='quant_ticker_pipeline',cardId=quant,tickerId=str(row['ticker_id']),observedAt=now.isoformat())
                if not intraday and row['mandate']['direction']=='long':
                    with connect_postgres(autocommit=False) as conn,conn.cursor(row_factory=dict_row) as lock:
                        _lock(lock,project)
                        current=_row(lock,project,deck,symbol)
                        if current['status']=='monitoring':
                            _qualify(lock,project,deck,quant,source,current,'initializer',None,None,None,None)
                            _save(lock,current)
                pipeline=row['mandate']['pipeline']
                receipts=dict(pipeline.get('forecastReceipts',{}))
                for component,frame,h,period in _slots(now):
                    if (frame!='1Day')!=intraday:
                        continue
                    key='/'.join([component,frame,str(h),period])
                    prior=receipts.get(key,{})
                    if prior.get('status')=='complete' or prior.get('at') and now-_time(prior['at'])<timedelta(minutes=5):
                        continue
                    try:
                        result=_issue(project,deck,quant,symbol,component,frame,h)
                        receipts[key]={k:result[k] for k in ('status','forecastId','reason') if k in result}
                    except Exception as error:
                        receipts[key]=dict(status='unavailable',reason=str(error)[:300])
                    receipts[key]['at']=now.isoformat()
                    _save_pipeline(project,deck,symbol,dict(forecastReceipts={key:receipts[key]}))
                if intraday:
                    if row['mandate']['direction']=='long' and 9<=now.astimezone(NY).hour<15:
                        _prepare_observations(project,deck,symbol,datetime.now(timezone.utc))
                    continue
                policy=_portfolio_settings(cur,project,deck,row['trader_card_id'])
                account=_account(_observer().broker.api)
                daily=next((r['forecastId'] for k,r in reversed(receipts.items()) if k.startswith(KRONOS+'/1Day/64/')
                            and r.get('status')=='complete' and r.get('forecastId')),None)
                try:
                    _option_candidates(project,deck,quant,row,daily,now)
                except Exception as error:
                    _save_pipeline(project,deck,symbol,dict(optionsCandidates=dict(status='unavailable',forecastId=daily,
                                   observedAt=now.isoformat(),reason=str(error)[:300],candidates=[])))
                if row['mandate']['direction']!='bearish_only':
                    try:
                        _count_assignment(project,deck,quant,row,policy,source,now)
                    except Exception as error:
                        _save_pipeline(project,deck,symbol,dict(countError=str(error)[:300]))
                if daily and row['mandate']['direction']=='long':
                    from app.python_models.trading_backtest import qualify_ticker_strategies
                    categories=normalize_allocation_policy(policy.get('allocationPolicy'))['categories']
                    share=next(x['targetPercent'] for x in categories if x['id']=='swing_trading')
                    budget=min(float(account.equity)*share/100,float(account.cash),policy.get('paperBudgetUsd') or float(account.cash))
                    if budget>0:
                        selection=qualify_ticker_strategies(project,deck,quant,symbol,daily,budget,end=now.date().isoformat())
                        _save_pipeline(project,deck,symbol,dict(strategyQualification=selection))
                        candidates=selection.get('candidates') or []
                        if candidates and selection.get('status')=='complete':
                            best=max((x for x in candidates if x.get('lossAdjustedEfficiency') is not None),
                                     key=lambda x:x['lossAdjustedEfficiency'],default=None)
                            if best:
                                with connect_postgres(autocommit=False) as conn,conn.cursor(row_factory=dict_row) as lock:
                                    _lock(lock,project)
                                    current=_row(lock,project,deck,symbol)
                                    if not any(a['sleeve']=='swing' and a['status'] not in ('closed','no_fill','withdrawn') for a in current['assignments']):
                                        _qualify(lock,project,deck,quant,source,current,best['bot'],best['backtestId'],budget,
                                                 {'kind':'native_exit','qualificationRunId':best['backtestId']},None)
                                        _save(lock,current)
            except Exception as error:
                _save_pipeline(project,deck,symbol,dict(error=str(error)[:300]))
                logging.getLogger(__name__).warning('Ticker research unavailable for %s: %s',symbol,type(error).__name__)
