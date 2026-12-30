# Entity: Trading
# Relationship: Plans and settles Quant trade qualification, refreshes pinned configurations, and presents saved forecasts with their chart indicators.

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
              current, historical, bot, bot_inputs, setup, trade_qualification=None, market_dataset=None, botOffsets=None):
    from app.python_models.forecast_components import INTRADAY_FRAMES, active_forecast_model
    from app.python_models.indicator_bot_rules import archived_daily_strategy
    from app.python_models.forecast_workbench import FRAMES
    from app.python_models.trading_backtest import _BOTS
    from app.python_models.trading_strategy_definitions import resolve_bot
    from app.python_models.trading_forecast import _timestamp

    if 'tradeQualification' in setup:
        raise TradingBoundaryError('trade_qualification_requires_planned_quant_operation')
    if trade_qualification is not None:
        setup = dict(setup,tradeQualification=trade_qualification)
    symbol = symbol.strip().upper()
    saved_definition=resolve_bot(bot,project_id,deck_id) if bot and bot not in _BOTS else None
    if (not symbol or len(symbol)>32 or timeframe not in FRAMES or not 1<=horizon<=64
            or any(not active_forecast_model(key,options=True,intraday=timeframe in INTRADAY_FRAMES) for key in (*current,*historical))
            or (bot is not None)!=(bot_inputs is not None)
            or (bot is not None and ((bot not in _BOTS and not saved_definition)
                                     or archived_daily_strategy(bot) or timeframe!='1Day'))
            or (botOffsets is not None and (not bot or botOffsets != [1]))):
        raise TradingBoundaryError('workbench_plan_invalid')
    cutoff = _timestamp(end)
    if cutoff > datetime.now(timezone.utc):
        raise TradingBoundaryError('workbench_cutoff_in_future')
    slots = dict.fromkeys([
        *(forecast_slot(key,'current',1) for key in current),
        *(forecast_slot(key,'backtest',i) for key in historical
          for i in range(1, 2 if trade_qualification else 4)),
        *([f'bot@{i}' for i in (botOffsets or ((1,) if bot_inputs.get('frogOverlay') else (1,2,3)))] if bot else []),
    ])
    if not slots or not owner:
        raise TradingBoundaryError('workbench_plan_empty')
    if trade_qualification and (not historical or bot is not None):
        raise TradingBoundaryError('model_qualification_requires_model_only_backtests')
    config = dict(symbol=symbol,timeframe=timeframe,horizon=horizon,dataCutoff=cutoff.isoformat(),
                  market={'assetClass':'US equity','feed':'iex','adjustment':'raw'},bot=bot,
                  current=list(current),historical=list(historical),botInputs=bot_inputs,setup=setup)
    if market_dataset is not None:
        config['marketDataset']=market_dataset
    if botOffsets is not None:
        config['botOffsets']=botOffsets
    if saved_definition:
        config['strategyVersion']=saved_definition['version']
    fingerprint = hashlib.sha256(json.dumps(config,sort_keys=True,allow_nan=False).encode()).hexdigest()
    config.update(setupFingerprint=fingerprint,expectedSlots=list(slots))
    run_id = str(uuid4())
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        card = _require_forecast_card(cursor,project_id,deck_id,card_id)
        if setup.get('tradeQualification'):
            if card['runtime_profile']!='quant-analyst' or current:
                raise TradingBoundaryError('trade_qualification_saved_quant_required')
            run_id = str(uuid5(NAMESPACE_URL,json.dumps(['trade-qualification',str(project_id),deck_id,card_id,
                             str(card['current_revision_id']),fingerprint])))
        if bot and not card['can_backtest']:
            raise TradingBoundaryError('workbench_backtest_grant_required')
        if historical:
            _require_forecast_card(cursor, project_id, deck_id, card_id, grant='backtest_market_bars')
        cursor.execute(
            """INSERT INTO ag_catalog.trading_lifecycle_runs
               (lifecycle_run_id, project_id, deck_id, card_id, card_revision_id, idempotency_key,
                mode, status, symbols, data_provenance, source_execution)
               VALUES (%s,%s,%s,%s,%s,%s,'workbench','running',%s::jsonb,%s::jsonb,%s::jsonb)
               ON CONFLICT DO NOTHING RETURNING created_at""",
            (run_id,project_id,deck_id,card_id,card['current_revision_id'],run_id,json.dumps([symbol]),
             json.dumps(config),json.dumps({'runtime':'workbench','ownerUserId':owner})),
        )
        row=cursor.fetchone()
        if row is None:
            cursor.execute("""SELECT created_at,status FROM ag_catalog.trading_lifecycle_runs
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s""",
                (project_id,deck_id,card_id,run_id))
            row=cursor.fetchone()
        return dict(workbenchRunId=run_id,setupFingerprint=fingerprint,status=row.get('status','running'),
                    createdAt=row['created_at'].isoformat(),expectedSlots=list(slots))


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
        called_provider = slot.startswith(('jev.','llm.')) and event['status']=='complete'
        if bot and result.get('condition',{}).get('component')=='jev.direction':
            called_provider = any('jev.direction' in decision.get('consumed',[])
                                  for decision in result.get('conditioned',{}).get('decisions',[]))
        called_provider |= any(forecast.get('component', '').startswith(('jev.','llm.')) for forecast in source_forecasts)
        snapshot = {'format': 'workbench.v1'}
        if done and config['setup'].get('tradeQualification'):
            from app.python_models.trading_trade_qualification import initial_trade_fits

            archived = _run_forecasts(cursor, project_id, deck_id, card_id,
                        [event for event in events if not event['slot'].endswith('@0')])
            snapshot['forecastFits']=initial_trade_fits(archived.values(),config,events)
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


def begin_trade_qualification(project, deck, card, *, symbol, frame, end, opportunity, side,
                              payoff=None, fitness=None, thresholds=None, kronos=None, management=None, model_ids=None):
    from concurrent.futures import ThreadPoolExecutor
    from time import perf_counter
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.forecast_workbench import FRAMES, required_symbols, series
    from app.python_models.frogtrader_agreement import POSITION_HORIZON
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_trade_qualification import qualification_plan

    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor,project,deck,card,grant='backtest_market_bars')
        if authority['runtime_profile']!='quant-analyst':
            raise TradingBoundaryError('trade_qualification_saved_quant_required')
        cursor.execute('SELECT owner_user_id FROM ag_catalog.projects WHERE id=%s',(project,))
        owner=cursor.fetchone()['owner_user_id']
    anchor=_timestamp(end)
    symbol=symbol.strip().upper()
    if frame not in FRAMES or anchor>datetime.now(timezone.utc):
        raise TradingBoundaryError('trade_qualification_dataset_scope_invalid')
    horizon=POSITION_HORIZON
    started=perf_counter()
    fitness = {} if fitness is None else fitness
    if not isinstance(fitness,dict) or set(fitness)-{'window','halfLife'}:
        raise TradingBoundaryError('trade_fitness_parameters_invalid')
    from app.python_models.frogtrader_agreement import FIT_HALF_LIFE, FIT_RESULTS

    from app.python_models.quant_backtests import _attached_study, _read_report, ANNUAL_STUDY
    attached,_=_attached_study(project)
    root=(attached.parent/ANNUAL_STUDY).resolve() if attached else None
    study=(_read_report(root,'scope.json') or {}) if root and root.parent==attached.parent else {}
    if model_ids is None and study.get('models'): model_ids=study['models']
    plan=qualification_plan(opportunity,side,frame,payoff=payoff,symbol=symbol,
                            fit_window=fitness.get('window',FIT_RESULTS),
                            fit_half_life=fitness.get('halfLife',FIT_HALF_LIFE),
                            thresholds=thresholds,kronos=kronos,management=management,model_ids=model_ids)
    now=anchor.isoformat()
    count=max(640,601+horizon)
    dataset=series(symbol,frame,now,count=count)
    rows=dataset['rows']
    if len(rows)<2:
        raise TradingBoundaryError('trade_qualification_completed_target_bars_unavailable')
    max_lead = max(c.get('countPathHorizon',1) for entry in plan['models'].values() for c in entry['criteria'].values())
    plan['inputCutoff']=rows[max(0,len(rows)-fitness.get('window',FIT_RESULTS)-max_lead)]['availableAfter']
    plan['actualThrough']=rows[-1]['availableAfter']
    required={key:required_symbols(COMPONENTS[key],symbol,choice['recipe'].get('marketQuestion',{}).get('benchmark','SPY'))
              for key,choice in plan['models'].items() if not choice['incompatible']}
    data={symbol:dict(rows=rows,slot=dataset['slot'].tolist())}
    peers=sorted({peer for group in required.values() for peer in group if peer!=symbol})
    unavailable={}
    with ThreadPoolExecutor(max_workers=3) as executor:
        reads={peer:executor.submit(series,peer,frame,now,count) for peer in peers}
        for peer,read in reads.items():
            try:
                equity=read.result()
                data[peer]=dict(rows=equity['rows'],slot=equity['slot'].tolist())
            except (ValueError,OSError) as error:
                unavailable[peer]=str(error)
    missing={key:'Missing aligned inputs: '+', '.join(peer for peer in symbols if peer not in data)
             for key,symbols in required.items() if any(peer not in data for peer in symbols)}
    saved=begin_run(project,deck,card,owner,symbol=symbol,timeframe=frame,horizon=horizon,end=end,current=[],
                    historical=list(plan['models']),bot=None,bot_inputs=None,setup={},
                    trade_qualification=plan,market_dataset=dict(series=data))
    for component, choice in plan['models'].items():
        if choice['incompatible'] and saved['status']=='running':
            settle_slot(project,deck,card,saved['workbenchRunId'],slot=f'{component}@1',symbol=symbol,
                        timeframe=frame,horizon=horizon,end=end,
                        result=dict(status='incompatible',reason=choice['incompatible']))
        elif component in missing and saved['status']=='running':
            settle_slot(project,deck,card,saved['workbenchRunId'],slot=f'{component}@1',symbol=symbol,
                        timeframe=frame,horizon=horizon,end=end,result=dict(status='unavailable',reason=missing[component]))
    saved['incompatibleModels']={key:spec['incompatible'] for key,spec in plan['models'].items() if spec['incompatible']}
    saved['applicableSlots']=[f'{key}@1' for key in required if key not in missing]
    saved['unavailableInputs']=unavailable
    saved['dataPreparationSeconds']=round(perf_counter()-started,3)
    saved.update(timeframe=frame,horizon=horizon)
    saved['inputCutoff']=plan['inputCutoff']
    saved['actualThrough']=plan['actualThrough']
    return saved


def trade_qualification_slot(project, deck, card, run_id, *, slot, instrument, anchor, component):
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_trade_qualification import RULE

    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT data_provenance,lifecycle_events FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='workbench' AND lifecycle_run_id=%s""",
            (project,deck,card,str(UUID(run_id))))
        row=cursor.fetchone()
        if not row:
            return None
        config=row['data_provenance']
        plan=config['setup'].get('tradeQualification')
        if not plan:
            return None
        if plan.get('rule')!=RULE:
            raise TradingBoundaryError('trade_qualification_requires_current_scoring')
        choice=plan['models'].get(component)
        if (choice is None or slot not in config['expectedSlots'] or
                instrument.strip().upper()!=config['symbol']
                or anchor is None or _timestamp(anchor)!=_timestamp(config['dataCutoff'])):
            raise TradingBoundaryError('trade_qualification_slot_scope_mismatch')
        prior=next((event for event in row['lifecycle_events'] if event['slot']==slot),None)
        if prior:
            return {'result': _run_forecasts(cursor,project,deck,card,[prior]).get(prior.get('forecastId'),prior)}
        from app.python_models.quant_backtests import _attached_study
        attached,_=_attached_study(project)
        saved=None
        previous_fit=[]
        if attached:
            cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND payload->>'symbol'=%s AND payload->>'timeframe'=%s AND payload->>'component'=%s
                AND payload->>'status'='complete' AND payload->>'phase'='current' AND payload->>'evidenceMode'='issued'
                AND payload->'modelRecipe'=%s::jsonb AND payload->'marketData'->>'feed'='iex'
                AND payload->'marketData'->>'adjustment'='raw' ORDER BY created_at ASC""",
                (project,deck,card,instrument.strip().upper(),config['timeframe'],component,json.dumps(choice['recipe'])))
            saved={}
            for item in cursor.fetchall():
                value=item['payload']
                if (value.get('horizon')==config['horizon'] and value.get('targetAvailability') and value.get('targets')
                    and value.get('issuedAt') and _timestamp(value['issuedAt'])<_timestamp(value['targetAvailability'][0])
                    and _timestamp(value['issuedAt'])<=_timestamp(plan['actualThrough'])):
                    saved.setdefault(_timestamp(value['cutoff']),value)
            cursor.execute("""SELECT payload FROM ag_catalog.trading_forecasts WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND payload->>'symbol'=%s AND payload->>'timeframe'=%s AND payload->>'component'=%s
                AND payload->'modelRecipe'=%s::jsonb AND payload ? 'fitnessReceipts' AND payload->'marketData'->>'feed'='iex'
                AND payload->'marketData'->>'adjustment'='raw' AND (payload->>'bootstrapThrough')::timestamptz<=%s
                ORDER BY (payload->>'bootstrapThrough')::timestamptz DESC,created_at DESC LIMIT 1""",
                (project,deck,card,instrument.strip().upper(),config['timeframe'],component,json.dumps(choice['recipe']),_timestamp(plan['actualThrough'])))
            prior_fit=cursor.fetchone()
            if prior_fit:
                seed=prior_fit['payload']
                if seed.get('horizon')==config['horizon']:
                    previous_fit=seed['fitnessReceipts']
                    saved.setdefault(_timestamp(seed['cutoff']),seed)
    return dict(choice,marketDataset=config.get('marketDataset'),timeframe=config['timeframe'],horizon=config['horizon'],
                savedIssues=saved,previousFit=previous_fit)


def qualified_forecast_handoff(cursor, project, deck, quant, run_id, symbol, side, *, opportunity=None):
    from app.python_models.trading_trade_qualification import RULE

    run = read_run(cursor,project,deck,run_id,producer_card_id=quant)
    config = run['configuration']
    plan = config['setup'].get('tradeQualification')
    if (not plan or run['unresolvedSlots'] or config['symbol']!=symbol or plan['side']!=side
            or opportunity is not None and plan['opportunity']!=opportunity):
        raise TradingBoundaryError('trade_qualification_scope_mismatch')
    if plan.get('rule')!=RULE:
        raise TradingBoundaryError('trade_requires_current_forecast_fit')
    reports=run.get('forecastFits')
    if not reports:
        raise TradingBoundaryError('trade_forecast_fit_results_unavailable')
    configurations=[]
    for row in reports:
        if row.get('rule')!=RULE:
            continue
        item={name:row[name] for name in ('configurationId','component','symbol','timeframe','horizon',
                                         'marketData','modelRecipe','resolvedModel')}
        item['initialFit']={key:row[key] for key in ('use','criterion','measurement','cutoff','through','status','fitnessReceipts')}
        item['initialFit']['modelRecipe']=item['modelRecipe']
        configurations.append(item)
    return dict(qualificationRunId=str(run['workbenchRunId']),opportunity=plan['opportunity'],
                qualificationRule=plan['rule'],
                qualificationCutoff=config['dataCutoff'],
                forecastPayoff=plan.get('payoff',{}),countThresholdSettings=plan['thresholds'],
                forecastConfigurations=configurations,
                **({'countManagement':plan['management']} if 'management' in plan else {}))


def ensure_qualification_unused_elsewhere(cursor, project, deck, run_id, entry_key):
    cursor.execute("""SELECT 1 FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s
        AND deck_id=%s AND mode='broker_paper' AND idempotency_key<>%s
        AND EXISTS (SELECT 1 FROM jsonb_array_elements(lifecycle_events) e
          WHERE COALESCE(e->'entryTerms'->>'qualificationRunId',e->'qualification'->>'qualificationRunId')=%s)
        LIMIT 1""", (project,deck,entry_key,run_id))
    if cursor.fetchone():
        raise TradingBoundaryError('trade_qualification_already_used')


def attach_trade_forecast_fit(project, deck, quant, execution_id, run_id, decision):
    from app.python_models.trading_trade_qualification import RULE
    from app.python_models.trading_bot_contracts import _latest, _trader, pinned_count_fit
    from app.python_models.trading_paper_orders import _executed_trade
    from app.python_models.trading_evidence import require_evidence_card

    if not isinstance(decision,str) or not 1<=len(decision.strip())<=2000:
        raise TradingBoundaryError('trade_forecast_fit_decision_required')
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority=require_evidence_card(cursor,project,deck,quant,'trading.manage_bot_contract')
        if authority['runtime_profile']!='quant-analyst':
            raise TradingBoundaryError('trade_qualification_saved_quant_required')
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(f'paper-order/{project}',))
        trader=_trader(cursor,project,deck)
        booked=_executed_trade(cursor,project,deck,trader,execution_id)
        previous=booked['selection'] or {}
        if booked['status']!='running' or previous.get('strategy')!='frogtrader':
            raise TradingBoundaryError('trade_forecast_fit_requires_managed_frogtrader_trade')
        terms=qualified_forecast_handoff(cursor,project,deck,quant,run_id,previous['instrument'],
            'long' if previous['side']=='buy' else 'short',
            opportunity=previous.get('opportunity') or f'execution:{execution_id}')
        if member:=previous.get('pinnedStrategy'):
            contract=_latest(cursor,project,deck,previous['botContractId'])
            terms=pinned_count_fit(contract['pinned_configuration'],member,terms)
        if previous.get('qualificationRule')==RULE and previous.get('qualificationRunId')!=terms['qualificationRunId']:
            raise TradingBoundaryError('trade_forecast_fit_already_initialized')
        ensure_qualification_unused_elsewhere(cursor,project,deck,terms['qualificationRunId'],booked['idempotency_key'])
        if previous.get('qualificationRunId')!=terms['qualificationRunId']:
            event=dict(kind='forecast_fit_attached',qualification=terms,
                       producerCardId=quant,decision=decision.strip(),recordedAt=datetime.now(timezone.utc).isoformat())
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events||%s::jsonb
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s AND status='running'""",
                (json.dumps([event],allow_nan=False),project,deck,trader,str(UUID(execution_id))))
            if cursor.rowcount!=1:
                raise TradingBoundaryError('trade_forecast_fit_execution_changed')
        connection.commit()
    return terms


def forecast_configuration(row):
    from app.python_models.forecast_components import COMPONENTS, RELATIVE_BASKET

    component, symbol, frame, horizon = (row.get(key) for key in ('component', 'symbol', 'timeframe', 'horizon'))
    market, recipe = row.get('marketData'), row.get('modelRecipe')
    if (component not in COMPONENTS and component != RELATIVE_BASKET.id or not recipe
            or market != dict(symbol=symbol, timeframe=frame, feed='iex', adjustment='raw')):
        return None
    keys = dict(component=component, symbol=symbol, timeframe=frame, horizon=horizon, marketData=market,
                modelRecipe=recipe, resolvedModel=row.get('native', {}).get('detail', {}).get('resolvedModel'))
    config_id = str(uuid5(NAMESPACE_URL, json.dumps(keys, sort_keys=True, allow_nan=False)))
    return dict(**keys, configurationId=config_id)


def tested_forecast_configurations(cursor, project, deck, card, symbol, forecast_ids):
    try:
        references = list(dict.fromkeys(str(UUID(value)) for value in forecast_ids))
    except (ValueError, TypeError, AttributeError) as error:
        raise TradingBoundaryError('quant_tested_forecast_receipt_invalid') from error
    rows = _run_forecasts(cursor, project, deck, card, [{'forecastId': value} for value in references])
    configurations = {}
    for identifier in references:
        row = rows.get(identifier) or {}
        component, frame, horizon = (row.get(key) for key in ('component', 'timeframe', 'horizon'))
        market = row.get('marketData')
        recipe = row.get('modelRecipe')
        if (row.get('kind') != 'workbench' or row.get('status') != 'complete' or row.get('phase') != 'backtest'
                or row.get('symbol') != symbol or not recipe
                or market != dict(symbol=symbol, timeframe=frame, feed='iex', adjustment='raw')
                or not row.get('actual') or (row.get('metrics') or {}).get('value') is None):
            raise TradingBoundaryError(f'quant_tested_forecast_receipt_invalid:{identifier}')
        configuration = forecast_configuration(row)
        if configuration is None:
            raise TradingBoundaryError(f'quant_tested_forecast_receipt_invalid:{identifier}')
        config_id = configuration['configurationId']
        if config_id in configurations:
            configurations[config_id]['backtestReceiptIds'].append(identifier)
            continue
        configurations[config_id] = dict(**configuration, backtestReceiptIds=[identifier])
    return list(configurations.values())


def refresh_execution_forecast(project, deck, card, execution_id, configuration_id, *, qualification_run_id=None,
                               quant_preview=False, observed_position=None, refresh_batch=False):
    from datetime import timedelta
    from app.python_models.forecast_components import COMPONENTS, INTRADAY_FRAMES, RELATIVE_BASKET, active_forecast_model, forecast_recipe
    from app.python_models.forecast_workbench import run_component
    from app.python_models.trading_forecast import _bar_windows, _timestamp
    from app.python_models.trading_paper_orders import read_portfolio_order

    from app.python_models.trading_forecast_store import require_forecast_card

    from app.python_models.trade_count import action_thresholds, opening_size_preview, qualified_trade_evidence

    try:
        if bool(execution_id)==bool(qualification_run_id):
            raise ValueError()
        reference = str(UUID(execution_id or qualification_run_id))
        configuration_id = str(UUID(configuration_id))
    except (ValueError, TypeError, AttributeError) as error:
        raise TradingBoundaryError('paper_forecast_execution_or_configuration_id_invalid') from error
    grant='backtest_market_bars' if quant_preview else 'trading.refresh_forecast'
    profile='quant-analyst' if quant_preview else 'trading'
    authority = require_forecast_card(project, deck, card, grant=grant)
    if authority['runtime_profile']!=profile or quant_preview and not qualification_run_id:
        raise TradingBoundaryError('paper_forecast_saved_trader_required')
    if qualification_run_id:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""SELECT card_id,data_provenance FROM ag_catalog.trading_lifecycle_runs
                WHERE project_id=%s AND deck_id=%s AND lifecycle_run_id=%s AND mode='workbench'""",(project,deck,reference))
            row=cursor.fetchone()
            plan=(row or {}).get('data_provenance',{}).get('setup',{}).get('tradeQualification')
            if not plan or quant_preview and row['card_id']!=card:
                raise TradingBoundaryError('trade_qualification_scope_mismatch')
            selection=qualified_forecast_handoff(cursor,project,deck,row['card_id'],reference,
                                                 row['data_provenance']['symbol'],plan['side'])
            selection['side']='buy' if plan['side']=='long' else 'sell'
        scope='qualificationRunId'
    else:
        position = observed_position or read_portfolio_order(project, deck, card, execution_id=reference)
        status = position.get('lifecycleStatus')
        if status not in {'PENDING', 'PARTIAL_FILL', 'FILLED'} or position.get('managementStatus') == 'broker_position_mismatch':
            raise TradingBoundaryError('paper_forecast_requires_active_paper_execution')
        selection=position.get('executedPlan') or {}
        scope='rollingExecutionId'
    adaptive=position.get('adaptiveForecasts') if execution_id else None
    if adaptive is not None and not refresh_batch and position.get('openQuantity',0)>0:
        from app.python_models.adaptive_trade_forecasts import adapt_trade_forecasts
        from app.python_models.trading_paper_orders import _executed_trade

        with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
            booked=_executed_trade(cursor,project,deck,card,reference)
            observations=read_operating_forecasts(cursor,project,deck,card,reference,native=True)
        adaptive=adapt_trade_forecasts(project,deck,card,reference,booked,observations)
    pinned=adaptive['eligible'] if adaptive is not None else selection.get('forecastConfigurations',[])
    configuration = next((item for item in pinned
                          if item['configurationId'] == configuration_id), None)
    if not configuration:
        raise TradingBoundaryError('paper_forecast_quant_configuration_not_found')
    if (qualification_run_id or selection.get('strategy')=='frogtrader') and not configuration.get('initialFit'):
        raise TradingBoundaryError('paper_forecast_requires_quant_initial_fit')
    symbol, frame, component, horizon = (configuration[field] for field in ('symbol', 'timeframe', 'component', 'horizon'))
    recipe = configuration['modelRecipe']
    question = recipe.get('marketQuestion') or {}
    settings = dict(benchmark=question.get('benchmark', 'SPY'), levels=question.get('levels'))
    if recipe.get('countEvidence'):
        settings['lead_directions']=True
    spec=RELATIVE_BASKET if component==RELATIVE_BASKET.id and configuration.get('backtestReceiptIds') else COMPONENTS.get(component)
    if spec is None or forecast_recipe(spec, frame, **settings) != recipe:
        raise TradingBoundaryError('paper_forecast_tested_model_recipe_changed')
    if spec is RELATIVE_BASKET:
        settings['relative_basket']=True
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    cutoffs = [available for _, available in _bar_windows(now - timedelta(days=15), now, frame) if available <= now]
    if not cutoffs:
        raise TradingBoundaryError('paper_forecast_completed_market_window_unavailable')
    cutoff = max(cutoffs)
    key_parts=['paper-forecast' if execution_id else 'qualification-forecast',project,deck,card,
               reference,configuration_id,cutoff.isoformat()]
    if adaptive is not None:
        key_parts.append(selection.get('qualificationRunId'))
    key = json.dumps(key_parts)
    forecast_id = str(uuid5(NAMESPACE_URL, key))
    with connect_postgres() as connection, connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        authority = _require_forecast_card(cursor, project, deck, card, grant=grant)
        if authority['runtime_profile']!=profile:
            raise TradingBoundaryError('paper_forecast_saved_trader_required')
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (key,))
        cursor.execute('SELECT payload FROM ag_catalog.trading_forecasts WHERE forecast_id=%s AND project_id=%s AND deck_id=%s AND card_id=%s',
                       (forecast_id, project, deck, card))
        if prior := cursor.fetchone():
            result=prior['payload']
            persistence='already_saved'
        else:
            if not active_forecast_model(component,intraday=frame in INTRADAY_FRAMES):
                raise TradingBoundaryError('paper_forecast_archived_model')
            criterion = (configuration.get('initialFit') or {}).get('criterion') or {}
            path_length = criterion.get('countPathHorizon')
            count_settings = {'count_path_horizon':path_length} if path_length is not None else {}
            result = run_component(symbol, frame, horizon, component, 'current', cutoff.isoformat(),
                                   **settings, **count_settings)
            if result['status'] != 'complete':
                raise TradingBoundaryError(f"paper_forecast_inference_failed:{component}:{result.get('reason') or result['status']}")
            if _timestamp(result['cutoff']) != cutoff:
                raise TradingBoundaryError('paper_forecast_completed_bar_not_yet_observed')
            if (result.get('modelRecipe') != recipe or result.get('marketData') != configuration['marketData']
                    or (configuration.get('resolvedModel') and configuration['resolvedModel'] !=
                        result.get('native', {}).get('detail', {}).get('resolvedModel'))):
                raise TradingBoundaryError('paper_forecast_tested_model_recipe_changed')
            result.update(kind='workbench', forecastId=forecast_id, configurationId=configuration_id,
                          requestedCutoff=cutoff.isoformat(),**{scope:reference})
            if adaptive is not None:
                result['tradeQualificationId']=selection.get('qualificationRunId')
            _insert_forecast(cursor, project, deck, card, result, authority['current_revision_id'], immutable_cache=True)
            persistence='saved'
    if refresh_batch:
        return {'persistence':{'status':persistence}}
    observations=[]
    if qualification_run_id or adaptive is not None or any(item.get('initialFit') for item in pinned):
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            observations=read_operating_forecasts(cursor,project,deck,card,reference,native=True,
                                                  pre_open=bool(qualification_run_id))
            if adaptive is not None:
                from app.python_models.trading_paper_orders import _executed_trade

                booked=_executed_trade(cursor,project,deck,card,reference)
    if adaptive is not None and not refresh_batch:
        from app.python_models.adaptive_trade_forecasts import adapt_trade_forecasts

        adaptive=adapt_trade_forecasts(project,deck,card,reference,booked,observations,
                                       validate=position.get('openQuantity',0)>0)
    evidence = adaptive['forecastEvidence'] if adaptive is not None else qualified_trade_evidence(
        pinned,observations,selection.get('side','buy'),payoff=selection.get('forecastPayoff'))
    if quant_preview and selection.get('countThresholdSettings'):
        for item in evidence:
            item['countThresholds']=action_thresholds(selection['countThresholdSettings'], {}, item['cutoff'])
            if selection.get('countManagement'):
                item['countManagement']=selection['countManagement']
    result = {**result, 'persistence': {'status':persistence},'tradeSide':selection.get('side','buy'),
              'forecastEvidence':evidence}
    management=selection.get('countManagement') or {}
    if quant_preview and management.get('entry') and management.get('baseInvestmentUsd') is not None:
        result['openingSize']=opening_size_preview(result,None,None,base_investment=management['baseInvestmentUsd'])
    return result


def refresh_active_trade_models(project,deck,card,execution_id,position,observations):
    """Refresh the eligible selection only when the source has actually completed a new bar."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from app.python_models.forecast_workbench import series
    from app.python_models.adaptive_trade_forecasts import retain_refresh_failure
    from app.python_models.forecast_components import INTRADAY_FRAMES, active_forecast_model
    from app.python_models.trading_forecast import _bar_windows, _timestamp

    adaptive=position['adaptiveForecasts']
    now=_timestamp(datetime.now(timezone.utc))
    anchor=now.floor('min').isoformat()
    cutoffs={}
    expected_by_frame={}
    latest={row['configurationId']:row for row in observations}
    failures={(event['configurationId'],event['cutoff']):event for event in adaptive.get('refreshFailures',[])}
    pending=[]
    errors=[]
    for item in adaptive['eligible']:
        if not active_forecast_model(item['component'],intraday=item['timeframe'] in INTRADAY_FRAMES):
            continue
        identity=item['configurationId']
        market=(item['symbol'],item['timeframe'])
        cutoff=None
        try:
            frame=item['timeframe']
            if frame not in expected_by_frame:
                completed=[end for _,end in _bar_windows(now-timedelta(days=15),now,frame) if end<=now]
                expected_by_frame[frame]=max(completed) if completed else None
            expected=expected_by_frame[frame]
            previous=latest.get(identity)
            if expected is None or previous and _timestamp(previous['cutoff'])>=expected:
                continue
            if market not in cutoffs:
                bars=series(*market,anchor,count=65)['rows']
                cutoffs[market]=_timestamp(bars[-1]['availableAfter']) if bars else None
            cutoff=cutoffs[market]
            if cutoff is None or previous and _timestamp(previous['cutoff'])>=cutoff:
                continue
            if failure:=failures.get((identity,cutoff.isoformat())):
                if failure.get('attempt',1)>=2 or now-_timestamp(failure['recordedAt'])<timedelta(minutes=5):
                    continue
            pending.append((identity,cutoff))
        except (TradingBoundaryError,ValueError,OSError,psycopg.Error) as error:
            errors.append(dict(configurationId=identity,reason=str(error)))

    def refresh(item):
        identity,cutoff=item
        try:
            refresh_execution_forecast(project,deck,card,execution_id,identity,observed_position=position,
                                       refresh_batch=True)
        except (TradingBoundaryError,ValueError,OSError,psycopg.Error) as error:
            try:
                retain_refresh_failure(project,deck,card,execution_id,position['executedPlan'].get('qualificationRunId'),
                                       identity,cutoff.isoformat(),str(error))
            except (TradingBoundaryError,ValueError,OSError,psycopg.Error):
                pass  # A failed receipt must not prevent another model from refreshing.
            return dict(configurationId=identity,reason=str(error))
        return None

    if pending:
        with ThreadPoolExecutor(max_workers=2) as executor:
            errors.extend(error for error in executor.map(refresh,pending) if error is not None)
    return [identity for identity,_ in pending],errors


def read_operating_forecasts(cursor, project, deck, card, execution_id, *, native=False, pre_open=False):
    cursor.execute("""SELECT DISTINCT ON (payload->>'configurationId') payload FROM ag_catalog.trading_forecasts
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>%s=%s
          AND payload ? 'configurationId'
        ORDER BY payload->>'configurationId', created_at DESC, forecast_id DESC""",
        (project, deck, card, 'qualificationRunId' if pre_open else 'rollingExecutionId', execution_id))
    rows = [row['payload'] for row in cursor.fetchall()]
    return rows if native else [operating_forecast_summary(row) for row in rows]


def operating_forecast_summary(row):
    return {key: row[key] for key in ('forecastId','configurationId','symbol','timeframe','horizon',
            'component','cutoff','issuedAt','status','normalized') if key in row}


SUPERCANDLE_TIP_MODELS = ('hmm.direction','jev.direction_sequence','gaussiannb.direction','mlp.direction')


def _supercandle_payload(configurations, aligned, compatible, forecast_evidence=None, members=None):
    from math import fsum, isfinite
    from app.python_models.trading_forecast import _timestamp
    if not aligned or not aligned[0].get('targets'):
        return None
    target=aligned[0]['targets'][0]
    member_fit={row['component']:row.get('fitFactor') for row in members or () if row.get('component')}
    variance_ratios={row['component']:row.get('varianceRatio') for row in members or () if row.get('component')}
    evidence=next((group for group in forecast_evidence or ()
                   if group.get('cutoff') and _timestamp(group['cutoff'])==_timestamp(aligned[0]['cutoff'])
                   and group.get('timeframe')==aligned[0]['timeframe'] and group.get('horizon')==aligned[0]['horizon']),None)
    votes={row['component']:row for row in (evidence or {}).get('votes',())}
    fit={component:vote.get('fitFactor') for component,vote in votes.items()}
    fit.update({component:value for component,value in member_fit.items() if component not in fit})

    marks=[]
    for row in compatible:
        if row.get('task') not in ('ohlc','sequence','return'):
            continue
        native=row.get('native') or {}
        steps=(native.get('candles') or {}).get('chart',{}).get('steps',[])
        points=([{'timestamp':point['timestamp'],'value':point['mean']} for point in steps]
                if steps else next(iter(native.get('lines',[])),[]))
        point=next((item for item in points if _timestamp(item['timestamp'])==_timestamp(target)),None)
        if not point or type(point.get('value')) not in (int,float) or not isfinite(point['value']) or point['value']<=0:
            continue
        weight=fit.get(row['component'])
        weight=weight if type(weight) in (int,float) and isfinite(weight) and weight>=0 else None
        vote=votes.get(row['component']) or {}
        market_vote, market_contribution = vote.get('marketVote'), vote.get('marketContribution')
        if vote and market_vote not in (-1, 0, 1):
            from app.python_models.frogtrader_agreement import answer
            try:
                native_answer = answer(row)
            except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
                native_answer = None
            if native_answer and native_answer[0] in (-1, 0, 1):
                market_vote = native_answer[0]
                market_contribution = market_vote*weight if weight is not None else None
        metric=row.get('metrics') or {}
        marks.append(dict(component=row['component'],name=row.get('family') or row['component'],
                          price=float(point['value']),fitFactor=weight,vote=vote.get('vote'),
                          weightedVote=vote.get('contribution'),marketVote=market_vote,
                          marketContribution=market_contribution,
                          error=metric.get('value'),errorLabel=metric.get('label')))
    weighted=[mark for mark in marks if mark['fitFactor'] is not None and mark['fitFactor']>0]
    denominator=sum(mark['fitFactor'] for mark in weighted)
    if not denominator:
        return None
    mean=sum(mark['price']*mark['fitFactor'] for mark in weighted)/denominator

    by_component={row.get('component'):row for row in aligned}
    tips=[]
    unavailable=[]
    for component in SUPERCANDLE_TIP_MODELS:
        row=by_component.get(component)
        normalized=(row or {}).get('normalized') or {}
        direction=normalized.get('direction')
        sequence=normalized.get('direction_sequence')
        if direction is None and isinstance(sequence,list) and sequence:
            direction={-1:'SELL',0:'NO_TRADE',1:'BUY'}.get(sequence[0])
        translated={'BUY':'up','SELL':'down','NO_TRADE':'neutral'}.get(direction,'neutral')
        weight=fit.get(component)
        weight=weight if type(weight) in (int,float) and isfinite(weight) and weight>=0 else None
        available=bool(row and direction in ('BUY','SELL','NO_TRADE') and weight is not None)
        tips.append(dict(component=component,direction=translated,fitFactor=weight,available=available))
        if not available:
            unavailable.append(component)

    def mist(component):
        row=next((item for item in compatible if item.get('component')==component),None)
        point=next((point for band in (row or {}).get('native',{}).get('bands',()) for point in band
                    if _timestamp(point['timestamp'])==_timestamp(target)),None)
        if not point or not all(type(point.get(key)) in (int,float) and isfinite(point[key]) for key in ('low','high')) \
                or point['low']>point['high']:
            unavailable.append(component)
            return None
        weight=fit.get(component)
        weight=weight if type(weight) in (int,float) and isfinite(weight) and weight>=0 else None
        ratio=variance_ratios.get(component)
        result=dict(low=float(point['low']),high=float(point['high']),fitFactor=weight)
        if type(ratio) in (int,float) and isfinite(ratio) and ratio>=0:
            result['varianceRatio']=ratio
        return result

    count_candle=next((row for row in (evidence or {}).get('candles',())
                       if row.get('target') and _timestamp(row['target'])==_timestamp(target)),None)
    immediate_votes=(count_candle or {}).get('votes', ())
    contributions=[vote.get('contribution') for vote in immediate_votes]
    count=fsum(contributions) if contributions and all(type(v) in (int,float) and isfinite(v) for v in contributions) else (
        (count_candle or {}).get('directionalCount'))
    count=float(count) if type(count) in (int,float) and isfinite(count) else None
    direction_only={row['component'] for row in aligned if row.get('task')=='direction'}
    directional_votes=[vote.get('contribution') for vote in immediate_votes if vote.get('component') in direction_only]
    direction_only_count=fsum(directional_votes) if directional_votes and all(
        type(value) in (int,float) and isfinite(value) for value in directional_votes) else None
    if count is None:
        unavailable.append('count')
    garch,gjr=mist('garch.variance'),mist('gjr.variance')
    bounds=[aligned[0]['origin']['close'],*[mark['price'] for mark in marks]]
    low,high=min(bounds),max(bounds)
    pad=max((high-low)*.12,aligned[0]['origin']['close']*.005)
    return dict(source='retained-forecast-evidence',target=target,railLow=low-pad,railHigh=high+pad,
                weightedMean=mean,marks=marks,tips=tips,count=count,directionOnlyCount=direction_only_count,garch=garch,gjrGarch=gjr,
                unavailable=sorted(set(unavailable)))


def qualified_forward_chart(configurations, observations, forecast_evidence=None, members=None):
    from math import exp, sqrt, isfinite
    from app.python_models.trading_forecast import _timestamp

    uses={entry['configurationId']:{entry['initialFit']['use']} if entry.get('initialFit') else set()
          for entry in configurations}
    compatible=[]
    for row in observations:
        qualified=uses.get(row.get('configurationId'),set())
        native=row.get('native') or {}
        task=row.get('task')
        price=bool(qualified.intersection(('return','sequence','ohlc'))) and task in ('return','sequence','ohlc')
        path=price and (native.get('candles') or native.get('lines'))
        volatility='variance' in qualified and native.get('bands')
        distribution='quantiles' in qualified and native.get('bands')
        barrier='barrier' in qualified and native.get('levels')
        levels=barrier or bool(qualified.intersection(('mfe','mae','quantiles')) and native.get('levels'))
        if row.get('evidenceMode')=='issued' and row.get('status')=='complete' and (price or volatility or levels or distribution):
            bands=native.get('bands',[]) if distribution else []
            steps=(native.get('detail') or {}).get('stepVariance') or []
            if volatility and len(steps)==len(row['targets']) and all(isfinite(v) and v>=0 for v in steps):
                anchor=row['origin']['close']
                total=0.
                envelope=[]
                for stamp,variance in zip(row['targets'],steps,strict=True):
                    total+=variance
                    sigma=sqrt(total)
                    envelope.append(dict(timestamp=stamp,low=anchor*exp(-sigma),high=anchor*exp(sigma)))
                bands.append(envelope)
            layer={'label':native['label'],'value':native['value'],'detail':{},
                   'lines':native.get('lines',[]) if path else [],
                   'bands':bands,
                   'levels':native.get('levels',[]) if levels or price and not path else [],
                   'candles':native.get('candles') if path else None}
            compatible.append({**row,'native':layer})
    if not compatible:
        return None
    latest=max(compatible,key=lambda row:_timestamp(row['cutoff']))
    same_window=[row for row in compatible if all(row[key]==latest[key]
                 for key in ('symbol','timeframe','horizon','cutoff','targets'))]
    aligned=[row for row in observations if row.get('evidenceMode')=='issued' and row.get('status')=='complete'
             and all(row.get(key)==latest.get(key) for key in ('symbol','timeframe','horizon','cutoff','targets'))]
    overlays=[{key:row[key] for key in ('component','family','use','task','phase','status','cutoff','origin',
                                      'targets','actual','history','seconds','native','normalized','forecastId')}
              for row in same_window]
    paths=[]
    for row in same_window:
        if row['task'] not in ('ohlc','sequence','return'):
            continue
        native=row['native']
        steps=(native.get('candles') or {}).get('chart',{}).get('steps',[])
        points=([{'timestamp':point['timestamp'],'value':point['mean']} for point in steps[:len(latest['targets'])]]
                if steps else next(iter(native['lines']),[]))
        if ([point['timestamp'] for point in points]==latest['targets']
                and all(type(point['value']) in (int,float) and point['value']>0 for point in points)):
            paths.append(points)
    if len(paths)>1:
        points=[dict(timestamp=stamp,value=sum(path[index]['value'] for path in paths)/len(paths))
                for index,stamp in enumerate(latest['targets'])]
        overlays.append(dict(overlays[0],component='qualified-forecast-mean',family='Qualified model mean',
                             task='sequence',native=dict(label='Mean of qualified model paths',value=None,
                                                         detail={},lines=[points],bands=[],levels=[])))
    return {**{key:latest[key] for key in ('symbol','timeframe','history','targets','origin','cutoff')},
            'overlays':overlays,'meanPathCount':len(paths),
            'supercandle':_supercandle_payload(configurations,aligned,same_window,forecast_evidence,members)}


def _simulation_summary(simulation):
    summary = {key: simulation[key] for key in ('start', 'endExclusive', 'cutoff', 'capital', 'condition',
                                                  'brokerOrdersSubmitted', 'executionPolicy') if key in simulation}
    for branch in ('baseline', 'conditioned'):
        if replay := simulation.get(branch):
            summary[branch] = dict(endingValue=replay['endingValue'], fills=len(replay.get('fills', [])),
                                   costs=replay.get('costs'), metrics=replay.get('metrics'),
                                   orderTypes=sorted({order.get('type') or order.get('orderType') or 'unknown'
                                                      for order in replay.get('orders', [])}))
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
    config = {key:value for key,value in row['data_provenance'].items() if key!='marketDataset'}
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
                if native and result.get('history') and result.get('component', '').startswith('kronos-'):
                    from app.python_models.trading_chart_context import add_replay_indicators
                    add_replay_indicators([result], result.get('history') or [])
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
    from app.python_models.trading_trade_qualification import RULE

    plan = config['setup'].get('tradeQualification')
    snapshot=row.get('snapshot') or {}
    if plan and plan.get('rule')==RULE:
        result['forecastFits']=snapshot.get('forecastFits',[])
    elif not plan and snapshot.get('forecastQualifications'):
        result['forecastQualifications']=snapshot['forecastQualifications']
    return result
