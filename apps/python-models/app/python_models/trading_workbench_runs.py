# Entity: Trading
# Relationship: Admits and reads scoped Workbench runs and settles their native forecast and bot receipts in the Trading lifecycle store.

from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID, uuid4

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
    slots = dict.fromkeys([
        *(forecast_slot(key,'current',1) for key in current),
        *(forecast_slot(key,'backtest',i) for i in (1,2,3) for key in historical),
        *([f'bot@{i}' for i in (1,2,3)] if bot else []),
    ])
    if not slots or not owner:
        raise TradingBoundaryError('workbench_plan_empty')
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
                bot_inputs=None,insert_forecast=False):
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
        called_provider = slot.startswith('jev.direction@') and event['status']=='complete'
        if bot and result.get('condition',{}).get('component')=='jev.direction':
            called_provider = any('jev.direction' in decision.get('consumed',[])
                                  for decision in result.get('conditioned',{}).get('decisions',[]))
        cursor.execute(
            """UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=%s::jsonb,
                 status=CASE WHEN %s THEN 'completed' ELSE 'running' END,
                 snapshot=CASE WHEN %s THEN '{"format":"workbench.v1"}'::jsonb ELSE NULL END,
                 finished_at=CASE WHEN %s THEN NOW() ELSE NULL END,
                 model_provider_calls=model_provider_calls OR %s
               WHERE lifecycle_run_id=%s""",
            (json.dumps(events,allow_nan=False),done,done,done,called_provider,run_id),
        )
        return 'saved'


def retain_slot(project_id, deck_id, card_id, run_id, **slot_data):
    if not run_id:
        return None
    try:
        return settle_slot(project_id,deck_id,card_id,run_id,**slot_data)
    except (TradingBoundaryError,ValueError,TypeError,psycopg.Error):
        return 'unconfirmed'


def read_run(cursor, project_id, deck_id, run_id, *, native=False):
    try:
        identifier = UUID(str(run_id))
    except (TypeError,ValueError) as error:
        raise TradingBoundaryError('workbench_run_id_invalid') from error
    cursor.execute(
        """SELECT * FROM ag_catalog.trading_lifecycle_runs WHERE lifecycle_run_id=%s
           AND project_id=%s AND deck_id=%s AND mode='workbench'""",
        (identifier,project_id,deck_id),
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
                baseline = simulation['baseline']
                item['simulationSummary'] = {key: simulation[key] for key in ('start','endExclusive','capital') if key in simulation}
                item['simulationSummary'].update(endingValue=baseline['endingValue'],fills=len(baseline.get('fills',[])),costs=baseline.get('costs'))
        slots.append(item)
    ok = sum(slot['status']=='complete' for slot in slots)
    status = ('incomplete' if row['status']=='running' else
              'completed' if ok==len(slots) else 'partial' if ok else 'failed')
    return dict(workbenchRunId=str(identifier),projectId=str(row['project_id']),deckId=row['deck_id'],
                producerCardId=row['card_id'],cardRevisionId=str(row['card_revision_id']),
                sourceExecution=row['source_execution'],configuration=config,slots=slots,status=status,
                unresolvedSlots=[key for key in config['expectedSlots'] if key not in by_slot],
                createdAt=row['created_at'].isoformat())
