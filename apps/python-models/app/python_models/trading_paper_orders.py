# Entity: Trading
# Relationship: Submits and reconciles paper limits, stock market orders by shares or dollars and exits from unassigned holdings while retaining Harvest contacts for Count additions.

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from math import floor
from math import gcd
import json
import os
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from alpaca.common.exceptions import APIError
from alpaca.trading.requests import GetOrdersRequest, GetOrderByIdRequest, LimitOrderRequest, MarketOrderRequest, OptionLegRequest
import psycopg
from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_broker_observation import _resolve_paper_observer
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_evidence import require_evidence_card
from app.python_models.trading_jobs import _execution_reference
from app.python_models.trading_portfolio_plans import _exact_plan, _portfolio_settings, _review_for_plan

_EQUITY = re.compile(r"[A-Z][A-Z0-9.]{0,14}")
_TERMINAL = {"filled", "rejected", "canceled", "cancelled", "expired", "replaced", "done_for_day"}



@dataclass(frozen=True)
class Ticket:
    symbol: str
    quantity: int | float
    side: str
    limit: Decimal | None
    duration: str = "day"
    legs: tuple[tuple[str, int, str], ...] = ()
    protection: tuple[Decimal, Decimal] | None = None
    order_type: str = "limit"
    notional: Decimal | None = None


def paper_order_enabled(project_id):
    return bool(project_id and project_id == os.environ.get("ALPACA_PAPER_ORDER_PROJECT_ID"))


def _price(value, *, options=False):
    try:
        price = Decimal(value)
        tick = Decimal(".01") if options or abs(price) >= 1 else Decimal(".0001")
        if not price.is_finite() or not price or price != price.quantize(tick):
            raise ValueError()
        return price.quantize(tick)
    except (ValueError, TypeError, InvalidOperation):
        raise TradingBoundaryError("paper_order_invalid_limit_price") from None


def _scope(project, deck, card):
    if not paper_order_enabled(project):
        raise TradingBoundaryError("paper_order_project_not_configured")
    return json.dumps([project, deck, card], separators=(",", ":"))


def _legacy_id(project, deck, card, request_id):
    return "liq-paper-" + uuid5(NAMESPACE_URL, json.dumps([project, deck, card, str(UUID(request_id))])).hex


def _plan_key(scope, plan_id, revision):
    return "liq-plan-" + uuid5(NAMESPACE_URL, f"{scope}/{plan_id}/{revision}").hex[:22]


def _close_request(key, count):
    return str(uuid5(NAMESPACE_URL, f"{key}/close/{count}"))

def _pyramid_request(key, cutoff):
    return str(uuid5(NAMESPACE_URL, f"{key}/pyramid/{cutoff}"))


def _bot_add_request(key, entry_count, close_count):
    return str(uuid5(NAMESPACE_URL, f"{key}/bot-add/{entry_count}/{close_count}"))


def _observer():
    observer, unavailable = _resolve_paper_observer()
    if observer is None or not getattr(observer.broker, "is_paper", False):
        raise TradingBoundaryError("paper_order_credentials_unavailable")
    return observer


def _enum(raw):
    return getattr(raw, "value", raw)


def _status(error):
    return getattr(error, "status_code", None)


def _lookup(api, client_id):
    try:
        order = api.get_order_by_client_id(client_id)
    except APIError as error:
        if _status(error) == 404:
            return None
        raise
    if _enum(order.order_class) in {"mleg", "bracket"} and not order.legs:
        order = api.get_order_by_id(order.id, GetOrderByIdRequest(nested=True))
    if order.client_order_id != client_id:
        raise TradingBoundaryError("paper_order_broker_identity_mismatch")
    return order


def _receipt(order):
    quantity = Decimal(str(order.qty or order.filled_qty or 0))
    result = {
        "mode": "paper", "orderId": str(order.id), "clientOrderId": order.client_order_id,
        "symbol": order.symbol, "side": _enum(order.side), "positionIntent": _enum(getattr(order, "position_intent", None)),
        "quantity": int(quantity) if quantity==int(quantity) else float(quantity),
        "limitPrice": order.limit_price, "status": _enum(order.status),
        "orderType": _enum(order.type), "timeInForce": _enum(order.time_in_force),
        "stopPrice": getattr(order, "stop_price", None),
        "filledQuantity": float(order.filled_qty or 0), "averageFillPrice": order.filled_avg_price,
        "submittedAt": order.submitted_at, "filledAt": order.filled_at,
        "legs": [_receipt(leg) for leg in (order.legs or [])],
    }
    if getattr(order,'commission',None) is not None:
        result['commissionUsd']=str(order.commission)
    if getattr(order,'notional',None) is not None:
        result['notionalUsd']=str(order.notional)
    return result


def _observed_stops(entry, closes, remaining):
    side='sell' if _enum(entry.side)=='buy' else 'buy'
    stops={}
    for order in closes:
        if order.symbol==entry.symbol and _enum(order.side)==side and _enum(order.type) in ('stop','stop_limit','trailing_stop'):
            stops[str(order.id)]=_receipt(order)
    working=sum(max(0.,row['quantity']-row['filledQuantity']) for row in stops.values()
                if row['status'] in ('new','partially_filled'))
    return dict(observedAt=datetime.now(timezone.utc).isoformat(),linkedStops=list(stops.values()),
                workingQuantity=min(float(remaining),working),withoutObservedWorkingStop=max(0.,float(remaining)-working))


def _assert_ticket(order, ticket):
    actual_limit = Decimal(order.limit_price) if order.limit_price is not None else None
    size_matches = (Decimal(str(getattr(order,'notional',None) or 0))==ticket.notional if ticket.notional is not None
                    else Decimal(str(order.qty or 0))==Decimal(str(ticket.quantity)))
    if (not size_matches or actual_limit != ticket.limit
            or _enum(order.time_in_force) != ticket.duration or _enum(order.type) != ticket.order_type):
        raise TradingBoundaryError("paper_order_idempotency_conflict")
    if len(ticket.legs) > 1:
        if _enum(order.order_class) != "mleg":
            raise TradingBoundaryError("paper_order_idempotency_conflict")
        actual = {(leg.symbol, _enum(leg.position_intent)): Decimal(leg.qty) for leg in (order.legs or [])}
        if actual != {(symbol, intent): ratio * ticket.quantity for symbol, ratio, intent in ticket.legs}:
            raise TradingBoundaryError("paper_order_idempotency_conflict")
    else:
        symbol, intent = (ticket.legs[0][0], ticket.legs[0][2]) if ticket.legs else (ticket.symbol, None)
        if (order.symbol != symbol or _enum(order.side) != ticket.side
                or intent and _enum(order.position_intent) != intent):
            raise TradingBoundaryError("paper_order_idempotency_conflict")
        if ticket.protection:
            stop, target = ticket.protection
            if _enum(order.order_class) != "bracket" or not all(
                any(getattr(leg, field, None) is not None and Decimal(getattr(leg, field)) == price
                    for leg in (order.legs or [])) for field, price in (("stop_price", stop), ("limit_price", target))
            ):
                raise TradingBoundaryError("paper_order_broker_protection_unconfirmed")
        elif _enum(order.order_class) not in {None, "", "simple"}:
            raise TradingBoundaryError("paper_order_idempotency_conflict")


def _recent(api, status, *, limit=500, symbols=None, after=None):
    orders = api.get_orders(GetOrdersRequest(status=status, nested=True, limit=limit, symbols=symbols, after=after))
    if not isinstance(orders, list) or len(orders) >= limit:
        raise TradingBoundaryError("paper_order_broker_order_scope_incomplete")
    return orders


def _symbols(order):
    return {order.symbol} | {leg.symbol for leg in (order.legs or [])}


def _account(api):
    account = api.get_account()
    if (_enum(account.status) != "ACTIVE" or account.account_blocked or account.trading_blocked):
        raise TradingBoundaryError("paper_order_account_trading_blocked")
    return account


def _funding(account, required, *, options=False):
    name = "options_buying_power" if options else "buying_power"
    try:
        available = Decimal(getattr(account, name))
        if not available.is_finite():
            raise InvalidOperation()
    except (TypeError, InvalidOperation):
        raise TradingBoundaryError("paper_order_buying_power_unverified") from None
    if available < required:
        raise TradingBoundaryError("paper_order_insufficient_buying_power")


def _equity(api, ticket, purpose, positions, account):
    asset = api.get_asset(ticket.symbol)
    if asset.symbol != ticket.symbol or not asset.tradable or _enum(asset.asset_class) != "us_equity":
        raise TradingBoundaryError("paper_order_requires_tradable_equity")
    held = positions.get(ticket.symbol, Decimal(0))
    if purpose == "close":
        if held == 0 or ticket.quantity > abs(held) or (held > 0) != (ticket.side == "sell"):
            raise TradingBoundaryError("paper_order_position_quantity_unavailable")
    elif purpose in {"add", "pyramid"}:
        if held == 0 or (held > 0) != (ticket.side == "buy"):
            raise TradingBoundaryError("paper_order_position_quantity_unavailable")
    elif held:
        raise TradingBoundaryError("paper_order_position_already_open")
    if purpose == "short" or purpose == "add" and ticket.side == "sell":
        if not (asset.shortable and account.shorting_enabled):
            raise TradingBoundaryError("paper_order_short_unavailable")
        if not getattr(asset, "easy_to_borrow", False):
            raise TradingBoundaryError("paper_order_short_requires_easy_to_borrow_asset")


def _transmit(observer, ticket, client_id, review=None):
    # Single orders use the installed LumiBot broker's native submit and its
    # published custom_params seam for a stable Alpaca client order ID.
    from lumibot.entities import Asset

    api = observer.broker.api
    if ticket.order_type == "market":
        if (not getattr(observer.broker,"is_paper",False) or ticket.legs or ticket.protection
                or ticket.limit is not None or ticket.duration!="day" or ticket.side not in ("buy","sell")
                or (ticket.notional is None and (ticket.quantity<=0 or ticket.side=="buy" and ticket.quantity!=1))
                or (ticket.notional is not None and (ticket.quantity!=0 or ticket.side!="buy"
                    or not ticket.notional.is_finite() or ticket.notional<1))):
            raise TradingBoundaryError("paper_market_equity_terms_required")
        api.submit_order(order_data=MarketOrderRequest(symbol=ticket.symbol, qty=ticket.quantity or None,
            notional=float(ticket.notional) if ticket.notional is not None else None,
            side=ticket.side, time_in_force="day", extended_hours=False, client_order_id=client_id,
            position_intent="sell_to_close" if ticket.side=="sell" else "buy_to_open"))
        return
    if not ticket.legs:
        params = {"client_order_id": client_id, "extended_hours": False}
        if ticket.protection:
            # The installed adapter's BRACKET branch changes the parent to
            # market. Its custom_params seam preserves our approved limit.
            stop, target = ticket.protection
            params.update(order_class="bracket", stop_loss={"stop_price": str(stop)},
                          take_profit={"limit_price": str(target)})
        order = observer.create_order(ticket.symbol, ticket.quantity, ticket.side,
                                      order_type="limit", time_in_force=ticket.duration,
                                      limit_price=ticket.limit, custom_params=params)
        observer.broker.submit_orders([order])
        return
    if len(ticket.legs) == 1:
        symbol, _, intent = ticket.legs[0]
        leg = review["legs"][0]
        asset = Asset(ticket.symbol, asset_type="option", expiration=date.fromisoformat(review["expiry"]),
                      strike=leg["strike"], right=leg["right"].upper(), multiplier=leg["deliverableShares"])
        order = observer.create_order(asset, ticket.quantity, intent, order_type="limit", time_in_force="day",
                                      limit_price=ticket.limit,
                                      custom_params={"client_order_id": client_id, "symbol": symbol})
        observer.broker.submit_orders([order])
        return
    # The installed Alpaca adapter drops client_order_id and conflates package
    # quantity with the first leg ratio. Its existing SDK client can transmit
    # the approved package intact in one MLEG request.
    legs = [OptionLegRequest(symbol=symbol, ratio_qty=ratio, position_intent=intent)
            for symbol, ratio, intent in ticket.legs]
    request = LimitOrderRequest(qty=ticket.quantity, symbol=None, time_in_force="day", order_class="mleg",
                                limit_price=float(ticket.limit), client_order_id=client_id, legs=legs)
    response = api.submit_order(order_data=request)
    observer.broker._unprocessed_orders.append(observer.broker._parse_broker_order(response, observer.name, observer))


def _send(observer, ticket, client_id, review=None):
    api = observer.broker.api
    try:
        _transmit(observer, ticket, client_id, review)
    except Exception as error:
        try:
            known = _lookup(api, client_id)
        except Exception:
            known = None
        if known is None:
            if isinstance(error, APIError) and _status(error) in {400, 403, 422}:
                raise TradingBoundaryError(f"paper_order_broker_rejected:{_status(error)}:{error}") from None
            raise TradingBoundaryError(f"paper_order_acknowledgement_unconfirmed:{client_id}") from None
        _assert_ticket(known, ticket)
        return _receipt(known)
    try:
        known = _lookup(api, client_id)
    except Exception:
        known = None
    if known is None:
        raise TradingBoundaryError(f"paper_order_acknowledgement_unconfirmed:{client_id}")
    _assert_ticket(known, ticket)
    return _receipt(known)


def _position_quantities(api):
    return {row.symbol: Decimal(row.qty) for row in api.get_all_positions()}


def close_unassigned_stock(project, deck, card, execution, symbol, quantity, request_id):
    """Sell only an exact, fully available paper holding outside managed ticker lots."""
    from app.python_models.trading_ticker_lifecycle import _lock, _trade_authority
    _scope(project, deck, card)
    if not isinstance(symbol,str) or not _EQUITY.fullmatch(symbol) or type(quantity)!=int or quantity<1:
        raise TradingBoundaryError("paper_exit_exact_stock_required")
    try:
        key = "liq-exit-"+uuid5(NAMESPACE_URL,json.dumps([project,deck,card,str(UUID(str(request_id)))])).hex
    except ValueError as error:
        raise TradingBoundaryError("paper_exit_request_id_required") from error
    with connect_postgres(autocommit=False) as db, db.cursor(row_factory=dict_row) as cur:
        _lock(cur,project)
        _trade_authority(cur,project,deck,card)
        require_evidence_card(cur,project,deck,card,"trading.close_execution")
        _execution_reference(execution,"trading")
        observer=_observer()
        api=observer.broker.api
        ticket=Ticket(symbol,quantity,"sell",None,order_type="market")
        prior=_lookup(api,key)
        if prior:
            _assert_ticket(prior,ticket)
            return _receipt(prior)
        _account(api)
        cur.execute("""SELECT 1 FROM ag_catalog.trading_ticker_mandates
            WHERE project_id=%s AND symbol=%s AND status!='closed'
            UNION ALL SELECT 1 FROM ag_catalog.trading_bot_run_contracts b
            JOIN ag_catalog.trading_lifecycle_runs r ON r.lifecycle_run_id=b.workbench_run_id
            WHERE b.project_id=%s AND b.state='active' AND
            (r.broker_instrument=%s OR r.data_provenance#>>'{definition,ticker}'=%s)
            LIMIT 1""",(project,symbol,project,symbol,symbol))
        if cur.fetchone():
            raise TradingBoundaryError("paper_exit_managed_position")
        positions=api.get_all_positions()
        held=[p for p in positions if p.symbol==symbol]
        if (len(held)!=1 or _enum(held[0].asset_class)!="us_equity"
                or Decimal(held[0].qty)!=quantity or Decimal(held[0].qty_available or 0)!=quantity):
            raise TradingBoundaryError("paper_exit_position_changed")
        for p in positions:
            if _enum(p.asset_class)=="us_option" and Decimal(p.qty)<0:
                contract=api.get_option_contract(p.symbol)
                if contract.underlying_symbol==symbol and _enum(contract.type)=="call":
                    raise TradingBoundaryError("paper_exit_shares_cover_call")
        for order in _recent(api,"open"):
            if symbol in _symbols(order) or _enum(getattr(order,"asset_class",None))=="us_option":
                raise TradingBoundaryError("paper_exit_conflicting_order")
        return _send(observer,ticket,key)


def read_opening_order(project_id, deck_id, card_id, request_id, *, observer=None):
    _scope(project_id, deck_id, card_id)
    client_id = _legacy_id(project_id, deck_id, card_id, request_id)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_evidence_card(cursor, project_id, deck_id, card_id, "trading.get_state")
    known = _lookup((observer or _observer()).broker.api, client_id)
    return _receipt(known) if known else {"mode": "paper", "clientOrderId": client_id, "status": "not_found"}


def _option_ticket(review, action, quantity, limit):
    legs = review["legs"]
    if gcd(*(leg["quantity"] for leg in legs)) != quantity and action == "open":
        raise TradingBoundaryError("paper_order_quantity_does_not_match_plan")
    units = gcd(*(leg["quantity"] for leg in legs))
    if len({leg["contract"] for leg in legs}) != len(legs):
        raise TradingBoundaryError("paper_order_duplicate_contract_legs")
    ordered = []
    for leg in legs:
        buy = (leg["side"] == "buy") == (action == "open")
        ordered.append((leg["contract"], leg["quantity"] // units,
                        ("buy" if buy else "sell") + "_to_" + action))
    if len(legs) == 1:
        leg_side = ordered[0][2].split("_", 1)[0]
        if action == "open" and leg_side != "buy" or limit < 0:
            raise TradingBoundaryError("paper_order_single_option_requires_long_position")
    else:
        leg_side = "buy" if limit > 0 else "sell"
    return Ticket(review["symbol"], quantity, leg_side, limit, legs=tuple(ordered))


def _option_preflight(api, account, review, ticket, action, positions):
    level = account.options_trading_level
    required_level = 3 if len(ticket.legs) > 1 else 2
    if level is None or level < required_level:
        raise TradingBoundaryError(f"paper_order_options_permission_level_{required_level}_required")
    for leg, (symbol, ratio, intent) in zip(review["legs"], ticket.legs):
        contract = api.get_option_contract(symbol)
        if (contract.symbol != symbol or not contract.tradable or _enum(contract.status) != "active"
                or str(contract.expiration_date) != review["expiry"]
                or contract.underlying_symbol != review["symbol"] or contract.strike_price != leg["strike"]
                or _enum(contract.type) != leg["right"] or Decimal(contract.size) != leg["deliverableShares"]):
            raise TradingBoundaryError(f"paper_order_contract_unavailable:{symbol}")
        held = positions.get(symbol, Decimal(0))
        if action == "close" and (abs(held) < ratio * ticket.quantity or (held > 0) != (intent == "sell_to_close")):
            raise TradingBoundaryError(f"paper_order_contract_position_unavailable:{symbol}")
        if action == "open" and held:
            raise TradingBoundaryError(f"paper_order_position_already_open:{symbol}")
    if action == "open":
        multipliers = {leg["deliverableShares"] for leg in review["legs"]}
        if len(multipliers) != 1:
            raise TradingBoundaryError("paper_order_mixed_option_deliverables_unsupported")
        quoted_net = sum(Decimal(str(leg["premium"])) * (ratio if leg["side"] == "buy" else -ratio)
                         for leg, (_, ratio, _) in zip(review["legs"], ticket.legs))
        if (quoted_net > 0) != (ticket.limit > 0):
            raise TradingBoundaryError("paper_order_package_price_direction_mismatch")
        payoff = review["scenario"]["combined"] or review["scenario"]["idea"]
        if payoff["maxLoss"] is None:
            raise TradingBoundaryError("paper_order_unbounded_option_risk")
        multiplier = Decimal(next(iter(multipliers)))
        entry_adjustment = (ticket.limit - quoted_net) * ticket.quantity * multiplier
        required = max(Decimal(0), Decimal(str(payoff["maxLoss"])) + entry_adjustment,
                       ticket.limit * ticket.quantity * multiplier)
        _funding(account, required, options=True)
        return required
    elif len(ticket.legs) > 1 and ticket.limit > 0:
        _funding(account, ticket.limit * ticket.quantity * Decimal(review["legs"][0]["deliverableShares"]), options=True)


def _historical_plan(cursor, project, deck, card, plan_id, revision):
    return _exact_plan(cursor, project, deck, {"portfolioCardId": card, "planId": plan_id, "expectedRevision": revision})


def _booked_orders(api, key):
    entry = _lookup(api, key)
    if entry is None:
        return [], []
    managed = (entry.legs or []) if _enum(entry.order_class) == "bracket" else []
    symbols = [entry.symbol] if _enum(entry.asset_class) == "us_equity" else None
    orders = _recent(api, "all", symbols=symbols, after=entry.submitted_at)
    additions = [row for row in orders if (row.client_order_id or "").startswith(key + "p")]
    closes = [*managed, *(row for row in orders if (row.client_order_id or "").startswith(key + "-"))]
    return [entry, *additions], closes


def read_order_history(project, deck, card, *, limit=25, offset=0, status=None):
    """Return a paged broker view of this Card's retained paper executions."""
    if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or offset < 0:
        raise TradingBoundaryError("paper_order_history_page_invalid")
    if status is not None and status not in {"new", "partially_filled", "filled", "canceled",
                                              "cancelled", "expired", "rejected", "replaced", "done_for_day"}:
        raise TradingBoundaryError("paper_order_history_status_invalid")
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = require_evidence_card(cursor, project, deck, card, "trading.order_history")
        if authority["runtime_profile"] != "trading":
            raise TradingBoundaryError("paper_order_history_trader_required")
        cursor.execute("""SELECT lifecycle_run_id, idempotency_key
            FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper'
            ORDER BY created_at DESC""", (project, deck, card))
        runs = cursor.fetchall()
    keys = {row["idempotency_key"]: str(row["lifecycle_run_id"]) for row in runs}
    if not keys:
        return {"mode": "paper", "orders": [], "total": 0, "offset": offset,
                "limit": limit, "nextOffset": None, "readOnly": True}
    api = _observer().broker.api
    rows = []
    for order in _recent(api, "all", limit=500):
        client_id = order.client_order_id or ""
        run_id = next((value for key, value in keys.items()
                       if client_id == key or client_id.startswith(key + "-") or client_id.startswith(key + "p")), None)
        if run_id is None:
            continue
        receipt = _receipt(order)
        if status is not None and receipt.get("status") != status:
            continue
        receipt["executionId"] = run_id
        rows.append(receipt)
    rows.sort(key=lambda row: (str(row.get("submittedAt") or ""), str(row.get("orderId") or "")), reverse=True)
    page = rows[offset:offset + limit]
    return {"mode": "paper", "orders": page, "total": len(rows), "offset": offset,
            "limit": limit, "nextOffset": offset + len(page) if offset + len(page) < len(rows) else None,
            "readOnly": True}


def _executed_trade(cursor, project, deck, card, execution_id):
    try:
        execution_id = str(UUID(execution_id))
    except (ValueError, TypeError, AttributeError):
        raise TradingBoundaryError("paper_execution_identity_invalid") from None
    cursor.execute("""SELECT idempotency_key, workflow_id, quant_evaluation_id, status,lifecycle_events,
          COALESCE((SELECT e->'entryTerms' FROM jsonb_array_elements(lifecycle_events) AS e
                    WHERE e->>'kind'='broker_order_acknowledged' AND e->>'action'='open'
                      AND e ? 'entryTerms' LIMIT 1), data_provenance->'executedPlan') AS selection,
          (SELECT e->'qualification' FROM jsonb_array_elements(lifecycle_events) WITH ORDINALITY AS ev(e,n)
            WHERE e->>'kind'='forecast_fit_attached' ORDER BY n DESC LIMIT 1) AS forecast_qualification,
          data_provenance->>'planId' AS "planId", data_provenance->'revision' AS revision
        FROM ag_catalog.trading_lifecycle_runs WHERE project_id=%s AND deck_id=%s AND card_id=%s
          AND mode='broker_paper' AND lifecycle_run_id=%s""",
        (project, deck, card, execution_id))
    result = cursor.fetchone()
    if not result:
        raise TradingBoundaryError("paper_execution_not_found")
    if result["workflow_id"]:
        from app.python_models.trading_run import read_executed_plan
        result["selection"] = read_executed_plan(cursor, project, deck, result["workflow_id"], result["quant_evaluation_id"])
    if result.get("forecast_qualification") and result["selection"]:
        result["selection"] = {**result["selection"], **result["forecast_qualification"]}
    return result


def _current_terms(project, deck, card, selection):
    from app.python_models.trading_option_quotes import read_option_review

    option = selection["assetClass"] == "option"
    review = None
    if option:
        if not selection.get("quoteSnapshot"):
            raise TradingBoundaryError("paper_order_exact_option_snapshot_required")
        review = read_option_review(project, deck, card, selection["quoteSnapshot"])
        if (review["symbol"] != selection["underlying"]
                or selection["instrument"] not in {leg["contract"] for leg in review["legs"]}):
            raise TradingBoundaryError("paper_order_exact_option_snapshot_required")
    return {"symbol": selection["underlying"] if option else selection["instrument"],
            "options": option, "budgetUsd": selection["allocationUsd"],
            "strategy": selection.get("strategy"),
            "paperBotRunId": selection.get("workbenchRunId") if selection.get("strategy")!="frogtrader" else None,
            "thesis": selection.get("thesis"),
            "botContractId": selection.get("botContractId"),
            "constituentId": selection.get("constituentId"),
            "sourceRefs": selection.get("sourceReferences", [])}, review


def _filled_quantity(orders):
    return sum((Decimal(row.filled_qty or 0) for row in orders), Decimal(0))


def _closeable(entries, closes):
    if not entries or _filled_quantity(entries) <= 0:
        raise TradingBoundaryError("paper_order_plan_has_no_confirmed_entry")
    if any(_enum(row.status) not in _TERMINAL for row in [*entries, *closes]):
        raise TradingBoundaryError("paper_order_already_pending")
    return _filled_quantity(entries) - _filled_quantity(closes)


def _pinned_position_quantities(cursor, api, project, deck, trader, contract_id, symbol):
    cursor.execute("""SELECT r.idempotency_key, event->'entryTerms'->>'constituentId' AS constituent
        FROM ag_catalog.trading_lifecycle_runs r CROSS JOIN LATERAL jsonb_array_elements(r.lifecycle_events) AS event
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND r.mode='broker_paper' AND r.status='running'
          AND r.symbols @> %s::jsonb AND event->>'kind'='broker_order_acknowledged' AND event->>'action'='open'
          AND event->'entryTerms'->>'botContractId'=%s AND event->'entryTerms' ? 'constituentId'""",
        (project,deck,trader,json.dumps([symbol]),str(contract_id)))
    quantities={}
    for row in cursor.fetchall():
        entries,closes=_booked_orders(api,row['idempotency_key'])
        if not entries:
            raise TradingBoundaryError('paper_contract_member_order_unavailable')
        if not _filled_quantity(entries):
            continue
        held=_closeable(entries,closes)
        if held:
            member=row['constituent']
            quantities[member]=quantities.get(member,Decimal(0))+held
    return quantities


def _pyramid_basis(cursor, project, deck, card, key, entries, closes):
    if not entries or closes or _enum(entries[0].order_class) != "simple":
        return None
    filled = [order for order in entries if Decimal(order.filled_qty or 0) > 0]
    if not filled or any(order.filled_at is None or order.filled_avg_price is None for order in filled):
        return None
    cursor.execute("""SELECT lifecycle_events FROM ag_catalog.trading_lifecycle_runs
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s
          AND mode='broker_paper' AND status='running'""", (project, deck, card, key))
    row = cursor.fetchone()
    reading = next((event['reading'] for event in (row or {}).get('lifecycle_events', [])
                    if event.get('kind') == 'entry_signal_observed'), None)
    volatility = (reading or {}).get('volatilityUnit')
    if not volatility:
        return None
    latest = max(filled, key=lambda order: order.filled_at)
    return float(latest.filled_avg_price), len(filled), volatility


def submit_opening_order(project, deck, card, execution, symbol, quantity, limit_price,
                         allocation_usd=None, *, side="buy", time_in_force="day", backtest_receipt_ids=(),
                         bot_contract_id=None, qualification_run_id=None, opportunity=None, strategy=None,
                         strategy_replay_run_id=None, base_quantity=None, count_entry_sizing=False, constituent_id=None):
    """Open a regular-hours equity limit order on the existing Alpaca paper account."""
    symbol = symbol.strip().upper()
    if not _EQUITY.fullmatch(symbol) or type(quantity) is not int or quantity < 1:
        raise TradingBoundaryError("paper_order_invalid_equity_quantity")
    if base_quantity is not None and (type(base_quantity) is not int or base_quantity<1):
        raise TradingBoundaryError("paper_order_invalid_base_quantity")
    if count_entry_sizing and not qualification_run_id and strategy!="frogtrader":
        raise TradingBoundaryError("count_entry_requires_qualification")
    limit = _price(str(limit_price))
    if limit <= 0 or side not in {"buy", "sell"} or time_in_force not in {"day", "gtc", "opg"}:
        raise TradingBoundaryError("paper_order_invalid_equity_terms")
    _scope(project, deck, card)

    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        author = require_evidence_card(cursor, project, deck, card, "trading.open_paper_order")
        if author["runtime_profile"] != "trading":
            raise TradingBoundaryError("paper_order_initial_entry_requires_saved_trader")
        source = _execution_reference(execution, author["runtime_profile"])
        cursor.execute("""SELECT c.card_id FROM ag_catalog.agent_cards c
            JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
            JOIN ag_catalog.deck_card_memberships m
              ON m.project_id=c.project_id AND m.deck_id=c.deck_id AND m.card_id=c.card_id
            WHERE c.project_id=%s AND c.deck_id=%s AND r.enabled
              AND r.runtime_kind='hermes' AND r.runtime_profile='quant-analyst'""", (project, deck))
        quants = cursor.fetchall()
        if len(quants) != 1:
            raise TradingBoundaryError("paper_order_saved_quant_qualification_unavailable")
        quant = quants[0]["card_id"]
        trader = card
        require_evidence_card(cursor, project, deck, trader, "trading.get_state")
        contract=None; member=None
        use_contract=bool(bot_contract_id and (strategy!='frogtrader' or constituent_id is not None))
        if not qualification_run_id and not use_contract:
            raise TradingBoundaryError('paper_order_quant_qualified_instruction_required')
        if use_contract:
            from app.python_models.trading_bot_contracts import active_bot_contract, contract_constituent, require_bot_capacity

            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
            if side!='buy':
                raise TradingBoundaryError('paper_rsi_contract_requires_long_equity')
            target=() if constituent_id is None else (constituent_id,)
            contract=active_bot_contract(cursor,project,deck,trader,bot_contract_id,symbol,*target)
            member=contract_constituent(contract,symbol,constituent_id)
            if member:
                policy=member['policy']
                if (policy['entry']!='original' or policy['exit']!='original' or policy['authorization']!='raw'
                        or policy['target'] not in ('direction','agreement_double') or policy.get('volatility_opening')
                        or policy.get('volatility_exit_mode','original')!='original' or strategy_replay_run_id or count_entry_sizing):
                    raise TradingBoundaryError('paper_contract_requires_supported_pinned_management')
                strategy='frogtrader'
            elif strategy=='frogtrader':
                raise TradingBoundaryError('paper_frogtrader_requires_matching_pinned_contract')
        elif constituent_id is not None:
            raise TradingBoundaryError('paper_constituent_requires_bot_contract')
        # A repeated call in the same Hermes turn reopens the same broker ticket.
        key = "liq-entry-" + uuid5(NAMESPACE_URL, json.dumps(
            [project, deck, card, source["sessionId"], source["turnId"], symbol,
             *([str(contract['contract_id']),member['constituentId']] if member else [])])).hex
        forecast_handoff = {}
        if backtest_receipt_ids:
            from app.python_models.trading_workbench_runs import tested_forecast_configurations

            try:
                with connection.transaction():
                    research = tested_forecast_configurations(
                        cursor, project, deck, quant, symbol, backtest_receipt_ids)
                if strategy=="frogtrader":
                    forecast_handoff["forecastResearchReceiptIds"] = [
                        value for item in research for value in item["backtestReceiptIds"]]
                else:
                    forecast_handoff["forecastConfigurations"] = research
            except (TradingBoundaryError, ValueError, TypeError, KeyError, ArithmeticError, psycopg.Error):
                forecast_handoff["forecastHandoff"] = {
                    "status": "unavailable",
                    "reason": "The supplied receipts did not identify completed Quant backtests for this symbol.",
                }
        if not use_contract:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
        if qualification_run_id:
            from app.python_models.trade_count import qualified_trade_evidence
            from app.python_models.trading_workbench_runs import (
                ensure_qualification_unused_elsewhere, qualified_forecast_handoff, read_operating_forecasts,
            )

            try:
                with connection.transaction():
                    handoff = qualified_forecast_handoff(cursor,project,deck,quant,qualification_run_id,symbol,
                                                         "long" if side=="buy" else "short",opportunity=opportunity)
                    if member:
                        from app.python_models.trading_bot_contracts import pinned_count_fit
                        handoff=pinned_count_fit(contract['pinned_configuration'],member,handoff)
                    ensure_qualification_unused_elsewhere(cursor,project,deck,handoff["qualificationRunId"],key)
                handoff["entryForecastEvidence"] = []
                forecast_handoff.update(handoff)
            except (TradingBoundaryError, ValueError, TypeError, KeyError, ArithmeticError, psycopg.Error) as error:
                raise TradingBoundaryError('paper_order_quant_qualified_instruction_required') from error
            else:
                try:
                    with connection.transaction():
                        observations = read_operating_forecasts(
                            cursor,project,deck,quant,handoff["qualificationRunId"],native=True,pre_open=True)
                        observations += read_operating_forecasts(
                            cursor,project,deck,trader,handoff["qualificationRunId"],native=True,pre_open=True)
                        observations.sort(key=lambda item:item["cutoff"])
                        forecast_handoff["entryForecastEvidence"] = qualified_trade_evidence(
                            handoff["forecastConfigurations"],observations,side,payoff=handoff.get("forecastPayoff"))
                except (TradingBoundaryError, ValueError, TypeError, KeyError, ArithmeticError, psycopg.Error) as error:
                    forecast_handoff["entryForecastUnavailable"] = str(error)
        count_management=forecast_handoff.get('countManagement') or {}
        quant_risk_budget=count_management.get('baseInvestmentUsd')
        count_entry_sizing=count_management.get('entry',count_entry_sizing)
        base_investment=count_management.get('baseInvestmentUsd')
        if strategy=="frogtrader":
            count_entry_sizing=False
            base_investment=limit*quantity
            forecast_handoff['countManagement']=dict(entry=False,exit=member is None,pyramid=not member or member['policy'].get('pyramid_strength',1.)>0)
        if base_investment is None and base_quantity is not None:
            base_investment=limit*base_quantity
        if base_investment is not None:
            base_quantity=floor(Decimal(str(base_investment))/limit)
            forecast_handoff.update(baseQuantity=base_quantity,baseInvestmentUsd=float(base_investment),
                                    baseReferencePrice=float(limit))
        if count_entry_sizing:
            from datetime import datetime, timezone
            from app.python_models.trade_count import COUNT_PROJECTION, confidence_quantity, timestamp

            if base_investment is None:
                raise TradingBoundaryError('count_entry_requires_original_base')
            now = datetime.now(timezone.utc)
            evidence = next((row for row in forecast_handoff.get('entryForecastEvidence', ())
                             if row.get('countProjection')==COUNT_PROJECTION and row.get('decisionScope')=='position'
                             and row.get('availableAfter') and timestamp(row['availableAfter'])>now),{})
            size = confidence_quantity(base_quantity,quantity,evidence.get('investmentCount'),
                evidence.get('participating',0),side,directional_count=evidence.get('directionalCount'),
                reference_price=float(limit),base_investment=base_investment)
            if not size['quantity']:
                return dict(mode='paper',status='not_submitted',reason=size['status'],openingSize=size)
            quantity = size['quantity']
            forecast_handoff['countEntrySizing'] = size
        ticket = Ticket(symbol, quantity, side, limit, time_in_force)
        notional = limit * quantity
        contract_terms = {}
        if contract is not None:
            contract_terms = {"botContractId": str(contract["contract_id"]),
                              "botContractRevision": contract["revision"],
                              "workbenchRunId": str(contract["workbench_run_id"])}
            if member:
                contract_terms.update(constituentId=member['constituentId'],pinnedStrategy=member,
                                      pinnedConfigurationId=contract['pinned_configuration']['configurationId'],
                                      pinnedVolatilityRecipes={key:contract['pinned_configuration']['recipes'][key]
                                          for key in contract['pinned_configuration']['models']['volatility']},
                                      pinnedQuantCardId=quant)
        observer = _observer()
        api = observer.broker.api
        opening_equity = None
        risk_admission = None
        existing = _lookup(api, key)
        if existing:
            _assert_ticket(existing, ticket)
            receipt = _receipt(existing)
        else:
            from app.python_models.trading_ticker_lifecycle import require_legacy_entry_scope
            require_legacy_entry_scope(cursor,project,deck,symbol)
            account = _account(api)
            equity=getattr(account,"equity",None)
            if equity is not None:
                opening_equity=float(equity)
            holdings, working = api.get_all_positions(), _recent(api, "open", symbols=[symbol])
            if any(symbol in _symbols(order) for order in working):
                raise TradingBoundaryError("paper_order_already_pending")
            positions={row.symbol:Decimal(row.qty) for row in holdings}
            purpose='open' if side=='buy' else 'short'
            if member:
                quantities=_pinned_position_quantities(cursor,api,project,deck,trader,contract['contract_id'],symbol)
                if member['constituentId'] in quantities or positions.get(symbol,0)!=sum(quantities.values()):
                    raise TradingBoundaryError('paper_contract_constituent_position_mismatch')
                if quantities:
                    purpose='add'
            _equity(api,ticket,purpose,positions,account)
            _funding(account, notional)
            from app.python_models.trading_ticker_lifecycle import require_unreserved_order
            risk_budget=quant_risk_budget
            if contract is not None:
                require_bot_capacity(contract,account,notional,weight=member['weight'] if member else 1)
                risk_budget=Decimal(str(account.equity))*contract['capital_percent']*Decimal(str(member['weight'] if member else 1))/100
            settings=_portfolio_settings(cursor,project,deck,trader)
            risk_admission=require_unreserved_order(cursor,project,api,ticket,account,settings=settings,budget=risk_budget)
            receipt = _send(observer, ticket, key)
        if receipt["status"] == "rejected":
            return receipt
        execution_id = _retain_paper_run(cursor, project, deck, trader, symbol, {
            "entry": receipt, "executionSource": source,
            "executedPlan": {"instrument": symbol, "underlying": symbol, "assetClass": "equity", "side": side,
                             "quantity": quantity, "limitPrice": float(limit), "timeInForce": time_in_force,
                             "allocationUsd": float(notional), **forecast_handoff, **contract_terms,
                             **({"riskAdmission":risk_admission,"riskBudgetUsd":float(risk_budget)} if risk_admission else {}),
                             **({"strategyReplayRunId": strategy_replay_run_id}
                                if strategy=="frogtrader" and strategy_replay_run_id else {}),
                             **({"openingEquityUsd": opening_equity} if opening_equity is not None else {}),
                             **({"strategy": strategy} if strategy else {}),
                             **({"allocationEstimateUsd": float(allocation_usd)} if allocation_usd is not None else {})},
        })
        connection.commit()
        return {**receipt, "executionId": execution_id,
                **({'openingSize': forecast_handoff['countEntrySizing']} if count_entry_sizing else {})}


def submit_portfolio_order(project, deck, card, plan_id, revision, action, quantity, limit_price, request_id,
                           *, side=None, observer=None, exit_strategy=None, execution_id=None, time_in_force="day"):
    current_selection = None
    if action not in {"close", "pyramid", "add"} or type(quantity) is not int or quantity <= 0:
        raise TradingBoundaryError("paper_order_invalid_action_or_quantity")
    if time_in_force != "day" and (action != "close" or time_in_force != "opg"):
        raise TradingBoundaryError("paper_order_invalid_time_in_force")
    scope = _scope(project, deck, card)
    order_suffix = uuid5(NAMESPACE_URL, str(UUID(request_id))).hex[:16]
    observer = observer or _observer()
    api = observer.broker.api
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
        actor = require_evidence_card(cursor,project,deck,card,'trading.get_state')
        if actor['runtime_profile']!='trading':
            raise TradingBoundaryError('paper_management_requires_saved_trader')
        if execution_id:
            booked = _executed_trade(cursor, project, deck, card, execution_id)
            current_selection = booked["selection"]
            plan_id, revision = booked.get("planId"), booked.get("revision")
        if current_selection:
            require_evidence_card(cursor, project, deck, card, "trading.get_state")
            key = booked["idempotency_key"]
            draft, review = _current_terms(project, deck, card, current_selection)
        else:
            key = _plan_key(scope, plan_id, revision)
            plan, _ = _historical_plan(cursor, project, deck, card, plan_id, revision)
            draft = plan["draft"]
            review = _review_for_plan(project, deck, card, draft)
        client_id = f"{key}{'-' if action == 'close' else 'p'}{order_suffix}"
        limit = _price(limit_price, options=bool(draft["options"]))
        if draft["options"]:
            if time_in_force == "opg":
                raise TradingBoundaryError("paper_order_opening_auction_requires_equity")
            if review is None or side is not None or action != "close":
                raise TradingBoundaryError("paper_order_exact_option_snapshot_required")
            ticket = _option_ticket(review, action, quantity, limit)
        else:
            if action in {"add", "close"} and execution_id and side is None:
                entry = _lookup(api, key)
                if entry is None:
                    raise TradingBoundaryError("paper_execution_broker_order_not_found")
                entry_side = _enum(entry.side)
                side = entry_side if action == "add" else ("sell" if entry_side == "buy" else "buy")
            if not _EQUITY.fullmatch(draft["symbol"]) or limit < 0 or side not in {"buy", "sell"}:
                raise TradingBoundaryError("paper_order_invalid_equity_terms")
            ticket = Ticket(draft["symbol"], quantity, side, limit, time_in_force)
        existing = _lookup(api, client_id)
        if existing:
            _assert_ticket(existing, ticket)
            return _receipt(existing)
        if action == "add":
            frog_trade = execution_id and draft.get("strategy")=="frogtrader"
            count_trade = (current_selection and current_selection.get('baseInvestmentUsd')
                           and current_selection.get('forecastConfigurations')
                           and (current_selection.get('countManagement') or {}).get('pyramid',True))
            if not (frog_trade or count_trade or draft.get("botContractId") and side == "buy") or draft["options"]:
                raise TradingBoundaryError("paper_add_managed_equity_trade_required")
            entries, closes = _booked_orders(api, key)
            held = _closeable(entries, closes)
            if held <= 0 or (frog_trade or count_trade) and _enum(entries[0].side) != side:
                raise TradingBoundaryError("paper_add_position_side_or_quantity_mismatch")
            if str(UUID(request_id)) != _bot_add_request(key, len(entries), len(closes)):
                raise TradingBoundaryError("paper_add_changed_refresh_broker_orders")
        if action == "pyramid":
            from app.python_models.workbench_bots import paper_rsi_decision
            entries, closes = _booked_orders(api, key)
            held = _closeable(entries, closes)
            basis = _pyramid_basis(cursor, project, deck, card, key, entries, closes)
            if not basis or side != "buy" or not draft.get("paperBotRunId"):
                raise TradingBoundaryError("paper_pyramid_approved_position_required")
            signal = paper_rsi_decision(cursor, project, deck, ticket.symbol, draft["paperBotRunId"],
                                        held=True, add_basis=basis)
            if signal["action"] != "PYRAMID" or str(UUID(request_id)) != _pyramid_request(key, signal["cutoff"]):
                raise TradingBoundaryError("paper_pyramid_condition_unmet")
        if action == "close":
            entries, closes = _booked_orders(api, key)
            if quantity > _closeable(entries, closes):
                raise TradingBoundaryError("paper_order_close_exceeds_plan_fill")
            if str(UUID(request_id)) != _close_request(key, len(closes)):
                raise TradingBoundaryError("paper_order_close_changed_refresh_broker_orders")
            if not review and _enum(entries[0].side) == side:
                raise TradingBoundaryError("paper_order_close_side_conflict")
        account = _account(api)
        position_rows = api.get_all_positions()
        positions = {row.symbol: Decimal(row.qty) for row in position_rows}
        symbols = {row[0] for row in ticket.legs} or {ticket.symbol}
        open_orders = _recent(api, "open", symbols=None if ticket.legs else [ticket.symbol])
        if any(symbols & _symbols(row) for row in open_orders):
            raise TradingBoundaryError("paper_order_already_pending")
        if review:
            _option_preflight(api, account, review, ticket, action, positions)
        pinned_add=action=='add' and draft.get('constituentId')
        if pinned_add:
            quantities=_pinned_position_quantities(cursor,api,project,deck,card,draft['botContractId'],ticket.symbol)
            if quantities.get(pinned_add)!=held or positions.get(ticket.symbol)!=sum(quantities.values()):
                raise TradingBoundaryError('paper_contract_constituent_position_mismatch')
        elif action in {"pyramid", "add"} and positions.get(ticket.symbol) != (held if side == "buy" else -held):
            raise TradingBoundaryError("paper_pyramid_broker_position_mismatch")
        if not review:
            _equity(api, ticket, action, positions, account)
            from app.python_models.trading_ticker_lifecycle import require_unreserved_order
            if action=='close':
                require_unreserved_order(cursor,project,api,ticket,account,closing=True)
            risk_budget=(current_selection or {}).get('riskBudgetUsd') or ((current_selection or {}).get('countManagement') or {}).get('baseInvestmentUsd')
            if action in {"pyramid", "add"} and draft.get("botContractId") and (draft.get('strategy')!='frogtrader' or pinned_add):
                from app.python_models.trading_bot_contracts import active_bot_contract, contract_constituent, require_bot_capacity

                target=(draft['constituentId'],) if pinned_add else ()
                contract = active_bot_contract(cursor,project,deck,card,draft['botContractId'],ticket.symbol,*target)
                member=contract_constituent(contract,ticket.symbol,draft.get('constituentId'))
                position = next(row for row in position_rows if row.symbol == ticket.symbol)
                marked=getattr(position,'market_value',None)
                if member and marked is not None:
                    marked=Decimal(str(marked))*held/positions[ticket.symbol]
                require_bot_capacity(contract,account,limit*quantity,marked,weight=member['weight'] if member else 1)
                risk_budget=Decimal(str(account.equity))*contract['capital_percent']*Decimal(str(member['weight'] if member else 1))/100
            if side == "buy" or action == "add":
                _funding(account, limit * quantity)
        retained_evidence = None
        count_management=(current_selection or {}).get('countManagement') or {}
        count_pyramiding=count_management.get('pyramid',True)
        if current_selection and current_selection.get("forecastConfigurations") and not draft["options"]:
            from app.python_models.trading_trade_qualification import RULE

            if (current_selection.get("qualificationRule")==RULE
                    and (count_management.get('exit',True) or count_pyramiding)):
                from app.python_models.adaptive_trade_forecasts import forecast_view, read_adaptive_issued_forecasts

                try:
                    with connection.transaction():
                        observations=read_adaptive_issued_forecasts(cursor,project,deck,card,execution_id,
                                                                   current_selection.get("qualificationRunId"))
                        retained_evidence=forecast_view(current_selection,booked.get("lifecycle_events",[]),observations)["forecastEvidence"]
                        _record_pinned_agreement(cursor,project,deck,current_selection,retained_evidence)
                except (TradingBoundaryError,ValueError,TypeError,KeyError,ArithmeticError,psycopg.Error):
                    retained_evidence=[]
        if action in ('add','pyramid') and count_management.get('exit',True) and retained_evidence:
            from app.python_models.trade_count import confidence_management

            if any(confidence_management(row.get('directionalCount'),held=True,can_manage=True,
                   strategy_allows_add=False,decision_scope=row.get('decisionScope','position'),
                   thresholds=row.get('countThresholds'))=='EXIT' for row in retained_evidence):
                raise TradingBoundaryError('paper_count_exit_has_priority')
        if action=="add" and (frog_trade or count_pyramiding and retained_evidence is not None):
            if draft.get('paperBotRunId'):
                from app.python_models.workbench_bots import paper_rsi_decision

                basis=_pyramid_basis(cursor,project,deck,card,key,entries,closes)
                if basis:
                    native=paper_rsi_decision(cursor,project,deck,ticket.symbol,draft['paperBotRunId'],held=True,add_basis=basis)
                    if native['action']=='PYRAMID':
                        raise TradingBoundaryError('paper_native_pyramid_has_priority')
            count_capacity=max((_forecast_add_quantity(row,entries,closes,limit,
                base_investment=current_selection.get('baseInvestmentUsd'),
                pinned_policy=(current_selection.get('pinnedStrategy') or {}).get('policy')) for row in (retained_evidence or ())
                if not _add_already_requested(entries,row.get('cutoff'))),default=0)
            if quantity>count_capacity:
                raise TradingBoundaryError("paper_add_exceeds_current_investment_count_target")
        if action=='pyramid':
            if count_pyramiding and retained_evidence is not None and _add_already_requested(entries,signal['cutoff']):
                raise TradingBoundaryError('paper_pyramid_already_requested_for_candle')
            adjusted=_native_pyramid_sizing(entries[0].qty,retained_evidence or () if count_pyramiding else (),signal['cutoff'],limit)
            if quantity!=adjusted['quantity']:
                raise TradingBoundaryError('paper_pyramid_quantity_changed_refresh_broker_orders')
        if not review and action in ('add','pyramid'):
            basis=max((Decimal(str(o.filled_avg_price)) for o in entries if o.filled_avg_price is not None),default=limit)
            closed_fills=[o for o in closes if Decimal(str(o.filled_qty or 0))>0]
            require_unreserved_order(cursor,project,api,ticket,account,settings=_portfolio_settings(cursor,project,deck,card),
                                     budget=risk_budget,held=held,reference_price=basis,closed_fills=closed_fills,
                                     realized_before_fees=_realized_before_fees(entries,closed_fills,None) if closed_fills else 0)
        receipt = _send(observer, ticket, client_id, review)
        if receipt["status"] != "rejected":
            events = [{"kind": "broker_order_acknowledged", "action": action, "order": receipt}]
            if exit_strategy is not None:
                events.append({"kind": "exit_signal_observed", "reading": exit_strategy})
            if retained_evidence is not None:
                events.append(dict(kind="forecast_management_evidence",action=action,
                                   quantity=quantity,forecastEvidence=retained_evidence))
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events || %s::jsonb
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper'
                AND status='running' AND idempotency_key=%s""",
                (json.dumps(events, default=str, allow_nan=False), project, deck, card, key))
            connection.commit()
        return receipt


def _realized_before_fees(entries, closes, review):
    filled_closes = [row for row in closes if Decimal(row.filled_qty or 0) > 0]
    if not filled_closes:
        return None
    entry = entries[0]
    average = None
    if len(entries) > 1:
        filled = [row for row in entries if Decimal(row.filled_qty or 0) > 0]
        if not filled or any(row.filled_avg_price is None for row in filled):
            return None
        average = sum(Decimal(row.filled_qty) * Decimal(row.filled_avg_price) for row in filled) / _filled_quantity(filled)
    multipliers = {leg["contract"]: leg["deliverableShares"] for leg in review["legs"]} if review else {}
    entry_legs = entry.legs if _enum(entry.order_class) == "mleg" else [entry]
    basis = {leg.symbol: leg for leg in (entry_legs or [])}
    realized = Decimal(0)
    for close in filled_closes:
        closing_legs = close.legs if _enum(close.order_class) == "mleg" else [close]
        if not closing_legs or {leg.symbol for leg in closing_legs} != set(basis):
            return None
        for leg in closing_legs:
            opened = basis[leg.symbol]
            price = average if average is not None else opened.filled_avg_price
            if not leg.filled_qty or leg.filled_avg_price is None or price is None:
                return None
            direction = 1 if _enum(opened.side) == "buy" else -1
            realized += (Decimal(leg.filled_avg_price) - Decimal(price)) * (
                Decimal(leg.filled_qty) * Decimal(multipliers.get(leg.symbol, 1)) * direction)
    return float(round(realized, 2))


def buy_and_hold_comparison(entry, exit_order, strategy_return):
    """Value the original equity lot using the first and final broker fill references."""
    symbol = entry.get("symbol") or ""
    if (not _EQUITY.fullmatch(symbol) or exit_order.get("symbol") != symbol
            or not entry.get("filledAt") or not exit_order.get("filledAt")):
        return None
    try:
        opened = Decimal(str(entry.get("averageFillPrice")))
        ended = Decimal(str(exit_order.get("averageFillPrice")))
        quantity = Decimal(str(entry.get("filledQuantity")))
        if not all(value.is_finite() and value > 0 for value in (opened, ended, quantity)):
            return None
    except InvalidOperation:
        return None
    hold_return = float(ended / opened - 1)
    return {"mode": "hypothetical_buy_and_hold", "symbol": symbol, "quantity": float(quantity),
            "entryOrderId": entry.get("orderId"), "exitReferenceOrderId": exit_order.get("orderId"),
            "entryAt": entry["filledAt"], "evaluationAt": exit_order["filledAt"],
            "entryPrice": float(opened), "exitReferencePrice": float(ended),
            "benchmarkPnlBeforeFeesUsd": float(round((ended - opened) * quantity, 2)),
            "benchmarkReturnBeforeFees": hold_return, "strategyReturnBeforeFees": strategy_return,
            "activeReturnDifferenceBeforeFees": strategy_return - hold_return if strategy_return is not None else None,
            "basis": "Initial filled quantity valued at the final closing order's broker-reported average fill. "
                     "The benchmark uses only the original lot. Strategy returns use all deployed entry capital."}


def _retain_paper_run(cursor, project, deck, card, symbol, result, closed_at=None):
    card_row = require_evidence_card(cursor, project, deck, card, "trading.get_state")
    entry = result["entry"]
    run_id = str(uuid5(NAMESPACE_URL, f"alpaca-paper/{project}/{deck}/{card}/{entry['orderId']}"))
    provenance = {"runtime": "alpaca_paper", "entryOrderId": entry["orderId"]}
    dimensions = {"provider": "Alpaca"}
    selection = result.get("executedPlan")
    if not selection:
        dimensions.update(planId=result["planId"], revision=result["revision"])
    if result.get("executionSource"):
        provenance["hermes"] = result["executionSource"]
    dimensions.update({key: result[key] for key in ("staleDataSeconds", "policyHash") if result.get(key)})
    events = ([{"kind": "broker_settled", **{key: result[key] for key in ("entry", "additions", "closes")}}]
              if closed_at else [{"kind": "broker_order_acknowledged", "action": "open", "order": entry}])
    if result.get("entryStrategy"):
        events.append({"kind": "entry_signal_observed", "reading": result["entryStrategy"]})
    linked = selection and selection.get("runId") and selection.get("attemptId")
    broker = (entry["orderId"], entry["submittedAt"], entry["symbol"] or selection["instrument"], entry["side"] or selection["side"],
              entry["quantity"], entry["limitPrice"]) if linked else (None,) * 6
    snapshot = {key: value for key, value in result.items() if key not in {"executedPlan", "entry", "additions", "closes"}}
    if selection and not linked and not closed_at:
        events[0]["entryTerms"] = selection
    cursor.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
        (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,
         symbols,source_execution,data_provenance,lifecycle_events,snapshot,finished_at,
         workflow_id,quant_evaluation_id,broker_order_id,broker_submitted_at,broker_instrument,
         broker_side,broker_quantity,broker_limit_price)
        VALUES (%s,%s,%s,%s,%s,%s,'broker_paper',%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s,
                %s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (lifecycle_run_id) DO UPDATE SET
          status=EXCLUDED.status, snapshot=EXCLUDED.snapshot, finished_at=EXCLUDED.finished_at,
          lifecycle_events=trading_lifecycle_runs.lifecycle_events || EXCLUDED.lifecycle_events
        WHERE trading_lifecycle_runs.status='running' AND EXCLUDED.status='completed'""",
        (run_id, project, deck, card, card_row["current_revision_id"], entry["clientOrderId"],
         "completed" if closed_at else "running", json.dumps([symbol]), json.dumps(provenance), json.dumps(dimensions),
         json.dumps(events, default=str), json.dumps(snapshot, default=str) if closed_at else None, closed_at,
         selection["runId"] if linked else None, selection["attemptId"] if linked else None, *broker))
    return run_id


def _record_confirmed_fills(cursor, project, deck, card, key, orders):
    for order in orders:
        if not order.filled_qty or Decimal(order.filled_qty) <= 0:
            continue
        event = {"kind": "broker_fill_observed", "order": _receipt(order)}
        cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs
            SET lifecycle_events=lifecycle_events || %s::jsonb
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s
              AND mode='broker_paper' AND status='running' AND NOT EXISTS (
                SELECT 1 FROM jsonb_array_elements(lifecycle_events) AS e
                WHERE e->>'kind'='broker_fill_observed' AND e->'order'->>'orderId'=%s
                  AND (e->'order'->>'filledQuantity')::numeric=%s)""",
            (json.dumps([event], default=str), project, deck, card, key, str(order.id), Decimal(order.filled_qty)))


def _record_pinned_agreement(cursor, project, deck, selection, groups):
    from math import log
    from app.python_models.volatility_count import volatility_vote

    model_recipes=selection.get('pinnedVolatilityRecipes')
    if not model_recipes or selection['pinnedStrategy']['policy']['target']!='agreement_double':
        return
    for group in groups:
        cutoff=group.get('cutoff')
        if not cutoff: continue
        cursor.execute("""SELECT DISTINCT ON (payload->>'component') payload FROM ag_catalog.trading_forecasts
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND payload->>'kind'='workbench'
              AND payload->>'symbol'=%s AND payload->>'timeframe'='1Day' AND payload->>'horizon'='1'
              AND payload->>'status'='complete' AND payload->>'evidenceMode'='issued'
              AND payload->>'component'=ANY(%s) AND payload->>'cutoff'=%s
            ORDER BY payload->>'component', created_at DESC""",
            (project,deck,selection['pinnedQuantCardId'],selection['instrument'],list(model_recipes),cutoff))
        votes={}; histories={}
        for item in cursor.fetchall():
            result=item['payload']; model=result['component']
            if result['modelRecipe']!=model_recipes[model]: continue
            history=result['history'][-41:]
            mean=result['native']['detail'].get('meanPercentReturn',0)/100
            recent=[(log(new['close']/old['close'])-mean)**2 for old,new in zip(history,history[1:])]
            predicted=result['native']['detail']['stepVariance'][0]
            if len(recent)==40:
                votes[model]=volatility_vote(recent,predicted)['vote']
                histories[model]=history
        group['pinnedVolatilityAgreement']=(all(v==1 for v in votes.values()) if len(votes)==2
                                             and list(histories.values())[0]==list(histories.values())[1] else None)


def _forecast_add_sizing(evidence, entries, closes, execution_price=None, *, base_investment=None,pinned_policy=None):
    from app.python_models.trade_count import COUNT_PROJECTION, investment_addition

    if evidence.get('countProjection') != COUNT_PROJECTION:
        return {'quantity':0}
    sizing=evidence.get('investmentCount')
    pyramid_rule=evidence.get('countThresholds',{}).get('pyramid',{})
    threshold=pyramid_rule.get('value')
    if sizing is None or threshold is None or pyramid_rule.get('status') not in ('calibrated','manual','raw'):
        return {'quantity':0}
    if not entries or _enum(entries[0].status) not in _TERMINAL:
        return {'quantity':0}
    if pinned_policy:
        if not entries[0].filled_qty or not entries[0].filled_avg_price or pyramid_rule['status']!='raw':
            return {'quantity':0}
        base_investment=Decimal(entries[0].filled_qty)*Decimal(entries[0].filled_avg_price)
    if not base_investment or base_investment<=0:
        return {'quantity':0}
    filled = _filled_quantity(entries)
    held = filled-_filled_quantity(closes)
    if held<=0 or filled<=0 or not entries[0].filled_qty:
        return {'quantity':0}
    filled_entries = [row for row in entries if row.filled_qty and Decimal(row.filled_qty)>0]
    price = execution_price if execution_price is not None else evidence.get('referencePrice')
    if price is None or any(row.filled_avg_price is None for row in filled_entries):
        return {'quantity':0}
    price = Decimal(str(price))
    if not price.is_finite() or price<=0:
        return {'quantity':0}
    # Use the execution ledger's average-cost convention for the remaining position.
    notional = sum(Decimal(row.filled_qty)*Decimal(row.filled_avg_price) for row in filled_entries)
    invested = notional*held/filled
    pending = Decimal(0)
    for row in entries[1:]:
        if _enum(row.status) not in _TERMINAL:
            remaining = max(Decimal(0),Decimal(row.qty or 0)-Decimal(row.filled_qty or 0))
            if remaining and row.limit_price is None:
                return {'quantity':0}
            pending += remaining*Decimal(row.limit_price or 0)
    directional=evidence.get('directionalCount')
    if pinned_policy:
        if pinned_policy.get('kronos')=='K1': sizing=directional
        if sizing is None: return {'quantity':0}
        strength=pinned_policy.get('pyramid_strength',1.)
        if pinned_policy['target']=='agreement_double' and evidence.get('pinnedVolatilityAgreement') is True:
            strength*=pinned_policy.get('agreement_multiplier',2.)
    else:
        strength=1
    target,additional = investment_addition(base_investment,invested,pending,directional,sizing*strength)
    if sizing<threshold:
        additional=Decimal(0)
    return dict(quantity=floor(additional/price),targetInvestmentUsd=float(target),additionalInvestmentUsd=float(additional))


def _forecast_add_quantity(evidence, entries, closes, execution_price=None, *, base_investment=None,pinned_policy=None):
    return _forecast_add_sizing(evidence,entries,closes,execution_price,base_investment=base_investment,
                                pinned_policy=pinned_policy)['quantity']


def _native_pyramid_sizing(quantity, evidence, cutoff, limit=None):
    from app.python_models.trade_count import COUNT_PROJECTION, confidence_quantity, timestamp

    current=next((row for row in evidence if row.get('countProjection')==COUNT_PROJECTION
                  and row.get('cutoff') and timestamp(row['cutoff'])==timestamp(cutoff)),{})
    return confidence_quantity(int(quantity),None,current.get('investmentCount'),current.get('participating',0),'buy',
                               directional_count=current.get('directionalCount'),reference_price=float(limit) if limit else None)


def _add_already_requested(entries, cutoff):
    from app.python_models.trade_count import timestamp

    return bool(cutoff and any(timestamp(order.submitted_at.isoformat())>=timestamp(cutoff)
                for order in entries[1:] if getattr(order,'submitted_at',None) and _enum(order.status)!='rejected'))


def _count_inventory(events, entries, closes):
    """Own only acknowledged Count additions. Opening and native pyramid fills never enter this ledger."""
    from collections import deque
    identified = set()
    for event, next_event in zip(events, events[1:]):
        if (event.get('kind')=='broker_order_acknowledged' and event.get('action')=='add'
                and next_event.get('kind')=='forecast_management_evidence' and next_event.get('action')=='add'
                and next_event.get('forecastEvidence')):
            identified.add(str(event['order']['orderId']))
    lots = deque()
    for fill in sorted((r for r in [*entries[1:],*closes] if Decimal(r.filled_qty or 0)>0),
                       key=lambda r:r.filled_at or r.submitted_at):
        qty = Decimal(fill.filled_qty)
        if fill in closes:
            while qty and lots:
                used = min(qty,lots[0][0])
                lots[0][0] -= used
                qty -= used
                if not lots[0][0]:
                    lots.popleft()
        elif str(fill.id) in identified and fill.filled_avg_price:
            lots.append([qty,Decimal(fill.filled_avg_price)])
    return sum((n for n,_ in lots),Decimal(0)),sum((n*p for n,p in lots),Decimal(0))


def _paper_harvest(symbol, side, quantity, basis, settings, now):
    from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
    from app.python_models.count_harvest import market_memory, harvest_decision
    from app.python_models.forecast_workbench import series
    from app.python_models.trading_option_quotes import quote_time_preflight
    from zoneinfo import ZoneInfo

    local=now.astimezone(ZoneInfo('America/New_York'))
    cutoff=local.replace(minute=local.minute//5*5,second=0,microsecond=0).isoformat()
    daily,weekly,hourly,bars=[series(symbol,frame,cutoff,count=count)['rows']
        for frame,count in (('1Day',40),('1Week',10),('1Hour',32),('5Min',80))]
    # Use the same completed daily observations as the chart, including a just-completed session.
    current=[b for b in bars if datetime.fromisoformat(b['availableAfter']).astimezone(local.tzinfo).date()==local.date()]
    from app.python_models.trading_chart_context import _read_liquidity_source
    memory=market_memory(daily,weekly,hourly,[],cutoff)
    if memory.get('measurementStart'):
        tape=_read_liquidity_source(symbol,'iex',memory['measurementStart'],cutoff)
        memory=market_memory(daily,weekly,hourly,tape.get('rows',[]),cutoff)
        if not memory.get('lastObservation') or datetime.fromisoformat(memory['lastObservation'])!=datetime.fromisoformat(cutoff):
            return dict(marketMemory=memory,triggered=False,status='unavailable',
                        reason=tape.get('reason') or 'Incomplete five-minute Market Memory at the decision cutoff.')
    result=dict(marketMemory=memory,triggered=False,status='unavailable')
    if memory['status']!='available' or not current or datetime.fromisoformat(current[-1]['availableAfter'])!=datetime.fromisoformat(cutoff):
        return result
    quote=get_market_snapshot(AlpacaInstrumentRef(symbol))
    check=quote_time_preflight(symbol,quote.quoteObservedAt,settings['staleDataSeconds'])
    bid,ask=quote.latestQuoteBid,quote.latestQuoteAsk
    if check['status']!='within_policy' or bid is None or ask is None or not 0<bid<=ask:
        return dict(result,reason=check['reason'])
    mark=float(bid if side>0 else ask)
    decision=harvest_decision(memory,side,mark,mark,quantity,basis,Decimal(str(settings.get('feeBps',0)))/10000)
    return dict(result,**decision) | dict(status='observed',quoteObservedAt=quote.quoteObservedAt,
        action='REDUCE' if decision['triggered'] else 'STAY', quantity=int(quantity) if decision['triggered'] else 0)


def _retain_harvest_contact(cursor, project, deck, card, execution_id, harvest, entries, closes):
    """Record the first qualified observation per inventory and cutoff. Never replay it as a fresh quote."""
    identity=dict(kind='harvest_contact',cutoff=harvest['structuralAsOf'],
                  fills=sorted((str(r.id),str(r.filled_qty)) for r in [*entries,*closes] if Decimal(r.filled_qty or 0)>0))
    event=dict(identity,**{k:harvest[k] for k in ('quoteObservedAt','observedExtreme','boundary','quantity',
                                                'zones','atr','estimatedNetAtDecision')})
    cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events || %s::jsonb
        WHERE project_id=%s AND deck_id=%s AND card_id=%s AND lifecycle_run_id=%s
        AND mode='broker_paper' AND status='running' AND NOT lifecycle_events @> %s::jsonb""",
        (json.dumps([event],default=str,allow_nan=False),project,deck,card,execution_id,json.dumps([identity])))


def read_portfolio_order(project, deck, card, plan_id=None, revision=None, *, observer=None, execution_id=None,
                         advance_forecasts=False):
    from app.python_models.trading_trade_qualification import RULE
    scope = _scope(project, deck, card)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        if execution_id:
            booked = _executed_trade(cursor, project, deck, card, execution_id)
            key, selection = booked["idempotency_key"], booked["selection"]
            if selection:
                terms, review = _current_terms(project, deck, card, selection)
            else:
                plan_id, revision = booked.get("planId"), booked.get("revision")
        else:
            key, selection = _plan_key(scope, plan_id, revision), None
    api = (observer or _observer()).broker.api
    entries, closes = _booked_orders(api, key)
    entry = entries[0] if entries else None

    if entry is None:
        return {"mode": "paper", "status": "not_found", "entry": None, "closes": [], "paperBot": None}
    remaining = _filled_quantity(entries) - _filled_quantity(closes)
    adaptive=None
    observations=[]
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _record_confirmed_fills(cursor, project, deck, card, key, [*entries, *closes])
        if selection is None:
            plan, _ = _historical_plan(cursor, project, deck, card, plan_id, revision)
            terms = plan["draft"]
            review = _review_for_plan(project, deck, card, terms)
        if terms.get("paperBotRunId"):
            from app.python_models.workbench_bots import paper_rsi_decision
            held = remaining > 0
            basis = _pyramid_basis(cursor, project, deck, card, key, entries, closes) if held else None
            try:
                bot_reading = paper_rsi_decision(cursor, project, deck, terms["symbol"],
                                                terms["paperBotRunId"], held=held, add_basis=basis)
            except (TradingBoundaryError, ValueError) as error:
                bot_reading = {"action": None, "status": "error", "diagnostic": str(error), "reason": str(error)}
        else:
            bot_reading = None
        forecasts = []
        forecast_evidence = []
        forecast_chart = None
        count_enabled=bool(execution_id and selection and selection.get("qualificationRule")==RULE
                           and not terms.get("options"))
        if execution_id and selection and selection.get("forecastConfigurations"):
            from app.python_models.trading_workbench_runs import (
                operating_forecast_summary, qualified_forward_chart, read_operating_forecasts,
            )

            if count_enabled:
                from app.python_models.adaptive_trade_forecasts import read_adaptive_issued_forecasts

                observations=read_adaptive_issued_forecasts(cursor,project,deck,card,execution_id,selection.get("qualificationRunId"))
            else:
                observations = read_operating_forecasts(cursor, project, deck, card, execution_id, native=True)
                forecasts = [operating_forecast_summary(row) for row in observations]
                forecast_chart = qualified_forward_chart(selection["forecastConfigurations"],observations)
    if count_enabled:
        from app.python_models.adaptive_trade_forecasts import adapt_trade_forecasts, forecast_view
        from app.python_models.trading_workbench_runs import qualified_forward_chart

        try:
            adaptive=adapt_trade_forecasts(project,deck,card,execution_id,booked,observations,
                                           validate=advance_forecasts and remaining>0)
        except (TradingBoundaryError,ValueError,OSError,KeyError,TypeError,psycopg.Error) as error:
            adaptive=forecast_view(selection,booked.get("lifecycle_events",[]),observations)
            adaptive["validationUnavailable"]=str(error)
        forecast_evidence=adaptive["forecastEvidence"]
    management_status = ("broker_position_mismatch" if remaining < 0 else "open" if remaining > 0
                         else "closed" if _filled_quantity(entries) > 0 else "no_fill")
    if remaining > 0:
        positions = _position_quantities(api)
        entry_legs = entry.legs if _enum(entry.order_class) == "mleg" else [entry]
        inventory_matches = bool(entry_legs) and all(
            positions.get(leg.symbol, 0) == remaining * Decimal(leg.qty) / Decimal(entry.qty) * (
                1 if _enum(leg.side) == "buy" else -1)
            for leg in entry_legs)
        if selection and selection.get('constituentId'):
            try:
                with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
                    quantities=_pinned_position_quantities(cursor,api,project,deck,card,selection['botContractId'],selection['instrument'])
                inventory_matches=(quantities.get(selection['constituentId'])==remaining and
                                   positions.get(selection['instrument'])==sum(quantities.values()))
            except TradingBoundaryError:
                inventory_matches=False
        if not inventory_matches:
            management_status = "broker_position_mismatch"
        elif _enum(entry.order_class) == "bracket" and any(_enum(order.status) not in _TERMINAL for order in closes):
            management_status = "broker_protection_active"
        elif review:
            from zoneinfo import ZoneInfo
            if date.fromisoformat(review["expiry"]) < datetime.now(ZoneInfo("America/New_York")).date():
                management_status = "expiry_requires_broker_review"
    can_close = management_status == "open" and all(_enum(order.status) in _TERMINAL for order in [*entries, *closes])
    native_pyramid=bool(can_close and bot_reading and bot_reading['action']=='PYRAMID')
    native_size=None
    if adaptive is not None:
        from app.python_models.trading_workbench_runs import (
            operating_forecast_summary,qualified_forward_chart,read_operating_forecasts,refresh_active_trade_models,
        )

        observations=adaptive.get("_observations",observations)
        if (advance_forecasts and remaining>0 and management_status!="broker_position_mismatch"
                and adaptive['eligible']):
            position=dict(adaptiveForecasts=adaptive,executedPlan=selection,openQuantity=float(remaining),
                          lifecycleStatus="FILLED" if _enum(entry.status)=="filled" else "PARTIAL_FILL",
                          managementStatus=management_status)
            try:
                attempted,errors=refresh_active_trade_models(project,deck,card,execution_id,position,observations)
                if attempted or errors:
                    with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
                        booked=_executed_trade(cursor,project,deck,card,execution_id)
                        observations=read_operating_forecasts(cursor,project,deck,card,execution_id,native=True)
                    adaptive=adapt_trade_forecasts(project,deck,card,execution_id,booked,observations)
            except (TradingBoundaryError,ValueError,OSError,psycopg.Error) as error:
                adaptive["refreshUnavailable"]=str(error)
        observations=adaptive.pop("_observations",observations)
        forecast_evidence=adaptive["forecastEvidence"]
        eligible_ids={item["configurationId"] for item in adaptive["eligible"]}
        available=set(adaptive["availableForecastIds"])
        current=[row for row in observations if row["configurationId"] in eligible_ids and row["forecastId"] in available]
        forecasts=[operating_forecast_summary(row) for row in current]
        forecast_chart=qualified_forward_chart(adaptive["eligible"],current,forecast_evidence,adaptive["members"])
    if count_enabled:
        from app.python_models.trade_count import confidence_management, count_diagnostics
        count_management=selection.get('countManagement') or {}
        count_pyramiding=count_management.get('pyramid',True)
        if selection.get('pinnedStrategy'):
            with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
                _record_pinned_agreement(cursor,project,deck,selection,forecast_evidence)
        for horizon in forecast_evidence:
            if can_close and count_pyramiding and not native_pyramid and not _add_already_requested(entries,horizon.get('cutoff')):
                horizon['pyramidSizing']=_forecast_add_sizing(horizon,entries,closes,
                    base_investment=selection.get('baseInvestmentUsd'),pinned_policy=(selection.get('pinnedStrategy') or {}).get('policy'))
            horizon['pyramidQuantity']=horizon.get('pyramidSizing',{}).get('quantity',0)
            horizon["management"]=confidence_management(horizon.get("directionalCount"),held=remaining>0,can_manage=can_close,
                strategy_allows_add=horizon["pyramidQuantity"]>0,decision_scope=horizon.get("decisionScope","position"),
                investment_count=horizon.get("investmentCount"),thresholds=horizon.get("countThresholds"),
                exits_enabled=count_management.get('exit',True))
        if adaptive is not None and not advance_forecasts:
            adaptive["countDiagnostics"] = count_diagnostics(
                adaptive["countHistory"], adaptive["validations"], forecast_evidence, selection["side"])
    if native_pyramid:
        economic=forecast_evidence if count_enabled and count_pyramiding else ()
        native_size=_native_pyramid_sizing(entry.qty,economic,bot_reading['cutoff'],entry.filled_avg_price)
    count_exit_ready=any(row.get('management')=='EXIT' for row in forecast_evidence)
    harvest=None
    if (count_enabled and can_close and not count_exit_ready and count_management.get('exit',True)
            and (bot_reading or {}).get('action')!='SELL'):
        try:
            quantity,basis=_count_inventory(booked.get('lifecycle_events') or [],entries,closes)
            if 0<quantity<=remaining and quantity==int(quantity):
                from app.python_models.trading_portfolio_plans import _portfolio_settings
                with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
                    settings=_portfolio_settings(cursor,project,deck,card)
                harvest=_paper_harvest(entry.symbol,1 if _enum(entry.side)=='buy' else -1,
                                       quantity,basis,settings,datetime.now(timezone.utc))
        except (ValueError,RuntimeError,KeyError,TypeError,ArithmeticError,OSError,psycopg.Error,TradingBoundaryError) as error:
            harvest=dict(status='unavailable',triggered=False,reason=str(error))
    if harvest and harvest['triggered']:
        count_exit_ready=True
        if advance_forecasts:
            with connect_postgres() as connection,connection.cursor(row_factory=dict_row) as cursor:
                _retain_harvest_contact(cursor,project,deck,card,execution_id,harvest,entries,closes)
        for horizon in forecast_evidence:
            horizon.update(management='REDUCE',harvestQuantity=harvest['quantity'],pyramidQuantity=0)
    next_add = (_pyramid_request(key,bot_reading['cutoff']) if not count_exit_ready and native_size and native_size['quantity']
                and (not count_enabled or not count_pyramiding or not _add_already_requested(entries,bot_reading['cutoff'])) else None)
    status = _enum(entry.status)
    if management_status == "closed":
        lifecycle = "CLOSED"
    elif status == "filled":
        lifecycle = "FILLED"
    elif remaining > 0:
        lifecycle = "PARTIAL_FILL"
    elif status in {"expired", "rejected"}:
        lifecycle = status.upper()
    elif status in {"canceled", "cancelled", "replaced", "done_for_day"}:
        lifecycle = "CANCELED"
    else:
        lifecycle = "PENDING"
    result = {"mode": "paper", "status": status, "lifecycleStatus": lifecycle, "entry": _receipt(entry),
            "assetClass": "option" if terms.get("options") else "equity",
            "additions": [_receipt(row) for row in entries[1:]],
            "closes": [_receipt(row) for row in closes], "openQuantity": float(remaining),
            "managementStatus": management_status,
            **({'harvest':harvest} if harvest else {}),
            "paperBot": bot_reading if management_status != "closed" else None,
            "operationalForecasts": forecasts, "forecastEvidence": forecast_evidence,
            "qualifiedForwardChart": forecast_chart,
            **({"adaptiveForecasts": adaptive} if adaptive is not None else {}),
            "nextCloseRequestId": _close_request(key, len(closes)) if can_close else None,
            "nextPyramidRequestId": next_add,
            "nativePyramidSizing":native_size,
            "nextAddRequestId": (_bot_add_request(key, len(entries), len(closes))
                                 if can_close and not count_exit_ready and not native_pyramid and selection and terms.get("options") is False
                                 and (any(row.get("pyramidQuantity",0)>0 for row in forecast_evidence) if count_enabled and count_pyramiding
                                      else selection.get("strategy")!="frogtrader"
                                      and selection.get("botContractId") and _enum(entry.side)=="buy")
                                 else None),
            "realizedPnlBeforeFeesUsd": _realized_before_fees(entries, closes, review),
            "executionId": execution_id,
            "legacyExitLevels": ({key: selection[key] for key in ("stopPrice", "takeProfitPrice") if key in selection}
                                 if selection and "exitLevels" not in selection else {}),
            **({"executedPlan": selection} if selection else
               {"planId": plan_id, "revision": revision}),
            "quoteReference": review["reference"] if review else None,
            "sourceRefs": terms.get("sourceRefs", []), "entryThesis": terms.get("thesis")}
    if _enum(getattr(entry,'asset_class',None))=='us_equity' and remaining>0:
        result['observedProtection']=_observed_stops(entry,closes,remaining)
    settled = [row for row in closes if Decimal(row.filled_qty or 0) > 0]
    if (management_status == "closed" and entry.filled_at and settled
            and all(row.filled_at for row in settled)
            and all(_enum(row.status) in _TERMINAL for row in [*entries, *closes])):
        result["closedAt"] = max(row.filled_at for row in settled)
        result["holdingSeconds"] = (result["closedAt"] - entry.filled_at).total_seconds()
        filled_entries = [row for row in entries if Decimal(row.filled_qty or 0) > 0]
        if (not review and _enum(entry.side) == "buy"
                and all(row.filled_avg_price is not None for row in filled_entries)):
            deployed = sum(Decimal(row.filled_qty) * Decimal(row.filled_avg_price) for row in filled_entries)
            if deployed > 0:
                result["capitalDeployedUsd"] = float(deployed)
                if result["realizedPnlBeforeFeesUsd"] is not None:
                    result["realizedReturnBeforeFees"] = float(Decimal(str(result["realizedPnlBeforeFeesUsd"])) / deployed)
        if not review:
            comparison = buy_and_hold_comparison(result["entry"], _receipt(max(settled, key=lambda row: row.filled_at)),
                                                 result.get("realizedReturnBeforeFees"))
            if comparison is not None:
                result["buyAndHold"] = comparison
        with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
            result["closedTradeId"] = _retain_paper_run(cursor, project, deck, card, terms["symbol"],
                                                        result, result["closedAt"])
            connection.commit()
    elif management_status == 'no_fill' and result['status'] in {'canceled', 'cancelled', 'expired', 'rejected'}:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            event = {"kind": "broker_entry_terminal", "order": result["entry"]}
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',
                error_code=%s, finished_at=now(), lifecycle_events=lifecycle_events || %s::jsonb
                WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND idempotency_key=%s AND mode='broker_paper' AND status='running'""",
                (f"entry_{result['status']}_without_fill", json.dumps([event], default=str), project, deck, card, key))
    return result


def manage_execution(project, deck, card, execution_id, quantity, limit_price, request_id, *, time_in_force="day"):
    return submit_portfolio_order(project, deck, card, None, None, "close", quantity, str(limit_price), request_id,
                                  execution_id=execution_id, time_in_force=time_in_force)


def add_bot_execution(project, deck, card, execution_id, quantity, limit_price, request_id):
    return submit_portfolio_order(project, deck, card, None, None, "add", quantity, str(limit_price), request_id,
                                  execution_id=execution_id)


def reconcile_paper_closures(project, deck, card):
    if not paper_order_enabled(project):
        return []
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT lifecycle_run_id, workflow_id, data_provenance,
            lifecycle_events @> '[{"kind":"broker_order_acknowledged","action":"open","entryTerms":{}}]'::jsonb AS has_entry
            FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper' AND status='running'
            ORDER BY started_at DESC LIMIT 10""", (project, deck, card))
        open_runs = cursor.fetchall()
    closed = []
    for row in open_runs:
        data = row['data_provenance']
        try:
            receipt = (read_portfolio_order(project, deck, card, execution_id=str(row['lifecycle_run_id']))
                       if row['workflow_id'] or row.get('has_entry') or data.get('executedPlan') else
                       read_portfolio_order(project, deck, card, data['planId'], data['revision']))
        except (TradingBoundaryError, APIError, OSError):
            continue
        if receipt.get('closedTradeId'):
            closed.append(receipt['closedTradeId'])
    return closed
