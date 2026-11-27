# Entity: Trading
# Relationship: Schedules FrogTrader forecast observation, validates issued forecasts, and derives participation from the paper execution ledger.

from datetime import datetime, timedelta, timezone
import json
import logging
from os import environ

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trade_count import qualified_trade_evidence
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast import _bar_windows, _timestamp
from app.python_models.trading_trade_qualification import validate_issued_forecast


def observe_open_trade_forecasts(project):
    from alpaca.common.exceptions import APIError
    from psycopg import Error as PostgresError
    from app.python_models.trading_paper_orders import _observer, paper_order_enabled, read_portfolio_order

    if not paper_order_enabled(project):
        return
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS claimed',
                       (f'paper-forecast-observation/{project}',))
        if not cursor.fetchone()['claimed']:
            return
        cursor.execute("""SELECT r.lifecycle_run_id,r.deck_id,r.card_id FROM ag_catalog.trading_lifecycle_runs r
            WHERE r.project_id=%s AND r.mode='broker_paper' AND r.status='running'
              AND (r.data_provenance->'executedPlan'->>'strategy'='frogtrader'
                OR r.lifecycle_events @> '[{"action":"open","entryTerms":{"strategy":"frogtrader"}}]'::jsonb)
            ORDER BY r.started_at""", (project,))
        runs=cursor.fetchall()
        if not runs:
            return
        observer=_observer()
        for run in runs:
            try:
                read_portfolio_order(project,run['deck_id'],run['card_id'],observer=observer,
                                     execution_id=str(run['lifecycle_run_id']),advance_forecasts=True)
            except (APIError,PostgresError,ValueError,OSError,TypeError,KeyError) as error:
                logging.getLogger(__name__).warning('FrogTrader forecast observation unavailable: %s',type(error).__name__)


def start_forecast_observation():
    project=environ.get('ALPACA_PAPER_ORDER_PROJECT_ID')
    if not project:
        return None
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler=BackgroundScheduler(timezone=timezone.utc)
    scheduler.add_job(observe_open_trade_forecasts,'interval',minutes=5,args=(project,),
                      id='frogtrader-forecast-observation',next_run_time=datetime.now(timezone.utc),
                      max_instances=1,coalesce=True)
    scheduler.start()
    return scheduler


def forecast_view(selection, events, observations):
    pinned=selection.get('forecastConfigurations',[])
    qualification=selection.get('qualificationRunId')
    preference=next((event for event in reversed(events) if event.get('kind')=='forecast_preference'),{})
    count_mode=preference.get('countMode','with_count')
    disabled=set(preference.get('disabledConfigurations',[]))
    qualified={item['configurationId'] for item in pinned
               if any(use.get('status')=='PASS' for use in item.get('qualifiedUses',[]))}
    revision=next((event.get('recordedAt') for event in reversed(events)
                   if event.get('kind')=='forecast_qualification_revised'),None)
    states={}
    validations=[]
    failures={}
    for event in events:
        kind=event.get('kind')
        if kind=='forecast_validation':
            receipt=event['receipt']
            validations.append({**receipt,'recordedAt':event.get('recordedAt')})
            if event.get('qualificationRunId')==qualification:
                key=receipt['configurationId']
                state=states.setdefault(key,{'invalidated':False})
                if any(row['status']=='FAIL' for row in receipt['outcomes']):
                    state['invalidated']=True
                state['lastValidation']=receipt
        elif kind=='forecast_refresh_unavailable' and event.get('qualificationRunId')==qualification:
            failures[event['configurationId']]=event
    observations=[item for item in observations
                  if item.get('tradeQualificationId') in (qualification,None)
                  and (not item.get('targetAvailability') or _timestamp(item['issuedAt'])<_timestamp(item['targetAvailability'][0]))
                  and (not revision or item.get('issuedAt') and _timestamp(item['issuedAt'])>=_timestamp(revision))
                  and (item['configurationId'] not in failures or
                       _timestamp(item['cutoff'])>=_timestamp(failures[item['configurationId']]['cutoff']))]
    eligible=[item for item in pinned if item['configurationId'] in qualified and item['configurationId'] not in disabled
              and not states.get(item['configurationId'],{}).get('invalidated')]
    group=qualified_trade_evidence(eligible,observations,selection['side'],payoff=selection.get('forecastPayoff'))
    if not group:
        group=[dict(timeframe=pinned[0]['timeframe'] if pinned else None,horizon=pinned[0]['horizon'] if pinned else None,
                    cutoff=None,count=0,votes=[],sizeEvidence=[],managementEvidence=[],unavailableModels=[],
                    supporting=0,opposing=0,neutral=0,participating=0,passingUses=0)]
    for record in group:
        if count_mode=='without_count':
            record.update(count=0,votes=[],supporting=0,opposing=0,neutral=0,participating=0)
        record['count']=record['count'] if record['count'] is not None else 0
        record['hasVotingEvidence']=bool(record['votes'])
    votes={item['configurationId']:item['vote'] for record in group for item in record['votes']}
    observed={item['configurationId']:item for item in observations}
    members=[]
    for item in pinned:
        key=item['configurationId']
        state=states.get(key,{})
        current=observed.get(key)
        phase=('INVALIDATED' if state.get('invalidated') else
               'INAPPLICABLE' if key not in qualified else 'DISABLED' if key in disabled else
               'PARTICIPATING' if key in votes else 'UNAVAILABLE' if not current else 'AVAILABLE')
        last=state.get('lastValidation')
        members.append(dict(configurationId=key,component=item['component'],state=phase,qualified=key in qualified,
                            vote=votes.get(key),
                            validationStatus=(last['status'] if last and current and last['forecastId']==current['forecastId']
                                              else 'AWAITING_MATURITY' if current else None),
                            native={key:value for key,value in current.get('native',{}).items() if key in ('label','value')}
                            if current else None,cutoff=current.get('cutoff') if current else None))
    return dict(members=members,eligible=eligible,forecastEvidence=group,validations=validations,countMode=count_mode,
                _observations=observations,
                availableForecastIds=[item['forecastId'] for item in observations],
                countHistory=[event for event in events if event.get('kind')=='adaptive_count_observed'],
                tradingDecisions=[event for event in events if event.get('kind') in (
                    'broker_order_acknowledged','forecast_management_evidence')],
                refreshFailures=list(failures.values()))


def _booked(cursor,project,deck,card,execution_id,*,lock=False):
    from app.python_models.trading_paper_orders import _executed_trade

    if lock:
        cursor.execute("""SELECT lifecycle_run_id FROM ag_catalog.trading_lifecycle_runs
              WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s AND mode='broker_paper'
              FOR UPDATE""",(project,deck,card,execution_id))
    return _executed_trade(cursor,project,deck,card,execution_id)


def _append(cursor,project,deck,card,execution_id,events):
    if events:
        cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s::jsonb
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s
              AND mode='broker_paper' AND status='running'""",
            (json.dumps(events,allow_nan=False),project,deck,card,execution_id))


def set_trade_forecast_preference(project,deck,card,execution_id,*,count_mode=None,configuration_id=None,enabled=None):
    from app.python_models.trading_evidence import require_evidence_card

    mode_change=count_mode in ('with_count','without_count') and configuration_id is None and enabled is None
    model_change=count_mode is None and configuration_id is not None and type(enabled) is bool
    if not (mode_change or model_change):
        raise TradingBoundaryError('paper_forecast_preference_invalid')
    with connect_postgres() as connection,connection.transaction(),connection.cursor(row_factory=dict_row) as cursor:
        authority=require_evidence_card(cursor,project,deck,card,'trading.get_state')
        if authority['runtime_profile']!='trading':
            raise TradingBoundaryError('paper_forecast_saved_trader_required')
        booked=_booked(cursor,project,deck,card,execution_id,lock=True)
        selection=booked['selection'] or {}
        if booked['status']!='running' or selection.get('strategy')!='frogtrader':
            raise TradingBoundaryError('paper_forecast_requires_active_paper_execution')
        view=forecast_view(selection,booked['lifecycle_events'],[])
        disabled={item['configurationId'] for item in view['members'] if item['state']=='DISABLED'}
        if model_change:
            member=next((item for item in view['members'] if item['configurationId']==configuration_id),None)
            if not member or not member['qualified'] or member['state']=='INVALIDATED':
                raise TradingBoundaryError('paper_forecast_configuration_not_eligible')
            if enabled:
                disabled.discard(configuration_id)
            else:
                disabled.add(configuration_id)
        event=dict(kind='forecast_preference',countMode=count_mode or view['countMode'],
                   disabledConfigurations=sorted(disabled),recordedAt=datetime.now(timezone.utc).isoformat())
        _append(cursor,project,deck,card,execution_id,[event])
        return event


def retain_refresh_failure(project,deck,card,execution_id,qualification_id,configuration_id,cutoff,reason):
    with connect_postgres() as connection,connection.transaction(),connection.cursor(row_factory=dict_row) as cursor:
        booked=_booked(cursor,project,deck,card,execution_id,lock=True)
        selection=booked['selection'] or {}
        if selection.get('qualificationRunId')!=qualification_id:
            return
        attempts=[row for row in booked['lifecycle_events'] if row.get('kind')=='forecast_refresh_unavailable'
                  and row.get('qualificationRunId')==qualification_id
                  and row.get('configurationId')==configuration_id and row.get('cutoff')==cutoff]
        now=datetime.now(timezone.utc)
        if len(attempts)>=2 or attempts and _timestamp(now)-_timestamp(attempts[-1]['recordedAt'])<timedelta(minutes=5):
            return
        _append(cursor,project,deck,card,execution_id,[dict(kind='forecast_refresh_unavailable',
            qualificationRunId=qualification_id,configurationId=configuration_id,cutoff=cutoff,reason=reason,
            attempt=len(attempts)+1,recordedAt=now.isoformat())])


def read_adaptive_issued_forecasts(cursor,project,deck,card,execution_id,epoch,*,history=False):
    cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s
          AND payload->>'evidenceMode'='issued' AND payload ? 'configurationId' AND (
            (card_id=%s AND payload->>'rollingExecutionId'=%s
              AND COALESCE(payload->>'tradeQualificationId',%s) IS NOT DISTINCT FROM %s)
            OR (payload->>'qualificationRunId'=%s AND (payload->>'issuedAt')::timestamptz <=
                (SELECT (e->'order'->>'submittedAt')::timestamptz FROM ag_catalog.trading_lifecycle_runs r
                 CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) e
                 WHERE r.lifecycle_run_id=%s AND e->>'action'='open' AND e ? 'entryTerms' LIMIT 1)))
          ORDER BY (payload->>'cutoff')::timestamptz,created_at""",
          (project,deck,card,execution_id,epoch,epoch,epoch,execution_id))
    candidates=[r['payload'] for r in cursor.fetchall()]
    return candidates if history else list({row['configurationId']:row for row in candidates}.values())


def adapt_trade_forecasts(project,deck,card,execution_id,booked,observations,*,validate=True):
    selection=booked['selection']
    events=booked['lifecycle_events']
    view=forecast_view(selection,events,observations)
    if not validate or booked['status']!='running':
        return view
    pinned={item['configurationId']:item for item in selection.get('forecastConfigurations',[]) if item.get('qualifiedUses')}
    if not pinned:
        return view
    epoch=selection.get('qualificationRunId')
    revision=next((event.get('recordedAt') for event in reversed(events) if event.get('kind')=='forecast_qualification_revised'),None)
    validated={event['receipt']['forecastId']:event for event in events
               if event.get('kind')=='forecast_validation' and event.get('qualificationRunId')==epoch}
    now=datetime.now(timezone.utc)
    with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
        candidates=read_adaptive_issued_forecasts(cursor,project,deck,card,execution_id,epoch,history=True)
    current_by_model={}
    pending=[]
    bars={}
    for row in candidates:
        key=row.get('configurationId')
        if (key not in pinned or row.get('rollingExecutionId') and row.get('tradeQualificationId') not in (None,epoch)
                or revision and _timestamp(row['issuedAt'])<_timestamp(revision)):
            continue
        if any(row.get(field)!=pinned[key].get(field) for field in ('symbol','timeframe','horizon','modelRecipe','marketData')):
            continue
        if not row.get('targetAvailability') or _timestamp(row['issuedAt'])>=_timestamp(row['targetAvailability'][0]):
            continue
        current_by_model[key]=row
        prior=validated.get(row['forecastId'],{})
        if prior.get('receipt',{}).get('status')=='EVALUATED':
            continue
        frame=row['timeframe']
        if frame not in bars:
            completed=[end for _,end in _bar_windows(_timestamp(now)-timedelta(days=15),
                                                      _timestamp(now),frame) if end<=_timestamp(now)]
            bars[frame]=max(completed) if completed else None
        observed=bars[frame]
        if observed is None or not row.get('targetAvailability') or _timestamp(row['targetAvailability'][0])>observed:
            continue
        same_bar=prior.get('observedAt')==observed.isoformat()
        attempts=prior.get('attempt',1) if same_bar else 0
        if same_bar and (attempts>=2 or prior['receipt']['status']!='UNAVAILABLE'
                         or _timestamp(now)-_timestamp(prior['recordedAt'])<timedelta(minutes=5)):
            continue
        try:
            receipt=validate_issued_forecast(row,pinned[key],observed,selection.get('forecastTolerances'))
        except (ValueError,OSError,KeyError,TypeError,IndexError) as error:
            receipt=dict(status='UNAVAILABLE',forecastId=row['forecastId'],configurationId=key,
                         component=row['component'],reason=str(error),outcomes=[])
        original=next((vote['vote'] for event in reversed(events) if event.get('kind')=='adaptive_count_observed'
                       for group in event['evidence'] for vote in group['votes']
                       if vote.get('forecastId')==row['forecastId']),None)
        if original is None:
            original=next((vote['vote'] for group in selection.get('entryForecastEvidence',[])
                           for vote in group['votes'] if vote.get('forecastId')==row['forecastId']),None)
        receipt['originalVote']=original
        pending.append(dict(kind='forecast_validation',qualificationRunId=epoch,observedAt=observed.isoformat(),attempt=attempts+1,
                            recordedAt=now.isoformat(),receipt=receipt))
    with connect_postgres() as connection,connection.transaction(),connection.cursor(row_factory=dict_row) as cursor:
        latest=_booked(cursor,project,deck,card,execution_id,lock=True)
        latest_events=latest['lifecycle_events']
        latest_selection=latest['selection'] or selection
        if latest_selection.get('qualificationRunId')!=epoch or latest['status']!='running':
            return forecast_view(latest_selection,latest_events,observations)
        retained={(event.get('qualificationRunId'),event['receipt']['forecastId'],event['observedAt'],event.get('attempt',1))
                  for event in latest_events if event.get('kind')=='forecast_validation'}
        pending=[event for event in pending if (epoch,event['receipt']['forecastId'],event['observedAt'],event['attempt']) not in retained]
        current=forecast_view(latest_selection,latest_events+pending,list(current_by_model.values()))
        previous=next((event for event in reversed(latest_events) if event.get('kind')=='adaptive_count_observed'),None)
        signature=[(group['cutoff'],group['count'],[vote['forecastId'] for vote in group['votes']])
                   for group in current['forecastEvidence']]
        signature=[list(item) for item in signature]
        if (not previous or previous.get('qualificationRunId')!=epoch
                or _timestamp(previous['recordedAt']) <= _timestamp(now) and previous.get('signature')!=signature):
            pending.append(dict(kind='adaptive_count_observed',qualificationRunId=epoch,recordedAt=now.isoformat(),
                                signature=signature,
                                evidence=current['forecastEvidence']))
        _append(cursor,project,deck,card,execution_id,pending)
    return current
