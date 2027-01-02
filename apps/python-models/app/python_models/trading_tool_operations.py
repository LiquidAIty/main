"""Trading state and decision Python tool handlers and definitions."""
# Entity: Trading
# Relationship: Exposes ticker research, scoped Quant comparisons and study receipts, qualification and Trader-owned paper execution to saved Cards.
# Entity: Main Chat
# Relationship: Offers an exact named study lookup through the saved Card's read-only backtest tool.

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any

import psycopg

from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition
from app.python_models.trading_contract import TradingBoundaryError, quant_diagnostic
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars
from app.python_models.trading_backtest import CARD_BACKTEST_BOTS, trading_list_bots, trading_backtest, trading_get_backtest
from app.python_models import trading_evidence
from app.python_models.trading_lumibot_tools import research_definitions
from app.python_models.jev_upstream import candidate_book_provenance, pick_stocks
from app.python_models.swing_screener import swing_request_schema


async def _evidence_call(function, arguments):
    try:
        return await asyncio.to_thread(function, **arguments)
    except TradingBoundaryError as error:
        raise ApplicationToolError(str(error)) from None


async def trading_define_bot_tool(name, rules=None, *, projectId, deckId, _callerCardId, baseBot=None, settings=None):
    from app.python_models.trading_strategy_definitions import save_strategy_definition, save_template_copy
    if baseBot is not None:
        if settings is None:
            raise ApplicationToolError('strategy_settings_required')
        definition = await asyncio.to_thread(save_template_copy, projectId, deckId, name, baseBot, settings,
                                              created_by=_callerCardId)
    else:
        if rules is None:
            raise ApplicationToolError('strategy_rules_required')
        definition = await asyncio.to_thread(save_strategy_definition, projectId, deckId, name, rules,
                                              created_by=_callerCardId)
    return {'status': 'saved', 'botId': definition['botId'], 'definition': definition}


async def trading_add_ticker_tool(symbol, thesis, evidence, direction, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_ticker_lifecycle import add_ticker
    return await _evidence_call(add_ticker, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution=_sourceExecution, symbol=symbol, thesis=thesis, evidence=evidence, direction=direction))


async def trading_ticker_status_tool(symbol=None, includeStudy=False, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_ticker_lifecycle import list_tickers, ticker_status
    scope = dict(project=projectId, deck=deckId, card=_callerCardId)
    result=(await _evidence_call(list_tickers, scope) if symbol is None
            else await _evidence_call(ticker_status, dict(scope, symbol=symbol)))
    if includeStudy:
        from app.python_models.quarterly_paper_study import quarterly_study_view
        study=await asyncio.to_thread(quarterly_study_view,projectId,deckId)
        if study['status']=='available':
            report=study['report']
            result['quarterlyStudy']=dict(studyId=study['studyId'],phase=report['phase'],
                observedAt=report['reportedAtUtc'],through=study['manifest']['targetDate'],
                active=report['active'].get(symbol.upper()) if symbol else report['active'],
                paperAccounts=report['observedPaperAccounts'])
        else:
            result['quarterlyStudy']=study
    return result


async def trading_advance_ticker_tool(symbol, action, *, projectId, deckId, _callerCardId, _sourceExecution,
                                      qualificationRunId=None, strategy=None, allocatedBudgetUsd=None,
                                      exitPlan=None, optionSnapshot=None, assignmentId=None, maximumBlocks=None, solutionId=None,
                                      cashBasket=None):
    from app.python_models.trading_ticker_lifecycle import advance_ticker
    return await _evidence_call(advance_ticker, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution=_sourceExecution, symbol=symbol, action=action, qualification_run_id=qualificationRunId,
        strategy=strategy, allocated_budget_usd=allocatedBudgetUsd, exit_plan=exitPlan,
        option_snapshot=optionSnapshot, assignment_id=assignmentId, maximum_blocks=maximumBlocks, solution_id=solutionId,
        cash_basket=cashBasket))


async def trading_request_ticker_exit_tool(symbol, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_ticker_lifecycle import request_ticker_exit
    return await _evidence_call(request_ticker_exit, dict(project=projectId, deck=deckId, card=_callerCardId,
                                                         execution=_sourceExecution, symbol=symbol))


async def trading_options_candidates_tool(symbol, expiry=None, forecastId=None, saleTarget=None,maxRisk=None,wingWidth=None,longExpiry=None, *, projectId, deckId, _callerCardId):
    from datetime import date
    from app.python_models.trading_market_evidence import option_workbench_candidates
    result = await _evidence_call(option_workbench_candidates, dict(project=projectId,deck=deckId,
        card=_callerCardId,symbol=symbol,expiry=date.fromisoformat(expiry) if expiry else None,forecast_id=forecastId,
        target=saleTarget,risk=maxRisk,width=wingWidth,long_expiry=date.fromisoformat(longExpiry) if longExpiry else None))
    fields = ('status','reason','symbol','tickerId','expiry','expirations','underlyingPrice','underlyingAsOf',
              'underlyingFeed','quoteFeed','holdings','optionPositions','strategies','forecastIndicators')
    return {**{key:result[key] for key in fields if key in result},
            'portfolioDrafts':[{k:plan.get(k) for k in ('title','id','runId','revision','expiry','legs','hedge','basis','fees','forecastId')}
                               for plan in result.get('plans',[])],
            'confidenceCount':result.get('confidenceCount')}


def _ticker_operations():
    symbol = {'type':'string', 'minLength':1, 'maxLength':15, 'pattern':'^[A-Za-z][A-Za-z0-9.]{0,14}$'}
    identity = {'type':'string', 'format':'uuid'}
    team = frozenset({'signal-analyst','bear','quant-analyst','trading'})
    operators = frozenset({'quant-analyst','trading'})
    operations = (
        ('add_ticker', 'Submit an investment ticker', trading_add_ticker_tool, team, False,
         'Register the ticker, thesis, evidence and direction once. On the automatic paper account a new long ticker queues one tracking share through Trader. Repeated mentions never add another.',
         dict(symbol=symbol, thesis={'type':'string','minLength':1,'maxLength':3000},
              evidence={'type':'array','minItems':1,'maxItems':64,'items':{'oneOf':[
                  {'type':'string','minLength':1,'maxLength':600},{'type':'object','minProperties':1}]}},
              direction={'type':'string','enum':['long','short','bearish_only']}), ['symbol','thesis','evidence','direction']),
        ('ticker_status', 'Read ticker lifecycle and allocations', trading_ticker_status_tool, team, True,
         'Omit symbol to list active oneShare assignments with exact IDs, budgets, decisions and nextOpen. Trader also sees the saved plan loss percent. Supply a symbol for holdings and execution evidence.',
         dict(symbol=symbol,includeStudy={'type':'boolean','default':False}), []),
        ('advance_ticker', 'Qualify or manage a ticker assignment', trading_advance_ticker_tool, operators, False,
         'On automatic paper accounts Quant uses qualify with symbol and cashBasket (symbol and strategy pairs) for directed swing purchases. Trader sizes by square root of realized profit after prior sales fill, then manages native exits and later entries. '
         'For a single native strategy use qualify, symbol, strategy (exact bot key), allocatedBudgetUsd and exitPlan {kind: native_exit}. '
         'Omit both IDs to bind the selected original Work with highest comparable net realized profit and register the ticker if absent. '
         'Only a pending unapproved one-share proposal can be superseded. For a specific holdout supply both qualificationRunId and solutionId. '
         'Manual accounts use execute with exact assignmentId and allocatedBudgetUsd. Automatic accounts need no confirmation. Never use maximumBlocks for one share.',
         dict(symbol=symbol, action={'type':'string','enum':['qualify','execute','reconcile','close']},
              cashBasket={'type':'array','minItems':1,'maxItems':100,'items':{'type':'object',
                'properties':{'symbol':symbol,'strategy':{'type':'string','minLength':1,'maxLength':120},
                              'adoptQuantity':{'type':'integer','minimum':1,'description':'Manage these exact existing shares in place, without selling or buying them.'}},
                'required':['symbol','strategy'],'additionalProperties':False}},
              qualificationRunId=identity, strategy={'type':'string','minLength':1,'maxLength':120},
              solutionId={'type':'string','minLength':1,'maxLength':128,'description':'Frozen native validation receipt ID for one share.'},
              allocatedBudgetUsd={'type':'number','exclusiveMinimum':0},
              exitPlan={'type':'object'}, optionSnapshot={'oneOf':[{'type':'object'},{'type':'string','maxLength':6500}]},
              assignmentId=identity, maximumBlocks={'type':'integer','minimum':1,'description':'Explicit Quant block ceiling for this assignment.'}),
         ['symbol','action']),
        ('request_ticker_exit', 'Request a planned ticker exit', trading_request_ticker_exit_tool, operators, False,
         'Record an exit request against the existing ticker plan. Trader reconciles open orders and coverage obligations before releasing available positions.',
         dict(symbol=symbol), ['symbol']),
        ('options_candidates', 'Read portfolio-backed option candidates', trading_options_candidates_tool, team, True,
         'Evaluate exact listed structures for this underlying and expiry with the saved account holdings. Include forecastId for Kronos range, strike selection and expiry scenarios. Returns separate indicative quotes, coverage and collateral.',
         dict(symbol=symbol, expiry={'type':'string','format':'date'}, forecastId=identity,
              saleTarget={'type':'number','exclusiveMinimum':0},maxRisk={'type':'number','exclusiveMinimum':0},
              wingWidth={'type':'number','exclusiveMinimum':0},longExpiry={'type':'string','format':'date'}), ['symbol']),
    )
    return [OperationDefinition(canonical_id='trading.'+name,title=title,description=description,
        handler=handler, parameters_schema={'type':'object','properties':properties,'required':required,
                                          'additionalProperties':False},output_schema={'type':'object'},
        available=True,publishers=frozenset({'internal-plugin'}),access='read' if read else 'write',
        namespace='trading',grant_eligible=True,grant_profiles=roles,external_source_id='python_runtime',
        dispatcher_context_arguments=frozenset({'projectId','deckId','_callerCardId'} | (set() if read else {'_sourceExecution'})),
        annotations=_annotations(read_only=read,destructive=False,idempotent=True,open_world=name=='advance_ticker'))
        for name,title,handler,roles,read,description,properties,required in operations]


async def workbench_catalog(*, projectId=None, family=None, compact=False, bot=None, symbol=None, **scope):
    result=await trading_list_bots(projectId=projectId,family=family,compact=compact,bot=bot,symbol=symbol,**scope)
    if projectId and bot:
        from app.python_models.indicator_bot_rules import parameter_contract
        from app.python_models.trading_strategy_definitions import resolve_bot
        definition=await asyncio.to_thread(resolve_bot,bot,projectId,scope.get('deckId'))
        contract_bot=definition.get('baseBot') if definition and definition.get('baseBot') else bot
        result['parameterContract']=parameter_contract(contract_bot,None if contract_bot!=bot else (definition.get('template') if definition else None))
    if projectId and family in ('swing','intraday','opening','scalping') and not bot:
        from app.python_models.quant_count_studies import optimizer_roster
        result['optimization']=await asyncio.to_thread(optimizer_roster,projectId,family,scope.get('deckId'))
    return result


def _optimizer_page(view, objectives, offset, limit):
    """Preserve the Optimizer's own order, objective senses and exact solution membership."""
    by_id={r['id']:r for r in view['rows']}
    front=view['frontier']
    page=[]
    for identity in front[offset:offset+limit]:
        row=by_id[identity]
        page.append({key:row.get(key) for key in dict.fromkeys((
            'id','studyId','ticker','bot','botLabel','strategyFamily','pnl','drawdown','trades','fees',
            'realized_pnl','unrealized_pnl','openAtCutoff','accounting','engineVersion','signalSource',*objectives))})
    return dict(period=view['period'],objectives=objectives,marketStudies=view.get('marketStudies',{}),
                progress=view.get('studyProgress',{}),population='profitable',
                evaluated=sum(v['completed'] for v in view['studyProgress'].values()),
                profitable=len(by_id),frontierCount=len(front),frontier=page,
                nextOffset=offset+len(page) if offset+len(page)<len(front) else None,
                basis='Current Optimizer view. Results can change as remaining studies settle. Drawdown is a fraction.')


async def quant_result(*, projectId, deckId, _callerCardId, mode='', offset=0, limit=5, compact=True,
                       section=None, **selection):
    if section is not None and (not selection.get('backtestId') or mode or any(
            key in selection for key in ('studyId', 'studyName', 'evidenceReference', 'symbol', 'solution'))):
        raise ApplicationToolError('Use section with one saved backtestId read.')
    if mode == 'reference':
        if offset or len(selection) != 1 or not set(selection) <= {'studyId', 'studyName', 'evidenceReference'}:
            raise ApplicationToolError('Use reference with one studyId, studyName or evidenceReference.')
        from app.python_models.quant_count_studies import read_study_reference
        return await _evidence_call(read_study_reference, dict(project=projectId, deck=deckId,
                                                              card_id=_callerCardId, **selection))
    if 'studyName' in selection or 'evidenceReference' in selection:
        raise ApplicationToolError('Use mode=reference for a study name or evidence reference.')
    if mode=='receipt' or (not mode and selection.get('solution')):
        if set(selection)!={'studyId','solution'} or not selection['solution']:
            raise ApplicationToolError('Provide the exact studyId and solution for a receipt.')
        from app.python_models.quant_count_studies import read_study_summary
        return await _evidence_call(read_study_summary,dict(project=projectId,deck=deckId,card_id=_callerCardId,
            study_id=selection['studyId'],solution=selection['solution'],offset=offset,limit=limit))
    if mode=='study':
        if set(selection)!={'studyId'} or offset:
            raise ApplicationToolError('For a saved study supply only mode=study and studyId.')
        from app.python_models.quant_count_studies import read_study_summary
        return await _evidence_call(read_study_summary,dict(project=projectId,deck=deckId,
            card_id=_callerCardId,study_id=selection['studyId']))
    if mode in ('comparison','recent') or (not mode and not any(selection.get(k) for k in ('symbol','studyId','solution','backtestId'))):
        if any(k in selection for k in ('studyId','solution','backtestId')):
            raise ApplicationToolError('Use an exact ID separately from comparison and recent.')
        from app.python_models.quant_optimization import saved_comparison
        return await _evidence_call(saved_comparison, dict(project=projectId,deck=deckId,card=_callerCardId,
            mode=mode or 'comparison',offset=offset,limit=limit,**selection))
    if any(k in selection for k in ('first','last','timeframe','bot','campaignId')):
        raise ApplicationToolError('Date, timeframe and bot filters require comparison or recent mode.')
    if not selection.get('studyId'):
        if offset and not selection.get('backtestId'):
            raise ApplicationToolError('Use offset with studyId and mode pareto.')
        return await trading_get_backtest(projectId=projectId,deckId=deckId,_callerCardId=_callerCardId,
                                          mode=mode,limit=limit,compact=compact,offset=offset,section=section,
                                          **selection)
    if mode not in ('','pareto') or not 1<=limit<=40 or offset<0 or any(selection.get(k) for k in ('backtestId','symbol')):
        raise ApplicationToolError('Supply one studyId with mode pareto, offset and limit.')
    from app.python_models.postgres import connect_postgres
    from app.python_models.quant_optimization import DesignQuery, quant_optimization
    from app.python_models.quant_count_studies import SCOPED
    def read():
        with connect_postgres() as db:
            scoped=db.execute(f"""SELECT data_provenance->'definition'->'objectives',
                (SELECT owner_user_id FROM ag_catalog.projects WHERE id=project_id)
                FROM ag_catalog.trading_lifecycle_runs WHERE {SCOPED} AND lifecycle_run_id=%s""",
                (projectId,deckId,_callerCardId,selection['studyId'])).fetchone()
        if not scoped or not scoped[0] or not scoped[1]:
            raise TradingBoundaryError('Study unavailable in this Quant Card.')
        query=DesignQuery(projectId=projectId,deckId=deckId,cardId=_callerCardId,ownerUserId=str(scoped[1]),
                          studyId=selection['studyId'],ticker='*',population='profitable',objectives=scoped[0])
        view=quant_optimization(query,frontier_only=True)
        if selection.get('solution'):
            if selection['solution'] not in view['frontier'] or not any(
                    r['id']==selection['solution'] and str(r['studyId'])==str(selection['studyId']) for r in view['rows']):
                raise TradingBoundaryError('Choose a solution on the profitable Optimizer frontier of this study.')
            return None
        return _optimizer_page(view,query.objectives,offset,limit)
    page=await _evidence_call(read,{})
    if page is not None:
        return page
    return await trading_get_backtest(projectId=projectId,deckId=deckId,_callerCardId=_callerCardId,
                                      compact=compact,offset=offset,section=section,**selection)


async def options_backtest_operation(*, symbol, start, end, expiry, bot=None, capital=100000.0,
                                      fee_bps=0.0, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.options_backtest import available_option_strategies, run_option_backtest
    try:
        if not bot:
            return await asyncio.to_thread(available_option_strategies, symbol, start, end, expiry)
        return await asyncio.to_thread(
            run_option_backtest, projectId, deckId, _callerCardId, _sourceExecution,
            symbol, start, end, expiry, bot, capital, fee_bps,
        )
    except (TradingBoundaryError, ApplicationToolError, OSError, ValueError, psycopg.Error) as error:
        return quant_diagnostic("trading.options_backtest", error,
                                {"symbol": symbol, "start": start, "end": end, "expiry": expiry, "bot": bot},
                                "Use a complete strategy id from the discovery result with historical option bars for every leg.")


async def quant_backtest_operation(*, projectId, deckId, _callerCardId, _sourceExecution, study=None, **inputs):
    if study is None:
        if not {'bot','symbols','start','end','capital'}.issubset(inputs):
            raise ApplicationToolError('Provide the backtest inputs or a bounded study.')
        result = await trading_backtest(projectId=projectId,deckId=deckId,_callerCardId=_callerCardId,
                                        _sourceExecution=_sourceExecution,**inputs)
        if isinstance(result, dict) and result.get('backtestId'):
            from app.python_models.trading_backtest import compact_backtest
            return compact_backtest(result)
        return result
    if inputs: raise ApplicationToolError('Submit one study or one ordinary backtest per call.')
    from uuid import NAMESPACE_URL, uuid5
    from app.python_models.postgres import connect_postgres
    from app.python_models.quant_count_studies import StudyRequest, digest, study_action
    from app.python_models.trading_jobs import _execution_reference
    def evaluate():
        turn=_execution_reference(_sourceExecution,'quant-analyst')
        with connect_postgres() as db:
            owner=db.execute('SELECT owner_user_id FROM ag_catalog.projects WHERE id=%s',(projectId,)).fetchone()
        if not owner: raise TradingBoundaryError('Project unavailable.')
        if study['action']=='save_strategy':
            from app.python_models.trading_strategy_definitions import save_strategy_definition
            saved=study.get('strategy')
            if not saved or set(study)!={'action','strategy'}:
                raise TradingBoundaryError('Supply one named strategy and its rules.')
            return {'status':'saved','definition':save_strategy_definition(projectId,deckId,saved['name'],saved['rules'],created_by=_callerCardId)}
        if 'originals' in study:
            from app.python_models.quant_count_studies import original_campaign
            if set(study)!={'action','originals'} or study['action'] not in ('plan','submit'):
                raise TradingBoundaryError('Use plan or submit with originals alone.')
            return original_campaign(projectId,deckId,_callerCardId,str(owner[0]),turn,study['action'],study['originals'])
        request=StudyRequest(projectId=projectId,deckId=deckId,cardId=_callerCardId,ownerUserId=str(owner[0]),
            action=study['action'],definition=study.get('definition'),portfolio=study.get('portfolio'),solution=study.get('solution'),
            extendBudget=study.get('extendBudget'),extendGenerations=study.get('extendGenerations'),
            studyId=study.get('studyId') or (uuid5(NAMESPACE_URL,digest([projectId,deckId,_callerCardId,turn]))
                                             if study['action']=='submit' else None))
        return study_action(request,source_turn=turn)
    try: return await asyncio.to_thread(evaluate)
    except (ValueError,KeyError,TradingBoundaryError) as error: raise ApplicationToolError(str(error)) from None


async def trading_read_portfolio_policy(portfolioCardId, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_jobs import read_saved_portfolio_policy

    return await _evidence_call(read_saved_portfolio_policy, dict(project_id=projectId, deck_id=deckId,
                                                                card_id=portfolioCardId))





_ENTRY_PRICES_SCHEMA = {"type": "object", "maxProperties": 2,
                        "additionalProperties": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e9},
                        "description": "Documented conditional equity entry limits keyed by exact contribution IDs."}


async def _model_result(tool, **arguments):
    try:
        result = await forecast_market_bars(**arguments)
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError, OSError, psycopg.Error) as error:
        reference = {key: arguments[key] for key in ("component", "symbol", "timeframe", "horizon", "end", "workbenchRunId", "paperExecutionId")
                     if key in arguments}
        return quant_diagnostic(tool, error, reference,
                                "Check the model and completed bars for this scope, then retry.")
    return result


def _compact_forecast(payload):
    """Return the receipt identity and status; the complete saved forecast is read on demand."""
    fields = ("forecastId", "status", "component", "symbol", "timeframe", "horizon", "cutoff",
              "requestedCutoff", "issuedAt", "generatedAt", "asOf", "phase", "kind", "savedAt",
              "reason", "diagnostic", "normalized", "persistence", "workbenchRunId", "runRetention")
    summary = {key: payload[key] for key in fields if key in payload}
    omitted = sorted(key for key, value in payload.items() if key not in summary and value not in (None, [], {}))
    summary["detailOmitted"] = omitted
    persistence = payload.get("persistence") if isinstance(payload.get("persistence"), dict) else {}
    retrieval_id = payload.get("forecastId") or persistence.get("reference")
    summary["detailAvailable"] = bool(retrieval_id)
    if retrieval_id:
        summary["detailPointer"] = {"tool": "trading.read_evidence", "forecastId": retrieval_id,
                                    "forecastView": "full"}
    return summary


async def trading_model_tool(tool, variants, *, model=None, **arguments):
    if model is None and len(variants) == 1:
        model = variants[0]
    if model not in variants:
        raise ApplicationToolError(f"Select a model in {tool}: {', '.join(variants)}.")
    result = await _model_result(tool, component=model, operation='current', **arguments)
    return _compact_forecast(result) if isinstance(result, dict) else result


async def trading_backtest_model_tool(model=None, offset=1, qualificationPlan=None, forwardConfigurationId=None,
                                      baseQuantity=None, maximumOpeningQuantity=None, **arguments):
    if forwardConfigurationId is not None:
        from app.python_models.trading_workbench_runs import refresh_execution_forecast

        if not arguments.get('workbenchRunId') or model is not None or qualificationPlan is not None:
            raise ApplicationToolError('Provide one fixed-population configuration and its saved fit run.')
        result=await _evidence_call(refresh_execution_forecast,dict(
            project=arguments['projectId'],deck=arguments['deckId'],card=arguments['_callerCardId'],
            execution_id=None,configuration_id=forwardConfigurationId,
            qualification_run_id=arguments['workbenchRunId'],quant_preview=True))
        preview={key:result[key] for key in ('status','component','cutoff','normalized','forecastEvidence','diagnostic',
                                             'reason','persistence') if key in result}
        if baseQuantity is not None and maximumOpeningQuantity is not None:
            from app.python_models.trade_count import opening_size_preview

            preview['openingSize']=opening_size_preview(result,baseQuantity,maximumOpeningQuantity)
        return preview
    if qualificationPlan is not None:
        from app.python_models.trading_workbench_runs import begin_trade_qualification

        if model is not None or arguments.get('workbenchRunId') or not arguments.get('end'):
            raise ApplicationToolError('A fit run needs a completed data cutoff. Run the fixed population in its saved slots.')
        return await _evidence_call(begin_trade_qualification, dict(
            project=arguments['projectId'],deck=arguments['deckId'],card=arguments['_callerCardId'],
            symbol=arguments['symbol'],frame=arguments['timeframe'],end=arguments['end'],
            opportunity=qualificationPlan['opportunity'],side=qualificationPlan['side'],
            payoff=qualificationPlan.get('payoff'),fitness=qualificationPlan.get('fitness'),
            thresholds=qualificationPlan.get('thresholds'),kronos=qualificationPlan.get('kronos'),
            management=qualificationPlan.get('management'),model_ids=qualificationPlan.get('modelIds')))
    if model is None:
        raise ApplicationToolError('Select a model and historical offset, or provide a qualification plan.')
    result = await _model_result('backtest_market_bars', component=model, operation='backtest',
                                 offset=offset, **arguments)
    if result.get('fitnessReceipts') is not None:
        from app.python_models.frogtrader_agreement import FIT_RESULTS

        requested=result.get('seedWindowsRequested',FIT_RESULTS)
        scored=sum(any(o['measurement'].get('lead',1)==1 for o in receipt.get('outcomes',()))
                   for receipt in result['fitnessReceipts'][-requested:])
    else:
        requested=1
        scored=int(result.get('status')=='complete' and (result.get('metrics') or {}).get('value') is not None)
    return {**result, 'coverage': {'model':model,'offset':offset,'windowsRequested':requested,
                                   'windowsScored':scored}}


async def trading_relative_basket_tool(candidates, **arguments):
    return await _model_result('trading.forecast_relative_basket', symbol=candidates[0],
                               candidates=candidates, component='jev.relative', **arguments)


async def trading_review_position_tool(executionId, symbol, horizon=5, *, projectId, deckId, _callerCardId):
    from app.python_models.jev_trade_cc import review_execution

    try:
        result = await asyncio.to_thread(review_execution, projectId, deckId, _callerCardId, executionId, symbol, horizon)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic('trading.review_position', error, dict(executionId=executionId, symbol=symbol, horizon=horizon),
                                'Check the open broker position, exact entry, and recorded protection.')
    return {key: value for key, value in result.items() if key != 'history'}


async def trading_refresh_forecast_tool(executionId=None, configurationId=None, qualificationRunId=None, *,
                                        projectId, deckId, _callerCardId):
    from app.python_models.trading_workbench_runs import refresh_execution_forecast

    try:
        result = await asyncio.to_thread(refresh_execution_forecast, projectId, deckId, _callerCardId,
                                         executionId, configurationId, qualification_run_id=qualificationRunId)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic('trading.refresh_forecast', error,
                                dict(executionId=executionId, configurationId=configurationId,
                                     qualificationRunId=qualificationRunId),
                                'Check the pinned qualification and the latest completed bar.')
    return {key: result[key] for key in ('forecastId', 'configurationId', 'rollingExecutionId', 'component',
        'symbol', 'timeframe', 'horizon', 'cutoff', 'status', 'normalized', 'modelRecipe', 'persistence',
        'qualificationRunId','forecastEvidence') if key in result}


async def trading_discover_stocks_tool(benchmark, *, projectId, deckId, _callerCardId, methodology='jev', swing=None):
    from app.python_models.jev_upstream import discover_for_hedger

    try:
        return await discover_for_hedger(benchmark, projectId, deckId, _callerCardId,
                                         methodology=methodology, swing=swing)
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic('trading.discover_stocks', error, {'benchmark': benchmark},
                                'Check the saved Analyst or Hedger grant and the available stock universe and market bars.')


async def trading_pick_stocks_tool(candidates, **arguments):
    try:
        result = await pick_stocks(candidates=candidates, **arguments)
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError, OSError, psycopg.Error) as error:
        reference = {key: arguments[key] for key in ("benchmark", "candidates", "end") if key in arguments}
        reference['candidates'] = candidates
        return quant_diagnostic("trading.pick_stocks", error, reference,
                                "Check the saved Analyst or Hedger grant and the market or filing evidence for these candidates.")
    if result.get("methodology") and result.get("kind") in {"hedger_fundamental_screen", "analyst_fundamental_screen"}:
        return {key: result[key] for key in ("status", "kind", "source", "forecastId", "candidateBookId", "benchmark",
                "cutoff", "asOf", "shortlist", "methodology") if key in result} | {
            **candidate_book_provenance(result),
            "candidates": [{key: row.get(key) for key in ("symbol", "status", "reason", "sector", "cik",
                                                            "peerCount", "swing", "swingMetadata") if key in row}
                           for row in result.get("candidates", [])],
        }
    if result.get("kind") in {"hedger_fundamental_screen", "analyst_fundamental_screen"}:
        return {key: result[key] for key in ("status", "kind", "source", "forecastId", "candidateBookId", "benchmark",
                "cutoff", "asOf", "shortlist") if key in result} | {
            **candidate_book_provenance(result),
            "candidates": [{key: row[key] for key in ("symbol", "status", "reason", "sector", "cik", "peerCount")
                            if key in row} for row in result["candidates"]],
        }
    return result


async def trading_technical_setup_tool(symbol, *, projectId, deckId, _callerCardId):
    from app.python_models.jev_trade_cc import technical_setup

    try:
        result = await asyncio.to_thread(technical_setup, projectId, deckId, _callerCardId, symbol)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic('trading.technical_setup', error, {'symbol': symbol},
                                'Check the Hedger grant and completed daily observations for this symbol.')
    return {key: value for key, value in result.items() if key != 'history'}


async def trading_read_evidence_tool(proposalId=None, decisionId=None, assessmentId=None, jobId=None, forecastId=None,
                                     candidateId=None, underlying=None,
                                     assetClass=None, limit=50, offset=0, forecastView='counts', workbenchRunId=None,
                                     closedTradeId=None, eventMarket=None, candidateBookId=None,
                                     latestCandidateBook=False,
                                     *, projectId, deckId, _callerCardId):
    inputs = dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, proposal_id=proposalId, decision_id=decisionId, assessment_id=assessmentId,
        job_id=jobId, forecast_id=forecastId, candidate_id=candidateId,
        underlying=underlying, asset_class=assetClass, limit=limit, offset=offset,
        forecast_view=(forecastView if forecastId else 'full'),
        workbench_run_id=workbenchRunId,
        closed_trade_id=closedTradeId, event_market=eventMarket, candidate_book_id=candidateBookId,
        latest_candidate_book=latestCandidateBook, exact_only=True)
    return await _evidence_call(trading_evidence.read_evidence, inputs)


async def trading_read_closed_trade_tool(closedTradeId=None, *, projectId, deckId, _callerCardId):
    if not closedTradeId:
        raise ApplicationToolError("paper_closed_trade_id_required")
    return await _evidence_call(trading_evidence.read_paper_closures, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, closed_trade_id=closedTradeId))


async def trading_event_markets_tool(query=None, marketSlug=None, *, projectId, deckId, _callerCardId):
    from app.python_models.prediction_market_evidence import read_event_markets
    return await _evidence_call(read_event_markets, {"query": query, "market_slug": marketSlug})


async def trading_calibrain_evaluate_tool(forecastIds, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.calibrain_evidence import evaluate_forecasts
    return await _evidence_call(evaluate_forecasts, {
        "project_id": projectId, "deck_id": deckId, "card_id": _callerCardId,
        "execution": _sourceExecution, "forecast_ids": forecastIds,
    })


async def trading_open_paper_order_tool(symbol, quantity, limitPrice, allocationUsd=None, side="buy", timeInForce="day",
                                        backtestReceiptIds=(), botContractId=None, qualificationRunId=None, opportunity=None,
                                        strategy=None, strategyReplayRunId=None, baseQuantity=None, countEntrySizing=False, constituentId=None,
                                        *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_paper_orders import submit_opening_order

    return await _evidence_call(submit_opening_order, dict(project=projectId, deck=deckId,
        card=_callerCardId, execution=_sourceExecution, symbol=symbol, quantity=quantity,
        limit_price=limitPrice, allocation_usd=allocationUsd, side=side, time_in_force=timeInForce,
        backtest_receipt_ids=backtestReceiptIds, bot_contract_id=botContractId,
        qualification_run_id=qualificationRunId, opportunity=opportunity, strategy=strategy,
        strategy_replay_run_id=strategyReplayRunId,base_quantity=baseQuantity,count_entry_sizing=countEntrySizing,
        constituent_id=constituentId))


async def trading_read_bot_contracts_tool(contractId=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_bot_contracts import read_bot_contracts

    return await _evidence_call(read_bot_contracts, dict(
        project=projectId, deck=deckId, card=_callerCardId, contract_id=contractId))


async def trading_add_bot_execution_tool(executionId, quantity, limitPrice, requestId,
                                         *, projectId, deckId, _callerCardId):
    from app.python_models.trading_paper_orders import add_bot_execution

    return await _evidence_call(add_bot_execution, dict(
        project=projectId, deck=deckId, card=_callerCardId, execution_id=executionId,
        quantity=quantity, limit_price=limitPrice, request_id=requestId))


async def trading_manage_bot_contract_tool(action, decision, contractId=None, workbenchRunId=None,
                                           expectedRevision=None, qualification=None, activationMode=None,
                                           capitalPercent=None, reviewAt=None, expiresAt=None, criteria=None,
                                           executionId=None, qualificationRunId=None, solutionId=None,
                                           *, projectId, deckId, _callerCardId):
    from app.python_models.trading_bot_contracts import manage_bot_contract

    if action=='attach_forecast_fit':
        from app.python_models.trading_workbench_runs import attach_trade_forecast_fit

        if not executionId or not qualificationRunId:
            raise ApplicationToolError('Provide the managed execution and completed Quant fit run.')
        return await _evidence_call(attach_trade_forecast_fit, dict(project=projectId,deck=deckId,quant=_callerCardId,
            execution_id=executionId,run_id=qualificationRunId,decision=decision))
    return await _evidence_call(manage_bot_contract, dict(
        project=projectId, deck=deckId, card=_callerCardId, action=action, decision=decision,
        contract_id=contractId, workbench_run_id=workbenchRunId, expected_revision=expectedRevision,
        qualification=qualification, activation_mode=activationMode, capital_percent=capitalPercent,
        review_at=reviewAt, expires_at=expiresAt, criteria=criteria, solution_id=solutionId))


async def trading_read_execution_tool(executionId, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_paper_orders import read_portfolio_order
    return await _evidence_call(read_portfolio_order, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution_id=executionId))


async def trading_order_history_tool(limit=25, offset=0, status=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_paper_orders import read_order_history
    return await _evidence_call(read_order_history, dict(
        project=projectId, deck=deckId, card=_callerCardId, limit=limit, offset=offset, status=status))


async def trading_close_execution_tool(quantity, requestId, executionId=None, limitPrice=None, timeInForce="day", symbol=None, orderType="limit", *, projectId, deckId, _callerCardId,
                                       _sourceExecution):
    from app.python_models.trading_paper_orders import manage_execution, close_unassigned_stock
    if orderType=="market" and symbol and executionId is None and limitPrice is None and timeInForce=="day":
        return await _evidence_call(close_unassigned_stock,dict(project=projectId,deck=deckId,card=_callerCardId,
            execution=_sourceExecution,symbol=symbol,quantity=quantity,request_id=requestId))
    if orderType!="limit" or symbol is not None or not executionId or limitPrice is None:
        raise ApplicationToolError("paper_close_exact_execution_or_unassigned_stock_required")
    return await _evidence_call(manage_execution, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution_id=executionId, quantity=quantity, limit_price=limitPrice, request_id=requestId,
        time_in_force=timeInForce))


async def trading_compare_proposals_tool(underlyingPrices, originalId=None, opposingId=None, portfolioCardId=None,
                                         allocationLane=None, alternativeUnderlyingPrices=None, proposedEntryPrices=None, *, projectId, deckId, _callerCardId):
    reference = {"originalId": originalId, "opposingId": opposingId, "underlyingPrices": underlyingPrices,
                 "alternativeUnderlyingPrices": alternativeUnderlyingPrices, "proposedEntryPrices": proposedEntryPrices}

    try:
        return await asyncio.to_thread(trading_evidence.compare_scenarios, project_id=projectId, deck_id=deckId, card_id=_callerCardId,
            original_id=originalId, opposing_id=opposingId, underlying_prices=underlyingPrices,
            portfolio_card_id=portfolioCardId, allocation_lane=allocationLane, alternative_prices=alternativeUnderlyingPrices,
            proposed_entry_prices=proposedEntryPrices)

    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic("trading.compare_proposals", error, reference,
                                "Check the proposal references and supply matched scenario prices and documented entry limits.")


async def portfolio_optimize_tool(portfolioCardId, symbols, allocationLanes, start, end,
                                  maximumTurnoverPercent, costBps, idempotencyKey,
                                  *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_statistics import optimize_portfolio
    return await _evidence_call(optimize_portfolio, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, portfolio_card_id=portfolioCardId,
        symbols=symbols, allocation_lanes=allocationLanes, start=start, end=end,
        maximum_turnover_percent=maximumTurnoverPercent, cost_bps=costBps, idempotency_key=idempotencyKey))


async def portfolio_risk_tool(portfolioCardId, proposalIds=None, proposedEntryPrices=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_portfolio_risk import portfolio_risk
    reference = {"portfolioCardId": portfolioCardId, "proposalIds": proposalIds or [],
                 "proposedEntryPrices": proposedEntryPrices}

    try:
        return await asyncio.to_thread(portfolio_risk, projectId, deckId, _callerCardId, portfolioCardId, proposalIds or [],
                                       proposed_entry_prices=proposedEntryPrices)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic("portfolio.risk_distribution", error, reference,
                                "Verify the saved proposal references, broker holdings and shared historical bars, then retry.")


def _evidence_definitions():
    uuid = {"type": "string", "format": "uuid"}
    key = {"type": "string", "minLength": 1, "maxLength": 160}
    limit_price = {"type": "number", "minimum": -1e8, "maximum": 1e8, "not": {"const": 0}}
    event_market = {"query": key, "marketSlug": {"type": "string", "minLength": 1, "maxLength": 220}}
    definitions = [
        ("read_execution", trading_read_execution_tool, True,
         "Read one submitted paper execution and its broker state. When Quant attached tested configurations, returns them and Trader's latest refresh results.",
         {"executionId": uuid}, ["executionId"]),
        ("order_history", trading_order_history_tool, True,
         "Read a page of this Project and Trader Card's own paper orders by execution. Returns compact broker receipts "
         "with executionId, status, symbol, side, quantities, prices and timestamps. No orders are submitted, changed or canceled.",
         {"limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 25},
          "offset": {"type": "integer", "minimum": 0, "default": 0},
          "status": {"type": "string", "enum": ["new", "partially_filled", "filled", "canceled", "cancelled",
                                                  "expired", "rejected", "replaced", "done_for_day"]}},
         []),
        ("close_execution", trading_close_execution_tool, False,
         "Reduce or exit an existing paper execution using its recorded position and exact close request ID. "
         "For a managed limit provide executionId and limitPrice. Set timeInForce=opg for opening auction only. "
         "To sell a full unassigned long paper stock position use symbol, orderType=market, exact quantity and requestId only. DAY orders outside the session queue with the broker.",
         {"executionId": uuid, "quantity": {"type": "integer", "minimum": 1}, "limitPrice": limit_price, "requestId": uuid,
          "symbol":{"type":"string","pattern":"^[A-Z][A-Z0-9.]{0,13}$"},"orderType":{"type":"string","enum":["limit","market"]},
          "timeInForce": {"type": "string", "enum": ["day", "opg"], "default": "day"}},
         ["quantity", "requestId"]),
        ("read_portfolio_policy", trading_read_portfolio_policy, True,
         "Read the current Project and deck's exact saved Trader allocation settings and separate options guideline. "
         "Returns the saved Card revision. Configured budget is not current broker cash or buying power. No broker access.",
         {"portfolioCardId": key}, ["portfolioCardId"]),
        ("read_evidence", trading_read_evidence_tool, True,
         "Read existing Project/deck evidence by one proposalId, decisionId, jobId, assessmentId, forecastId or workbenchRunId, or search by candidateId/underlying. "
         "Use candidateBookId with limit and offset for saved candidates, requested cutoff, actual data cutoff, coverage, "
         "save time, model and sources. After an uncertain save, check latestCandidateBook and match the request before retrying. "
         "Use latestCandidateBook=true to discover the newest saved Candidate Book, including its status. "
         "An exact receipt ID returns that event. Use a separate explicit lookup for another receipt. "
         "Use closedTradeId for an actual broker-paper closure. Use eventMarket with a marketSlug to reopen an exact public event reference. Count does not authorize or block an order or broker receipt read. For stored forecasts, forecastView=counts (default) includes the outcome and probabilities without the full history. Use forecastView=full only when raw forecast data is needed. Producer identity remains intact; use returned stable IDs to reopen exact evidence.",
         {"proposalId": uuid, "decisionId": uuid, "assessmentId": uuid, "jobId": uuid, "forecastId": uuid, "workbenchRunId": uuid,
          "candidateBookId": uuid, "latestCandidateBook": {"type": "boolean"},
          "closedTradeId": uuid,
          "eventMarket": {"type": "object", "properties": event_market, "additionalProperties": False},
          "forecastView": {"type": "string", "enum": ["full", "counts"], "default": "counts"},
          "candidateId": key,
          "underlying": {"type": "string", "minLength": 1, "maxLength": 80},
          "assetClass": {"type": "string", "enum": ["equity", "option", "future", "forex", "crypto", "prediction_market"]},
          "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
          "offset": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0}}, []),
        ("read_closed_trade", trading_read_closed_trade_tool, True,
         "Read one exact broker-paper close for a learning review. Includes actual fills and broker IDs, before-fee result, and Count inputs when recorded.",
         {"closedTradeId": uuid}, ["closedTradeId"]),
        ("event_markets", trading_event_markets_tool, True,
         "Find public Polymarket event markets by query, or read one exact marketSlug. Results are indicative context with resolution rules and sources. Compare to independent evidence. No account, wagering, or order operations.",
         event_market, []),
        ("compare_proposals", trading_compare_proposals_tool, True,
         "Calculate conditional payoff for two retained historical proposals. For older terms without a structured equity limit, supply the documented limit by contribution ID in proposedEntryPrices. Supply paired prices at each proposal's own horizon when dates or underlyings differ. Supply both portfolioCardId and allocationLane to add an optional portfolio overlay. Use archived IDs only for historical research. Report required calculation failures as ERROR with their diagnostic.",
         {"originalId": uuid, "opposingId": uuid,
          "proposedEntryPrices": _ENTRY_PRICES_SCHEMA,
          "underlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
             "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "alternativeUnderlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
              "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "portfolioCardId": key, "allocationLane": {"type": "string", "enum": [
              "options", "day_trading", "swing_trading", "microcaps", "core", "defensive", "crypto", "prediction_markets"]}},
         ["underlyingPrices"]),
    ]
    return [OperationDefinition(canonical_id=f"trading.{name}", title=name.replace("_", " ").capitalize(),
        description=description, parameters_schema={"type": "object", "properties": properties,
        "required": required, "additionalProperties": False},
        output_schema={"type": "object"}, handler=handler, available=True, publishers=frozenset({"internal-plugin"}),
        access="read" if read else "write", namespace="trading", grant_eligible=True, external_source_id="python_runtime",
        dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"} | (set() if read else {"_sourceExecution"})),
        annotations=_annotations(read_only=read, destructive=False, idempotent=True, open_world=False))
        for name, handler, read, description, properties, required in definitions]

async def trading_get_state_tool(
    limit: int = 10, offset: int = 0, *, projectId: str, deckId: str, _callerCardId: str,
) -> dict[str, Any]:
    from app.python_models.trading_jobs import read_portfolio_context

    if type(limit) is not int or not 1 <= limit <= 20 or type(offset) is not int or offset < 0:
        raise ApplicationToolError("trading_state_invalid_page")
    state = await asyncio.to_thread(
        read_portfolio_context,
        project_id=projectId,
        deck_id=deckId,
        card_id=_callerCardId,
        include_broker_state=True,
        shared_reader=True,
    )
    allocation = state["allocation"]
    positions, orders = state["positions"], state["workingOrders"]
    from collections import Counter
    from app.python_models.trading_broker_observation import lumibot_readiness
    from app.python_models.trading_ticker_lifecycle import automation_assignments
    trader_id = state["cardId"]
    automation, assignments = await asyncio.to_thread(_read_portfolio_automation, projectId, deckId, trader_id)
    if assignments is None and automation["configured"]:
        try:
            assignments = await asyncio.to_thread(automation_assignments, projectId, deckId, trader_id)
        except (psycopg.Error, TradingBoundaryError, ValueError, TypeError):
            pass
    assignment_counts = Counter(str(item.get("status") or "") for item in (assignments or []))
    active_count = sum(item.get("running") is True for item in assignments) if assignments is not None else None
    engine = lumibot_readiness(automation, active_count)
    assignment_summary = ({
        "total": len(assignments),
        "active": active_count,
        "paused": len(assignments) - active_count,
        "statuses": dict(sorted(assignment_counts.items())),
        "reportedBy": "trading/automation" if automation["observedAt"] else "saved_assignments",
    } if assignments is not None else None)
    assignment_page = assignments[offset:offset + limit] if assignments is not None else None
    return {
        "cardId": state["cardId"], "paperOnly": True, "connection": state["connection"],
        "observedAt": state.get("observedAt"), "paperAccounts": state.get("paperAccounts"),
        "engine": engine,
        "automation": {
            **automation,
            "assignments": assignment_summary,
            "assignmentPage": assignment_page,
            "nextAssignmentOffset": offset + limit if assignments and len(assignments) > offset + limit else None,
            **({"assignmentsUnavailable": True} if assignment_summary is None else {}),
        },
        "portfolio": {key: value for key, value in state["portfolio"].items() if key != "equityCurve"},
        "allocation": {key: allocation[key] for key in ("policyHash", "policySaved",
            "allocationComplete", "reservedCapitalUsd", "minimumLiquidReserveUsd", "availableUnreservedCashUsd")},
        "positions": positions[offset:offset + limit],
        "workingOrders": orders[offset:offset + limit] if orders is not None else None,
        "managedExecutions": state["managedExecutions"][offset:offset + limit],
        "page": {"offset": offset, "limit": limit, "positionCount": len(positions),
                 "workingOrderCount": len(orders) if orders is not None else None,
                 "managedExecutionCount": len(state["managedExecutions"]),
                 "nextOffset": offset + limit if max(len(positions), len(orders or []), len(state["managedExecutions"]))
                    > offset + limit else None},
    }


def _read_portfolio_automation(project, deck, trader):
    """Read the same scoped automation endpoint as Portfolio from the separate MCP host."""
    from os import environ

    import httpx

    from app.python_models.trading_contract import utc_now_text
    from app.python_models.trading_paper_orders import paper_order_enabled

    configured = paper_order_enabled(project)
    unavailable = dict(configured=configured, available=False, running=None, schedulerRunning=None,
                       jobs=[], observedAt=None, status="unavailable" if configured else "unconfigured")
    origin = environ.get("PYTHON_RAILS_URL", "").strip().rstrip("/")
    if not configured or not origin:
        return unavailable, None
    try:
        reply = httpx.get(f"{origin}/trading/automation", timeout=5.0, trust_env=False,
                          params=dict(projectId=project, deckId=deck, cardId=trader))
        reply.raise_for_status()
        data = reply.json()
    except (httpx.HTTPError, ValueError):
        return unavailable, None
    if not isinstance(data, dict) or not isinstance(data.get("assignments"), list):
        return unavailable, None
    assignments = data["assignments"]
    if data.get("available") is not True or type(data.get("schedulerRunning")) is not bool or type(data.get("running")) is not bool:
        return {**unavailable, "observedAt": utc_now_text()}, assignments
    status = "stopped" if not data["schedulerRunning"] else "running" if data["running"] else "paused"
    return {"configured": True, "available": True, "status": status, "observedAt": utc_now_text(),
            "running": data["running"], "schedulerRunning": data["schedulerRunning"], "jobs": data["jobs"]}, assignments


def _annotations(
    *, read_only: bool, destructive: bool, idempotent: bool, open_world: bool,
) -> dict[str, bool]:
    return {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }
_RULE_FIELDS = {
    'indicator': {'type': 'string', 'minLength': 1, 'maxLength': 60},
    'comparison': {'type': 'string', 'enum': ['above', 'below', 'at_least', 'at_most', 'equals', 'crosses_above', 'crosses_below', 'changes']},
    'length': {'type': 'integer', 'minimum': 2, 'maximum': 120},
    'fastLength': {'type': 'integer', 'minimum': 0, 'maximum': 119},
    'signalLength': {'type': 'integer', 'minimum': 0, 'maximum': 120},
    'lookback': {'type': 'integer', 'minimum': 0, 'maximum': 120},
    'level': {'type': 'number', 'minimum': -100000, 'maximum': 100000},
    'output': {'type': 'integer', 'minimum': 0, 'maximum': 63},
    'inverted': {'type': 'boolean'},
}
_RULE_ITEM = {'type': 'object', 'properties': _RULE_FIELDS, 'required': ['indicator', 'comparison'], 'additionalProperties': False}
_RULE_GROUP = {'type': 'object', 'properties': {'match': {'type': 'string', 'enum': ['all', 'any']},
    'rules': {'type': 'array', 'maxItems': 12, 'items': _RULE_ITEM}}, 'additionalProperties': False}
_STRATEGY_RULES = {'type': 'object', 'additionalProperties': False, 'properties': {
    'entry': _RULE_GROUP, 'short': _RULE_GROUP, 'exit': _RULE_GROUP,
    'indicators': {'type': 'array', 'maxItems': 12, 'items': _RULE_ITEM},
    'atrStop': {'type': ['boolean', 'null']}, 'pyramid': {'type': ['boolean', 'null']},
    'forecast': {'type': ['object', 'null']}},
    'description': 'StrategyRules: long entry runs on entry checks, short entry runs on short checks, and exit runs on held checks; at least one entry rule is required.'}


def trading_tool_operation_definitions() -> list[OperationDefinition]:
    from app.python_models.forecast_components import ACTIVE_DIRECTIONAL_MODELS, COMPONENTS, FORECAST_TOOL_PURPOSES, forecast_tool_id
    from app.python_models.forecast_workbench import FRAMES

    internal = frozenset({"internal-plugin"})
    read_closed = _annotations(
        read_only=True, destructive=False, idempotent=True, open_world=False,
    )
    write_closed = _annotations(
        read_only=False, destructive=False, idempotent=True, open_world=False,
    )
    symbol = {"type": "string", "minLength": 1, "maxLength": 32}
    horizon = {"type": "integer", "minimum": 1, "maximum": 64}
    timeframe = {"type": "string", "enum": list(FRAMES)}
    component = {"type": "string", "enum": [key for key in COMPONENTS if forecast_tool_id(key,intraday=True)]}
    execution_id = {"type": "string", "format": "uuid"}
    symbols = {"type": "array", "minItems": 2, "maxItems": 8, "items": symbol}
    model_scope = {"symbol": symbol, "timeframe": timeframe}
    forecast_inputs = {**model_scope, "horizon": horizon, "end": {"type": ["string", "null"]},
                       "workbenchRunId": execution_id}
    threshold_settings = {"type":"object","additionalProperties":False,"properties":{
        "mode":{"type":"string","enum":["adaptive","manual"]}, "manual":{"type":"number"},
        "historyLength":{"type":"integer","minimum":1},
        "halfLife":{"type":["number","null"],"exclusiveMinimum":0}}}
    qualification = {"type": "object", "properties": {
        "opportunity": {"type": "string", "minLength": 1, "maxLength": 120},
        "side": {"type": "string", "enum": ["long","short"]},
        "fitness":{"type":"object","additionalProperties":False,"properties":{
            "window":{"type":"integer","minimum":1},"halfLife":{"type":"number","exclusiveMinimum":0}}},
        "thresholds":{"type":"object","additionalProperties":False,
                      "properties":{"exit":threshold_settings,"pyramid":threshold_settings}},
        "kronos":{"type":"object","additionalProperties":False,"properties":{
            "horizon":{"type":"integer","minimum":1,"maximum":64},
            "decay":{"type":"number","minimum":0,"exclusiveMaximum":1}}},
        "modelIds":{"type":"array","items":{"type":"string","enum":list(ACTIVE_DIRECTIONAL_MODELS)},"minItems":1,"uniqueItems":True},
        "management":{"type":"object","additionalProperties":False,"properties":{
            **{key:{"type":"boolean"} for key in ("entry","exit","pyramid")},
            "baseInvestmentUsd":{"type":"number","exclusiveMinimum":0,"maximum":1e8}}},
        "payoff": {"type":"object","properties":{
            "decisionScope":{"type":"string","enum":["position","add"]},
            "levels":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","exclusiveMinimum":0}}},
            "additionalProperties":False}},
        "required": ["opportunity","side"], "additionalProperties": False}
    forecast_output = {"type": "object", "properties": {"status": {"type": "string"}, "forecastId": execution_id,
        "component": {"type": "string"}, "cutoff": {"type": "string"}, "normalized": {"type": "object"}},
        "required": ["status"]}
    current_tools = []
    for key, (name, description) in FORECAST_TOOL_PURPOSES.items():
        identity = 'trading.' + name
        variants = tuple(model for model in COMPONENTS if forecast_tool_id(model,intraday=True) == identity)
        if not variants:
            continue
        inputs = dict(forecast_inputs)
        required = list(model_scope)
        if len(variants) > 1:
            inputs['model'] = {"type": "string", "enum": list(variants)}
            required.append('model')
        current_tools.append(OperationDefinition(canonical_id=identity, title=name.replace('_', ' ').capitalize(),
            description=description + " For a historical check, use backtest_market_bars with the returned model ID and the same settings.",
            handler=partial(trading_model_tool, identity, variants),
            dispatcher_owner='app.python_models.trading_tool_operations.trading_model_tool',
            parameters_schema={"type": "object", "properties": inputs, "required": required, "additionalProperties": False},
            output_schema=forecast_output, available=True, publishers=internal, access='write', namespace='trading',
            grant_eligible=True, grant_profiles=frozenset({'quant-analyst'}), external_source_id='python_runtime',
            dispatcher_context_arguments=frozenset({'projectId', 'deckId', '_callerCardId'}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=True)))
    individual_tools = [
        ("backtest_market_bars", "Backtest forecasts and initialize trade fit", "Quant can freeze one dataset with qualificationPlan, horizon and end. Run the ensemble model@1 slots against the withheld final bars to initialize Fit Factors. Set payoff.decisionScope=add for add-only evidence.",
         trading_backtest_model_tool, {**forecast_inputs, "model": component,
             "offset": {"type": "integer", "minimum": 1, "maximum": 24}, "qualificationPlan": qualification,
             "forwardConfigurationId": execution_id,
             "baseQuantity": {"type":"integer","minimum":1},
             "maximumOpeningQuantity": {"type":"integer","minimum":1}},
         list(model_scope), False, 'quant-analyst'),
        ("trading.refresh_forecast", "Refresh one qualified trade forecast", "Trader runs the pinned configuration on the newest completed bar. Use qualificationRunId before opening for sizing evidence, or executionId to manage an actual position. Directional Count drives exits. Positive Directional Count permits sizing and adds based on Investment Count, the sum of Directional and Volatility Counts. Same-bar repeats reopen the retained result.",
         trading_refresh_forecast_tool, {"executionId": execution_id, "qualificationRunId": execution_id,
                                          "configurationId": execution_id},
         ["configurationId"], False, 'trading'),
        ("trading.review_position", "Review an open paper position", "Assess the observed holding condition of one confirmed long equity position using Jev Trade CC and its recorded entry and protection.",
         trading_review_position_tool, {"executionId": execution_id, "symbol": symbol, "horizon": horizon},
         ["executionId", "symbol"], False, 'trading'),
        ("trading.discover_stocks", "Discover candidates for the Jev, Swing, or Combined screen",
         "Read the existing bounded market universe, activity and daily bars. methodology=jev is the existing JEV candidate discovery. "
         "methodology=swing ranks by the Qullamaggie-inspired technical swing factors and rejects illiquid, wide-spread or incomplete names before ranking. "
         "methodology=combined blends swing score with the existing JEV relative-return percentile. "
         "Set swing.direction to both, long or short; all thresholds and weights are returned in methodology. "
         "Swing is a screener only: it does not open, size or execute a trade.",
         trading_discover_stocks_tool,
         {"benchmark": symbol,
          "methodology": {"type": "string", "enum": ["jev", "swing", "combined"], "default": "jev"},
          "swing": swing_request_schema()},
         ["benchmark"], True, ('bear', 'signal-analyst')),
    ]
    return [
        *_evidence_definitions(),
        *_ticker_operations(),
        *research_definitions(),
        *current_tools,
        OperationDefinition(
            canonical_id="trading.add_bot_execution", title="Add to an existing paper strategy position",
            description="Trader supplies the limit addition and the current nextAddRequestId from trading.read_execution. "
                        "For FrogTrader with pinned forecasts, use the returned pyramidQuantity as the upper quantity before funding limits. "
                        "The position side comes from the broker. The RSI workflow uses its own retained capital setting.",
            handler=trading_add_bot_execution_tool,
            parameters_schema={"type": "object", "properties": {
                "executionId": execution_id, "quantity": {"type": "integer", "minimum": 1, "maximum": 1000000},
                "limitPrice": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e8}, "requestId": execution_id,
            }, "required": ["executionId", "quantity", "limitPrice", "requestId"], "additionalProperties": False},
            output_schema={"type": "object"}, available=True, publishers=internal, access="write",
            namespace="trading", grant_eligible=True, grant_profiles=frozenset({"trading"}),
            external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.read_bot_contracts", title="Read paper bot contracts and pinned configurations",
            description="List contracts and review dates. Open a contract to read its exact qualified FrogTrader or portfolio "
                        "configuration, constituent identifiers, allocation, and validation. The list includes exact Quant candidates saved for forward review. "
                        "These candidates retain their evidence and broker eligibility status. RSI contracts retain their replay details.",
            handler=trading_read_bot_contracts_tool,
            parameters_schema={"type": "object", "properties": {"contractId": execution_id},
                               "additionalProperties": False}, output_schema={"type": "object"},
            available=True, publishers=internal, access="read", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"quant-analyst", "trading"}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations=_annotations(read_only=True, destructive=False, idempotent=True, open_world=False),
        ),
        OperationDefinition(
            canonical_id="trading.manage_bot_contract", title="Review or manage a paper bot contract",
            description="Quant records the requested criteria, exact completed replay and qualified or declined decision. "
                        "For a qualified launch include the authorized paper allocation, desk or preauthorized "
                        "management, reviewAt and expiresAt. Trader submits the qualified opening limit and uses "
                        "schedule_review, renew or pause on the same contract. For FrogTrader or a portfolio, supply the completed "
                        "study ID as workbenchRunId and an exact frozen profitable validation receipt as solutionId.",
            handler=trading_manage_bot_contract_tool,
            parameters_schema={"type": "object", "properties": {
                "action": {"type": "string", "enum": ["qualify", "schedule_review", "renew", "pause","attach_forecast_fit"]},
                "decision": {"type": "string", "minLength": 1, "maxLength": 2000},
                "criteria": {"type": "string", "minLength": 1, "maxLength": 2000},
                "contractId": execution_id, "workbenchRunId": execution_id,
                "solutionId": {"type": "string", "minLength": 1, "maxLength": 128},
                "executionId": execution_id, "qualificationRunId": execution_id,
                "expectedRevision": {"type": "integer", "minimum": 1},
                "qualification": {"type": "string", "enum": ["qualified", "declined"]},
                "activationMode": {"type": "string", "enum": ["desk", "preauthorized"]},
                "capitalPercent": {"type": "number", "exclusiveMinimum": 0, "maximum": 3},
                "reviewAt": {"type": "string", "format": "date-time"},
                "expiresAt": {"type": "string", "format": "date-time"},
            }, "required": ["action", "decision"], "additionalProperties": False}, output_schema={"type": "object"},
            available=True, publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"quant-analyst", "trading"}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=False),
        ),
        *(OperationDefinition(canonical_id=identity, title=title, description=description, handler=handler,
             parameters_schema={"type": "object", "properties": properties, "required": required, "additionalProperties": False},
             output_schema={"type": "object"}, available=True, publishers=internal, access="read" if read else "write",
             namespace="trading", grant_eligible=True, grant_profiles=frozenset((profile,)) if isinstance(profile, str) else frozenset(profile), external_source_id="python_runtime",
             dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
             annotations=_annotations(read_only=read, destructive=False, idempotent=read or identity == 'trading.refresh_forecast', open_world=True))
          for identity, title, description, handler, properties, required, read, profile in individual_tools),
        OperationDefinition(
            canonical_id="trading.calibrain_evaluate", title="Evaluate saved forecasts with upstream Calibrain",
            description="Run the pinned Calibrain repository's original question validation, independent-window "
                        "selection, calibration fit and multiclass metrics on one bounded set of saved, labeled "
                        "Jev Workbench forecast IDs. The diagnostic receipt is readable by forecastId. No orders "
                        "or Count qualification are performed.",
            parameters_schema={"type": "object", "properties": {"forecastIds": {
                "type": "array", "minItems": 2, "maxItems": 60, "uniqueItems": True,
                "items": {"type": "string", "format": "uuid"},
            }}, "required": ["forecastIds"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_calibrain_evaluate_tool,
            available=True, publishers=internal, access="write", namespace="trading",
            grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            annotations=write_closed,
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
        ),
        OperationDefinition(
            canonical_id="portfolio.risk_distribution", title="Compare portfolio risk across shared scenarios",
            description="Compare retained proposals against one observed portfolio snapshot. "
                        "For older equities supply documented limits by proposal ID in proposedEntryPrices. Use saved IDs "
                        "for historical research. Returns shared historical shocks, sample counts and downside. Excludes pending orders. "
                        "Required calculation failures return ERROR diagnostics.",
            parameters_schema={"type": "object", "properties": {
                "portfolioCardId": {"type": "string", "minLength": 1, "maxLength": 160},
                "proposalIds": {"type": "array", "maxItems": 2, "uniqueItems": True,
                                "items": {"type": "string", "format": "uuid"}},
                "proposedEntryPrices": _ENTRY_PRICES_SCHEMA,
            }, "required": ["portfolioCardId"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=portfolio_risk_tool,
            available=True, publishers=internal, access="read", namespace="portfolio",
            grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            annotations=_annotations(read_only=True, destructive=False, idempotent=True, open_world=True),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="portfolio.optimize", title="Compare classical portfolio allocation",
            description="Retain a bounded long-only minimum-variance comparison against actual same-Project holdings. Uses 1 to 5 US stocks or ETFs and 90 to 366 historical days (end exclusive), exact calendar-aligned raw IEX bars, saved category/position limits and explicit assumed costs/turnover. Produces an attributed assessment receipt.",
            parameters_schema={"type": "object", "properties": {
                "portfolioCardId": {"type": "string", "minLength": 1},
                "symbols": {"type": "array", "minItems": 1, "maxItems": 5, "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
                "allocationLanes": {"type": "object", "minProperties": 1, "maxProperties": 5, "additionalProperties": {
                    "type": "string", "enum": ["day_trading", "swing_trading", "microcaps", "core", "defensive"]}},
                "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
                "maximumTurnoverPercent": {"type": "number", "minimum": 0, "maximum": 100},
                "costBps": {"type": "number", "minimum": 0, "maximum": 1000},
                "idempotencyKey": {"type": "string", "minLength": 1, "maxLength": 120},
            }, "required": ["portfolioCardId", "symbols", "allocationLanes", "start", "end", "maximumTurnoverPercent", "costBps", "idempotencyKey"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=portfolio_optimize_tool, available=True,
            publishers=internal, access="write", namespace="trading", grant_eligible=True,
            external_source_id="python_runtime", dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.list_bots", title="Discover Workbench trading strategies",
            description="Use compact=true with family=swing, intraday, scalping or opening. Read optimization.ids, optimization.total, timeframe and executionEngine from the attached Quant Optimizer. Use study.originals only for Swing. The separate groups and total describe individual Workbench definitions. Specify a bot ID for its single-run rules.",
            parameters_schema={"type": "object", "properties": {
                "bot":{"type":"string","minLength":1,"maxLength":140},
                "symbol":symbol,
                "compact":{"type":"boolean","default":False},
                "family":{"type":"string","enum":["swing","intraday","scalping","opening","options"]}},
                "additionalProperties": False},
            output_schema={"type": "object"}, handler=workbench_catalog, available=True, publishers=internal,
            access="read", namespace="trading", grant_eligible=True, external_source_id="python_runtime", annotations=read_closed,
            dispatcher_context_arguments=frozenset({"projectId", "deckId"}),
        ),
        OperationDefinition(
            canonical_id="trading.define_bot", title="Save a custom swing strategy definition",
            description="Create or update one named daily StrategyRules strategy for this Project and return its saved bot id. "
                        "Supply entry rules (at least one indicator rule) and optional exit rules, indicators, atrStop and pyramid. "
                        "Optional short rules open short positions when the short checks hold. The bot id appears in trading.list_bots and is accepted by trading.backtest.",
            parameters_schema={"type": "object", "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 80},
                "rules": _STRATEGY_RULES,
                "baseBot": {"type":"string","minLength":1,"maxLength":120,
                    "description":"Settings-driven template to copy, e.g. supertrend_long or channel_20_10. Supply settings for its parameter contract instead of rules."},
                "settings": {"type":"object","description":"Complete or partial parameter values for the baseBot parameter contract. Missing keys use the saved template defaults."}},
                "required": ["name"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_define_bot_tool, available=True, publishers=internal,
            access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"quant-analyst", "trading"}), external_source_id="python_runtime",
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="trading.backtest", title="Run Quant Optimization or a historical backtest",
            description="For all original swing bots use study alone with action plan then submit and originals={tickers,first,last,campaignId?}. "
                        "This is the actual Quant Optimization workflow. Dates are inclusive sessions. No tuning, Count or broker orders. "
                        "Use the same campaignId to add tickers. Check returned member statuses before continuing. "
                        "Run original Workbench strategy rules on validated historical US stock/ETF daily Alpaca bars. "
                        "Supply forecastId to also simulate its coherent saved daily OHLCV paths and report projected results, "
                        "exposure, holding times and loss-adjusted capital efficiency separately. "
                        "Specify pathIndex for one sample or historicalBacktestId to reuse an exact historical control. "
                        "Historical simulation only: no broker connection or orders. Explicit 7-366 day dates, end exclusive. "
                        "Persists the completed result and input snapshot in Trading with actual producing Card/Hermes references. "
                        "Ordinary backtests return a compact summary with backtestId, original metrics, counts and data/cost assumptions. "
                        "Read the saved evidence with trading.get_backtest and backtestId: section=equity, orders, fills or decisions pages it; compact=false returns the full simulation. "
                        "For evolution, pass study alone. Use action plan to preview the evaluation budget. "
                        "A daily candle-only evolutionary study with no baseBots specified seeds the enabled daily roster. "
                        "New Count studies default to frozen Profit 16 with a separate GARCH/GJR-GARCH agreement policy. "
                        "Use action evidence to inspect compatible saved forecasts and model gaps. "
                        "Use action submit only when authorized to run the requested evaluations. "
                        "Use trading.get_backtest by symbol first to inspect completed work. Study dates are inclusive.",
            parameters_schema={"type": "object", "properties": {
                "bot": {"type": "string", "minLength": 1, "maxLength": 120,
                        "description": "Exact bot id from trading.list_bots, including saved Project strategy definitions."},
                "symbols": {"type": "array", "minItems": 1, "maxItems": 5, "uniqueItems": True,
                            "items": {"type": "string", "minLength": 1}},
                "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
                "capital": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000},
                "fee_bps": {"type": "number", "minimum": 0, "maximum": 1000, "default": 0},
                "slippage_per_share": {"type": "number", "const": 0, "default": 0},
                "forecastId": execution_id, "historicalBacktestId": execution_id,
                "optimizationStudyId": execution_id,
                "optimizationSolution": {"type":"string","minLength":1,"maxLength":160},
                "pathIndex":{"type":"integer","minimum":0},
                "study": {"type":"object","properties":{"action":{"type":"string","enum":["evidence","plan","submit","stop","resume","save_solution","save_strategy"]},
                    "strategy":{"type":"object","properties":{"name":{"type":"string","maxLength":80},"rules":_STRATEGY_RULES},
                                "required":["name","rules"],"additionalProperties":False},
                    "originals":{"type":"object","additionalProperties":False,
                        "description":"Fixed-settings PineWASM Optimizer campaign. Submit starts one missing stock. With explicit continueRemaining true the completed member hands off to the next requested eligible stock until the finite list ends. A plan is read-only.",
                        "properties":{"tickers":{"type":"array","items":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9.-]{0,14}$"},"minItems":1,"maxItems":100},
                                      "first":{"type":"string","format":"date"},"last":{"type":"string","format":"date"},
                                      "campaignId":{"type":"string","format":"uuid"},
                                      "continueRemaining":{"type":"boolean","description":"Continue the authorized list only. No recurring jobs or broker orders."}},
                        "required":["tickers","first","last"]},
                    "studyId":{"type":"string","format":"uuid","description":"Exact existing study for stop, resume or save_solution. For submit, reuse the same ID on a retry."},
                    "extendBudget":{"type":"integer","minimum":1,"description":"New total budget for resuming training before holdout evaluation."},
                    "extendGenerations":{"type":"integer","minimum":1,"description":"New generation limit for resuming training before holdout evaluation."},
                    "solution":{"type":"string","description":"Exact completed solution receipt for save_solution."},
                    "definition":{"type":"object","description":"Supply name, ticker, bot ID, inclusive first/last sessions, budget and alternatives. For daily candle-only studies use periodMode=bot_only and empty alternatives. Discover exact parameter fields from trading.list_bots. Send single values as evolution.parameterValues and range samples as evolution.parameterAlternatives. Use evolution.searchMethod genetic or tpe. A fixed-only run can use budget=1 with a population and generation count of 1. For a Count study use the existing saved_count workflow and frozen inputs."},
                    "portfolio":{"type":"object","description":"Plan or submit one shared $100,000 simulation. Supply receipts [{studyId, solution}], inclusive first and last dates, validationStart, weightPercents, trainingBudget, generations, and validationBudget. Use profitable matched Count training receipts on multiple tickers. Multiple strategies can share a symbol."}},
                    "required":["action"],"additionalProperties":False},
            }, "additionalProperties": False},
            output_schema={"type": "object"}, handler=quant_backtest_operation, available=True, publishers=internal,
            access="write", namespace="trading", grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.options_backtest", title="Run historical option-structure backtests",
            description="Uses the existing Alpaca option-contract and historical option-bars data path. Omit bot to "
                        "discover the option structures whose complete quoted legs are available for this entry date, "
                        "expiry and symbol. Supply a returned strategy id as bot to simulate that structure from the "
                        "first session to the exclusive end date and retain the exact leg marks as backtest evidence. "
                        "Daily option-bar closes are used as bid/ask marks; no historical NBBO spread or Greeks are invented. "
                        "No option order is submitted. Quant uses this for testing; Trader uses saved results for bots.",
            parameters_schema={"type":"object","additionalProperties":False,"properties":{
                "symbol":{"type":"string","minLength":1,"maxLength":15},
                "start":{"type":"string","format":"date"},"end":{"type":"string","format":"date"},
                "expiry":{"type":"string","format":"date"},
                "bot":{"type":"string","minLength":1,"maxLength":140},
                "capital":{"type":"number","default":100000,"exclusiveMinimum":0,"maximum":1000000},
                "fee_bps":{"type":"number","default":0,"minimum":0,"maximum":1000},
            },"required":["symbol","start","end","expiry"]},
            output_schema={"type":"object"}, handler=options_backtest_operation, available=True,
            publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"quant-analyst","trading"}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId","deckId","_callerCardId","_sourceExecution"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.get_backtest", title="Read saved Quant comparisons, studies and backtests",
            description="Read only. For annual PineWASM coverage or best bots across all tickers use mode=comparison with no ID. "
                        "For a named chat link use mode=reference and one exact studyName, studyId or evidenceReference. "
                        "Use chatReference.markdown in chat or chatReference.name in plain text. A study link identifies a record, not independent verification. "
                        "Returns unique completed pairs, best by ticker and paged ranking after costs including losses. "
                        "Default latest Swing period, timeframe=5Min for Day Trading. Filter by symbol, bot or inclusive first and last. "
                        "Use mode=recent for submission and finish times, study and campaign IDs. Use campaignId to restrict comparison or recent to one campaign. "
                        "Use mode=receipt with studyId and solution for the actual parameters, metrics and paged fills including losing or inactive results. "
                        "Use mode=study and studyId for saved study status and results. Use mode=pareto for the profitable frontier. "
                        "A comparison lists recorded coverage, which may differ from an original exclusion list. "
                        "Use symbol alone for ticker evidence or backtestId alone for a retained simulation. No submission required.",
            parameters_schema={"type": "object", "properties": {
                "backtestId": {"type": "string", "format": "uuid"},
                "studyId": {"type": "string", "format": "uuid"},
                "studyName": {"type": "string", "minLength": 1, "maxLength": 512, "description": "Exact saved name for mode=reference."},
                "evidenceReference": {"type": "string", "pattern": "^[a-f0-9]{64}$", "description": "Stored evidence key for mode=reference."},
                "solution": {"type": "string", "minLength": 1, "description": "Exact configuration receipt ID within studyId."},
                "symbol": symbol,
                "limit": {"type":"integer","minimum":1,"maximum":40,"default":5},
                 "mode": {"type":"string","description":"comparison, recent, study or pareto with studyId, receipt with studyId and solution, or a saved configuration key with symbol."},
                 "campaignId":{"type":"string","minLength":1,"maxLength":100,"description":"Exact campaign from recent. Omit for the full Run All population."},
                "timeframe": {"type":"string","enum":["1Day","5Min"]},
                "first":{"type":"string","format":"date"},
                "last":{"type":"string","format":"date"},
                "bot":{"type":"string","minLength":1,"maxLength":140,"description":"Exact bot ID in comparison mode."},
                "compact": {"type":"boolean","default":True,"description":"For a backtestId read, true (default) returns the compact summary — backtestId, bot, symbols, window, totalReturn, pnl, maxDrawdown, trades, metrics and costs — and omits equity, orders, fills and decisions. False returns the full retained simulation. Use section to page omitted evidence without rerunning."},
                "section": {"type":"string","enum":["equity","orders","fills","decisions"],"description":"With one backtestId, page the omitted evidence: returns the compact summary plus items, total, offset, limit and nextOffset."},
                "offset": {"type":"integer","minimum":0,"description":"Use the returned nextOffset to read another page."},
            }, "additionalProperties": False},
            output_schema={"type": "object"}, handler=quant_result,
            available=True, publishers=internal, access="read", namespace="trading", grant_eligible=True,
            external_source_id="python_runtime", annotations=read_closed,
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="trading.open_paper_order",
            title="Open an Alpaca paper equity order",
            description="Trader submits a qualified regular-hours equity limit through the Project's Alpaca paper account. "
                        "Choose the symbol, whole shares, limit price, side and DAY, GTC or OPG. OPG is eligible only at the opening auction. "
                        "A sell opens a short from flat. "
                        "Pass qualificationRunId and its opportunity to pin the current forecast configurations. "
                        "Supply baseQuantity to retain the bot's original unmultiplied basis for Count management. "
                        "When countEntrySizing is enabled, quantity is the opening ceiling and current positive Count sizes the order. "
                        "An optional strategyReplayRunId records the selected FrogTrader settings for position review. "
                        "Trader owns protection and broker reconciliation. For a qualified portfolio supply botContractId and the exact constituentId. "
                        "For a qualified FrogTrader supply its botContractId. Returns the broker "
                        "receipt and links the accepted order to Trader. A same-turn retry reopens the same order.",
            parameters_schema={"type": "object", "properties": {
                "symbol": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9.]{0,14}$"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 1000000},
                "baseQuantity": {"type": "integer", "minimum": 1, "maximum": 1000000},
                "countEntrySizing": {"type": "boolean", "default": False},
                "strategyReplayRunId": execution_id,
                "limitPrice": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e8},
                "side": {"type": "string", "enum": ["buy", "sell"], "default": "buy"},
                "timeInForce": {"type": "string", "enum": ["day", "gtc", "opg"], "default": "day"},
                "allocationUsd": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e8},
                "backtestReceiptIds": {"type": "array", "items": {"type": "string", "format": "uuid"},
                                       "maxItems": 24},
                "botContractId": execution_id,
                "constituentId": {"type":"string","minLength":1,"maxLength":128},
                "qualificationRunId": execution_id,
                "opportunity": {"type": "string", "minLength": 1, "maxLength": 120},
                "strategy": {"type": "string", "enum": ["frogtrader"]},
            }, "required": ["symbol", "quantity", "limitPrice"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_open_paper_order_tool,
            available=True, publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"trading"}), external_source_id="python_runtime",
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=True),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
        ),
        OperationDefinition(
            canonical_id="trading.get_state",
            title="Read paper trading state",
            description=(
                "Read this Project's paper account capital, allocation headroom, broker positions and working orders. "
                "Active plan references identify the exact broker plan and Quant selection to reopen. "
                "Positions, orders, and plan references are paged. Use trading.read_evidence to open a specific revision. "
                "Automation reports the Portfolio scheduler observation and paged bot assignments, including their "
                "account, instrument, strategy, and open quantity. Active assignments are enabled in storage. "
                "The scheduler observation separately reports whether it is running, paused, or unavailable. "
                "Use trading.ticker_status for pending exit details."
            ),
            parameters_schema={"type": "object", "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                "offset": {"type": "integer", "minimum": 0},
            }, "required": [], "additionalProperties": False},
            output_schema={"type": "object"},
            handler=trading_get_state_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_closed,
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "_callerCardId",
            }),
        ),
        OperationDefinition(
            canonical_id="trading.technical_setup",
            title="Assess a stock's observed technical setup",
            description="Run the pinned Jev Trade CC setup assessment on completed daily observations for one stock. Use alongside technical market evidence when choosing a counterweight. Returns a retained setup assessment.",
            parameters_schema={"type": "object", "properties": {"symbol": {"type": "string", "minLength": 1, "maxLength": 12}},
                               "required": ["symbol"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_technical_setup_tool, available=True,
            publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({'bear'}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.pick_stocks",
            title="Screen companies for the Candidate Book",
            description=("Supply two to eight candidate symbols and a separate benchmark to screen fundamentals with the pinned Jev screener. "
                         "Pass exact Project Know IDs by symbol in evidenceRefs when relevant. The saved result updates the Opportunity Book for the calling Analyst or Hedger. "
                         "Use methodology=jev for the existing fundamental picker, swing to assess those symbols with the technical swing factors, "
                         "or combined to require both and rank by their blend. Swing thresholds, direction and weights accept the same schema as trading.discover_stocks."),
            parameters_schema={"type": "object", "properties": {
                "benchmark": {"type": "string", "minLength": 1},
                "candidates": {"type": "array", "minItems": 2, "maxItems": 8, "items": {"type": "string"}},
                "end": {"type": ["string", "null"]},
                "methodology": {"type": "string", "enum": ["jev", "swing", "combined"], "default": "jev"},
                "swing": swing_request_schema(),
                "evidenceRefs": {"type": "object", "additionalProperties": {
                    "type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 350}}},
            }, "required": ["benchmark", "candidates"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_pick_stocks_tool, available=True,
            publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({'bear', 'signal-analyst'}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=True),
        ),
    ]
