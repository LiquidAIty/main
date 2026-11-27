"""Trading boundary routes."""

# Entity: Trading
# Relationship: Exposes Trading evidence, simulations, and owner-authorized paper submissions through their Python owners.

from fastapi import APIRouter, Depends, Header, HTTPException
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from app.python_models.trading_broker_observation import lumibot_readiness
from app.python_models.trading_contract import TradingBoundaryError
from app.application_tool_error import ApplicationToolError
from app.python_models.trading_jobs import read_trading_state
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars, read_forecast_history
from app.python_models.trading_forecast_store import read_forecasts, compare_forecast, retain_comparison
from app.python_models.workbench_bots import BotSettings
from app.python_models.trading_option_scenarios import ScenarioDraft, option_scenarios
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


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
    component: str = 'kronos-small.ohlc'
    operation: str = 'current'
    horizon: int | None = None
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


class PaperLimitReplay(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    quoteMaxAgeSeconds: int = Field(ge=15, le=86400)
    capitalLimitPercent: float = Field(gt=0, le=3)
    baseAllocationPercent: float | None = Field(default=None, gt=0, le=3)
    fastExit: bool | None = None
    countSizing: bool | None = None
    trendPyramids: bool | None = None
    qualificationRunId: str | None = None


class WorkspaceBotInputs(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    capital: float = 10000
    feeBps: float = 0
    slippage: float = 0
    secondSymbol: str | None = None
    settings: BotSettings = Field(default_factory=BotSettings)
    forecastComponents: list[str] = Field(default_factory=list,max_length=100)
    paperLimit: PaperLimitReplay | None = None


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
    setup: dict[str,Any] = Field(default_factory=dict)
    qualificationPlan: dict[str,Any] | None = None


@router.post('/trading/forecast/workbench-runs')
def workbench_run_begin(payload: WorkbenchRunRequest):
    from app.python_models.trading_workbench_runs import begin_run, begin_trade_qualification
    data = payload.model_dump()
    scope = [data.pop(field) for field in ('projectId','deckId','cardId','ownerUserId')]
    bot_inputs = data.pop('botInputs')
    qualification = data.pop('qualificationPlan')
    if bot_inputs is not None:
        if payload.botInputs.paperLimit:
            bot_inputs['paperLimit'] = payload.botInputs.paperLimit.model_dump(exclude_none=True)
        else:
            bot_inputs.pop('paperLimit', None)
    try:
        if qualification is not None:
            return begin_trade_qualification(*scope[:3],symbol=payload.symbol,frame=payload.timeframe,
                horizon=payload.horizon,end=payload.end,opportunity=qualification.get('opportunity'),
                side=qualification.get('side','long'),models=qualification.get('models'),
                acceptance=qualification.get('acceptance'),tolerances=qualification.get('tolerances'),
                payoff=qualification.get('payoff'))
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


@router.get('/trading/paper-orders/executions/{execution_id}', dependencies=[Depends(require_paper_transport)])
def read_paper_execution(execution_id: UUID, projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_paper_orders import read_portfolio_order
    try:
        return read_portfolio_order(projectId, deckId, cardId, execution_id=str(execution_id))
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class PaperForecastPreference(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    executionId: str
    countMode: Literal['with_count','without_count'] | None = None
    configurationId: str | None = None
    enabled: bool | None = None


@router.post('/trading/paper-orders/executions/forecast-preference', dependencies=[Depends(require_paper_transport)])
def set_paper_forecast_preference(payload: PaperForecastPreference):
    from app.python_models.adaptive_trade_forecasts import set_trade_forecast_preference

    try:
        return set_trade_forecast_preference(payload.projectId,payload.deckId,payload.cardId,str(UUID(payload.executionId)),
            count_mode=payload.countMode,configuration_id=payload.configurationId,enabled=payload.enabled)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/paper-orders/executions/close', dependencies=[Depends(require_paper_transport)])
def close_paper_execution(payload: PaperExecutionCloseRequest):
    from app.python_models.trading_paper_orders import manage_execution
    try:
        return manage_execution(payload.projectId, payload.deckId, payload.cardId, str(UUID(payload.executionId)),
                                payload.quantity, payload.limitPrice, str(UUID(payload.requestId)))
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
    from app.python_models.indicator_bot_rules import discover_indicators
    from importlib.metadata import files
    shipped=sorted(item.stem for item in files('lumibot') or [] if item.parent.as_posix()=='lumibot/example_strategies'
                   and item.suffix=='.py' and not item.name.startswith('_'))
    return {'market':'US equities · IEX','models':catalog(),
            'bots':[dict(id=k,composable=k in INDICATOR_BOTS,
                         secondTicker=k in TWO_SYMBOL_BOTS or k=='momentum_rotation',**v)
                    for k,v in _BOTS.items()],
            'indicators':list(discover_indicators().values()),'shippedBotExamples':shipped}


from app.python_models.trade_count import TradeCountConfiguration, TradeTerms, configuration_version


class TradeCountScope(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str


class TradeCountSave(TradeCountScope):
    configuration: TradeCountConfiguration


class TradeCountPreview(TradeCountScope):
    trade: TradeTerms
    cutoff: str
    configuration: TradeCountConfiguration | None = None
    configurationVersion: str | None = None
    historical: bool = False


def _trade_count_scope(cursor, project, deck, card):
    from app.python_models.trading_evidence import require_evidence_card
    authority = require_evidence_card(cursor, project, deck, card, 'trading.read_evidence')
    if authority['runtime_profile'] != 'quant-analyst':
        raise TradingBoundaryError('Saved Quant is required to configure a proposed trade.')


@router.get('/trading/trade-count/configuration')
def trade_count_configuration(projectId: str, deckId: str, cardId: str):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trade_count_store import read_configuration
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            _trade_count_scope(cursor, projectId, deckId, cardId)
            configured = read_configuration(cursor, projectId, deckId, cardId)
            return {'configuration': configured.model_dump(), 'configurationVersion': configuration_version(configured)}
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/trade-count/configuration')
def save_trade_count_configuration(payload: TradeCountSave):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trade_count_store import save_configuration
    scope = (payload.projectId, payload.deckId, payload.cardId)
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            _trade_count_scope(cursor, *scope)
            return {'configurationVersion': save_configuration(cursor, *scope, payload.configuration)}
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/trade-count/preview')
def preview_trade_count(payload: TradeCountPreview):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trade_count_store import calculate_series, read_configuration
    scope = (payload.projectId, payload.deckId, payload.cardId)
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            _trade_count_scope(cursor, *scope)
            if payload.configuration is not None and payload.configurationVersion:
                raise TradingBoundaryError('Provide one draft or saved configuration version.')
            config = payload.configuration or read_configuration(cursor, *scope, payload.configurationVersion)
            result, _ = calculate_series(cursor, *scope, payload.trade, config, payload.cutoff,
                                         historical=payload.historical)
            return result
    except (TradingBoundaryError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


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
    from app.python_models.alpaca_market_data import read_equity_tape, read_last_equity_quote
    from app.python_models.trading_backtest import _run, CHANNEL_BOTS, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.forecast_workbench import run_component, series
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.workbench_bots import ForecastContext
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.trading_workbench_runs import retain_slot
    bot_inputs = payload.model_dump(include=set(WorkspaceBotInputs.model_fields))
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
        strategy=payload.settings.strategy
        if strategy is not None and payload.bot not in INDICATOR_BOTS:
            raise ValueError('Indicator rules are available on the composable strategy templates.')
        condition=strategy.forecast if strategy and payload.bot!='frogtrader' else None
        channel_limits = payload.bot in CHANNEL_BOTS and paper_limit is not None
        trend_pyramids = bool(paper_limit and paper_limit.get('trendPyramids'))
        if paper_limit and paper_limit.get('baseAllocationPercent', 0) > paper_limit['capitalLimitPercent']:
            raise ValueError('Base allocation cannot exceed the simulated exposure cap.')
        if trend_pyramids and (payload.bot != 'frogtrader' or not paper_limit.get('fastExit')
                or not paper_limit.get('baseAllocationPercent')):
            raise ValueError('Supertrend adds use FrogTrader, the five-session exit, and an explicit base allocation.')
        if channel_limits:
            if strategy is not None:
                raise ValueError('Channel DAY-limit comparisons use the selected channel rules.')
            condition=None
        symbols=[payload.symbol.strip().upper()]
        if payload.bot in ('momentum_rotation',*TWO_SYMBOL_BOTS):
            second=(payload.secondSymbol or '').strip().upper()
            if not second or second==symbols[0]: raise ValueError('Select a distinct second ticker.')
            symbols.append(second)
        end=_timestamp(payload.end)
        from datetime import datetime,timezone
        if end>datetime.now(timezone.utc): raise ValueError('Historical anchor must be completed.')
        material={s:series(s,'1Day',end.isoformat())['rows'] for s in symbols}
        rows=material[symbols[0]]
        index=len(rows)-1-payload.horizon*payload.offset
        if index<65: raise ValueError('Insufficient strategy warm-up.')
        actual=rows[index+1:index+1+payload.horizon]
        first=_timestamp(actual[0]['timestamp']).tz_convert('America/New_York').date().isoformat()
        last=(_timestamp(actual[-1]['timestamp']).tz_convert('America/New_York').date()+timedelta(days=1)).isoformat()
        args=(payload.bot,symbols,first,last,payload.capital,payload.feeBps,payload.slippage)
        if payload.forecastIds and payload.bot!='frogtrader':
            raise ValueError('Select an explicit decision-cutoff forecast condition in the strategy editor.')
        if condition:
            component=COMPONENTS.get(condition.component)
            if condition.component not in payload.forecastComponents or component is None or component.task not in ('direction','return','sequence','ohlc'):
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

        tape_reader=lru_cache(maxsize=256)(read_equity_tape)
        result=_run(*args,market_rows=material,settings=payload.settings,paper_limit=paper_limit,
                    quote_reader=quote_reader,tape_reader=tape_reader)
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
            comparison=dict(conditioned=summary(conditioned),condition=condition.model_dump(),blockedDecisions=blocked)
        if payload.bot=='frogtrader' and paper_limit and paper_limit.get('countSizing'):
            from psycopg import Error as PostgresError
            from psycopg.rows import dict_row
            from app.python_models.postgres import connect_postgres
            from app.python_models.trade_count import confidence_management, qualified_trade_evidence
            from app.python_models.trading_workbench_runs import qualified_forecast_handoff

            pinned=[]
            note=None
            if qualification_id:=paper_limit.get('qualificationRunId'):
                try:
                    with connect_postgres() as con, con.cursor(row_factory=dict_row) as cursor:
                        qualified=qualified_forecast_handoff(cursor,payload.projectId,payload.deckId,payload.cardId,
                                                            qualification_id,symbols[0],'long')
                    if _timestamp(qualified['qualificationCutoff'])>_timestamp(rows[index]['availableAfter']):
                        raise TradingBoundaryError('trade_qualification_postdates_replay')
                    pinned=qualified['forecastConfigurations']
                except (TradingBoundaryError, PostgresError, ValueError, TypeError, KeyError) as error:
                    note=str(error)
            if not pinned and note is None:
                note='Base replay uses ordinary size when there are no passing forecasts for this trade.'

            @lru_cache(maxsize=64)
            def observe(cutoff):
                observations=[]
                for configuration in pinned:
                    try:
                        question=configuration['modelRecipe'].get('marketQuestion',{})
                        forecast=run_component(symbols[0],configuration['timeframe'],configuration['horizon'],
                            configuration['component'],'current',cutoff,decision_cutoff=cutoff,
                            benchmark=question.get('benchmark','SPY'),levels=question.get('levels'))
                    except (TradingBoundaryError, ValueError, RuntimeError, OSError, TypeError, KeyError, ArithmeticError):
                        continue
                    if (forecast['status']=='complete' and forecast.get('modelRecipe')==configuration['modelRecipe']
                            and forecast['native'].get('detail',{}).get('resolvedModel')==configuration['resolvedModel']):
                        forecast.update(kind='workbench',forecastId=str(uuid4()),configurationId=configuration['configurationId'])
                        source_forecasts.append(forecast)
                        observations.append(forecast)
                return qualified_trade_evidence(pinned,observations,'buy',reconstructed=True)

            def count_at(cutoff, action):
                evidence=observe(cutoff)
                values=[row['count'] for row in evidence if row['count'] is not None]
                count=sum(values) if values else None
                if action=='EXIT':
                    decision=confidence_management(count,held=True,can_manage=True,strategy_allows_add=False)
                    return dict(count=count,evidence=evidence,earlyExit=decision=='EXIT')
                return dict(count=count,evidence=evidence)

            sized=(_run(*args,market_rows=material,settings=payload.settings,paper_limit=paper_limit,
                        quote_reader=quote_reader,count_at=count_at,tape_reader=tape_reader,count_actions=True)
                   if pinned else result)
            def order_sequence(run, action=None):
                return [(decision['session'],decision['action'],decision.get('limitPrice'))
                        for decision in run['decisions'] if decision.get('orderId')
                        and (action is None or decision['action']==action)]
            comparison.update(countSized=summary(sized), countExperiment={
                'component':'; '.join(item['component'] for item in pinned) or 'Base FrogTrader',
                'evidenceMode':'reconstructed',
                'sizeRule':note or 'Positive Count boosts eligible entry and add sizes within the exposure cap.',
                'matchedOrders':order_sequence(result)==order_sequence(sized),
                'matchedBaseEntries':order_sequence(result,'ENTER')==order_sequence(sized,'ENTER'),
                'scoredEntries':sum(d.get('countSizing',{}).get('count') is not None for d in sized['decisions']),
                'resizedEntries':sum(d.get('sizedQuantity')!=d.get('baseQuantity') for d in sized['decisions']),
                'declinedAdds':sum(d.get('orderStatus')=='count_declined_optional_add' for d in sized['decisions']),
            })
        receipt=dict(bot=payload.bot,engine='LumiBot',source='manual-workspace',start=first,endExclusive=last,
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
            if trend_pyramids:
                receipt['executionPolicy'].update(
                    priceSource='reclaimed level for entry; last eligible IEX ask for adds and bid for exits',
                    protectiveOrders='completed close through the five-session or Turtle ATR floor, or a down flip, queues a DAY exit',
                    marketEvidence='completed daily price structure and IEX executions during the saved pre-close quote window',
                    forecastUse='sizing of optional pyramid adds')
        status=retain(receipt)
        if status:
            receipt.update(workbenchRunId=payload.workbenchRunId,runRetention=status)
        return receipt
    except (ValueError, TradingBoundaryError, TradingForecastError, ApplicationToolError) as exc:
        retain(dict(status='error',reason=str(exc)))
        raise HTTPException(status_code=400,detail=str(exc)) from exc


@router.post("/trading/forecast")
async def trading_forecast(payload: ForecastRequest):
    args = payload.model_dump()
    args["_callerCardId"] = args.pop("cardId")
    configuration=args.pop('forwardConfigurationId')
    try:
        if configuration:
            import asyncio
            from app.python_models.trading_workbench_runs import refresh_execution_forecast

            return await asyncio.to_thread(refresh_execution_forecast,payload.projectId,payload.deckId,
                payload.cardId,None,configuration,qualification_run_id=payload.workbenchRunId,quant_preview=True)
        return await forecast_market_bars(**args)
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


@router.get("/trading/forecasts")
def trading_forecasts(projectId: str, deckId: str, cardId: str, forecastId: str | None = None, compare: bool = False,
                      neutralReturnPercent: float = 0., directionSharePercent: float = 50., kind: str = "forecast",
                      limit: int = 20, offset: int = 0, symbol: str | None = None, timeframe: str | None = None):
    try:
        if compare:
            if not forecastId:
                raise TradingBoundaryError("trading_forecast_id_required")
            return compare_forecast(projectId, deckId, cardId, forecastId)
        return read_forecasts(projectId, deckId, cardId, forecastId,
            neutral_return_percent=neutralReturnPercent, direction_share_percent=directionSharePercent, kind=kind,
            limit=limit,offset=offset,symbol=symbol,timeframe=timeframe)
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


@router.get("/trading/forecast/history")
def trading_forecast_history(projectId: str, deckId: str, cardId: str, symbol: str, timeframe: str,
                             end: str | None = None, context: bool = False, forecastId: str | None = None,
                             currentWindow: int = 1, higherWindow: int = 1, profileWindow: int | None = None):
    try:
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
def workbench_option_chain(projectId: str, deckId: str, cardId: str, symbol: str, expiry: date | None = None):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_market_evidence import option_chain, option_underlying
    from app.python_models.forecast_components import current_forecast_grants

    symbol = symbol.strip().upper()
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, projectId, deckId, cardId,
                                  (*current_forecast_grants(), 'trading.options_get_chain', 'trading.read_execution'))
        bar, feed = option_underlying(symbol)
        if bar is None:
            return dict(symbol=symbol, status='unavailable', reason='No completed underlying candle.', expirations=[], contracts=[])
        chain = option_chain(symbol, bar['close'], datetime.now(ZoneInfo('America/New_York')).date(), expiry)
        return {**chain, 'underlyingAsOf': bar['availableAfter'], 'underlyingFeed': feed}
    except (TradingBoundaryError, ValueError, TradingForecastError, ApplicationToolError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/options/ideas')
async def workbench_option_ideas(projectId: str, deckId: str, cardId: str, symbol: str):
    from app.python_models.trading_evidence import read_option_ideas

    try:
        return await read_option_ideas(project_id=projectId, deck_id=deckId, card_id=cardId, symbol=symbol)
    except (TradingBoundaryError, ApplicationToolError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class OptionScenarioRequest(ScenarioDraft):
    portfolioCardId: str | None = None


@router.post('/trading/options/scenarios')
def workbench_option_scenarios(payload: OptionScenarioRequest):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card

    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, payload.projectId, payload.deckId, payload.cardId, 'trading.read_evidence')
        result = option_scenarios(payload)
        return result
    except TradingBoundaryError as error:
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


