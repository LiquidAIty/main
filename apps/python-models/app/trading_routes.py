"""Trading boundary routes."""

# Entity: Trading
# Relationship: Exposes Trading readiness, Project-scoped fixed-profile forecasts, comparisons and state reads through the existing Python owners.

from fastapi import APIRouter, HTTPException
from datetime import timedelta
from app.python_models.trading_broker_observation import lumibot_readiness
from app.python_models.trading_contract import TradingBoundaryError
from app.application_tool_error import ApplicationToolError
from app.python_models.trading_jobs import read_trading_state
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars, read_forecast_history
from app.python_models.trading_forecast_store import read_forecasts, compare_forecast, retain_comparison
from pydantic import BaseModel, ConfigDict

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


@router.get('/trading/forecast/models')
def forecast_models(projectId: str, deckId: str, cardId: str):
    from app.python_models.trading_forecast_store import require_forecast_card
    from app.python_models.forecast_components import catalog
    require_forecast_card(projectId,deckId,cardId)
    from app.python_models.trading_backtest import _BOTS
    return {'market':'US equities · IEX','models':catalog(),
            'bots':[dict(id=k,**v) for k,v in _BOTS.items()]}


class WorkspaceBotRequest(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    projectId: str
    deckId: str
    cardId: str
    symbol: str
    timeframe: str
    end: str
    horizon: int
    offset: int
    bot: str
    capital: float = 10000
    feeBps: float = 0
    slippage: float = 0
    secondSymbol: str | None = None
    forecastIds: list[str] = []
    condition: str = 'all'


@router.post('/trading/forecast/bot-backtest')
def workspace_bot_backtest(payload: WorkspaceBotRequest):
    """Manual owned-project simulation; never creates a fictitious agent execution or broker order."""
    from app.python_models.trading_backtest import _run
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.trading_forecast_store import require_forecast_card
    try:
        require_forecast_card(payload.projectId,payload.deckId,payload.cardId)
        if payload.timeframe!='1Day' or not 1<=payload.horizon<=64 or not 1<=payload.offset<=10:
            raise ValueError('LumiBot strategies in this library require daily bars and a completed window.')
        symbols=[payload.symbol.strip().upper()]
        if payload.bot=='momentum_rotation': symbols.append((payload.secondSymbol or '').strip().upper())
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
            raise ValueError('Forecast-driven strategy rules are deferred; this simulation runs the selected bot alone.')
        result=_run(*args,market_rows=material)
        def summary(run):
            return {k:run[k] for k in ('equity','metrics','costs','orders','fills','decisions')} | dict(endingValue=run['endingPortfolioValue'])
        return dict(bot=payload.bot,engine='LumiBot',source='manual-workspace',start=first,endExclusive=last,
                    cutoff=rows[index]['availableAfter'],history=rows[max(0,index-149):index+1],actual=actual,
                    baseline=summary(result),capital=payload.capital,brokerOrdersSubmitted=False)
    except (ValueError, TradingBoundaryError, TradingForecastError, ApplicationToolError) as exc:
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


