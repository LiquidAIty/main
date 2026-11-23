# Entity: Trading
# Relationship: Submits authenticated current-run instructions through LumiBot, retains the submitted plan with its Alpaca receipt, and reconciles the resulting position.

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from math import gcd
import json
import os
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from alpaca.common.exceptions import APIError
from alpaca.trading.requests import GetOrdersRequest, GetOrderByIdRequest, LimitOrderRequest, OptionLegRequest
from psycopg.rows import dict_row

from app.python_models.postgres import connect_postgres
from app.python_models.trading_broker_observation import _resolve_paper_observer
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_evidence import require_evidence_card
from app.python_models.trading_portfolio_plans import _exact_plan, _portfolio_settings, _review_for_plan
from app.python_models.trading_option_quotes import option_quote_preflight

_EQUITY = re.compile(r"[A-Z][A-Z0-9.]{0,14}")
_TERMINAL = {"filled", "rejected", "canceled", "cancelled", "expired", "replaced", "done_for_day"}


@dataclass(frozen=True)
class Ticket:
    symbol: str
    quantity: int
    side: str
    limit: Decimal
    duration: str = "day"
    legs: tuple[tuple[str, int, str], ...] = ()
    protection: tuple[Decimal, Decimal] | None = None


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


def _execution_key(scope, attempt):
    return "liq-run-" + uuid5(NAMESPACE_URL, f"{scope}/{attempt}").hex[:22]


def _close_request(key, count):
    return str(uuid5(NAMESPACE_URL, f"{key}/close/{count}"))

def _pyramid_request(key, cutoff):
    return str(uuid5(NAMESPACE_URL, f"{key}/pyramid/{cutoff}"))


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
    return {
        "mode": "paper", "orderId": str(order.id), "clientOrderId": order.client_order_id,
        "symbol": order.symbol, "side": _enum(order.side), "positionIntent": _enum(getattr(order, "position_intent", None)),
        "quantity": int(Decimal(order.qty)), "limitPrice": order.limit_price, "status": _enum(order.status),
        "orderType": _enum(order.type), "timeInForce": _enum(order.time_in_force),
        "stopPrice": getattr(order, "stop_price", None),
        "filledQuantity": float(order.filled_qty or 0), "averageFillPrice": order.filled_avg_price,
        "submittedAt": order.submitted_at, "filledAt": order.filled_at,
        "legs": [_receipt(leg) for leg in (order.legs or [])],
    }


def _assert_ticket(order, ticket):
    if (Decimal(order.qty) != ticket.quantity or Decimal(order.limit_price) != ticket.limit
            or _enum(order.time_in_force) != ticket.duration or _enum(order.type) != "limit"):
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


def _recent(api, status, *, limit=500):
    orders = api.get_orders(GetOrdersRequest(status=status, nested=True, limit=limit))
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
    elif purpose == "pyramid":
        if held <= 0 or ticket.side != "buy":
            raise TradingBoundaryError("paper_order_position_quantity_unavailable")
    elif held:
        raise TradingBoundaryError("paper_order_position_already_open")
    if purpose == "short" and not (asset.shortable and account.shorting_enabled):
        raise TradingBoundaryError("paper_order_short_unavailable")


def _transmit(observer, ticket, client_id, review=None):
    # Single orders use the installed LumiBot broker's native submit and its
    # published custom_params seam for a stable Alpaca client order ID.
    from lumibot.entities import Asset

    api = observer.broker.api
    if not ticket.legs:
        params = {"client_order_id": client_id}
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
                raise TradingBoundaryError(f"paper_order_broker_rejected:{_status(error)}") from None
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


def submit_opening_order(project_id, deck_id, card_id, symbol, quantity, limit_price, request_id, *, observer=None):
    _scope(project_id, deck_id, card_id)
    symbol = symbol.strip().upper()
    if not _EQUITY.fullmatch(symbol) or type(quantity) is not int or quantity < 1:
        raise TradingBoundaryError("paper_order_invalid_equity_quantity")
    ticket = Ticket(symbol, quantity, "buy", _price(limit_price), "opg")
    if ticket.limit < 0:
        raise TradingBoundaryError("paper_order_invalid_limit_price")
    client_id = _legacy_id(project_id, deck_id, card_id, request_id)
    observer = observer or _observer()
    api = observer.broker.api
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_evidence_card(cursor, project_id, deck_id, card_id, "trading.get_state")
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project_id}",))
        existing = _lookup(api, client_id)
        if existing is not None:
            _assert_ticket(existing, ticket)
            return _receipt(existing)
        account = _account(api)
        _equity(api, ticket, "open", _position_quantities(api), account)
        if any(symbol in _symbols(row) for row in _recent(api, "open")):
            raise TradingBoundaryError("paper_order_already_pending")
        _funding(account, ticket.limit * quantity)
        return _send(observer, ticket, client_id)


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
    orders = _recent(api, "all")
    additions = [row for row in orders if (row.client_order_id or "").startswith(key + "p")]
    closes = [*managed, *(row for row in orders if (row.client_order_id or "").startswith(key + "-"))]
    return [entry, *additions], closes


def _executed_trade(cursor, project, deck, card, execution_id):
    try:
        execution_id = str(UUID(execution_id))
    except (ValueError, TypeError, AttributeError):
        raise TradingBoundaryError("paper_execution_identity_invalid") from None
    cursor.execute("""SELECT idempotency_key, workflow_id, quant_evaluation_id, data_provenance->'executedPlan' AS selection,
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
            "stopPrice": selection.get("stopPrice"), "takeProfitPrice": selection.get("takeProfitPrice"),
            "paperBotRunId": selection.get("workbenchRunId"), "thesis": selection["thesis"],
            "sourceRefs": selection["sourceReferences"]}, review


def _filled_quantity(orders):
    return sum((Decimal(row.filled_qty or 0) for row in orders), Decimal(0))


def _closeable(entries, closes):
    if not entries or _filled_quantity(entries) <= 0:
        raise TradingBoundaryError("paper_order_plan_has_no_confirmed_entry")
    if any(_enum(row.status) not in _TERMINAL for row in [*entries, *closes]):
        raise TradingBoundaryError("paper_order_already_pending")
    return _filled_quantity(entries) - _filled_quantity(closes)


def _pyramid_basis(cursor, project, deck, card, key, entries, closes):
    if not entries or closes or _enum(entries[0].order_class) != "simple":
        return None, None
    filled = [order for order in entries if Decimal(order.filled_qty or 0) > 0]
    if not filled or any(order.filled_at is None or order.filled_avg_price is None for order in filled):
        return None, None
    cursor.execute("""SELECT r.data_provenance, r.lifecycle_events, a.risk_budget_usd,
          a.content->'roundTripCostUsd' AS cost, p.proposal->>'horizon_end' AS expires_at
        FROM ag_catalog.trading_lifecycle_runs r
        LEFT JOIN ag_catalog.trading_assessments a ON a.project_id=r.project_id AND a.deck_id=r.deck_id
          AND a.workflow_id=r.workflow_id AND a.assessment_id=r.quant_evaluation_id
        LEFT JOIN ag_catalog.trading_proposals p ON p.project_id=a.project_id AND p.deck_id=a.deck_id
          AND p.workflow_id=a.workflow_id AND p.proposal_id=a.selected_contribution_id
        WHERE r.project_id=%s AND r.deck_id=%s AND r.card_id=%s AND r.idempotency_key=%s
          AND r.mode='broker_paper' AND r.status='running'""", (project, deck, card, key))
    row = cursor.fetchone()
    saved = (row or {}).get("data_provenance") or {}
    bounds = saved.get("selectionBounds")
    reading = next((event["reading"] for event in (row or {}).get("lifecycle_events", [])
                    if event.get("kind") == "entry_signal_observed"), saved.get("entryCount"))
    if (row or {}).get("risk_budget_usd") is not None:
        bounds = {"maximumLossUsd": float(row["risk_budget_usd"]), "expiresAt": row["expires_at"],
                  "policyHash": saved.get("policyHash"), "roundTripCostUsd": row["cost"] or 0}
    volatility = (reading or {}).get("volatilityUnit")
    if not bounds or not volatility:
        return None, None
    latest = max(filled, key=lambda order: order.filled_at)
    return (float(latest.filled_avg_price), len(filled), volatility), bounds


def _check_selection_capital(settings, selection, account, position_rows, open_orders, *, required_cash, exposure):
    from app.python_models.portfolio_policy import allocation_view, pending_entry_capital
    from app.python_models.trading_broker_observation import _optional_number, _public_order, _public_position

    broker = {"connection": {"status": "available"},
              "account": {key: _optional_number(getattr(account, field, None)) for key, field in
                          (("portfolioValueUsd", "equity"), ("cashUsd", "cash"), ("buyingPowerUsd", "buying_power"))},
              "positions": [_public_position(row) for row in position_rows],
              "orders": [_public_order(row) for row in open_orders]}
    portfolio = allocation_view(settings.get("allocationPolicy"), broker, reserved_capital=pending_entry_capital(broker))
    cash, capital = portfolio.get("availableUnreservedCashUsd"), broker["account"]["portfolioValueUsd"]
    if cash is None or required_cash > cash:
        raise TradingBoundaryError("quant_selection_unreserved_capital_unavailable")
    for cap, amount in (("maximumPositionLossPercent", selection["maximumLossUsd"]),
                        ("maximumPositionWeightPercent", exposure)):
        maximum = portfolio["policy"].get(cap)
        if maximum is not None and (capital is None or amount > capital * maximum / 100):
            raise TradingBoundaryError("quant_selection_saved_position_limit_exceeded")


def submit_portfolio_order(project, deck, card, plan_id, revision, action, quantity, limit_price, request_id,
                           *, side=None, observer=None, exit_count=None, source_execution=None,
                           current_selection=None, execution_id=None):
    if action not in {"open", "close", "pyramid"} or type(quantity) is not int or quantity <= 0:
        raise TradingBoundaryError("paper_order_invalid_action_or_quantity")
    if action == "open" and not current_selection:
        raise TradingBoundaryError("paper_entry_requires_current_quant_selection")
    scope = _scope(project, deck, card)
    order_suffix = uuid5(NAMESPACE_URL, str(UUID(request_id))).hex[:16]
    observer = observer or _observer()
    api = observer.broker.api
    quant_selection = None
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
        if execution_id:
            booked = _executed_trade(cursor, project, deck, card, execution_id)
            current_selection = booked["selection"]
            plan_id, revision = booked.get("planId"), booked.get("revision")
        if current_selection:
            settings = _portfolio_settings(cursor, project, deck, card)
            key = _execution_key(scope, current_selection["attemptId"])
            draft, review = _current_terms(project, deck, card, current_selection)
            if action == "open":
                quant_selection = {**current_selection, "maximumLossUsd": current_selection["riskBudgetUsd"]}
        else:
            key = _plan_key(scope, plan_id, revision)
            plan, settings = _historical_plan(cursor, project, deck, card, plan_id, revision)
            draft = plan["draft"]
            review = _review_for_plan(project, deck, card, draft)
        client_id = key if action == "open" else f"{key}{'p' if action == 'pyramid' else '-'}{order_suffix}"
        limit = _price(limit_price, options=bool(draft["options"]))
        if draft["options"]:
            if review is None or side is not None or action == "pyramid":
                raise TradingBoundaryError("paper_order_exact_option_snapshot_required")
            ticket = _option_ticket(review, action, quantity, limit)
        else:
            if not _EQUITY.fullmatch(draft["symbol"]) or limit < 0 or side not in {"buy", "sell"}:
                raise TradingBoundaryError("paper_order_invalid_equity_terms")
            protection = None
            if action == "open" and draft.get("stopPrice") is not None:
                stop, target = (_price(str(draft[field])) for field in ("stopPrice", "takeProfitPrice"))
                if not (stop < limit < target if side == "buy" else target < limit < stop):
                    raise TradingBoundaryError("paper_order_protection_prices_must_straddle_entry")
                protection = (stop, target)
            ticket = Ticket(draft["symbol"], quantity, side, limit, protection=protection)
        existing = _lookup(api, client_id)
        if existing:
            _assert_ticket(existing, ticket)
            receipt = _receipt(existing)
            if action == "open" and receipt["status"] != "rejected":
                receipt = _retain_execution(cursor, project, deck, card, current_selection, source_execution,
                                            receipt, settings, entry_count=None)
                connection.commit()
            return receipt | ({"submission": "reopened_existing"} if action == "open" else {})
        notional = ticket.limit * quantity
        if review:
            notional = abs(ticket.limit) * quantity * Decimal(review["legs"][0]["deliverableShares"])
        exposure = notional
        if action == "open":
            if notional > Decimal(str(draft["budgetUsd"])):
                raise TradingBoundaryError("paper_order_limit_exceeds_selected_allocation")
        if current_selection and action == "open" and datetime.fromisoformat(current_selection["handoffExpiresAt"]) <= datetime.now(timezone.utc):
            raise TradingBoundaryError("trading_run_handoff_expired")
        if action == "pyramid":
            from app.python_models.workbench_bots import paper_rsi_decision
            entries, closes = _booked_orders(api, key)
            held = _closeable(entries, closes)
            basis, quant_selection = _pyramid_basis(cursor, project, deck, card, key, entries, closes)
            if not basis or side != "buy" or quantity != Decimal(entries[0].qty) or not draft.get("paperBotRunId"):
                raise TradingBoundaryError("paper_pyramid_approved_position_required")
            signal = paper_rsi_decision(cursor, project, deck, ticket.symbol, draft["paperBotRunId"],
                                        held=True, add_basis=basis)
            if signal["action"] != "PYRAMID" or str(UUID(request_id)) != _pyramid_request(key, signal["cutoff"]):
                raise TradingBoundaryError("paper_pyramid_condition_unmet")
            committed = sum(Decimal(row.filled_qty or 0) * Decimal(row.filled_avg_price) for row in entries
                            if Decimal(row.filled_qty or 0) > 0)
            exposure = committed + notional
            if exposure > Decimal(str(draft["budgetUsd"])):
                raise TradingBoundaryError("paper_pyramid_plan_budget_exceeded")
            quant_selection = {**quant_selection,
                "maximumLossUsd": quant_selection["maximumLossUsd"] * float((held + quantity) / quantity)}
        entry_count = None
        if action == "open" and draft.get("paperBotRunId"):
            from app.python_models.workbench_bots import paper_rsi_decision
            if side != "buy":
                raise TradingBoundaryError("paper_rsi_requires_long_equity_entry")
            entry_count = paper_rsi_decision(cursor, project, deck, draft["symbol"], draft["paperBotRunId"])
            if entry_count["action"] != "BUY":
                return {"strategyAction": "IGNORE", "strategyReading": entry_count}
        if quant_selection is not None:
            from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
            from app.python_models.portfolio_policy import normalize_allocation_policy, policy_hash
            from app.python_models.trading_option_quotes import quote_time_preflight
            if datetime.fromisoformat(quant_selection["expiresAt"]) <= datetime.now(timezone.utc):
                raise TradingBoundaryError("paper_order_quant_selection_expired")
            if quant_selection.get("policyHash") and quant_selection["policyHash"] != policy_hash(normalize_allocation_policy(settings.get("allocationPolicy"))):
                raise TradingBoundaryError("paper_order_selected_portfolio_policy_changed")
            clock = api.get_clock()
            if clock.is_open and not review:
                snapshot = get_market_snapshot(AlpacaInstrumentRef(symbol=ticket.symbol))
                if (snapshot.status != "available" or snapshot.latestQuoteBid is None or snapshot.latestQuoteAsk is None
                        or not 0 < snapshot.latestQuoteBid <= snapshot.latestQuoteAsk
                        or quote_time_preflight(ticket.symbol, snapshot.quoteObservedAt,
                                                settings["staleDataSeconds"])["status"] != "within_policy"):
                    raise TradingBoundaryError("paper_order_current_quote_unavailable")
            elif not clock.is_open and datetime.fromisoformat(quant_selection["expiresAt"]) <= clock.next_open:
                raise TradingBoundaryError("paper_order_selection_expires_before_next_session")
        if action == "close":
            entries, closes = _booked_orders(api, key)
            if quantity > _closeable(entries, closes):
                raise TradingBoundaryError("paper_order_close_exceeds_plan_fill")
            if str(UUID(request_id)) != _close_request(key, len(closes)):
                raise TradingBoundaryError("paper_order_close_changed_refresh_broker_orders")
            if not review and _enum(entries[0].side) == side:
                raise TradingBoundaryError("paper_order_close_side_conflict")
        if action == "open" and review and (not current_selection or clock.is_open):
            freshness = option_quote_preflight(review, settings["staleDataSeconds"])
            if freshness["status"] != "indicative":
                raise TradingBoundaryError(freshness["reason"])
        account = _account(api)
        position_rows = api.get_all_positions()
        positions = {row.symbol: Decimal(row.qty) for row in position_rows}
        open_orders = _recent(api, "open")
        symbols = {row[0] for row in ticket.legs} or {ticket.symbol}
        if any(symbols & _symbols(row) for row in open_orders):
            raise TradingBoundaryError("paper_order_already_pending")
        if review:
            option_capital = _option_preflight(api, account, review, ticket, action, positions)
            if action == "open":
                if option_capital > Decimal(str(draft["budgetUsd"])):
                    raise TradingBoundaryError("paper_order_limit_exceeds_selected_allocation")
                if option_capital > Decimal(str(quant_selection["maximumLossUsd"])):
                    raise TradingBoundaryError("paper_order_selected_option_risk_budget_exceeded")
                notional = exposure = option_capital
        if quant_selection is not None:
            if action == "pyramid" and positions.get(ticket.symbol) != held:
                raise TradingBoundaryError("paper_pyramid_broker_position_mismatch")
            _check_selection_capital(settings, quant_selection, account, position_rows, open_orders,
                required_cash=float(notional) + quant_selection.get("roundTripCostUsd", 0), exposure=float(exposure))
        if not review:
            purpose = "short" if action == "open" and side == "sell" else action
            _equity(api, ticket, purpose, positions, account)
            if purpose != "close" or side == "buy":
                _funding(account, limit * quantity)
        receipt = _send(observer, ticket, client_id, review)
        if action == "open" and current_selection and receipt["status"] != "rejected":
            receipt = _retain_execution(cursor, project, deck, card, current_selection, source_execution,
                                        receipt, settings, entry_count=entry_count)
            connection.commit()
        elif action in {"close", "pyramid"} and receipt["status"] != "rejected":
            events = [{"kind": "broker_order_acknowledged", "action": action, "order": receipt}]
            if exit_count is not None:
                events.append({"kind": "exit_signal_observed", "reading": exit_count})
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events || %s::jsonb
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper'
                AND status='running' AND idempotency_key=%s""",
                (json.dumps(events, default=str, allow_nan=False), project, deck, card, key))
            connection.commit()
        return receipt | ({"submission": "submitted"} if action == "open" else {})


def execute_quant_selection(project, deck, card, selection_token, execution, *, limit_price):
    from app.python_models.trading_jobs import _execution_reference
    from app.python_models.trading_run import open_selection

    selection = open_selection(project, deck, selection_token)
    if not selection.get("quantRevisionId"):
        raise TradingBoundaryError("current_trade_handoff_requires_linked_contributions")
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = require_evidence_card(cursor, project, deck, card, "trading.execute_selection")
        if authority["runtime_profile"] != "trading":
            raise TradingBoundaryError("paper_order_saved_trader_required")
        source_execution = _execution_reference(execution, authority["runtime_profile"])
    receipt = submit_portfolio_order(project, deck, card, None, None,
        "open", selection["quantity"], str(limit_price), selection["attemptId"],
        side=selection["side"] if selection["assetClass"] == "equity" else None,
        source_execution=source_execution, current_selection=selection)
    result = {"runId": selection["runId"], "attemptId": selection["attemptId"]}
    if receipt.get("strategyAction") == "IGNORE":
        return {**result, **receipt, "brokerOrder": None}
    return {**result, "strategyAction": selection["side"].upper(), "brokerOrder": receipt}


def _retain_execution(cursor, project, deck, card, selection, source, receipt, settings, *, entry_count):
    from app.python_models.portfolio_policy import normalize_allocation_policy, policy_hash
    from app.python_models.trading_run import retain_workflow

    retain_workflow(cursor, project, deck, selection)
    execution_id = _retain_paper_run(cursor, project, deck, card, selection["underlying"], {
        "entry": receipt, "executedPlan": selection, "executionSource": source,
        "entryCount": entry_count, "staleDataSeconds": settings["staleDataSeconds"],
        "policyHash": policy_hash(normalize_allocation_policy(settings.get("allocationPolicy"))),
    })
    return {**receipt, "executionId": execution_id, "paperRsiAuthorized": entry_count is not None}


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
    if result.get("entryCount"):
        events.append({"kind": "entry_signal_observed", "reading": result["entryCount"]})
    settlement = {key: value for key, value in result.items()
                  if key in {"mode", "status", "lifecycleStatus", "managementStatus", "openQuantity", "closedAt",
                             "realizedPnlBeforeFeesUsd", "holdingSeconds", "capitalDeployedUsd", "realizedReturnBeforeFees"}}
    cursor.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
        (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,
         symbols,source_execution,data_provenance,lifecycle_events,snapshot,finished_at,workflow_id,quant_evaluation_id,
         broker_order_id,broker_submitted_at,broker_instrument,broker_side,broker_quantity,broker_limit_price)
        VALUES (%s,%s,%s,%s,%s,%s,'broker_paper',%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s,
                %s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (lifecycle_run_id) DO UPDATE SET status=EXCLUDED.status, finished_at=EXCLUDED.finished_at,
            snapshot=EXCLUDED.snapshot,
            lifecycle_events=ag_catalog.trading_lifecycle_runs.lifecycle_events || EXCLUDED.lifecycle_events
        WHERE ag_catalog.trading_lifecycle_runs.mode='broker_paper'
          AND ag_catalog.trading_lifecycle_runs.status='running' AND EXCLUDED.status='completed'""",
        (run_id, project, deck, card, card_row["current_revision_id"], entry["clientOrderId"],
         "completed" if closed_at else "running",
         json.dumps([symbol]), json.dumps(provenance), json.dumps(dimensions, default=str, allow_nan=False),
         json.dumps(events, default=str, allow_nan=False),
         json.dumps(settlement, default=str, allow_nan=False) if closed_at else None, closed_at,
         *((selection["runId"], selection["attemptId"], entry["orderId"], entry["submittedAt"],
            entry.get("symbol") or selection["underlying"], entry["side"], entry["quantity"], entry["limitPrice"])
           if selection else (None,) * 8)))
    return run_id


def _record_confirmed_fills(cursor, project, deck, card, key, orders):
    for order in orders:
        if Decimal(order.filled_qty or 0) <= 0:
            continue
        receipt = _receipt(order)
        identity = str(uuid5(NAMESPACE_URL, json.dumps([
            receipt["orderId"], receipt["status"], receipt["filledQuantity"], receipt["averageFillPrice"],
        ], default=str)))
        event = {"eventId": identity, "kind": "broker_fill_observed", "order": receipt}
        cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET lifecycle_events=lifecycle_events || %s::jsonb
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s
              AND mode='broker_paper' AND status='running' AND NOT lifecycle_events @> %s::jsonb""",
            (json.dumps([event], default=str, allow_nan=False), project, deck, card, key,
             json.dumps([{"eventId": identity}])))


def read_portfolio_order(project, deck, card, plan_id=None, revision=None, *, observer=None, execution_id=None):
    scope = _scope(project, deck, card)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_evidence_card(cursor, project, deck, card, "trading.get_state")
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
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _record_confirmed_fills(cursor, project, deck, card, key, [*entries, *closes])
        if selection is None:
            plan, _ = _historical_plan(cursor, project, deck, card, plan_id, revision)
            terms = plan["draft"]
            review = _review_for_plan(project, deck, card, terms)
        if terms.get("paperBotRunId"):
            from app.python_models.workbench_bots import paper_rsi_decision
            from app.python_models.trading_workbench_runs import read_held_jev
            held = remaining > 0
            basis, _ = _pyramid_basis(cursor, project, deck, card, key, entries, closes) if held else (None, None)
            try:
                bot_reading = paper_rsi_decision(cursor, project, deck, terms["symbol"],
                                                terms["paperBotRunId"], held=held, add_basis=basis)
            except (TradingBoundaryError, ValueError) as error:
                bot_reading = {"action": "IGNORE", "diagnostic": str(error), "reason": str(error)}
            rolling_jev = read_held_jev(cursor, project, deck, card, plan_id, revision, bot_reading,
                                       execution_id=execution_id)
        else:
            bot_reading = None
            rolling_jev = []
    management_status = ("broker_position_mismatch" if remaining < 0 else "open" if remaining > 0
                         else "closed" if _filled_quantity(entries) > 0 else "no_fill")
    if remaining > 0:
        positions = _position_quantities(api)
        entry_legs = entry.legs if _enum(entry.order_class) == "mleg" else [entry]
        inventory_matches = bool(entry_legs) and all(
            positions.get(leg.symbol, 0) == remaining * Decimal(leg.qty) / Decimal(entry.qty) * (
                1 if _enum(leg.side) == "buy" else -1)
            for leg in entry_legs)
        if not inventory_matches:
            management_status = "broker_position_mismatch"
        elif _enum(entry.order_class) == "bracket" and any(_enum(order.status) not in _TERMINAL for order in closes):
            management_status = "broker_protection_active"
        elif review:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            if date.fromisoformat(review["expiry"]) < datetime.now(ZoneInfo("America/New_York")).date():
                management_status = "expiry_requires_broker_review"
    can_close = management_status == "open" and all(_enum(order.status) in _TERMINAL for order in [*entries, *closes])
    next_add = _pyramid_request(key, bot_reading["cutoff"]) if can_close and bot_reading and bot_reading["action"] == "PYRAMID" else None
    status = _enum(entry.status)
    if management_status == "closed":
        lifecycle = "CLOSED"
    elif status == "filled":
        lifecycle = "FILLED"
    elif remaining > 0:
        lifecycle = "PARTIAL_FILL"
    elif status in {"canceled", "cancelled", "expired", "replaced", "done_for_day"}:
        lifecycle = "CANCELED"
    else:
        lifecycle = "ERROR" if status == "rejected" else "PENDING"
    result = {"mode": "paper", "status": status, "lifecycleStatus": lifecycle, "entry": _receipt(entry),
            "additions": [_receipt(row) for row in entries[1:]],
            "closes": [_receipt(row) for row in closes], "openQuantity": float(remaining),
            "managementStatus": management_status,
            "paperBot": bot_reading if management_status != "closed" else None,
            "rollingJev": rolling_jev,
            "nextCloseRequestId": _close_request(key, len(closes)) if can_close else None,
            "nextPyramidRequestId": next_add,
            "realizedPnlBeforeFeesUsd": _realized_before_fees(entries, closes, review),
            "executionId": execution_id,
            **({"executedPlan": selection} if selection else
               {"planId": plan_id, "revision": revision}),
            "quoteReference": review["reference"] if review else None,
            "sourceRefs": terms.get("sourceRefs", []), "entryThesis": terms.get("thesis")}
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
        with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
            result["closedTradeId"] = _retain_paper_run(cursor, project, deck, card, terms["symbol"],
                                                        result, result["closedAt"])
            connection.commit()
    elif management_status == 'no_fill' and result['status'] in {'canceled', 'cancelled', 'expired', 'rejected'}:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',
                error_code=%s, finished_at=now() WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND idempotency_key=%s AND mode='broker_paper' AND status='running'""",
                (f"entry_{result['status']}_without_fill", project, deck, card, key))
    return result


def manage_execution(project, deck, card, execution_id, quantity, limit_price, request_id):
    receipt = read_portfolio_order(project, deck, card, execution_id=execution_id)
    if not receipt.get("entry"):
        raise TradingBoundaryError("paper_execution_broker_order_not_found")
    side = None if receipt["quoteReference"] else ("sell" if receipt["entry"]["side"] == "buy" else "buy")
    return submit_portfolio_order(project, deck, card, None, None, "close", quantity, str(limit_price), request_id,
                                  side=side, execution_id=execution_id)


def reconcile_paper_closures(project, deck, card):
    if not paper_order_enabled(project):
        return []
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT lifecycle_run_id, workflow_id, data_provenance FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper' AND status='running'
            ORDER BY started_at DESC LIMIT 10""", (project, deck, card))
        open_runs = cursor.fetchall()
    closed = []
    for row in open_runs:
        data = row['data_provenance']
        try:
            receipt = (read_portfolio_order(project, deck, card, execution_id=str(row['lifecycle_run_id']))
                       if row['workflow_id'] or data.get('executedPlan') else
                       read_portfolio_order(project, deck, card, data['planId'], data['revision']))
        except (TradingBoundaryError, APIError, OSError):
            continue
        if receipt.get('closedTradeId'):
            closed.append(receipt['closedTradeId'])
    return closed
