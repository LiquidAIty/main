# Entity: Trading
# Relationship: Settles scoped Workbench receipts and refreshes Quant-selected configurations for existing paper executions.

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
        if bot and not card['can_backtest']:
            raise TradingBoundaryError('workbench_backtest_grant_required')
        if historical:
            _require_forecast_card(cursor, project_id, deck_id, card_id, grant='backtest_market_bars')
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
        if done and config['setup'].get('qualifyForecasts'):
            from app.python_models.trading_forecast_qualification import qualify_workbench_forecasts
            archived = _run_forecasts(cursor, project_id, deck_id, card_id,
                        [event for event in events if not event['slot'].endswith('@0')])
            snapshot['forecastQualifications'] = qualify_workbench_forecasts(
                list(archived.values()),
                datetime.now(timezone.utc).isoformat())
            reported = {item['component'] for item in snapshot['forecastQualifications']}
            for key in config['historical']:
                if key.startswith('jev.') and key not in reported:
                    snapshot['forecastQualifications'].append({
                        'component': key, 'status': 'UNAVAILABLE', 'coverage': 0,
                        'reason': 'No Jev historical receipts could be evaluated.',
                    })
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


def forecast_configuration(row):
    from app.python_models.forecast_components import COMPONENTS

    component, symbol, frame, horizon = (row.get(key) for key in ('component', 'symbol', 'timeframe', 'horizon'))
    market, recipe = row.get('marketData'), row.get('modelRecipe')
    if component not in COMPONENTS or not recipe or market != dict(symbol=symbol, timeframe=frame, feed='iex', adjustment='raw'):
        return None
    keys = dict(component=component, symbol=symbol, timeframe=frame, horizon=horizon, marketData=market,
                modelRecipe=recipe, resolvedModel=row.get('native', {}).get('detail', {}).get('resolvedModel'))
    config_id = str(uuid5(NAMESPACE_URL, json.dumps(keys, sort_keys=True, allow_nan=False)))
    return dict(**keys, configurationId=config_id)


def tested_forecast_configurations(cursor, project, deck, card, symbol, forecast_ids):
    from app.python_models.forecast_components import COMPONENTS

    references = list(dict.fromkeys(str(value) for value in forecast_ids))
    rows = _run_forecasts(cursor, project, deck, card, [{'forecastId': value} for value in references])
    configurations = {}
    for identifier in references:
        row = rows.get(identifier) or {}
        component, frame, horizon = (row.get(key) for key in ('component', 'timeframe', 'horizon'))
        market = row.get('marketData')
        recipe = row.get('modelRecipe')
        if (row.get('kind') != 'workbench' or row.get('status') != 'complete' or row.get('phase') != 'backtest'
                or row.get('symbol') != symbol or component not in COMPONENTS or not recipe
                or market != dict(symbol=symbol, timeframe=frame, feed='iex', adjustment='raw')
                or not row.get('actual') or (row.get('metrics') or {}).get('value') is None):
            raise TradingBoundaryError(f'quant_tested_forecast_receipt_invalid:{identifier}')
        configuration = forecast_configuration(row)
        config_id = configuration['configurationId']
        if config_id in configurations:
            configurations[config_id]['backtestReceiptIds'].append(identifier)
            continue
        configurations[config_id] = dict(**configuration, backtestReceiptIds=[identifier])
    return list(configurations.values())


def refresh_execution_forecast(project, deck, card, execution_id, configuration_id):
    from datetime import timedelta
    from app.python_models.forecast_components import COMPONENTS, forecast_recipe
    from app.python_models.forecast_workbench import run_component
    from app.python_models.trading_forecast import _bar_windows, _timestamp
    from app.python_models.trading_paper_orders import read_portfolio_order

    from app.python_models.trading_forecast_store import require_forecast_card

    try:
        execution_id, configuration_id = str(UUID(execution_id)), str(UUID(configuration_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise TradingBoundaryError('paper_forecast_execution_or_configuration_id_invalid') from error
    authority = require_forecast_card(project, deck, card, grant='trading.refresh_forecast')
    if authority['runtime_profile'] != 'trading':
        raise TradingBoundaryError('paper_forecast_saved_trader_required')
    position = read_portfolio_order(project, deck, card, execution_id=execution_id)
    status = position.get('lifecycleStatus')
    if status not in {'PENDING', 'PARTIAL_FILL', 'FILLED'} or position.get('managementStatus') == 'broker_position_mismatch':
        raise TradingBoundaryError('paper_forecast_requires_active_paper_execution')
    configuration = next((item for item in (position.get('executedPlan') or {}).get('forecastConfigurations', [])
                          if item['configurationId'] == configuration_id), None)
    if not configuration:
        raise TradingBoundaryError('paper_forecast_quant_configuration_not_found')
    symbol, frame, component, horizon = (configuration[field] for field in ('symbol', 'timeframe', 'component', 'horizon'))
    recipe = configuration['modelRecipe']
    question = recipe.get('marketQuestion') or {}
    settings = dict(benchmark=question.get('benchmark', 'SPY'), levels=question.get('levels'))
    if component not in COMPONENTS or forecast_recipe(COMPONENTS[component], frame, **settings) != recipe:
        raise TradingBoundaryError('paper_forecast_tested_model_recipe_changed')
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    cutoffs = [available for _, available in _bar_windows(now - timedelta(days=15), now, frame) if available <= now]
    if not cutoffs:
        raise TradingBoundaryError('paper_forecast_completed_market_window_unavailable')
    cutoff = max(cutoffs)
    key = json.dumps(['paper-forecast', project, deck, card, execution_id, configuration_id, cutoff.isoformat()])
    forecast_id = str(uuid5(NAMESPACE_URL, key))
    with connect_postgres() as connection, connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor, project, deck, card, grant='trading.refresh_forecast')
        if authority['runtime_profile'] != 'trading':
            raise TradingBoundaryError('paper_forecast_saved_trader_required')
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (key,))
        cursor.execute('SELECT payload FROM ag_catalog.trading_forecasts WHERE forecast_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s',
                       (forecast_id, project, deck, card))
        if prior := cursor.fetchone():
            return {**prior['payload'], 'persistence': {'status': 'already_saved'}}
        result = run_component(symbol, frame, horizon, component, 'current', cutoff.isoformat(), **settings)
        if result['status'] != 'complete':
            raise TradingBoundaryError(f"paper_forecast_inference_failed:{component}:{result.get('reason') or result['status']}")
        if _timestamp(result['cutoff']) != cutoff:
            raise TradingBoundaryError('paper_forecast_completed_bar_not_yet_observed')
        if (result.get('modelRecipe') != recipe or result.get('marketData') != configuration['marketData']
                or (configuration.get('resolvedModel') and configuration['resolvedModel'] !=
                    result.get('native', {}).get('detail', {}).get('resolvedModel'))):
            raise TradingBoundaryError('paper_forecast_tested_model_recipe_changed')
        result.update(kind='workbench', forecastId=forecast_id, rollingExecutionId=execution_id,
                      configurationId=configuration_id, requestedCutoff=cutoff.isoformat())
        _insert_forecast(cursor, project, deck, card, result, authority['current_revision_id'], immutable_cache=True)
    return {**result, 'persistence': {'status': 'saved'}}


def read_operating_forecasts(cursor, project, deck, card, execution_id):
    cursor.execute("""SELECT DISTINCT ON (payload->>'configurationId') payload FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'rollingExecutionId'=%s
          AND payload ? 'configurationId'
        ORDER BY payload->>'configurationId', created_at DESC, forecast_id DESC""", (project, deck, card, execution_id))
    return [{key: row['payload'][key] for key in ('forecastId', 'configurationId', 'symbol', 'timeframe', 'horizon',
             'component', 'cutoff', 'issuedAt', 'status', 'normalized') if key in row['payload']}
            for row in cursor.fetchall()]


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


def read_run(cursor, project_id, deck_id, run_id, *, producer_card_id=None, native=False):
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
    result = dict(workbenchRunId=str(identifier),projectId=str(row['project_id']),deckId=row['deck_id'],
                producerCardId=row['card_id'],cardRevisionId=str(row['card_revision_id']),
                sourceExecution=row['source_execution'],configuration=config,slots=slots,status=status,
                unresolvedSlots=[key for key in config['expectedSlots'] if key not in by_slot],
                createdAt=row['created_at'].isoformat())
    if reports := (row.get('snapshot') or {}).get('forecastQualifications'):
        result['forecastQualifications'] = reports
    return result
