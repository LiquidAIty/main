"""Trading boundary routes."""

# Entity: Trading
# Relationship: Exposes Trading evidence, independent chart readings, simulations and authorized paper submissions through their Python owners.

from fastapi import APIRouter, Depends, Header, HTTPException
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from app.python_models.trading_broker_observation import lumibot_readiness
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.chart_lines import ChartRequest, chart_lines
from app.python_models.quant_optimization import BotLookup, DesignQuery, quant_optimization, ticker_results
from app.python_models.quant_count_studies import StudyRequest, study_action
from app.application_tool_error import ApplicationToolError
from app.python_models.trading_jobs import read_trading_state
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars, read_forecast_history
from app.python_models.trading_forecast_store import read_forecasts, compare_forecast, retain_comparison
from app.python_models.workbench_bots import BotSettings
from app.python_models.trading_option_scenarios import ScenarioDraft, option_scenarios
from app.python_models.portfolio_option_drafts import DraftRevision, Screen, save_draft, screen_structures
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()

class AutomationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    projectId: str
    deckId: str
    cardId: str
    running: bool
    assignmentIds: list[UUID] | None = Field(default=None, min_length=1, max_length=250)


def _automation_authority(project, deck, card):
    from os import environ
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card
    if project != environ.get('ALPACA_PAPER_ORDER_PROJECT_ID'):
        raise TradingBoundaryError('Trading automation is unavailable for this Project.')
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = require_evidence_card(cursor, project, deck, card, 'trading.ticker_status')
        if authority['runtime_profile'] != 'trading':
            raise TradingBoundaryError('The Trader Card is required.')


@router.get('/trading/automation')
def read_automation(projectId: str, deckId: str, cardId: str, assignmentId: UUID | None = None):
    from app.python_models.adaptive_trade_forecasts import automation_status
    from app.python_models.trading_ticker_lifecycle import automation_assignments, read_automation_assignment
    try:
        _automation_authority(projectId, deckId, cardId)
        if assignmentId is not None:
            return read_automation_assignment(projectId, deckId, cardId, assignmentId)
        return {**automation_status(), 'assignments': automation_assignments(projectId, deckId, cardId)}
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/automation')
def change_automation(payload: AutomationRequest):
    from app.python_models.adaptive_trade_forecasts import automation_status, set_automation
    from app.python_models.trading_ticker_lifecycle import automation_assignments
    try:
        _automation_authority(payload.projectId, payload.deckId, payload.cardId)
        scope = (payload.projectId, payload.deckId, payload.cardId)
        if payload.assignmentIds is not None:
            assignments = automation_assignments(*scope, ids=payload.assignmentIds, running=payload.running)
            return {**automation_status(), 'assignments': assignments}
        status = set_automation(payload.running)
        return {**status, 'assignments': automation_assignments(*scope)}
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class PortfolioRiskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    projectId: str
    deckId: str
    cardId: str
    portfolioCardId: str
    proposalIds: list[str] = Field(default_factory=list, max_length=2)


@router.get("/trading/portfolio/risk-proposals")
def risk_proposals(projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_portfolio_risk import list_risk_proposals
    try:
        return {"proposals": list_risk_proposals(projectId, deckId, cardId)}
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post("/trading/portfolio/risk")
async def risk_distribution(payload: PortfolioRiskRequest):
    from app.python_models.trading_tool_operations import portfolio_risk_tool

    result = await portfolio_risk_tool(payload.portfolioCardId, payload.proposalIds,
        projectId=payload.projectId, deckId=payload.deckId, _callerCardId=payload.cardId)
    if result.get("status") == "ERROR":
        raise HTTPException(status_code=400, detail=result)
    return result


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    projectId: str
    deckId: str
    cardId: str
    symbol: str
    timeframe: str = "1Day"
    end: str | None = None
    component: str = 'kronos-mini.ohlc'
    operation: str = 'current'
    horizon: int | None = None
    countPathHorizon: int | None = Field(default=None,ge=1,le=64)
    offset: int = 1
    workbenchRunId: str | None = None
    forwardConfigurationId: str | None = None
    candidates: list[str] | None = Field(default=None, max_length=8)
    benchmark: str | None = None
    levels: dict[str, float] | None = None
    evidenceRefs: dict[str, list[str]] | None = None
    simulatedPosition: dict[str, str | float] | None = None
    paperExecutionId: str | None = None
    paperPlan: dict[str, str | int] | None = None


class StockPickerRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    projectId: str
    deckId: str
    cardId: str
    benchmark: str
    candidates: list[str] | None = Field(default=None, max_length=8)
    evidenceRefs: dict[str, list[str]] | None = None
    end: str | None = None
    methodology: Literal['jev', 'swing', 'combined'] = 'jev'
    swing: dict | None = None


class PaperLimitReplay(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    quoteMaxAgeSeconds: int = Field(ge=15, le=86400)
    capitalLimitPercent: float = Field(gt=0, le=3)
    baseAllocationPercent: float | None = Field(default=None, gt=0, le=3)
    fastExit: bool | None = None
    trendPyramids: bool | None = None
    side: Literal['long','short'] | None = None


class WorkspaceBotInputs(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    capital: float = 10000
    feeBps: float = 0
    slippage: float = 0
    secondSymbol: str | None = None
    settings: BotSettings = Field(default_factory=BotSettings)
    forecastComponents: list[str] = Field(default_factory=list,max_length=100)
    paperLimit: PaperLimitReplay | None = None
    frogOverlay: bool = False


class WorkbenchRunRequest(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    projectId: str
    deckId: str
    cardId: str
    ownerUserId: str
    symbol: str
    timeframe: str
    horizon: int
    end: str
    current: list[str] = Field(max_length=100)
    historical: list[str] = Field(max_length=100)
    bot: str | None = None
    botInputs: WorkspaceBotInputs | None = None
    botOffsets: list[Literal[1]] | None = None
    setup: dict[str,Any] = Field(default_factory=dict)
    qualificationPlan: dict[str,Any] | None = None


@router.post('/trading/forecast/optimization')
def workbench_optimization(payload: StudyRequest | BotLookup | DesignQuery):
    try:
        if isinstance(payload, StudyRequest):
            return study_action(payload)
        if isinstance(payload, BotLookup):
            return ticker_results(payload.projectId,payload.deckId,payload.cardId,payload.ticker,payload.mode,payload.resultId,
                                  study_ids=payload.studyIds,preview_only=payload.previewOnly)
        return quant_optimization(payload)
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class StrategyDefinitionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    projectId: str
    deckId: str
    name: str = Field(min_length=1, max_length=80)
    rules: dict[str, Any] | None = None
    baseBot: str | None = None
    settings: dict[str, float] | None = None


@router.get("/trading/strategy-definitions")
def strategy_definitions(projectId: str, deckId: str | None = None):
    from app.python_models.trading_strategy_definitions import public_definition, saved_strategy_rows
    try:
        rows = saved_strategy_rows(projectId, deckId)
    except Exception:
        rows = []
    return {"bots": [public_definition(row) for row in rows]}


@router.post("/trading/strategy-definitions")
def save_strategy_definition(draft: StrategyDefinitionDraft):
    from app.python_models.trading_strategy_definitions import save_strategy_definition as save, save_template_copy
    try:
        definition = (save_template_copy(draft.projectId, draft.deckId, draft.name, draft.baseBot, draft.settings, created_by="owner")
                      if draft.baseBot else save(draft.projectId, draft.deckId, draft.name, draft.rules or {}, created_by="owner"))
        return {"status": "saved", "definition": definition}
    except ApplicationToolError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/forecast/backtests')
def workbench_backtests(projectId: str, deckId: str, cardId: str, runId: str | None = None,
                        start: str | None = None, end: str | None = None, results: str = '', replayDate: str | None = None,
                        botsOnly: bool = False, marketSymbol: str | None = None):
    from app.python_models.quant_backtests import quant_backtests

    try:
        result_ids = results.split(',') if results else ()
        if len(result_ids) > 6 or (replayDate and len(result_ids) != 1):
            raise TradingBoundaryError('Select one replay result or up to five charts and one detailed result.')
        return quant_backtests(projectId, deckId, cardId, runId, start=start, end=end,
                               result_ids=result_ids, replay_date=replayDate, bots_only=botsOnly, market_symbol=marketSymbol)
    except (TradingBoundaryError, ApplicationToolError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error
    except (KeyError, OSError, ValueError):
        raise HTTPException(status_code=503,detail='Saved backtests are temporarily unavailable.') from None


@router.post('/trading/forecast/workbench-runs')
def workbench_run_begin(payload: WorkbenchRunRequest):
    from app.python_models.trading_workbench_runs import begin_run, begin_trade_qualification
    data = payload.model_dump()
    scope = [data.pop(field) for field in ('projectId','deckId','cardId','ownerUserId')]
    bot_inputs = data.pop('botInputs')
    qualification = data.pop('qualificationPlan')
    if bot_inputs is not None:
        if not bot_inputs['frogOverlay']:
            bot_inputs.pop('frogOverlay')
        if payload.botInputs.paperLimit:
            bot_inputs['paperLimit'] = payload.botInputs.paperLimit.model_dump(exclude_none=True)
        else:
            bot_inputs.pop('paperLimit', None)
    try:
        if qualification is not None:
            return begin_trade_qualification(*scope[:3],symbol=payload.symbol,frame=payload.timeframe,
                end=payload.end,opportunity=qualification.get('opportunity'),
                side=qualification.get('side','long'),
                payoff=qualification.get('payoff'),fitness=qualification.get('fitness'),
                thresholds=qualification.get('thresholds'),kronos=qualification.get('kronos'),
                management=qualification.get('management'),model_ids=qualification.get('modelIds'))
        return begin_run(*scope,bot_inputs=bot_inputs,**data)
    except (TradingBoundaryError,ValueError,TypeError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


@router.get('/trading/forecast/workbench-runs/{run_id}')
def workbench_run_get(run_id: str, projectId: str, deckId: str, cardId: str, summary: bool = False):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_workbench_runs import read_run
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor,projectId,deckId,cardId,'trading.read_evidence')
            return read_run(cursor, projectId, deckId, run_id, producer_card_id=cardId, native=not summary)
    except (TradingBoundaryError,ApplicationToolError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


def require_paper_transport(secret: str = Header(default="", alias="X-LiquidAIty-Internal-MCP-Secret")):
    from secrets import compare_digest
    from app.mcp_auth import INTERNAL_MCP_SECRET
    if len(INTERNAL_MCP_SECRET) < 32 or not compare_digest(secret.encode(), INTERNAL_MCP_SECRET.encode()):
        raise HTTPException(status_code=403, detail="paper_order_transport_unauthorized")


@router.get('/trading/paper-orders/opening/{request_id}', dependencies=[Depends(require_paper_transport)])
def read_paper_opening(request_id: UUID, projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_paper_orders import read_opening_order
    try:
        return read_opening_order(projectId,deckId,cardId,str(request_id))
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


class PaperExecutionCloseRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    executionId: str
    quantity: int = Field(ge=1)
    limitPrice: str = Field(min_length=1, max_length=32)
    requestId: str
    timeInForce: Literal['day', 'opg'] = 'day'


@router.get('/trading/paper-orders/executions/{execution_id}', dependencies=[Depends(require_paper_transport)])
def read_paper_execution(execution_id: UUID, projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_paper_orders import read_portfolio_order
    try:
        return read_portfolio_order(projectId, deckId, cardId, execution_id=str(execution_id))
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/paper-orders/executions/close', dependencies=[Depends(require_paper_transport)])
def close_paper_execution(payload: PaperExecutionCloseRequest):
    from app.python_models.trading_paper_orders import manage_execution
    try:
        return manage_execution(payload.projectId, payload.deckId, payload.cardId, str(UUID(payload.executionId)),
                                payload.quantity, payload.limitPrice, str(UUID(payload.requestId)),
                                time_in_force=payload.timeInForce)
    except (ValueError, TradingBoundaryError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/forecast/models')
def forecast_models(projectId: str, deckId: str, cardId: str, audit: bool = False):
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.forecast_components import catalog
    require_forecast_card(projectId,deckId,cardId)
    if audit:
        from app.python_models.forecast_model_audit import read_forecast_model_audit

        return read_forecast_model_audit(projectId, deckId, cardId)
    from app.python_models.trading_backtest import _BOTS, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.indicator_bot_rules import archived_daily_strategy, discover_indicators, parameter_contract
    from app.python_models.trading_strategy_definitions import saved_contract, saved_strategy_rows, settings_variant
    from importlib.metadata import files
    shipped=sorted(item.stem for item in files('lumibot') or [] if item.parent.as_posix()=='lumibot/example_strategies'
                   and item.suffix=='.py' and not item.name.startswith('_'))
    from app.python_models.quant_backtests import _attached_study, _read_report, ANNUAL_STUDY
    from app.python_models.quant_study_archive import DATA, completed_archive, studied_profile
    attached,_=_attached_study(projectId)
    annual_root=(attached.parent/ANNUAL_STUDY).resolve() if attached else None
    bundle=completed_archive() if annual_root==DATA else None
    profile=studied_profile(bundle) if bundle else None
    ensemble=[*profile['directional'],*profile['volatility']] if profile else []
    bots=[dict(id=k,composable=k in INDICATOR_BOTS and k!='frogtrader',
               parameterContract=parameter_contract(k),
               secondTicker=k in TWO_SYMBOL_BOTS or k=='momentum_rotation',**v)
          for k,v in _BOTS.items() if not archived_daily_strategy(k)]+[
          dict(id=row['bot_id'], name=row['name'], composable=not bool(settings_variant(row['rules'])),
               **({'baseBot': row['rules']['baseBot'], 'settings': row['rules']['settings']}
                  if settings_variant(row['rules']) else {'template': row['rules']}),
               rules='Saved template copy' if settings_variant(row['rules']) else 'Saved strategy rules',
               symbols='One US stock or ETF', parameterContract=saved_contract(row))
          for row in saved_strategy_rows(projectId,deckId)]
    if annual_root and (annual_root/'scope.json').is_file():
        archived_scope=_read_report(annual_root,'scope.json') or {}
        definitions=_read_report(annual_root,archived_scope.get('strategyDefinitions') or 'strategy-candidates.json') or {}
        present={item['id'] for item in bots}
        bots.extend(dict(
            id=row['id'], name=row['title'], composable=True, template=row['rules'],
            parameterContract=parameter_contract(row['id'],row['rules']),
            rules=row.get('settingsNote') or 'Archived daily indicator strategy.',
            symbols='One US stock or ETF', implementation='Archived Quant study strategy',
        ) for row in definitions.get('compatible',())
            if row.get('id') not in present and row.get('rules'))
    return {'market':'US equities Â· IEX','models':catalog(),'studyEnsemble':ensemble,
            'bots':bots,
            'indicators':list(discover_indicators().values()),'shippedBotExamples':shipped}


class WorkspaceBotRequest(WorkspaceBotInputs):
    projectId: str
    deckId: str
    cardId: str
    symbol: str
    timeframe: str
    end: str
    horizon: int
    offset: int
    bot: str
    forecastIds: list[str] = []
    condition: str = 'all'
    workbenchRunId: str | None = None


@router.post('/trading/forecast/bot-backtest')
def workspace_bot_backtest(payload: WorkspaceBotRequest):
    """Manual owned-project simulation; never creates a fictitious agent execution or broker order."""
    from functools import lru_cache
    from uuid import uuid4
    from app.python_models.alpaca_market_data import read_last_equity_quote
    from app.python_models.trading_backtest import _run, CHANNEL_BOTS, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.forecast_workbench import run_component, series
    from app.python_models.forecast_components import COMPONENTS, active_forecast_model
    from app.python_models.workbench_bots import ForecastContext
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.trading_workbench_runs import retain_slot
    bot_inputs = payload.model_dump(include=set(WorkspaceBotInputs.model_fields))
    if not payload.frogOverlay:
        bot_inputs.pop('frogOverlay')
    paper_limit = payload.paperLimit.model_dump(exclude_none=True) if payload.paperLimit else None
    if paper_limit:
        bot_inputs['paperLimit'] = paper_limit
    else:
        bot_inputs.pop('paperLimit', None)
    source_forecasts = []
    def retain(result):
        return retain_slot(payload.projectId,payload.deckId,payload.cardId,payload.workbenchRunId,
                           slot=f'bot@{payload.offset}',symbol=payload.symbol,timeframe=payload.timeframe,
                           horizon=payload.horizon,end=payload.end,result=result,bot=payload.bot,bot_inputs=bot_inputs,
                           source_forecasts=source_forecasts)
    try:
        card=require_forecast_card(payload.projectId,payload.deckId,payload.cardId)
        if not card['can_backtest']:
            raise ValueError('Bot simulations require the saved Card backtest grant.')
        if payload.timeframe!='1Day' or not 1<=payload.horizon<=64 or not 1<=payload.offset<=10:
            raise ValueError('LumiBot strategies in this library require daily bars and a completed window.')
        from app.python_models.trading_strategy_definitions import resolve_bot, SAVED_BOT_PREFIX
        saved = resolve_bot(payload.bot, payload.projectId, payload.deckId) if payload.bot.startswith(SAVED_BOT_PREFIX) and payload.bot!='custom_indicator' else None
        engine = saved['baseBot'] if saved and saved.get('baseBot') else ('custom_indicator' if saved else payload.bot)
        if saved and saved.get('settings'):
            supplied=payload.settings.model_fields_set
            payload.settings=payload.settings.model_copy(update={key:value for key,value in saved['settings'].items() if key not in supplied})
        if saved and not saved.get('baseBot') and not payload.settings.strategy:
            raise ValueError('Open the saved bot rules before running the draft.')
        if payload.frogOverlay and (engine not in INDICATOR_BOTS or engine=='frogtrader' or paper_limit):
            raise ValueError('Frog it uses a supported native daily bot through the historical market-fill simulator.')
        strategy=payload.settings.strategy
        if strategy is not None and engine not in INDICATOR_BOTS:
            raise ValueError('Indicator rules are available on the composable strategy templates.')
        condition=strategy.forecast if strategy and engine!='frogtrader' else None
        channel_limits = engine in CHANNEL_BOTS and paper_limit is not None
        trend_protection = bool(paper_limit and paper_limit.get('trendPyramids'))
        if paper_limit and paper_limit.get('baseAllocationPercent', 0) > paper_limit['capitalLimitPercent']:
            raise ValueError('Base allocation cannot exceed the simulated exposure cap.')
        if trend_protection and (engine != 'frogtrader' or not paper_limit.get('fastExit')
                or not paper_limit.get('baseAllocationPercent')):
            raise ValueError('Supertrend protection uses FrogTrader, the five-session exit, and an explicit base allocation.')
        if channel_limits:
            if strategy is not None:
                raise ValueError('Channel DAY-limit comparisons use the selected channel rules.')
            condition=None
        symbols=[payload.symbol.strip().upper()]
        if engine in ('momentum_rotation',*TWO_SYMBOL_BOTS):
            second=(payload.secondSymbol or '').strip().upper()
            if not second or second==symbols[0]: raise ValueError('Select a distinct second ticker.')
            symbols.append(second)
        end=_timestamp(payload.end)
        from datetime import datetime,timezone
        if end>datetime.now(timezone.utc): raise ValueError('Historical anchor must be completed.')
        frozen,counts,settings=None,{},None
        if engine=='frogtrader' or payload.frogOverlay:
            from app.python_models.quant_backtests import frog_study_counts

            frozen,counts,settings=frog_study_counts(payload.projectId,symbols[0],end,payload.horizon,payload.offset,
                                                    allow_earlier_anchor=payload.frogOverlay)
            if payload.frogOverlay and not frozen:
                raise ValueError('No compatible saved daily Confidence Count covers this bot-replay window.')
        material=({symbols[0]:frozen['rows']} if frozen else
                  {s:series(s,'1Day',end.isoformat())['rows'] for s in symbols})
        rows=material[symbols[0]]
        index=len(rows)-1-payload.horizon*payload.offset
        if index<65: raise ValueError('Insufficient strategy warm-up.')
        actual=rows[index+1:index+1+payload.horizon]
        first=_timestamp(actual[0]['timestamp']).tz_convert('America/New_York').date().isoformat()
        last=(_timestamp(actual[-1]['timestamp']).tz_convert('America/New_York').date()+timedelta(days=1)).isoformat()
        # Historical strategy clocks advance past the anchor. Include the
        # first actual candle, including when the horizon is a single bar.
        engine_first=(date.fromisoformat(first)-timedelta(days=1)).isoformat()
        args=(engine,symbols,engine_first,last,payload.capital,payload.feeBps,payload.slippage)
        if payload.forecastIds and engine!='frogtrader':
            raise ValueError('Select an explicit decision-cutoff forecast condition in the strategy editor.')
        if condition:
            component=COMPONENTS.get(condition.component)
            if (condition.component not in payload.forecastComponents or not active_forecast_model(condition.component)
                    or component.task not in ('direction','return','sequence','ohlc')):
                raise ValueError('Direction agreement requires a selected forecast with a supported direction output.')
        def context_at(cutoff):
            record=run_component(symbols[0],'1Day',payload.horizon,condition.component,'current',end.isoformat(),
                                 decision_cutoff=cutoff)
            if record['status']=='complete' and _timestamp(record['cutoff'])!=_timestamp(cutoff):
                record={'status':'unavailable','reason':'Forecast cutoff did not match the strategy decision.'}
            return ForecastContext({condition.component:record},(condition.component,))
        @lru_cache(maxsize=256)
        def quote(symbol, start, end):
            return read_last_equity_quote(symbol, start=start, end=end)

        def quote_reader(instrument, *, start, end):
            return quote(instrument, start, end)

        options=dict(market_rows=material,settings=payload.settings,paper_limit=paper_limit,quote_reader=quote_reader)
        count_receipt={}
        if engine=='frogtrader':
            from app.python_models.trade_count import native_action_opportunities

            window=sum(_timestamp(row['availableAfter']) in counts for row in rows[index:index+payload.horizon])
            count_receipt=dict(status='available' if window else 'unavailable',
                               matchedDecisionBars=window,requestedDecisionBars=payload.horizon)
            if window:
                options['market_feed']=frozen['feed']
                count_receipt['marketSource']='retained study'
                sign=-1 if paper_limit and paper_limit.get('side')=='short' else 1

                def count_at(cutoff,action):
                    record=counts.get(_timestamp(cutoff))
                    if not record:
                        return {}
                    return dict(countProjection=record['countProjection'],
                                directionalCount=sign*record['directionalCount'],
                                investmentCount=sign*record['investmentCount'],
                                decisionScope='add' if action.startswith('ADD') else 'position')

                warm=next(target for source,target in zip(rows,rows[1:])
                          if _timestamp(source['availableAfter']) in counts)
                warm_day=_timestamp(warm['timestamp']).tz_convert('America/New_York').date()
                reference_args=(payload.bot,symbols,(warm_day-timedelta(days=1)).isoformat(),*args[3:])
                reference=_run(*reference_args,**options,count_at=count_at,count_thresholds=settings,
                               count_adds=True,count_exits=False)
                options.update(count_at=count_at,count_thresholds=settings,
                               action_opportunities=native_action_opportunities(reference,rows))
            else:
                count_receipt['reason']='No matching retained daily Confidence Count evidence for this window.'
        if payload.frogOverlay:
            options['market_feed']=frozen['feed']
        result=_run(*args,**options)
        if payload.frogOverlay:
            def host_count_at(cutoff, action):
                record=counts.get(_timestamp(cutoff))
                return {**record,'decisionScope':'add'} if record else {}

            sessions=frozen.get('harvestSessions',{})
            conditioned=_run(*args,**options,count_at=host_count_at,count_adds=True,count_entries=False,count_exits=False,
                             count_thresholds={'pyramid':{'mode':'raw'}},
                             volatility_research={'independent_count':True,'executed_opening':True,'harvest_sessions':sessions})
            window=sum(_timestamp(row['availableAfter']) in counts for row in rows[index:index+payload.horizon])
            count_receipt=dict(status='available',matchedDecisionBars=window,requestedDecisionBars=payload.horizon,
                               marketSource='retained study',scope='additions',
                               harvest=dict(mode='multi-timeframe',observedSessions=len(sessions.get('bars',{})),dynamicPressure=False),
                               referenceCutoff=rows[-1]['availableAfter'])
        else:
            conditioned=(_run(*args,market_rows=material,settings=payload.settings,context_at=context_at,paper_limit=paper_limit)
                         if condition else None)
        def summary(run):
            return {k:run[k] for k in ('equity','metrics','costs','orders','fills','decisions','computeSeconds')} | dict(endingValue=run['endingPortfolioValue'])
        comparison={}
        if conditioned:
            baseline_actions={row['cutoff']:row['action'] for row in result['decisions']}
            blocked=[]
            for row in conditioned['decisions']:
                if row['entryPermitted']:
                    continue
                matched=row['eligibleAction']==baseline_actions.get(row['cutoff'])
                if matched and row['consumed']:
                    blocked.append(dict(cutoff=row['cutoff'],session=row['session'],action=row['eligibleAction'],
                                        matchedBaseline=matched,forecasts=row['forecasts']))
            comparison=dict(conditioned=summary(conditioned),blockedDecisions=blocked)
            if condition and not payload.frogOverlay:
                comparison['condition']=condition.model_dump()
        receipt=dict(bot=payload.bot,engine=result['engine'],source='manual-workspace',start=first,endExclusive=last,
                    cutoff=rows[index]['availableAfter'],origin=rows[index],history=rows[max(0,index-149):index+1],actual=actual,
                    baseline=summary(result),capital=payload.capital,settings=payload.settings.model_dump(),
                    symbols=symbols,brokerOrdersSubmitted=False,**comparison)
        if paper_limit:
            receipt['executionPolicy'] = {
                'mode': 'day_limit', 'priceSource': 'last valid IEX ask for buys or bid for sells before signal-session close',
                'fillModel': 'next-session IEX daily bar; price eligibility without observed queue position',
                **paper_limit,
            }
            if channel_limits:
                receipt['executionPolicy'].update(
                    priceSource='channel level for buy limits and last eligible IEX bid for exits',
                    protectiveOrders='one position; no simulated ATR stops or pyramiding in the channel comparison')
        if engine=='frogtrader':
            receipt.setdefault('executionPolicy',dict(mode='market',fillModel='next-session opening price'))
            receipt['executionPolicy'].update(
                priceSource='eligible closing book quote' if paper_limit else 'next-session opening auction modeled by LumiBot',
                protectiveOrders='Donchian channel exit with any configured ATR or other price protection',
                forecastUse=f'base entry, {payload.settings.frogPyramidMode} Count additions and adaptive Count exits',
                confidenceCount=count_receipt)
        elif payload.frogOverlay:
            receipt['executionPolicy']=dict(mode='market',forecastUse='Count additions with structural Harvest on completed five-minute bars',
                                            confidenceCount=count_receipt)
            snapshot=counts.get(_timestamp(rows[index]['availableAfter']))
            if snapshot:
                receipt['countEvidence']={**snapshot,'immediateCount':snapshot['directionalCount'],
                                          'cutoff':rows[index]['availableAfter'],'timeframe':payload.timeframe}
        status=retain(receipt)
        if status:
            receipt.update(workbenchRunId=payload.workbenchRunId,runRetention=status)
        return receipt
    except (ValueError, TradingBoundaryError, TradingForecastError, ApplicationToolError) as exc:
        retain(dict(status='error',reason=str(exc)))
        raise HTTPException(status_code=400,detail=str(exc)) from exc


@router.post("/trading/forecast")
async def trading_forecast(payload: ForecastRequest):
    import asyncio
    from app.python_models.option_vintages import attach_saved_cloud
    args = payload.model_dump()
    args["_callerCardId"] = args.pop("cardId")
    configuration=args.pop('forwardConfigurationId')
    try:
        if configuration:
            from app.python_models.trading_workbench_runs import refresh_execution_forecast

            result = await asyncio.to_thread(refresh_execution_forecast,payload.projectId,payload.deckId,
                payload.cardId,None,configuration,qualification_run_id=payload.workbenchRunId,quant_preview=True)
        else:
            result = await forecast_market_bars(**args)
        if (isinstance(result, dict) and result.get('forecastId') and result.get('phase') == 'current'
                and result.get('component') in ('kronos-mini.ohlc','kronos-base.ohlc')):
            await asyncio.to_thread(attach_saved_cloud, payload.projectId, payload.deckId, payload.cardId, result)
        return result
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post("/trading/stock-picker")
async def trading_stock_picker(payload: StockPickerRequest):
    from app.python_models.jev_upstream import pick_stocks

    args = payload.model_dump()
    args["_callerCardId"] = args.pop("cardId")
    try:
        return await pick_stocks(**args)
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.get("/trading/analyst-evidence")
async def analyst_evidence(projectId: str, deckId: str, cardId: str,
                           section: Literal["market","instruments","filings","prediction","market-activity","news","sentiment","documents","passage"],
                           query: str = "", marketSlug: str | None = None,
                           marketScope: Literal["active","historical"] = "active", subject: str | None = None):
    import asyncio
    import time
    import httpx
    from app.python_models.analyst_research import instruments_for_subjects, issuer_filings, market_series, news_evidence
    from app.python_models.document_tool_operations import read_document_passage, search_documents
    from app.python_models.prediction_market_evidence import read_event_markets, read_market_activity
    from app.python_models.trading_forecast_store import require_forecast_card
    try:
        if (not query.strip() and not (section in {"prediction","market-activity"} and marketSlug)) or len(query) > 256 or len(subject or "") > 160:
            raise ApplicationToolError("analyst_exact_query_required")
        grant = {"documents":"documents.search","passage":"documents.get_passage","prediction":"trading.event_markets",
                 "market-activity":"trading.event_markets"}.get(
            section, "get_historical_bars")
        card = await asyncio.to_thread(require_forecast_card, projectId, deckId, cardId, grant=grant)
        if card["runtime_profile"] != "signal-analyst" or not card["enabled"]:
            raise ApplicationToolError("saved_analyst_required")
        if section == "market":
            return await asyncio.to_thread(market_series, query)
        if section == "instruments":
            if query == "*":
                from app.python_models.canonical_entity_directory import build_canonical_entity_directory
                directory = await asyncio.to_thread(build_canonical_entity_directory, projectId)
                subjects = [row["canonicalName"] for row in directory["entities"]]
            else:
                subjects = [name.strip() for name in query.split("\n") if name.strip()]
                if not 1 <= len(subjects) <= 10:
                    raise ApplicationToolError("analyst_subject_scope_invalid")
            return await asyncio.to_thread(instruments_for_subjects, subjects)
        if section == "filings":
            return await asyncio.to_thread(issuer_filings, query)
        if section == "prediction":
            return await asyncio.to_thread(read_event_markets, query=None if marketSlug else query,
                                           market_slug=marketSlug, include_history=True, scope=marketScope, subject=subject)
        if section == "market-activity":
            try:
                return await asyncio.to_thread(read_market_activity, marketSlug or "", int(time.time())//60)
            except (httpx.HTTPError, ValueError):
                return {"status":"provider_unavailable","marketSlug":marketSlug}
        if section == "documents":
            return await search_documents(query, 8, projectId=projectId)
        if section == "passage":
            return await read_document_passage(query, 0, projectId=projectId)
        return await asyncio.to_thread(news_evidence, query, section)
    except (TradingBoundaryError, ApplicationToolError, ValueError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.get("/trading/forecasts")
def trading_forecasts(projectId: str, deckId: str, cardId: str, forecastId: str | None = None, compare: bool = False,
                      neutralReturnPercent: float = 0., directionSharePercent: float = 50., kind: str = "forecast",
                      limit: int = 20, offset: int = 0, symbol: str | None = None, timeframe: str | None = None):
    try:
        if compare:
            if not forecastId:
                raise TradingBoundaryError("trading_forecast_id_required")
            return compare_forecast(projectId, deckId, cardId, forecastId)
        result = read_forecasts(projectId, deckId, cardId, forecastId,
            neutral_return_percent=neutralReturnPercent, direction_share_percent=directionSharePercent, kind=kind,
            limit=limit,offset=offset,symbol=symbol,timeframe=timeframe)
        if forecastId and result.get('component') in ('kronos-mini.ohlc','kronos-base.ohlc'):
            from app.python_models.option_vintages import attach_saved_cloud
            attach_saved_cloud(projectId, deckId, cardId, result)
        return result
    except (TradingBoundaryError, TradingForecastError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


class ForecastComparisonRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    forecastId: str


@router.post('/trading/forecasts/compare')
def trading_compare_forecast(payload: ForecastComparisonRequest):
    try:
        return retain_comparison(payload.projectId, payload.deckId, payload.cardId, payload.forecastId)
    except (TradingBoundaryError, TradingForecastError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err


@router.post('/trading/forecast/indicators')
def independent_indicators(request: ChartRequest):
    from app.python_models.trading_forecast_store import require_forecast_card
    try:
        require_forecast_card(request.projectId, request.deckId, request.cardId)
        return chart_lines(request)
    except (TradingBoundaryError, TradingForecastError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/trading/forecast/history")
def trading_forecast_history(projectId: str, deckId: str, cardId: str, symbol: str, timeframe: str,
                             end: str | None = None, context: bool = False, forecastId: str | None = None,
                             currentWindow: int = 1, higherWindow: int = 1, profileWindow: int | None = None,
                             saved: bool = False):
    try:
        if saved:
            from app.python_models.trading_forecast_store import read_saved_market_candles
            return read_saved_market_candles(projectId,deckId,cardId,symbol,timeframe)
        return read_forecast_history(projectId, deckId, cardId, symbol, timeframe, end=end,
                                     context=context, forecast_id=forecastId, current_window=currentWindow,
                                     higher_window=higherWindow, profile_window=profileWindow)
    except (TradingBoundaryError, TradingForecastError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

@router.get('/trading/forecast/market-evidence')
def chart_market_evidence(projectId: str, deckId: str, cardId: str, symbol: str, timeframe: str,
                          end: str, options: bool = False, tape: bool = False):
    from datetime import datetime, timezone
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_market_evidence import candle_tape, option_levels
    try:
        symbol = symbol.strip().upper()
        observed = read_forecast_history(projectId, deckId, cardId, symbol, timeframe, end=None if options else end)
        history = observed.get('history') or []
        if not history or _timestamp(history[-1]['availableAfter']) != _timestamp(end):
            return dict(cutoff=end, options=dict(status='unavailable', levels=[],
                        reason='Current options evidence requires the latest completed chart origin.'),
                        tape=dict(status='unavailable', reason='No completed candle at the requested chart cutoff.'))
        bar = history[-1]
        outcome = dict(cutoff=bar['availableAfter'])
        if options:
            session = _timestamp(datetime.now(timezone.utc)).tz_convert('America/New_York').date()
            outcome['options'] = option_levels(symbol, bar['close'], session)
        if tape:
            outcome['tape'] = candle_tape(symbol, observed['feed'], bar['timestamp'], bar['availableAfter'])
        return outcome
    except (ValueError, TradingForecastError, ApplicationToolError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/options/chain')
def workbench_option_chain(projectId: str, deckId: str, cardId: str, symbol: str, expiry: date | None = None,
                           forecastId: str | None = None,saleTarget:float|None=None,maxRisk:float|None=None,
                           wingWidth:float|None=None,longExpiry:date|None=None,fees:float=0):
    from app.python_models.trading_market_evidence import option_workbench_candidates
    try:
        return option_workbench_candidates(projectId,deckId,cardId,symbol,expiry=expiry,forecast_id=forecastId,
            target=saleTarget,risk=maxRisk,width=wingWidth,long_expiry=longExpiry,fees=fees)
    except (TradingBoundaryError, ValueError, TradingForecastError, ApplicationToolError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/options/ideas')
async def workbench_option_ideas(projectId: str, deckId: str, cardId: str, symbol: str):
    from app.python_models.trading_evidence import read_option_ideas

    try:
        from app.python_models.portfolio_option_drafts import portfolio_index
        import asyncio
        view=await read_option_ideas(project_id=projectId, deck_id=deckId, card_id=cardId, symbol=symbol)
        view['drafts']=await asyncio.to_thread(portfolio_index,projectId,deckId,cardId)
        return view
    except (TradingBoundaryError, ApplicationToolError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/tickers')
def workbench_tickers(projectId: str, deckId: str, cardId: str, symbol: str | None = None):
    from app.python_models.trading_ticker_lifecycle import list_tickers, ticker_status
    try:
        return ticker_status(projectId,deckId,cardId,symbol) if symbol else list_tickers(projectId,deckId,cardId)
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


class OptionScenarioRequest(ScenarioDraft):
    saveDraft: DraftRevision | None = None
    screen: Screen | None = None
    portfolioCardId: str | None = None
    forecastId: str | None = None
    stockStrategy: Literal['covered-call','protective-put','collar'] | None = None


@router.post('/trading/options/scenarios')
def workbench_option_scenarios(payload: OptionScenarioRequest):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card

    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            card=require_evidence_card(cursor, payload.projectId, payload.deckId, payload.cardId, 'trading.read_evidence')
            if payload.screen:
                if payload.saveDraft or not payload.underlying or card['runtime_profile']!='quant-analyst':
                    raise TradingBoundaryError('A Quant analysis needs the scoped underlying.')
                require_evidence_card(cursor,payload.projectId,payload.deckId,payload.cardId,'trading.backtest')
        if payload.screen:
            chain=workbench_option_chain(payload.projectId,payload.deckId,payload.cardId,payload.underlying,
                date.fromisoformat(payload.expiry),payload.forecastId)
            return screen_structures(payload,chain)
        stock = None
        if payload.stockStrategy:
            from app.python_models.ticker_option_positions import option_terms
            if not payload.underlying or payload.hedge or not all(leg.contract for leg in payload.legs):
                raise TradingBoundaryError('A covered draft requires an underlying and exact listed contracts.')
            chain=workbench_option_chain(payload.projectId,payload.deckId,payload.cardId,payload.underlying,date.fromisoformat(payload.expiry))
            holdings=chain['holdings']
            rows={row['contract']:row for row in chain.get('contracts',[])}
            terms=[]
            from app.python_models.count_condor import _standard
            for leg in payload.legs:
                row=rows.get(leg.contract)
                if (not row or not _standard(row,payload.underlying,payload.expiry) or row['right']!=leg.right
                        or row['strike']!=leg.strike or row['multiplier']!=leg.multiplier):
                    raise TradingBoundaryError('Verify the exact option deliverable for the stock overlay.')
                terms.append(dict(contract=leg.contract,right=leg.right,side=leg.side,strike=leg.strike,
                                  quantity=1,deliverableShares=row['multiplier'],premium=leg.premium))
            if len({leg.quantity for leg in payload.legs})!=1:
                raise TradingBoundaryError('A stock overlay requires matched quantities.')
            option_terms(payload.stockStrategy.replace('-','_'),terms,direction='long')
            quantity=payload.legs[0].quantity*payload.legs[0].multiplier
            if (holdings.get('status')!='available' or holdings.get('averageEntryPrice') is None
                    or (holdings.get('coverEligibleShares') or 0)<quantity):
                raise TradingBoundaryError('Insufficient verified shares for the selected stock overlay.')
            stock=dict(symbol=payload.underlying,quantity=quantity,entryPrice=holdings['averageEntryPrice'])
        result = option_scenarios(payload,stock=stock)
        if payload.forecastId:
            from app.python_models.trading_forecast_store import read_forecasts
            from app.python_models.trading_option_scenarios import forecast_expiry_scenarios
            from app.python_models.option_vintages import attach_saved_cloud
            forecast=read_forecasts(payload.projectId,payload.deckId,payload.cardId,payload.forecastId)
            attach_saved_cloud(payload.projectId, payload.deckId, payload.cardId, forecast)
            result['forecastExpiry']=forecast_expiry_scenarios(payload,forecast,result)
        if payload.saveDraft:
            result['saved']=save_draft(payload,result)
        return result
    except (TradingBoundaryError,ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/trading/readiness")
def trading_readiness():
    return lumibot_readiness()


@router.get("/trading/state")
def trading_state(
    projectId: str,
    deckId: str,
    cardId: str,
    timeframe: str = "5Min",
    selectedJobId: str | None = None,
):
    try:
        return read_trading_state(
            project_id=str(projectId or "").strip(),
            deck_id=str(deckId or "").strip(),
            card_id=str(cardId or "").strip(),
            timeframe=str(timeframe or "").strip(),
            selected_job_id=str(selectedJobId or "").strip() or None,
        )
    except TradingBoundaryError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
