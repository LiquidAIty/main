# Entity: Trading
# Relationship: Admits and reads scoped Workbench runs and settles their native forecast and bot receipts in the Trading lifecycle store.

from datetime import datetime, timezone
import hashlib
import json
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import psycopg
from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast_store import _insert_forecast, _require_forecast_card


def forecast_slot(component, operation, offset):
    return f'{component}@{offset if operation == "backtest" else 0}'


def begin_run(project_id, deck_id, card_id, owner, *, symbol, timeframe, horizon, end,
              current, historical, bot, bot_inputs, setup):
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.forecast_workbench import FRAMES
    from app.python_models.trading_backtest import _BOTS
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.directional_count import DirectionalCountSetup

    symbol = symbol.strip().upper()
    if (not symbol or len(symbol)>32 or timeframe not in FRAMES or not 1<=horizon<=64
            or any(key not in COMPONENTS for key in (*current,*historical))
            or (bot is not None)!=(bot_inputs is not None)
            or (bot is not None and (bot not in _BOTS or timeframe!='1Day'))):
        raise TradingBoundaryError('workbench_plan_invalid')
    cutoff = _timestamp(end)
    if cutoff > datetime.now(timezone.utc):
        raise TradingBoundaryError('workbench_cutoff_in_future')
    qualification_windows = setup.get('qualificationWindows', 3)
    if type(qualification_windows) is not int or not 3 <= qualification_windows <= 24:
        raise TradingBoundaryError('workbench_qualification_windows_invalid')
    if not setup.get('qualifyForecasts'):
        qualification_windows = 3
    slots = dict.fromkeys([
        *(forecast_slot(key,'current',1) for key in current),
        *(forecast_slot(key,'backtest',i) for key in historical
          for i in range(1, 1 + (qualification_windows if key.startswith('jev.') else 3))),
        *([f'bot@{i}' for i in (1,2,3)] if bot else []),
    ])
    if not slots or not owner:
        raise TradingBoundaryError('workbench_plan_empty')
    if 'directionalCount' in setup:
        count = DirectionalCountSetup.model_validate(setup['directionalCount'])
        setup = {**setup, 'directionalCount': count.model_dump()}
    if setup.get('qualifyForecasts') and (not historical or bot is not None):
        raise TradingBoundaryError('model_qualification_requires_model_only_backtests')
    config = dict(symbol=symbol,timeframe=timeframe,horizon=horizon,dataCutoff=cutoff.isoformat(),
                  market={'assetClass':'US equity','feed':'iex','adjustment':'raw'},bot=bot,
                  current=list(current),historical=list(historical),botInputs=bot_inputs,setup=setup)
    fingerprint = hashlib.sha256(json.dumps(config,sort_keys=True,allow_nan=False).encode()).hexdigest()
    config.update(setupFingerprint=fingerprint,expectedSlots=list(slots))
    run_id = str(uuid4())
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        card = _require_forecast_card(cursor,project_id,deck_id,card_id)
        if (bot or historical) and not card['can_backtest']:
            raise TradingBoundaryError('workbench_backtest_grant_required')
        cursor.execute(
            """INSERT INTO ag_catalog.trading_lifecycle_runs
               (lifecycle_run_id, project_id, deck_id, card_id, card_revision_id, idempotency_key,
                mode, status, symbols, data_provenance, source_execution)
               VALUES (%s,%s,%s,%s,%s,%s,'workbench','running',%s::jsonb,%s::jsonb,%s::jsonb)
               RETURNING created_at""",
            (run_id,project_id,deck_id,card_id,card['current_revision_id'],run_id,json.dumps([symbol]),
             json.dumps(config),json.dumps({'runtime':'workbench','ownerUserId':owner})),
        )
        return dict(workbenchRunId=run_id,setupFingerprint=fingerprint,status='running',
                    createdAt=cursor.fetchone()['created_at'].isoformat())


def settle_slot(project_id, deck_id, card_id, run_id, *, slot, symbol, timeframe, horizon, end, result, bot=None,
                bot_inputs=None,insert_forecast=False, source_forecasts=()):
    from app.python_models.trading_forecast import _timestamp

    with connect_postgres() as connection, connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        card = _require_forecast_card(cursor,project_id,deck_id,card_id)
        cursor.execute(
            """SELECT status,card_revision_id,data_provenance,lifecycle_events
               FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s AND project_id=%s
               AND deck_id=%s AND card_id=%s AND mode='workbench' FOR UPDATE""",
            (run_id,project_id,deck_id,card_id),
        )
        row = cursor.fetchone()
        if not row or row['card_revision_id']!=card['current_revision_id']:
            raise TradingBoundaryError('workbench_run_scope_mismatch')
        config = row['data_provenance']
        if (slot not in config['expectedSlots'] or config['symbol']!=symbol.strip().upper()
            or config['timeframe']!=timeframe or config['horizon']!=horizon or not end
            or config['dataCutoff']!=_timestamp(end).isoformat()
            or (slot.startswith('bot@') and (bot!=config['bot'] or config.get('botInputs')!=bot_inputs))):
            raise TradingBoundaryError('workbench_slot_mismatch')
        if any(event['slot']==slot for event in row['lifecycle_events']):
            return 'already_saved'
        if row['status']!='running':
            raise TradingBoundaryError('workbench_run_closed')
        event = dict(slot=slot,status=result.get('status','complete' if bot else 'error'))
        if bot and event['status']=='complete':
            for forecast in source_forecasts:
                _insert_forecast(cursor, project_id, deck_id, card_id, forecast, card['current_revision_id'])
            event['simulation'] = result
        elif result.get('forecastId'):
            if insert_forecast:
                _insert_forecast(cursor,project_id,deck_id,card_id,result,card['current_revision_id'])
            event['forecastId'] = result['forecastId']
        else:
            event['reason'] = result.get('reason') or 'Result retention unavailable.'
            if event['status']=='complete':
                event['status'] = 'unavailable'
        events = [*row['lifecycle_events'],event]
        done = len(events)==len(config['expectedSlots'])
        called_provider = slot.startswith('jev.') and event['status']=='complete'
        if bot and result.get('condition',{}).get('component')=='jev.direction':
            called_provider = any('jev.direction' in decision.get('consumed',[])
                                  for decision in result.get('conditioned',{}).get('decisions',[]))
        called_provider |= any(forecast.get('component', '').startswith('jev.') for forecast in source_forecasts)
        snapshot = {'format': 'workbench.v1'}
        count_setup = config['setup'].get('directionalCount')
        if done and config['setup'].get('qualifyForecasts'):
            from app.python_models.directional_count import DirectionalCountSetup
            from app.python_models.trading_forecast_qualification import qualify_workbench_forecasts
            archived = _run_forecasts(cursor, project_id, deck_id, card_id,
                        [event for event in events if not event['slot'].endswith('@0')])
            snapshot['forecastQualifications'] = qualify_workbench_forecasts(
                list(archived.values()), DirectionalCountSetup.model_validate(count_setup or {}),
                datetime.now(timezone.utc).isoformat())
            reported = {item['component'] for item in snapshot['forecastQualifications']}
            for key in config['historical']:
                if key.startswith('jev.') and key not in reported:
                    snapshot['forecastQualifications'].append({
                        'component': key, 'status': 'UNAVAILABLE', 'coverage': 0,
                        'reason': 'No Jev historical receipts could be evaluated.',
                    })
        if done and count_setup and count_setup.get('enabled'):
            snapshot['directionalCounts'] = _calculate_counts(cursor, project_id, deck_id, card_id, config, events, count_setup)
        cursor.execute(
            """UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=%s::jsonb,
                 status=CASE WHEN %s THEN 'completed' ELSE 'running' END,
                 snapshot=CASE WHEN %s THEN %s::jsonb ELSE NULL END,
                 finished_at=CASE WHEN %s THEN NOW() ELSE NULL END,
                 model_provider_calls=model_provider_calls OR %s
               WHERE lifecycle_run_id=%s""",
            (json.dumps(events,allow_nan=False),done,done,json.dumps(snapshot,allow_nan=False),done,called_provider,run_id),
        )
        return 'saved'


def retain_slot(project_id, deck_id, card_id, run_id, **slot_data):
    if not run_id:
        return None
    try:
        return settle_slot(project_id,deck_id,card_id,run_id,**slot_data)
    except (TradingBoundaryError,ValueError,TypeError,psycopg.Error):
        return 'unconfirmed'


def _run_forecasts(cursor, project_id, deck_id, card_id, events):
    ids = [UUID(event['forecastId']) for event in events if event.get('forecastId')]
    if not ids:
        return {}
    cursor.execute("""SELECT forecast_id, payload FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND forecast_id=ANY(%s)""",
        (project_id, deck_id, card_id, ids))
    return {str(row['forecast_id']): row['payload'] for row in cursor.fetchall()}


def read_count_qualifications(cursor, project_id, deck_id, symbol, timeframe, horizon, cutoff, as_of, band):
    from app.python_models.directional_count import matching_qualification
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.trading_forecast import _timestamp
    if not cutoff or not as_of:
        return {}
    origin, decision = _timestamp(cutoff), _timestamp(as_of)
    cursor.execute("""SELECT lifecycle_run_id,snapshot->'forecastQualifications' AS reports
        FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND mode='workbench'
        AND status='completed' AND finished_at<=%s AND snapshot ? 'forecastQualifications'
        AND data_provenance->>'symbol'=%s AND data_provenance->>'timeframe'=%s AND data_provenance->>'horizon'=%s
        ORDER BY finished_at DESC,lifecycle_run_id DESC""", (project_id,deck_id,decision,symbol,timeframe,str(horizon)))
    matched = {}
    for row in cursor.fetchall():
        for evidence in row['reports']:
            key = evidence['component']
            if key in COMPONENTS and key not in matched and matching_qualification(
                evidence, key, symbol, timeframe, horizon, origin, decision, band
            ):
                matched[key] = {**evidence, 'workbenchRunId':str(row['lifecycle_run_id'])}
    return matched


def read_live_count(cursor, project_id, deck_id, symbol, timeframe, horizon, cutoff, setup):
    from app.python_models.directional_count import directional_count
    from app.python_models.trading_forecast import _timestamp
    as_of = datetime.now(timezone.utc)
    qualifications = read_count_qualifications(cursor, project_id, deck_id, symbol, timeframe, horizon,
                                               cutoff, as_of, setup.fixedLogReturnBand)
    cursor.execute("""SELECT DISTINCT ON (payload->>'component') payload FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND payload->>'kind'='workbench' AND payload->>'evidenceMode'='issued'
        AND payload->>'symbol'=%s AND payload->>'timeframe'=%s AND payload->>'horizon'=%s
        AND (payload->>'cutoff')::timestamptz=%s AND created_at<=%s
        ORDER BY payload->>'component', created_at DESC, forecast_id DESC""",
        (project_id,deck_id,symbol,timeframe,str(horizon),_timestamp(cutoff),as_of))
    forecasts = {row['payload']['component']:row['payload'] for row in cursor.fetchall()}
    return directional_count(setup, forecasts, symbol=symbol, timeframe=timeframe, horizon=horizon,
                             cutoff=cutoff, qualifications=qualifications, live_at=as_of)


def refresh_held_jev(project, deck, card, plan_id, revision, position, *, execution_id=None):
    """Advance only configured held-paper forecasts on a new completed RSI bar."""
    from app.python_models.forecast_workbench import run_component
    from app.python_models.trading_forecast import _timestamp

    signal = position.get('paperBot') or {}
    entry = position.get('entry') or {}
    if not position.get('openQuantity', 0) > 0 or not all(signal.get(field)
            for field in ('workbenchRunId', 'cutoff', 'symbol', 'horizon')):
        return False
    cutoff = _timestamp(signal['cutoff']).isoformat()
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor, project, deck, card)
        cursor.execute("""SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs
            WHERE lifecycle_run_id=%s AND project_id=%s AND deck_id=%s AND mode='workbench'
              AND status='completed'""", (signal['workbenchRunId'], project, deck))
        saved = cursor.fetchone()
        if not saved:
            return False
        config = saved['data_provenance']
        components = dict.fromkeys((config.get('botInputs') or {}).get('forecastComponents') or [])
        selected = [component for component in components if component in ('jev.direction', 'jev.continuation', 'jev.barrier')]
        if not selected or config.get('bot') != 'rsi_mean_reversion' or config.get('symbol') != signal['symbol']:
            return False
        changed = False
        for component in selected:
            identity = execution_id or f'{plan_id}/{revision}'
            key = f'paper-jev/{project}/{deck}/{card}/{identity}/{component}/{cutoff}'
            cursor.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired", (key,))
            if not cursor.fetchone()['acquired']:
                continue
            forecast_id = str(uuid5(NAMESPACE_URL, key))
            cursor.execute("SELECT 1 FROM ag_catalog.trading_forecasts WHERE forecast_id=%s", (forecast_id,))
            if cursor.fetchone():
                continue
            price = {
                'side': entry.get('side'), 'entryPrice': entry.get('averageFillPrice'),
                'quantity': position['openQuantity'], 'entryOrderId': entry.get('orderId'),
            }
            stop = next((leg['stopPrice'] for leg in position.get('closes', []) if leg.get('stopPrice')), None)
            target = next((leg['limitPrice'] for leg in position.get('closes', []) if leg.get('limitPrice')), None)
            settings = {}
            if component == 'jev.barrier':
                settings['position'] = {key: value for key, value in price.items() if key != 'entryOrderId'}
                if stop and target:
                    low, high = sorted((float(stop), float(target)))
                    settings['levels'] = {'lower': low, 'upper': high}
            result = run_component(signal['symbol'], '1Day', signal['horizon'], component, 'current', cutoff, **settings)
            reference = {'rollingExecutionId': execution_id} if execution_id else {'rollingPlan': {'planId': plan_id, 'revision': revision}}
            result.update(kind='workbench', forecastId=forecast_id, **reference, rollingPosition=price, requestedCutoff=cutoff)
            if result['status'] == 'complete' and _timestamp(result['cutoff']) != _timestamp(cutoff):
                result['status'] = 'unavailable'
                result['reason'] = 'The forecast origin did not match the completed position bar.'
            _insert_forecast(cursor, project, deck, card, result, authority['current_revision_id'], immutable_cache=True)
            changed = True
        return changed


def read_held_jev(cursor, project, deck, card, plan_id, revision, signal, *, execution_id=None):
    from app.python_models.trading_forecast import _timestamp

    predicate, reference = (("payload->>'rollingExecutionId'=%s", (execution_id,)) if execution_id else
                            ("payload->'rollingPlan'->>'planId'=%s AND payload->'rollingPlan'->>'revision'=%s",
                             (plan_id, str(revision))))
    cursor.execute(f"""SELECT payload FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND {predicate}
        ORDER BY created_at DESC, forecast_id DESC LIMIT 12""", (project, deck, card, *reference))
    grouped = {}
    for row in cursor.fetchall():
        result = row['payload']
        group = grouped.setdefault(result['component'], [])
        if not group or (len(group) == 1 and result['status'] == 'complete'):
            group.append(result)
    votes = {row['component']: row for row in (signal or {}).get('votes', [])}
    return [{
        'component': key, 'forecastId': rows[0]['forecastId'],
        'status': ('ERROR' if rows[0]['status'] == 'error' else 'NEEDS_DATA' if rows[0]['status'] != 'complete'
                   or not (signal or {}).get('cutoff') or _timestamp(signal['cutoff']) != _timestamp(rows[0]['cutoff'])
                   else 'current'),
        'cutoff': rows[0].get('requestedCutoff'), 'reason': rows[0].get('reason'),
        'choice': rows[0].get('native', {}).get('label'), 'modelRecipe': rows[0].get('modelRecipe'),
        'previous': {'cutoff': rows[1].get('cutoff'), 'choice': rows[1].get('native', {}).get('label')} if len(rows) > 1 else None,
        'qualification': (votes.get(key, {}).get('qualification') or {}).get('status'),
        'admitted': votes.get(key, {}).get('admitted', False), 'vote': votes.get(key, {}).get('vote'),
    } for key, rows in grouped.items()]


def _calculate_counts(cursor, project_id, deck_id, card_id, config, events, setup):
    from app.python_models.directional_count import DirectionalCountSetup, directional_count
    count = DirectionalCountSetup.model_validate(setup)
    if not count.enabled:
        return {}
    retained = _run_forecasts(cursor, project_id, deck_id, card_id, events)
    windows = {slot.rsplit('@',1)[1]: {} for slot in config['expectedSlots'] if not slot.startswith('bot@')}
    known_cutoffs = {'0':config['dataCutoff']}
    for event in events:
        offset = event['slot'].rsplit('@', 1)[1]
        if cutoff := (event.get('simulation') or {}).get('cutoff'):
            known_cutoffs[offset] = cutoff
        if forecast := retained.get(event.get('forecastId')):
            windows.setdefault(offset, {})[forecast['component']] = forecast
    results = {}
    for offset, forecasts in windows.items():
        origin = next(iter(forecasts.values()), {}).get('cutoff') or known_cutoffs.get(offset)
        now = datetime.now(timezone.utc) if offset == '0' else None
        identity = {field:config[field] for field in ('symbol','timeframe','horizon')}
        qualifications = read_count_qualifications(cursor, project_id, deck_id, **identity,
                                      cutoff=origin, as_of=now or origin, band=count.fixedLogReturnBand)
        results[offset] = directional_count(count, forecasts, **identity, cutoff=origin,
                                           qualifications=qualifications, live_at=now)
    return results


def _simulation_summary(simulation):
    summary = {key: simulation[key] for key in ('start', 'endExclusive', 'cutoff', 'capital', 'condition',
                                                  'brokerOrdersSubmitted') if key in simulation}
    for branch in ('baseline', 'conditioned'):
        if replay := simulation.get(branch):
            summary[branch] = dict(endingValue=replay['endingValue'], fills=len(replay.get('fills', [])),
                                   costs=replay.get('costs'))
            if simulation.get('capital'):
                summary[branch]['returnOnInitialCapital'] = replay['endingValue'] / simulation['capital'] - 1
    if 'blockedDecisions' in simulation:
        summary['blockedDecisions'] = simulation['blockedDecisions']
    return summary


def read_run(cursor, project_id, deck_id, run_id, *, producer_card_id=None, native=False, count_preview=None):
    try:
        identifier = UUID(str(run_id))
    except (TypeError,ValueError) as error:
        raise TradingBoundaryError('workbench_run_id_invalid') from error
    cursor.execute(
        """SELECT * FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s
           AND project_id=%s AND deck_id=%s AND mode='workbench'
           AND card_id=COALESCE(%s,card_id)""",
        (identifier,project_id,deck_id,producer_card_id),
    )
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError('workbench_run_not_found')
    config = row['data_provenance']
    by_slot = {event['slot']: event for event in row['lifecycle_events']}
    events = [by_slot[key] for key in config['expectedSlots'] if key in by_slot]
    forecasts = {}
    ids = [UUID(event['forecastId']) for event in events if event.get('forecastId')]
    if ids:
        cursor.execute("""SELECT forecast_id, CASE WHEN %s THEN payload ELSE
            jsonb_strip_nulls(jsonb_build_object('cutoff',payload->'cutoff','label',payload->'native'->'label',
              'normalized',payload->'normalized','metrics',payload->'metrics')) END AS result
            FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s AND forecast_id=ANY(%s)""",
            (native,project_id,deck_id,row['card_id'],ids))
        forecasts = {str(child['forecast_id']): child['result'] for child in cursor.fetchall()}
    slots = []
    for event in events:
        item = {key:value for key,value in event.items() if key!='simulation'}
        if event.get('forecastId'):
            result = forecasts.get(event['forecastId'])
            if result is None:
                item.update(status='unavailable',reason='Forecast receipt unavailable.')
            else:
                item['result' if native else 'forecastSummary'] = result
        if simulation := event.get('simulation'):
            if native:
                item['simulation'] = simulation
            else:
                item['simulationSummary'] = _simulation_summary(simulation)
        slots.append(item)
    ok = sum(slot['status']=='complete' for slot in slots)
    status = ('incomplete' if row['status']=='running' else
              'completed' if ok==len(slots) else 'partial' if ok else 'failed')
    counts = (row.get('snapshot') or {}).get('directionalCounts')
    if count_preview is not None:
        counts = _calculate_counts(cursor, project_id, deck_id, row['card_id'], config, events, count_preview)
    result = dict(workbenchRunId=str(identifier),projectId=str(row['project_id']),deckId=row['deck_id'],
                producerCardId=row['card_id'],cardRevisionId=str(row['card_revision_id']),
                sourceExecution=row['source_execution'],configuration=config,slots=slots,status=status,
                unresolvedSlots=[key for key in config['expectedSlots'] if key not in by_slot],
                createdAt=row['created_at'].isoformat())
    if counts is not None:
        result['directionalCounts'] = counts
    if reports := (row.get('snapshot') or {}).get('forecastQualifications'):
        result['forecastQualifications'] = reports
    return result
