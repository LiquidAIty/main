"""Trading boundary routes."""

# Entity: Trading
# Relationship: Exposes Trading evidence, simulations, and owner-authorized paper submissions through their Python owners.

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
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
from app.python_models.trading_portfolio_plans import read_portfolio_plans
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
def risk_distribution(payload: PortfolioRiskRequest):
    from app.python_models.trading_portfolio_risk import portfolio_risk
    try:
        return portfolio_risk(payload.projectId, payload.deckId, payload.cardId,
                              payload.portfolioCardId, payload.proposalIds)
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/portfolio/plans')
def portfolio_plan_list(projectId: str, deckId: str, cardId: str, readerCardId: str | None = None):
    try:
        return read_portfolio_plans(project_id=projectId, deck_id=deckId, portfolio_card_id=cardId,
                                    reader_card_id=readerCardId)
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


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
    candidates: list[str] | None = Field(default=None, max_length=8)
    benchmark: str | None = None
    levels: dict[str, float] | None = None
    evidenceRefs: dict[str, list[str]] | None = None
    simulatedPosition: dict[str, str | float] | None = None
    paperPlan: dict[str, str | int] | None = None


class WorkspaceBotInputs(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    capital: float = 10000
    feeBps: float = 0
    slippage: float = 0
    secondSymbol: str | None = None
    settings: BotSettings = Field(default_factory=BotSettings)
    forecastComponents: list[str] = Field(default_factory=list,max_length=100)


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


@router.post('/trading/forecast/workbench-runs')
def workbench_run_begin(payload: WorkbenchRunRequest):
    from app.python_models.trading_workbench_runs import begin_run
    data = payload.model_dump()
    scope = [data.pop(field) for field in ('projectId','deckId','cardId','ownerUserId')]
    try:
        return begin_run(*scope,bot_inputs=data.pop('botInputs'),**data)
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
            return read_run(cursor,projectId,deckId,run_id,native=not summary)
    except (TradingBoundaryError,ApplicationToolError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


class CountPreviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    setup: dict[str, Any]


class CurrentCountRequest(CountPreviewRequest):
    symbol: str
    timeframe: str
    horizon: int = Field(ge=1, le=64)
    cutoff: str
    paperPosition: bool = False


def _read_paper_rsi(payload, count):
    from psycopg.rows import dict_row
    from app.python_models.forecast_workbench import series
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot
    from app.python_models.trading_jobs import require_trading_card
    from app.python_models.trading_paper_orders import paper_order_enabled
    from app.python_models.workbench_bots import evaluate_held_rsi
    if payload.timeframe != '1Day' or not paper_order_enabled(payload.projectId):
        return {'status':'unavailable'}
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_trading_card(cursor,payload.projectId,payload.deckId,payload.cardId)
    state = read_lumibot_paper_snapshot()
    if state['connection']['status'] != 'available':
        return {'status':'paper_account_unavailable'}
    position = next((row for row in state['positions']
                     if row['symbol']==count['symbol'] and (row.get('quantity') or 0)>0),None)
    if position is None:
        return {'status':'no_open_position'}
    bars = series(count['symbol'],'1Day',count['cutoff'],count=90)['rows']
    return evaluate_held_rsi(position,bars,count)


@router.post('/trading/forecast/current-count')
def current_count(payload: CurrentCountRequest):
    from app.python_models.trading_evidence import read_evidence
    try:
        context = payload.model_dump(exclude={'projectId','deckId','cardId','paperPosition'})
        count = read_evidence(project_id=payload.projectId,deck_id=payload.deckId,
                              card_id=payload.cardId,count_context=context)['currentCount']
        if payload.paperPosition:
            try:
                count['paperRsi'] = _read_paper_rsi(payload,count)
            except (ValueError, TradingBoundaryError, TradingForecastError):
                count['paperRsi'] = {'status':'unavailable'}
        return count
    except (ValueError, TypeError, TradingBoundaryError, ApplicationToolError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


class PaperOpeningOrderRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    symbol: str
    quantity: int = Field(ge=1)
    limitPrice: str = Field(max_length=32)
    requestId: str


def require_paper_transport(secret: str = Header(default="", alias="X-LiquidAIty-Internal-MCP-Secret")):
    from secrets import compare_digest
    from app.mcp_auth import INTERNAL_MCP_SECRET
    if len(INTERNAL_MCP_SECRET) < 32 or not compare_digest(secret.encode(), INTERNAL_MCP_SECRET.encode()):
        raise HTTPException(status_code=403, detail="paper_order_transport_unauthorized")


@router.post('/trading/paper-orders/opening', dependencies=[Depends(require_paper_transport)])
def submit_paper_opening(payload: PaperOpeningOrderRequest):
    from app.python_models.trading_paper_orders import submit_opening_order
    try:
        request_id = str(UUID(payload.requestId))
        return submit_opening_order(payload.projectId,payload.deckId,payload.cardId,
                                    payload.symbol,payload.quantity,payload.limitPrice,request_id)
    except (ValueError, TradingBoundaryError) as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


@router.get('/trading/paper-orders/opening/{request_id}', dependencies=[Depends(require_paper_transport)])
def read_paper_opening(request_id: UUID, projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_paper_orders import read_opening_order
    try:
        return read_opening_order(projectId,deckId,cardId,str(request_id))
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


class PaperPortfolioOrderRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    planId: str
    revision: int = Field(ge=1)
    action: Literal['open', 'close']
    quantity: int = Field(ge=1)
    limitPrice: str = Field(min_length=1, max_length=32)
    requestId: str
    side: Literal['buy', 'sell'] | None = None


@router.post('/trading/paper-orders/portfolio', dependencies=[Depends(require_paper_transport)])
def submit_paper_portfolio(payload: PaperPortfolioOrderRequest, background: BackgroundTasks):
    from app.python_models.trading_paper_orders import submit_portfolio_order
    try:
        receipt = submit_portfolio_order(payload.projectId, payload.deckId, payload.cardId, str(UUID(payload.planId)),
            payload.revision, payload.action, payload.quantity, payload.limitPrice, str(UUID(payload.requestId)), side=payload.side)
        if payload.action == 'open':
            from app.python_models.workbench_bots import start_paper_rsi
            background.add_task(start_paper_rsi)
        return receipt
    except (ValueError, TradingBoundaryError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/paper-orders/portfolio/{plan_id}/{revision}', dependencies=[Depends(require_paper_transport)])
def read_paper_portfolio(plan_id: UUID, revision: int, projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_paper_orders import read_portfolio_order
    try:
        return read_portfolio_order(projectId, deckId, cardId, str(plan_id), revision)
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post('/trading/forecast/workbench-runs/{run_id}/count')
def workbench_count_preview(run_id: str, payload: CountPreviewRequest):
    from psycopg.rows import dict_row
    from app.python_models.postgres import connect_postgres
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_workbench_runs import read_run
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, payload.projectId, payload.deckId, payload.cardId, 'trading.read_evidence')
            return read_run(cursor, payload.projectId, payload.deckId, run_id,
                            count_preview=payload.setup)['directionalCounts']
    except (TradingBoundaryError, ApplicationToolError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get('/trading/forecast/models')
def forecast_models(projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.forecast_components import catalog
    require_forecast_card(projectId,deckId,cardId)
    from app.python_models.trading_backtest import _BOTS, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.indicator_bot_rules import COUNT_ENTRY_BOT, discover_indicators
    from importlib.metadata import files
    shipped=sorted(item.stem for item in files('lumibot') or [] if item.parent.as_posix()=='lumibot/example_strategies'
                   and item.suffix=='.py' and not item.name.startswith('_'))
    return {'market':'US equities · IEX','models':catalog(),
            'bots':[dict(id=k,composable=k in INDICATOR_BOTS,countEntryFilter=k==COUNT_ENTRY_BOT,
                         secondTicker=k in TWO_SYMBOL_BOTS or k=='momentum_rotation',**v)
                    for k,v in _BOTS.items()],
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
    from app.python_models.trading_backtest import _run, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.forecast_workbench import run_component, series
    from app.python_models.forecast_components import COMPONENTS
    from app.python_models.indicator_bot_rules import COUNT_ENTRY_BOT, CountCondition, SignedCountCondition
    from app.python_models.workbench_bots import ForecastContext
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.trading_workbench_runs import retain_slot
    from uuid import uuid4
    bot_inputs = payload.model_dump(include=set(WorkspaceBotInputs.model_fields))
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
        condition=strategy.forecast if strategy else None
        position_rule=strategy.positionCount if strategy else None
        signed_entry=isinstance(condition, SignedCountCondition)
        if isinstance(condition, CountCondition):
            raise ValueError('Saved pilot replays remain readable. Choose signed Count for a new replay.')
        count_rule=condition if signed_entry else position_rule
        if count_rule and payload.bot!=COUNT_ENTRY_BOT:
            raise ValueError('Signed Count is available on RSI mean reversion.')
        if count_rule and (not payload.workbenchRunId or not count_rule.setup.enabled):
            raise ValueError('Signed Count needs an enabled setup and a saved Workbench run.')
        if position_rule and condition and (not signed_entry or position_rule.setup!=condition.setup):
            raise ValueError('Entry and open-position Count must use the same forecast setup.')
        if count_rule:
            from psycopg.rows import dict_row
            from app.python_models.postgres import connect_postgres
            from app.python_models.trading_workbench_runs import read_run
            with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
                saved = read_run(cursor, payload.projectId, payload.deckId, payload.workbenchRunId, native=True)
            frozen = saved['configuration']
            if (saved['producerCardId'] != payload.cardId or frozen['bot'] != payload.bot
                    or frozen['botInputs'] != bot_inputs or frozen['symbol'] != payload.symbol.strip().upper()
                    or frozen['horizon'] != payload.horizon or frozen['timeframe'] != payload.timeframe
                    or _timestamp(frozen['dataCutoff']) != _timestamp(payload.end)):
                raise ValueError('Signed Count replay inputs differ from the saved Workbench setup.')
            existing = next((event for event in saved['slots'] if event['slot'] == f'bot@{payload.offset}'), None)
            if existing:
                if prior := existing.get('simulation'):
                    return {**prior, 'workbenchRunId': payload.workbenchRunId, 'runRetention': 'already_saved'}
                raise ValueError('This replay slot already recorded an unsuccessful result.')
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
        if payload.forecastIds:
            raise ValueError('Select an explicit decision-cutoff forecast condition in the strategy editor.')
        if condition and not signed_entry:
            component=COMPONENTS.get(condition.component)
            if condition.component not in payload.forecastComponents or component is None or component.task not in ('direction','return','sequence','ohlc'):
                raise ValueError('Direction agreement requires a selected forecast with a supported direction output.')
        forecasts_at = {}
        def context_at(cutoff):
            if count_rule:
                from app.python_models.directional_count import count_representatives, directional_count
                from app.python_models.trading_workbench_runs import read_count_qualifications
                if cutoff not in forecasts_at:
                    forecasts = {}
                    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
                        accepted = read_count_qualifications(cursor,payload.projectId,payload.deckId,
                            symbols[0],'1Day',payload.horizon,cutoff,cutoff,count_rule.setup.fixedLogReturnBand)
                    selected = {use.component for use in count_rule.setup.models}
                    representatives = set(count_representatives(count_rule.setup,accepted).values())
                    for key, evidence in accepted.items():
                        if (key=='jev.direction' or evidence['status']!='PASS'
                                or (count_rule.setup.selection=='selected' and key not in selected)
                                or (count_rule.setup.familyPolicy=='one-per-family' and key not in representatives)):
                            continue
                        native = run_component(symbols[0], '1Day', payload.horizon, key, 'current',
                                               end.isoformat(), decision_cutoff=cutoff)
                        if native['status'] == 'complete':
                            native.update(forecastId=str(uuid4()), kind='workbench')
                            source_forecasts.append(native)
                        forecasts[key] = native
                    forecasts_at[cutoff] = (forecasts, accepted)
                forecasts, accepted = forecasts_at[cutoff]
                score = directional_count(count_rule.setup, forecasts, symbol=symbols[0], timeframe='1Day',
                                          horizon=payload.horizon, cutoff=cutoff,qualifications=accepted)
                return ForecastContext({'count':{'normalized':score}},('count',) if signed_entry else (),
                                       condition if signed_entry else None)
            record=run_component(symbols[0],'1Day',payload.horizon,condition.component,'current',end.isoformat(),
                                 decision_cutoff=cutoff)
            if record['status']=='complete' and _timestamp(record['cutoff'])!=_timestamp(cutoff):
                record={'status':'unavailable','reason':'Forecast cutoff did not match the strategy decision.'}
            return ForecastContext({condition.component:record},(condition.component,))
        result=_run(*args,market_rows=material,settings=payload.settings)
        conditioned=_run(*args,market_rows=material,settings=payload.settings,context_at=context_at) if condition or position_rule else None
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
                if signed_entry or (matched and row['consumed']):
                    blocked.append(dict(cutoff=row['cutoff'],session=row['session'],action=row['eligibleAction'],
                                        matchedBaseline=matched,forecasts=row['forecasts']))
            comparison=dict(conditioned=summary(conditioned),condition=(condition or position_rule).model_dump(),blockedDecisions=blocked)
        receipt=dict(bot=payload.bot,engine='LumiBot',source='manual-workspace',start=first,endExclusive=last,
                    cutoff=rows[index]['availableAfter'],origin=rows[index],history=rows[max(0,index-149):index+1],actual=actual,
                    baseline=summary(result),capital=payload.capital,settings=payload.settings.model_dump(),
                    symbols=symbols,brokerOrdersSubmitted=False,**comparison)
        status=retain(receipt)
        if count_rule and status != 'saved':
            raise ValueError('Signed Count replay could not confirm retention of its source receipts.')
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
    try:
        return await forecast_market_bars(**args)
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
    from app.python_models.trading_option_quotes import attest_option_chain

    symbol = symbol.strip().upper()
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, projectId, deckId, cardId, ('forecast_market_bars', 'trading.options_get_chain'))
        bar, feed = option_underlying(symbol)
        if bar is None:
            return dict(symbol=symbol, status='unavailable', reason='No completed underlying candle.', expirations=[], contracts=[])
        chain = option_chain(symbol, bar['close'], datetime.now(ZoneInfo('America/New_York')).date(), expiry)
        return attest_option_chain(projectId, deckId, {**chain, 'underlyingAsOf': bar['availableAfter'], 'underlyingFeed': feed})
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
    from app.python_models.trading_option_quotes import seal_option_review, read_option_review
    from app.python_models.trading_portfolio_plans import _portfolio_settings
    from app.python_models.portfolio_policy import options_sizing_guidance, option_plan_sizing
    from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot

    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, payload.projectId, payload.deckId, payload.cardId, 'trading.read_evidence')
            policy = (_portfolio_settings(cursor, payload.projectId, payload.deckId, payload.portfolioCardId)
                      if payload.portfolioCardId and payload.quoteProofs else None)
        result = option_scenarios(payload)
        if payload.quoteProofs:
            draft = ScenarioDraft.model_validate(payload.model_dump(exclude={'portfolioCardId'}))
            result['reviewCode'] = seal_option_review(draft)
            if policy is not None:
                review = read_option_review(payload.projectId, payload.deckId, payload.cardId, result['reviewCode'])
                guidance = options_sizing_guidance(policy, read_lumibot_paper_snapshot())
                result['sizingImpact'] = option_plan_sizing(guidance, review)
        return result
    except TradingBoundaryError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class OptionReviewRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    projectId: str
    deckId: str
    cardId: str
    quoteSnapshot: str = Field(min_length=1, max_length=6500)


@router.post('/trading/options/review')
def workbench_option_review(payload: OptionReviewRequest):
    from app.python_models.trading_evidence import read_evidence

    try:
        return read_evidence(project_id=payload.projectId, deck_id=payload.deckId, card_id=payload.cardId,
                             quote_snapshot=payload.quoteSnapshot, include_option_chart=True)['optionQuoteReview']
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


