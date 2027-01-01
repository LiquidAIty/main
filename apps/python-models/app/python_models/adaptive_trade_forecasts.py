# Entity: Trading
# Relationship: Schedules paper reconciliation and observation jobs while keeping forecast research outside automatic execution.

from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
import json
import logging
from os import environ
from threading import Event, RLock

from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trade_count import COUNT_PROJECTION, action_thresholds, count_kind, count_threshold_settings, qualified_trade_evidence
from app.python_models.frogtrader_agreement import SCORING_VERSION, fit_criterion_valid, measured_fit
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast import _bar_windows, _timestamp
from app.python_models.trading_trade_qualification import RULE, validate_issued_forecast

_automation_lock = RLock()
_cycle_lock = RLock()
_entry_lock = RLock()
_automation_enabled = Event()
_automation_scheduler = None


def automation_status():
    with _automation_lock:
        scheduler = _automation_scheduler
        jobs = []
        if scheduler is not None:
            for job in scheduler.get_jobs():
                next_run = getattr(job, 'next_run_time', None)
                jobs.append({
                    'id': str(job.id),
                    'nextRunAt': next_run.isoformat() if hasattr(next_run, 'isoformat') else next_run,
                    'paused': next_run is None,
                    'pending': bool(getattr(job, 'pending', False)),
                })
        return {
            'running': _automation_enabled.is_set(),
            'available': scheduler is not None,
            'schedulerRunning': bool(scheduler is not None and getattr(scheduler, 'running', False)),
            'jobs': sorted(jobs, key=lambda job: job['id']),
        }

@contextmanager
def automation_entry():
    with _entry_lock:
        yield _automation_enabled.is_set()


def set_automation(running):
    with _automation_lock:
        scheduler = _automation_scheduler
        if scheduler is None:
            raise TradingBoundaryError('Trading automation is unavailable for this Project.')
        if running:
            if not _automation_enabled.is_set():
                _automation_enabled.set()
                try:
                    scheduler.resume_job('quarterly-paper-study-mark')
                    scheduler.resume_job('ticker-paper-management')
                except Exception:
                    _automation_enabled.clear()
                    scheduler.pause_job('quarterly-paper-study-mark')
                    scheduler.pause_job('ticker-paper-management')
                    raise
            return automation_status()
        with _entry_lock:
            _automation_enabled.clear()
        scheduler.pause_job('quarterly-paper-study-mark')
        scheduler.pause_job('ticker-paper-management')
        # A cycle that already entered is allowed to settle before stop returns.
        with _cycle_lock:
            pass
        from app.python_models.trading_broker_observation import stop_paper_trade_updates
        stop_paper_trade_updates()
        return automation_status()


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
              AND (r.data_provenance->'executedPlan'->>'qualificationRule'=%s
                OR r.lifecycle_events @> %s::jsonb)
            ORDER BY r.started_at""", (project,RULE,json.dumps([dict(action='open',entryTerms={'qualificationRule':RULE})])))
        runs=cursor.fetchall()
        if not runs:
            return
        observer=_observer()
        for run in runs:
            try:
                read_portfolio_order(project,run['deck_id'],run['card_id'],observer=observer,
                                     execution_id=str(run['lifecycle_run_id']),advance_forecasts=True)
            except (APIError,PostgresError,ValueError,OSError,TypeError,KeyError) as error:
                logging.getLogger(__name__).warning('Position forecast observation unavailable: %s',type(error).__name__)


def start_forecast_observation():
    global _automation_scheduler
    project=environ.get('ALPACA_PAPER_ORDER_PROJECT_ID')
    if not project:
        return None
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.events import EVENT_SCHEDULER_SHUTDOWN
    from app.python_models.trading_broker_observation import stop_paper_trade_updates
    from app.python_models.trading_ticker_lifecycle import monitor_tickers
    from app.python_models.quarterly_paper_study import refresh_quarterly_paper_study

    with _automation_lock:
        if _automation_scheduler is not None and _automation_scheduler.running:
            return _automation_scheduler
    scheduler=BackgroundScheduler(timezone=timezone.utc)
    fill_received=Event()
    def wake():
        fill_received.set()
        if scheduler.running and _automation_enabled.is_set():
            scheduler.modify_job('ticker-paper-management',next_run_time=datetime.now(timezone.utc))
    def reconcile():
        with _cycle_lock:
            while _automation_enabled.is_set():
                fill_received.clear()
                monitor_tickers(project,on_fill=wake)
                if not fill_received.is_set():
                    break
    def refresh():
        with _cycle_lock:
            if _automation_enabled.is_set():
                refresh_quarterly_paper_study(project)
    def shutdown(_):
        global _automation_scheduler
        _automation_enabled.clear()
        stop_paper_trade_updates()
        with _automation_lock:
            if _automation_scheduler is scheduler:
                _automation_scheduler = None
    scheduler.add_listener(shutdown,EVENT_SCHEDULER_SHUTDOWN)
    scheduler.add_job(refresh,'interval',minutes=15,
                      id='quarterly-paper-study-mark',next_run_time=None,
                      max_instances=1,coalesce=True)
    scheduler.add_job(reconcile,'interval',seconds=3,id='ticker-paper-management',
                      next_run_time=None,max_instances=1,coalesce=True)
    scheduler.start()
    with _automation_lock:
        _automation_enabled.clear()
        _automation_scheduler = scheduler
    return scheduler


def forecast_view(selection, events, observations):
    pinned=[item for item in selection.get('forecastConfigurations',[])
            if not selection.get('options') and selection.get('assetClass','equity')=='equity'
            if fit_criterion_valid((item.get('initialFit') or {}).get('criterion'))]
    qualification=selection.get('qualificationRunId')
    revisions=[event['recordedAt'] for event in events if event.get('kind')=='forecast_fit_attached']
    revision=revisions[-1] if revisions else None
    by_configuration={item['configurationId']:item for item in pinned}
    voting_ids={key for key,item in by_configuration.items()
                if count_kind(item['component'],item['initialFit']['criterion'])=='directional'}
    measured={}
    invalid=set()
    newest={}
    failures={}
    validations=[]
    for event in events:
        if event.get('qualificationRunId')!=qualification:
            continue
        if event['kind']=='forecast_validation':
            receipt=event['receipt']
            key=receipt['configurationId']
            if receipt.get('scoringVersion')!=SCORING_VERSION or key not in by_configuration:
                continue
            validations.append(dict(receipt,recordedAt=event.get('recordedAt')))
            measured.setdefault(key,[]).append(receipt)
            if receipt['status']=='INVALID_OUTPUT':
                invalid.add(receipt['forecastId'])
            boundary=receipt.get('observedThrough') or receipt.get('through')
        elif event['kind']=='forecast_refresh_unavailable':
            key=event['configurationId']
            if key not in by_configuration:
                continue
            failures[key]=event
            boundary=event['cutoff']
        else:
            continue
        if boundary and key in voting_ids:
            config=by_configuration[key]
            group=(config['timeframe'],config['horizon'])
            cutoff=_timestamp(boundary)
            newest[group]=max(newest.get(group,cutoff),cutoff)
    observed={}
    for row in sorted(observations,key=lambda item:(_timestamp(item['cutoff']),_timestamp(item.get('issuedAt') or item['cutoff']))):
        key=row['configurationId']
        if (key not in by_configuration or row.get('tradeQualificationId') not in (qualification,None)
                or revision and (not row.get('issuedAt') or _timestamp(row['issuedAt'])<_timestamp(revision))
                or row.get('targetAvailability') and _timestamp(row['issuedAt'])>=_timestamp(row['targetAvailability'][0])):
            continue
        group=(row['timeframe'],row['horizon'])
        cutoff=_timestamp(row['cutoff'])
        if key in voting_ids:
            newest[group]=max(newest.get(group,cutoff),cutoff)
        observed[key]=row
    current=[row for row in observed.values() if row['forecastId'] not in invalid
             and (row['configurationId'] not in voting_ids
                  or _timestamp(row['cutoff'])==newest[row['timeframe'],row['horizon']])]
    group=qualified_trade_evidence(pinned,current,selection['side'],payoff=selection.get('forecastPayoff'),
                                   validations=validations)
    if not group:
        group=[dict(timeframe=None,horizon=None,cutoff=None,count=None,directionalCount=None,volatilityCount=None,
                    investmentCount=None,candles=[],votes=[],sizeEvidence=[],managementEvidence=[],
                    unavailableModels=[],intervalModels=[],supporting=0,opposing=0,neutral=0,participating=0)]
    settings=count_threshold_settings(selection.get('countThresholdSettings'),frogtrader=selection.get('strategy')=='frogtrader')
    outcomes={'exit':[], 'pyramid':[]}
    for event in events:
        step=event.get('step') or {}
        if (event.get('kind')=='count_action_resolved' and event.get('qualificationRunId')==qualification
                and event.get('countProjection')==COUNT_PROJECTION and step.get('action') in outcomes
                and all(key in step for key in ('episode','cutoff','resolvedAt','count','benefit'))):
            outcomes[step['action']].append(step)
    for record in group:
        record['hasVotingEvidence']=bool(record['votes'])
        if selection.get('countManagement'):
            record['countManagement']=selection['countManagement']
        at=record.get('cutoff') or selection.get('qualificationCutoff')
        if at:
            record['countThresholds']=action_thresholds(settings,outcomes,at)
        else:
            record['countThresholds']=action_thresholds(settings,{},datetime.now(timezone.utc).isoformat())

    votes={item['configurationId']:item for record in group for item in record['votes']}
    intervals={model for record in group for model in record['intervalModels']}
    references={model for record in group for model in record.get('referenceModels',())}
    members=[]
    for item in pinned:
        key=item['configurationId']
        row=observed.get(key)
        state=('PARTICIPATING' if key in votes else
               'REFERENCE_ONLY' if item['component'] in references else
               'INTERVAL_ONLY' if item['component'] in intervals else
               'INVALIDATED' if row and row['forecastId'] in invalid else 'UNAVAILABLE')
        recent=measured.get(key,[])
        last=recent[-1] if recent else None
        initial=item['initialFit']
        at=newest.get((item['timeframe'],item['horizon']))
        fit=votes.get(key) or measured_fit(initial,recent,initial['criterion'],as_of=at.isoformat() if at else initial.get('through'))
        members.append(dict(configurationId=key,component=item['component'],state=state,
                            vote=fit.get('vote'),**{name:fit[name] for name in ('fitFactor','correct','incorrect','resolved','correctWeight','incorrectWeight','evidenceIds')},
                            validationStatus=(last['status'] if last and row and last['forecastId']==row['forecastId']
                                              else 'AWAITING_MATURITY' if row else None),
                            cutoff=row['cutoff'] if row else None))
    return dict(members=members,eligible=pinned,forecastEvidence=group,validations=validations,
                _observations=list(observed.values()),availableForecastIds=[row['forecastId'] for row in current],
                countHistory=[event for event in events if event.get('kind')=='adaptive_count_observed'
                              and event.get('qualificationRunId')==qualification
                              and event.get('countProjection')==COUNT_PROJECTION],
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
    pinned={item['configurationId']:item for item in selection.get('forecastConfigurations',[])
            if fit_criterion_valid((item.get('initialFit') or {}).get('criterion'))}
    if not pinned:
        return view
    epoch=selection.get('qualificationRunId')
    revision=next((event.get('recordedAt') for event in reversed(events) if event.get('kind')=='forecast_fit_attached'),None)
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
        if prior.get('receipt',{}).get('status') in ('EVALUATED','INVALID_OUTPUT'):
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
            receipt=validate_issued_forecast(row,pinned[key],observed)
        except (ValueError,OSError,KeyError,TypeError,IndexError) as error:
            receipt=dict(status='UNAVAILABLE',forecastId=row['forecastId'],configurationId=key,
                         component=row['component'],reason=str(error),outcomes=[],scoringVersion=SCORING_VERSION)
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
        signature=[[group['cutoff'],group.get('target'),
                    [[vote['forecastId'],vote['correct'],vote['resolved'],vote['fitFactor']] for vote in group['votes']],
                    [[vote['lead'],vote['correct'],vote['resolved'],vote['fitFactor']]
                     for vote in group.get('kronosFutureVotes',())]]
                   for group in current['forecastEvidence']]
        if (not previous or previous.get('qualificationRunId')!=epoch or previous.get('countProjection')!=COUNT_PROJECTION
                or _timestamp(previous['recordedAt']) <= _timestamp(now) and previous.get('signature')!=signature):
            pending.append(dict(kind='adaptive_count_observed',qualificationRunId=epoch,recordedAt=now.isoformat(),
                                signature=signature,
                                countProjection=COUNT_PROJECTION,
                                scoringVersion=SCORING_VERSION,
                                evidence=current['forecastEvidence']))
        _append(cursor,project,deck,card,execution_id,pending)
    return current
