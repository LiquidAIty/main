"""Actual read-only LumiBot and Alpaca observation for paper trading state."""

# Entity: Trading
# Relationship: Reads bounded paper-account, position, order, equity, and market observations through configured LumiBot and Alpaca interfaces without starting a strategy or authorizing orders.

from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from importlib import metadata
import math
from threading import Lock, Thread
from time import monotonic
from typing import Any

from app.python_models.alpaca_market_data import (
    AlpacaInstrumentRef,
    get_historical_bars,
    get_market_snapshot,
)
from app.python_models.provider_config import (
    DEFAULT_DATA_URL,
    DEFAULT_PAPER_TRADING_URL,
    MODE_PAPER,
    load_alpaca_config,
    resolve_alpaca_credentials,
    resolve_scalp_paper_credentials,
)
from app.python_models.trading_contract import (
    MARKET_TIMEFRAMES,
    TradingBoundaryError,
    optional_iso_text,
    utc_now_text,
)


_OBSERVATION_CACHE_SECONDS = 15.0
_MAX_MARKET_SYMBOLS = 50

_broker_lock = Lock()
_broker_read_lock = Lock()
_paper_broker: Any | None = None
_paper_observer: Any | None = None
_scalp_observer: Any | None = None
_trade_updates: dict[str, tuple[Any, Thread]] = {}
_paper_broker_snapshot: tuple[float, dict[str, Any]] | None = None
_market_cache_lock = Lock()
_market_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


def lumibot_readiness(automation: dict[str, Any] | None = None, active_assignments: int | None = None) -> dict[str, Any]:
    """Read installed Lumibot identity without instantiating a broker or strategy."""
    from app.python_models.adaptive_trade_forecasts import automation_status
    from app.python_models.workbench_bots import paper_rsi_running

    local = automation is None
    automation = automation_status() if local else automation
    available = automation.get('available') is True
    scheduler_running = automation.get('schedulerRunning') is True
    enabled = automation.get('running') is True
    status = automation.get('status') or (
        'unavailable' if not available else 'stopped' if not scheduler_running else 'running' if enabled else 'paused'
    )
    lifecycle = {
        'status': status,
        'activeStrategies': active_assignments,
        'scheduler': ('running' if scheduler_running else 'stopped') if available else status,
        'observedAt': automation.get('observedAt'),
        'jobs': automation.get('jobs', []),
        'paperRsiRunning': paper_rsi_running() if local else None,
    }
    try:
        version = metadata.version("lumibot")
        from lumibot.strategies.strategy import Strategy  # noqa: PLC0415
        from lumibot.traders.trader import Trader  # noqa: PLC0415
    except (ImportError, metadata.PackageNotFoundError) as error:
        return {
            "status": "dependency_unavailable",
            "version": None,
            "strategyClassAvailable": False,
            "traderClassAvailable": False,
            "paperOnly": True,
            "orderSubmission": "not_exposed",
            "diagnostics": type(error).__name__,
            "lifecycle": lifecycle,
        }
    return {
        "status": "available",
        "version": version,
        "strategyClassAvailable": isinstance(Strategy, type),
        "traderClassAvailable": isinstance(Trader, type),
        "paperOnly": True,
        "orderSubmission": "owner_authorized_paper",
        "diagnostics": None,
        "lifecycle": lifecycle,
    }


def _optional_number(value: Any) -> float | None:
    try:
        result = float(value) if value is not None and not isinstance(value, bool) else None
        return result if result is not None and math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _enum_text(value: Any) -> str | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw or "").strip()
    return text or None


def _unavailable_broker_state(status: str, diagnostics: str) -> dict[str, Any]:
    return {
        "connection": {
            "provider": "alpaca",
            "status": status,
            "mode": "unavailable",
            "accountStatus": None,
            "fetchedAt": utc_now_text(),
            "diagnostics": diagnostics,
        },
        "account": {
            "portfolioValueUsd": None,
            "cashUsd": None,
            "buyingPowerUsd": None,
            "dailyPnlUsd": None,
            "totalUnrealizedPnlUsd": None,
            "maxDrawdownUsd": None,
            "maxDrawdownPercent": None,
            "unavailableMetrics": [
                "portfolioValueUsd", "cashUsd", "buyingPowerUsd",
                "dailyPnlUsd", "totalUnrealizedPnlUsd", "maxDrawdownUsd",
                "maxDrawdownPercent",
            ],
        },
        "positions": [],
        "orders": [],
        "equityCurve": [],
    }


def _cleanup_paper_broker() -> None:
    global _paper_broker, _paper_observer, _scalp_observer
    brokers = [_paper_broker, _scalp_observer.broker if _scalp_observer else None]
    _paper_broker = None
    _paper_observer = None
    _scalp_observer = None
    stop_paper_trade_updates()
    for broker in filter(None, brokers):
        try:
            broker.cleanup_streams()
        except Exception:  # pragma: no cover - process shutdown best effort
            pass


atexit.register(_cleanup_paper_broker)


def stop_paper_trade_updates():
    with _broker_lock:
        subscriptions=list(_trade_updates.values())
        _trade_updates.clear()
    for stream,thread in subscriptions:
        if thread.is_alive():
            try:
                stream.stop()
                thread.join(timeout=2)
            except (RuntimeError,OSError):
                pass


def subscribe_paper_fills(observer,wake,*,scalp=False):
    """Deliver paper fill and cancellation notifications to the existing reconciler's wake signal."""
    from alpaca.trading.stream import TradingStream
    if not observer.broker.is_paper:
        raise TradingBoundaryError('ticker_fill_stream_requires_paper_account')
    account=observer.broker.api.get_account()
    if not account.id:
        raise TradingBoundaryError('ticker_fill_stream_account_unavailable')
    key=str(account.id)
    with _broker_lock:
        prior=_trade_updates.get(key)
        if prior and prior[1].is_alive():
            return
        credentials=resolve_scalp_paper_credentials() if scalp else resolve_alpaca_credentials()
        if not credentials or credentials.mode!=MODE_PAPER:
            raise TradingBoundaryError('ticker_fill_stream_paper_credentials_unavailable')
        stream=TradingStream(credentials.key_id,credentials.secret_key,paper=True)
        async def notify(update):
            event=getattr(update.event,'value',update.event)
            if event in {'fill','partial_fill','canceled','rejected','expired','replaced'}:
                wake()
        stream.subscribe_trade_updates(notify)
        worker=Thread(target=stream.run,name='paper-trade-updates',daemon=True)
        _trade_updates[key]=(stream,worker)
        worker.start()


def _paper_strategy(credentials, name):
    from lumibot.brokers import Alpaca
    from lumibot.strategies import Strategy

    broker = Alpaca({"API_KEY": credentials.key_id, "API_SECRET": credentials.secret_key, "PAPER": True},
                    connect_stream=False)
    return Strategy(broker=broker, name=name, benchmark_asset=None, should_backup_variables_to_database=False,
                    should_send_summary_to_discord=False, save_logfile=False)


def scalp_paper_observer(core_observer):
    return _distinct_paper_account(core_observer)[0]


def _distinct_paper_account(core_observer,core_account=None):
    global _scalp_observer
    credentials = resolve_scalp_paper_credentials()
    if not credentials or not core_observer.broker.is_paper:
        raise TradingBoundaryError('ticker_distinct_scalp_paper_account_unavailable')
    with _broker_lock:
        if _scalp_observer is None:
            _scalp_observer = _paper_strategy(credentials,'PaperScalpObserver')
        if not _scalp_observer.broker.is_paper:
            raise TradingBoundaryError('ticker_scalp_account_not_paper')
        core_id = getattr(core_account or core_observer.broker.api.get_account(),'id',None)
        hedge_account = _scalp_observer.broker.api.get_account()
        hedge_id = getattr(hedge_account,'id',None)
        if not core_id or not hedge_id or str(core_id)==str(hedge_id):
            raise TradingBoundaryError('ticker_distinct_scalp_paper_account_required')
        return _scalp_observer,hedge_account


def paper_accounts(observer=None,core_account=None):
    def summary(account,reason=None):
        account_id=getattr(account,'id',None)
        return dict(mode='paper',status='available' if account_id else 'unavailable',
                    accountEnding=str(account_id)[-4:] if account_id else None,
                    buyingPowerUsd=_optional_number(getattr(account,'buying_power',None)),
                    cashUsd=_optional_number(getattr(account,'cash',None)),reason=reason)
    core=summary(core_account,None if core_account else 'primary_paper_account_unavailable')
    scalp=summary(None,'separate_paper_credentials_missing')
    if resolve_scalp_paper_credentials():
        if observer is None or core_account is None:
            scalp=summary(None,'primary_identity_required_for_distinct_account_verification')
        else:
            try:
                _,alternate=_distinct_paper_account(observer,core_account)
                scalp=summary(alternate)
            except Exception as error:
                cause=str(error) if isinstance(error,TradingBoundaryError) else 'separate_paper_account_observation_unavailable'
                scalp=summary(None,cause)
    return dict(core=core,scalp=scalp,distinctVerified=scalp['status']=='available')


def _resolve_paper_observer() -> tuple[Any | None, dict[str, Any] | None]:
    """Create one process-owned LumiBot observer in strict paper mode.

    Construction and reads use only LumiBot's public Strategy/Broker API. The
    observer is never added to a Trader, so no strategy heartbeat or order path
    starts before the separate execution approval.
    """

    global _paper_broker, _paper_observer
    config = load_alpaca_config()
    if config.readiness != "ready" or config.mode != MODE_PAPER:
        return None, _unavailable_broker_state(
            "provider_unconfigured" if config.readiness == "unconfigured" else "invalid_configuration",
            "alpaca paper credentials are not configured" if config.readiness == "unconfigured"
            else "live or invalid Alpaca configuration is rejected",
        )
    credentials = resolve_alpaca_credentials()
    if credentials is None:
        return None, _unavailable_broker_state(
            "provider_unconfigured", "alpaca paper credentials are not configured",
        )
    if (
        credentials.paper_trading_url != DEFAULT_PAPER_TRADING_URL
        or credentials.data_url != DEFAULT_DATA_URL
    ):
        return None, _unavailable_broker_state(
            "invalid_configuration",
            "the pinned LumiBot Alpaca adapter cannot prove custom paper endpoints",
        )
    with _broker_lock:
        if _paper_observer is None:
            try:
                _paper_observer = _paper_strategy(credentials,"TradingCardPaperObserver")
                _paper_broker = _paper_observer.broker
            except Exception as error:  # noqa: BLE001
                _paper_broker = None
                _paper_observer = None
                return None, _unavailable_broker_state(
                    "provider_error", f"lumibot_paper_broker_error:{type(error).__name__}",
                )
    return _paper_observer, None


def _history_points(history: Any) -> list[dict[str, Any]]:
    times = getattr(history, "timestamp", None)
    values = getattr(history, "equity", None)
    if not isinstance(times, list) or not isinstance(values, list) or len(times) != len(values):
        return []
    points: list[dict[str, Any]] = []
    peak: float | None = None
    for timestamp, amount in list(zip(times, values))[-90:]:
        value = _optional_number(amount)
        if value is not None and _optional_number(timestamp) is not None:
            try:
                label = datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            peak = value if peak is None else max(peak, value)
            drawdown = value - peak
            points.append({
                "timestamp": label,
                "valueUsd": value,
                "drawdownUsd": drawdown,
                "drawdownPercent": (drawdown / peak * 100) if peak else 0.0,
            })
    return points


def _public_position(position: Any) -> dict[str, Any]:
    # Use the configured LumiBot Alpaca client's public Position projection.
    # The generic Strategy projection drops contract IDs, prices and market value.
    symbol = str(getattr(position, "symbol", "")).upper()
    return {
        "symbol": symbol,
        "instrumentId": symbol,
        "assetClass": _enum_text(getattr(position, "asset_class", None)),
        "side": _enum_text(getattr(position, "side", None)),
        "quantity": _optional_number(getattr(position, "qty", None)),
        "averageEntryPrice": _optional_number(getattr(position, "avg_entry_price", None)),
        "currentPrice": _optional_number(getattr(position, "current_price", None)),
        "marketValueUsd": _optional_number(getattr(position, "market_value", None)),
        "costBasisUsd": _optional_number(getattr(position, "cost_basis", None)),
        "unrealizedPnlUsd": _optional_number(getattr(position, "unrealized_pl", None)),
        "strategy": None,
    }


def _public_order(order: Any) -> dict[str, Any]:
    asset = getattr(order, "asset", None)
    quantity = _optional_number(getattr(order, "quantity", None) or getattr(order, "qty", None))
    filled = _optional_number(getattr(order, "filled_qty", getattr(order, "filled_quantity", None)))
    limit_price = _optional_number(getattr(order, "limit_price", None))
    intent = _enum_text(getattr(order, "position_intent", None))
    asset_class = _enum_text(getattr(order, "asset_class", None))
    order_type = _enum_text(getattr(order, "order_type", None) or getattr(order, "type", None))
    entry_value = None
    if (intent == "buy_to_open" and asset_class == "us_equity" and order_type in {"limit", "stop_limit"}
            and quantity is not None and filled is not None and 0 <= filled <= quantity
            and limit_price is not None and limit_price > 0):
        entry_value = round((quantity - filled) * limit_price, 2)
    return {
        "orderId": str(getattr(order, "identifier", "") or getattr(order, "id", "") or ""),
        "clientOrderId": str(getattr(order, "client_order_id", "") or ""),
        "symbol": str(getattr(asset, "symbol", "") or getattr(order, "symbol", "") or "").upper(),
        "side": _enum_text(getattr(order, "side", None)),
        "quantity": quantity,
        "filledQuantity": filled,
        "type": order_type,
        "status": _enum_text(getattr(order, "status", None)),
        "limitPrice": limit_price,
        "positionIntent": intent,
        "assetClass": asset_class,
        "pendingEntryValueUsd": entry_value,
        "stopPrice": _optional_number(getattr(order, "stop_price", None)),
        "averageFillPrice": _optional_number(
            getattr(order, "avg_fill_price", None) or getattr(order, "filled_avg_price", None)
        ),
        "createdAt": optional_iso_text(
            getattr(order, "date_created", None) or getattr(order, "created_at", None)
        ),
        "updatedAt": optional_iso_text(
            getattr(order, "broker_update_date", None) or getattr(order, "updated_at", None)
        ),
        "filledAt": optional_iso_text(getattr(order, "filled_at", None)),
    }


def read_lumibot_paper_snapshot(*, observer: Any | None = None) -> dict[str, Any]:
    """Read through the existing LumiBot broker and its public Alpaca SDK client."""

    global _paper_broker_snapshot
    supplied_observer = observer is not None
    now_mono = monotonic()
    if not supplied_observer and _paper_broker_snapshot is not None:
        recorded_at, cached = _paper_broker_snapshot
        if now_mono - recorded_at < _OBSERVATION_CACHE_SECONDS:
            return deepcopy(cached)
    unavailable: dict[str, Any] | None = None
    if observer is None:
        observer, unavailable = _resolve_paper_observer()
    if observer is None:
        return unavailable or _unavailable_broker_state(
            "provider_error", "lumibot paper broker unavailable",
        )
    try:
        with _broker_read_lock:
            account = observer.broker.api.get_account()
            portfolio_value = _optional_number(account.equity)
            cash = _optional_number(account.cash)
            buying_power = _optional_number(account.buying_power)
            positions = [_public_position(item) for item in observer.broker.api.get_all_positions()]
            # Strategy.get_orders() reconstructs LumiBot Orders and rejects an
            # accepted Alpaca bracket whose child details are still held.
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest, GetPortfolioHistoryRequest
            orders = [_public_order(item) for item in observer.broker.api.get_orders(
                GetOrdersRequest(status=QueryOrderStatus.OPEN, limit=500))]
            # LumiBot's older convenience method uses REST-v1 kwargs/.df. Its
            # already-configured SDK client owns the current typed read contract.
            history_diagnostics = None
            try:
                history = observer.broker.api.get_portfolio_history(
                    GetPortfolioHistoryRequest(period="12M", timeframe="1D"))
            except Exception as error:  # optional history must not erase observed balances
                history = None
                history_diagnostics = f"portfolio_history_unavailable:{type(error).__name__}"
        equity_curve = _history_points(history)
        daily_equity_change = None
        if len(equity_curve) >= 2:
            daily_equity_change = equity_curve[-1]["valueUsd"] - equity_curve[-2]["valueUsd"]
        unrealized_values = [
            item["unrealizedPnlUsd"] for item in positions
            if item["unrealizedPnlUsd"] is not None
        ]
        unrealized = sum(unrealized_values) if len(unrealized_values) == len(positions) else None
        unavailable_metrics = [key for key, value in (
            ("portfolioValueUsd", portfolio_value), ("cashUsd", cash),
            ("buyingPowerUsd", buying_power), ("totalUnrealizedPnlUsd", unrealized),
        ) if value is None]
        # Equity changes include cash flows. Without reconciled activities they
        # cannot be called trading P&L, nor can account drawdown be strategy loss.
        unavailable_metrics.append("dailyPnlUsd")
        unavailable_metrics.append("settledCashUsd")
        if daily_equity_change is None:
            unavailable_metrics.append("dailyEquityChangeUsd")
        if not equity_curve:
            unavailable_metrics.extend(["maxDrawdownUsd", "maxDrawdownPercent"])
        result = {
            "paperAccounts": paper_accounts(observer,account),
            "connection": {
                "provider": "alpaca",
                "status": "available",
                "mode": "paper",
                "accountStatus": _enum_text(getattr(account, "status", None)),
                "fetchedAt": utc_now_text(),
                "diagnostics": history_diagnostics,
            },
            "account": {
                "portfolioValueUsd": portfolio_value,
                "cashUsd": cash,
                "buyingPowerUsd": buying_power,
                "optionsBuyingPowerUsd": _optional_number(getattr(account, "options_buying_power", None)),
                "optionsTradingLevel": _optional_number(getattr(account, "options_trading_level", None)),
                "settledCashUsd": None,
                "dailyPnlUsd": None,
                "dailyEquityChangeUsd": daily_equity_change,
                "totalUnrealizedPnlUsd": unrealized,
                "maxDrawdownUsd": min(
                    (point["drawdownUsd"] for point in equity_curve), default=None,
                ),
                "maxDrawdownPercent": min(
                    (point["drawdownPercent"] for point in equity_curve), default=None,
                ),
                "unavailableMetrics": unavailable_metrics,
            },
            "positions": positions,
            "orders": orders,
            "equityCurve": equity_curve,
        }
    except Exception as error:  # noqa: BLE001
        result = _unavailable_broker_state(
            "provider_error", f"lumibot_paper_read_error:{type(error).__name__}",
        )
    if not supplied_observer:
        _paper_broker_snapshot = (now_mono, deepcopy(result))
    return result


def _read_market_observation(symbol: str, timeframe: str) -> dict[str, Any]:
    key = (symbol, timeframe)
    now_mono = monotonic()
    with _market_cache_lock:
        cached = _market_cache.get(key)
        if cached is not None and now_mono - cached[0] < _OBSERVATION_CACHE_SECONDS:
            return deepcopy(cached[1])
    snapshot = get_market_snapshot(AlpacaInstrumentRef(symbol)).to_dict()
    bars = get_historical_bars(
        AlpacaInstrumentRef(symbol), timeframe, limit=72,
    ).to_dict()
    status = (
        "available" if snapshot.get("status") == "available"
        and bars.get("status") in {"available", "empty"}
        else str(snapshot.get("status") or bars.get("status") or "unavailable")
    )
    result = {
        "status": status,
        "provider": snapshot.get("provider") or bars.get("provider"),
        "feed": snapshot.get("feed") or bars.get("feed"),
        "timeframe": timeframe,
        "fetchedAt": snapshot.get("fetchedAt") or bars.get("fetchedAt"),
        "observedAt": snapshot.get("observedAt"),
        "freshness": snapshot.get("freshness"),
        "currentPrice": snapshot.get("latestTradePrice"),
        "bars": bars.get("bars") or [],
        "diagnostics": snapshot.get("diagnostics") or bars.get("diagnostics"),
    }
    with _market_cache_lock:
        _market_cache[key] = (now_mono, deepcopy(result))
    return result


def market_observations(
    jobs: list[dict[str, Any]], timeframe: str, selected_job_id: str | None,
) -> dict[str, dict[str, Any]]:
    if timeframe not in MARKET_TIMEFRAMES:
        raise TradingBoundaryError("trading_timeframe_invalid")
    selected_symbol = next((
        str(job.get("symbol") or "") for job in jobs
        if str(job.get("job_id") or "") == selected_job_id
    ), "")
    symbols = list(dict.fromkeys(
        str(job.get("symbol") or "").upper()
        for job in jobs
        if job.get("state") in {"monitoring", "paused"}
    ))
    if selected_symbol and selected_symbol.upper() not in symbols:
        symbols.append(selected_symbol.upper())
    symbols = [symbol for symbol in symbols if symbol][:_MAX_MARKET_SYMBOLS]
    if not symbols:
        return {}
    with ThreadPoolExecutor(max_workers=min(12, len(symbols))) as executor:
        values = executor.map(lambda item: _read_market_observation(item, timeframe), symbols)
        return dict(zip(symbols, values, strict=True))
