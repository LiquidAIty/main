"""Trading boundary routes."""

# Entity: Trading
# Relationship: Exposes Project-scoped forecasts, daily LumiBot simulations, comparisons, readiness and state reads through their Python owners.

from fastapi import APIRouter, HTTPException
from datetime import timedelta
from typing import Any
from app.python_models.trading_broker_observation import lumibot_readiness
from app.python_models.trading_contract import TradingBoundaryError
from app.application_tool_error import ApplicationToolError
from app.python_models.trading_jobs import read_trading_state
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars, read_forecast_history
from app.python_models.trading_forecast_store import read_forecasts, compare_forecast, retain_comparison
from app.python_models.workbench_bots import BotSettings
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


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


@router.get('/trading/forecast/models')
def forecast_models(projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.forecast_components import catalog
    require_forecast_card(projectId,deckId,cardId)
    from app.python_models.trading_backtest import _BOTS, INDICATOR_BOTS, TWO_SYMBOL_BOTS
    from app.python_models.indicator_bot_rules import discover_indicators
    from importlib.metadata import files
    shipped=sorted(item.stem for item in files('lumibot') or [] if item.parent.as_posix()=='lumibot/example_strategies'
                   and item.suffix=='.py' and not item.name.startswith('_'))
    return {'market':'US equities · IEX','models':catalog(),
            'bots':[dict(id=k,composable=k in INDICATOR_BOTS,secondTicker=k in TWO_SYMBOL_BOTS or k=='momentum_rotation',**v)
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
    from app.python_models.workbench_bots import ForecastContext
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.trading_workbench_runs import retain_slot
    bot_inputs = payload.model_dump(include=set(WorkspaceBotInputs.model_fields))
    def retain(result):
        return retain_slot(payload.projectId,payload.deckId,payload.cardId,payload.workbenchRunId,
                           slot=f'bot@{payload.offset}',symbol=payload.symbol,timeframe=payload.timeframe,
                           horizon=payload.horizon,end=payload.end,result=result,bot=payload.bot,bot_inputs=bot_inputs)
    try:
        card=require_forecast_card(payload.projectId,payload.deckId,payload.cardId)
        if not card['can_backtest']:
            raise ValueError('Bot simulations require the saved Card backtest grant.')
        if payload.timeframe!='1Day' or not 1<=payload.horizon<=64 or not 1<=payload.offset<=10:
            raise ValueError('LumiBot strategies in this library require daily bars and a completed window.')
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
        strategy=payload.settings.strategy
        if strategy is not None and payload.bot not in INDICATOR_BOTS:
            raise ValueError('Indicator rules are available on the composable strategy templates.')
        condition=strategy.forecast if strategy else None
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
        result=_run(*args,market_rows=material,settings=payload.settings)
        conditioned=_run(*args,market_rows=material,settings=payload.settings,context_at=context_at) if condition else None
        def summary(run):
            return {k:run[k] for k in ('equity','metrics','costs','orders','fills','decisions','computeSeconds')} | dict(endingValue=run['endingPortfolioValue'])
        comparison={}
        if conditioned:
            baseline_actions={row['cutoff']:row['action'] for row in result['decisions']}
            comparison=dict(conditioned=summary(conditioned),condition=condition.model_dump(),
                blockedDecisions=[dict(cutoff=row['cutoff'],action=row['eligibleAction'],forecasts=row['forecasts'])
                                  for row in conditioned['decisions'] if row.get('eligibleAction')==baseline_actions.get(row['cutoff'])
                                  and not row['entryPermitted'] and row['consumed']])
        receipt=dict(bot=payload.bot,engine='LumiBot',source='manual-workspace',start=first,endExclusive=last,
                    cutoff=rows[index]['availableAfter'],origin=rows[index],history=rows[max(0,index-149):index+1],actual=actual,
                    baseline=summary(result),capital=payload.capital,settings=payload.settings.model_dump(),
                    symbols=symbols,brokerOrdersSubmitted=False,**comparison)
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


