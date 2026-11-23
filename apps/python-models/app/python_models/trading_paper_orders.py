# Entity: Trading
# Relationship: Submits authorized LumiBot orders, reconciles broker fills, and retains confirmed paper closures in the Trading lifecycle.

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
from app.python_models.trading_portfolio_plans import _portfolio_settings, _review_for_plan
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


def _close_request(key, count):
    return str(uuid5(NAMESPACE_URL, f"{key}/close/{count}"))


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
        _funding(account, max(Decimal(0), Decimal(str(payoff["maxLoss"])) + entry_adjustment,
                              ticket.limit * ticket.quantity * multiplier), options=True)
    elif len(ticket.legs) > 1 and ticket.limit > 0:
        _funding(account, ticket.limit * ticket.quantity * Decimal(review["legs"][0]["deliverableShares"]), options=True)


def _plan(cursor, project, deck, card, plan_id, revision, *, historical=False):
    settings = _portfolio_settings(cursor, project, deck, card)
    plan = next((row for row in settings.get("portfolioPlans") or [] if row["planId"] == plan_id
                 and row["revision"] == revision and row["kind"] == "plan"), None)
    if plan is None and historical:
        cursor.execute("""SELECT item.value AS plan FROM ag_catalog.agent_cards c
            JOIN ag_catalog.agent_card_revisions r ON r.project_id=c.project_id AND r.deck_id=c.deck_id AND r.card_id=c.card_id
            CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(r.runtime_extension_config #> '{configuration,trading,portfolioPlans}')='array'
                THEN r.runtime_extension_config #> '{configuration,trading,portfolioPlans}' ELSE '[]'::jsonb END) item
            WHERE c.project_id=%s AND c.deck_id=%s AND c.card_id=%s
            AND item.value->>'planId'=%s AND item.value->>'revision'=%s AND item.value->>'kind'='plan'
            ORDER BY r.revision_number LIMIT 1""",
            (project, deck, card, plan_id, str(revision)))
        retained = cursor.fetchone()
        plan = retained["plan"] if retained else None
    if plan is None:
        raise TradingBoundaryError("portfolio_plan_revision_conflict")
    return plan, settings


def _booked_orders(api, key):
    entry = _lookup(api, key)
    if entry is None:
        return None, []
    managed = (entry.legs or []) if _enum(entry.order_class) == "bracket" else []
    closes = [*managed, *(row for row in _recent(api, "all") if (row.client_order_id or "").startswith(key + "-"))]
    return entry, closes


def _closeable(entry, closes):
    if entry is None or Decimal(entry.filled_qty or 0) <= 0:
        raise TradingBoundaryError("paper_order_plan_has_no_confirmed_entry")
    if any(_enum(row.status) not in _TERMINAL for row in [entry, *closes]):
        raise TradingBoundaryError("paper_order_already_pending")
    return Decimal(entry.filled_qty) - sum(Decimal(row.filled_qty or 0) for row in closes)


def submit_portfolio_order(project, deck, card, plan_id, revision, action, quantity, limit_price, request_id,
                           *, side=None, observer=None, exit_count=None, quant_selection_id=None, source_execution=None,
                           quant_selection=None):
    if action not in {"open", "close"} or type(quantity) is not int or quantity <= 0:
        raise TradingBoundaryError("paper_order_invalid_action_or_quantity")
    scope = _scope(project, deck, card)
    key = _plan_key(scope, plan_id, revision)
    close_id = uuid5(NAMESPACE_URL, str(UUID(request_id))).hex[:16]
    client_id = key if action == "open" else f"{key}-{close_id}"
    observer = observer or _observer()
    api = observer.broker.api
    with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"paper-order/{project}",))
        plan, settings = _plan(cursor, project, deck, card, plan_id, revision, historical=action == "close")
        draft = plan["draft"]
        review = _review_for_plan(project, deck, card, draft)
        limit = _price(limit_price, options=bool(draft["options"]))
        if draft["options"]:
            if review is None or side is not None:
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
            if action == "open":
                _retain_paper_run(cursor, project, deck, card, draft["symbol"],
                                  {"entry": receipt, "planId": plan_id, "revision": revision})
                connection.commit()
            return receipt | ({"submission": "reopened_existing"} if quant_selection_id else {})
        if draft["status"] == "WAIT" and action == "open":
            raise TradingBoundaryError("paper_order_plan_deferred")
        if quant_selection_id:
            from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_market_snapshot
            from app.python_models.portfolio_policy import normalize_allocation_policy, policy_hash
            from app.python_models.trading_option_quotes import quote_time_preflight
            if datetime.fromisoformat(quant_selection["expiresAt"]) <= datetime.now(timezone.utc):
                raise TradingBoundaryError("paper_order_quant_selection_expired")
            if quant_selection["policyHash"] != policy_hash(normalize_allocation_policy(settings.get("allocationPolicy"))):
                raise TradingBoundaryError("paper_order_selected_portfolio_policy_changed")
            snapshot = get_market_snapshot(AlpacaInstrumentRef(symbol=ticket.symbol))
            if (snapshot.status != "available" or snapshot.latestQuoteBid is None or snapshot.latestQuoteAsk is None
                    or not 0 < snapshot.latestQuoteBid <= snapshot.latestQuoteAsk
                    or quote_time_preflight(ticket.symbol, snapshot.quoteObservedAt,
                                            settings["staleDataSeconds"])["status"] != "within_policy"):
                raise TradingBoundaryError("paper_order_current_quote_unavailable")
        entry_count = None
        if action == "open" and draft.get("paperBotRunId"):
            from app.python_models.workbench_bots import paper_rsi_decision
            if side != "buy":
                raise TradingBoundaryError("paper_rsi_requires_long_equity_entry")
            entry_count = paper_rsi_decision(cursor, project, deck, draft["symbol"], draft["paperBotRunId"])
            if entry_count["action"] != "ENTRY_CONDITION":
                code = "paper_rsi_entry_needs_data" if entry_count["action"] == "NEEDS_DATA" else "paper_rsi_entry_wait"
                raise TradingBoundaryError(f"{code}:{entry_count['reason'] or 'RSI or Count entry condition unmet'}")
        if action == "close":
            entry, closes = _booked_orders(api, key)
            if quantity > _closeable(entry, closes):
                raise TradingBoundaryError("paper_order_close_exceeds_plan_fill")
            if str(UUID(request_id)) != _close_request(key, len(closes)):
                raise TradingBoundaryError("paper_order_close_changed_refresh_broker_orders")
            if not review and _enum(entry.side) == side:
                raise TradingBoundaryError("paper_order_close_side_conflict")
        if action == "open" and review:
            freshness = option_quote_preflight(review, settings["staleDataSeconds"])
            if freshness["status"] != "indicative":
                raise TradingBoundaryError(freshness["reason"])
        account = _account(api)
        positions = _position_quantities(api)
        symbols = {row[0] for row in ticket.legs} or {ticket.symbol}
        if any(symbols & _symbols(row) for row in _recent(api, "open")):
            raise TradingBoundaryError("paper_order_already_pending")
        if review:
            _option_preflight(api, account, review, ticket, action, positions)
        else:
            purpose = "short" if action == "open" and side == "sell" else action
            _equity(api, ticket, purpose, positions, account)
            if purpose != "close" or side == "buy":
                _funding(account, limit * quantity)
        receipt = _send(observer, ticket, client_id, review)
        if action == "open":
            _retain_paper_run(cursor, project, deck, card, draft["symbol"],
                              {"entry": receipt, "planId": plan_id, "revision": revision, "entryCount": entry_count,
                               **({"quantSelectionId": quant_selection_id, "executionSource": source_execution}
                                  if quant_selection_id else {}),
                               "staleDataSeconds": settings["staleDataSeconds"]})
            connection.commit()
            if entry_count:
                receipt["paperRsiAuthorized"] = True
        elif exit_count is not None:
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET data_provenance=data_provenance || %s::jsonb
                WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper'
                AND status='running' AND idempotency_key=%s""",
                (json.dumps({'exitCount': exit_count}), project, deck, card, key))
            connection.commit()
        return receipt | ({"submission": "submitted"} if quant_selection_id else {})


def execute_quant_selection(project, deck, card, selection_id, execution):
    from app.python_models.trading_evidence import identity, require_evidence_card
    from app.python_models.trading_jobs import _execution_reference
    from app.python_models.trading_portfolio_plans import QUANT_SELECTION_VERSION

    selection_id = identity(selection_id)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        authority = require_evidence_card(cursor, project, deck, card, "trading.execute_selection")
        if authority["runtime_profile"] != "trading":
            raise TradingBoundaryError("paper_order_saved_trader_required")
        source_execution = _execution_reference(execution, authority["runtime_profile"])
        cursor.execute("""SELECT a.content->'quantSelection' AS selection FROM ag_catalog.trading_assessments a
            JOIN ag_catalog.agent_card_revisions r ON r.revision_id=a.card_revision_id
            WHERE a.project_id=%s AND a.deck_id=%s AND a.assessment_id=%s
              AND a.kind IN ('quant_initial','quant_comparison') AND a.content->>'recommendation'='RECOMMEND'
              AND r.runtime_profile='quant-analyst'""", (project, deck, selection_id))
        row = cursor.fetchone()
        selection = row["selection"] if row else None
        if (not selection or selection["version"] != QUANT_SELECTION_VERSION
                or selection["portfolioCardId"] != card):
            raise TradingBoundaryError("paper_order_exact_quant_selection_required")
    receipt = submit_portfolio_order(project, deck, card, selection["planId"], selection["revision"],
        "open", selection["quantity"], str(selection["limitPrice"]), selection_id, side=selection["side"],
        quant_selection_id=selection_id, source_execution=source_execution, quant_selection=selection)
    return {"quantSelectionId": selection_id, "planId": selection["planId"],
            "revision": selection["revision"], "brokerOrder": receipt}


def _realized_before_fees(entry, closes, review):
    filled_closes = [row for row in closes if Decimal(row.filled_qty or 0) > 0]
    if not filled_closes:
        return None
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
            if not leg.filled_qty or leg.filled_avg_price is None or opened.filled_avg_price is None:
                return None
            direction = 1 if _enum(opened.side) == "buy" else -1
            realized += (Decimal(leg.filled_avg_price) - Decimal(opened.filled_avg_price)) * (
                Decimal(leg.filled_qty) * Decimal(multipliers.get(leg.symbol, 1)) * direction)
    return float(round(realized, 2))


def _retain_paper_run(cursor, project, deck, card, symbol, result, closed_at=None):
    card_row = require_evidence_card(cursor, project, deck, card, "trading.get_state")
    entry = result["entry"]
    run_id = str(uuid5(NAMESPACE_URL, f"alpaca-paper/{project}/{deck}/{card}/{entry['orderId']}"))
    provenance = {"runtime": "alpaca_paper", "entryOrderId": entry["orderId"]}
    dimensions = {"provider": "Alpaca", "planId": result["planId"], "revision": result["revision"]}
    if result.get("quantSelectionId"):
        dimensions["quantSelectionId"] = result["quantSelectionId"]
        provenance["hermes"] = result["executionSource"]
    if result.get("entryCount"):
        dimensions["entryCount"] = result["entryCount"]
        dimensions["staleDataSeconds"] = result["staleDataSeconds"]
    cursor.execute("""INSERT INTO ag_catalog.trading_lifecycle_runs
        (lifecycle_run_id,project_id,deck_id,card_id,card_revision_id,idempotency_key,mode,status,
         symbols,source_execution,data_provenance,snapshot,finished_at)
        VALUES (%s,%s,%s,%s,%s,%s,'broker_paper',%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb,%s)
        ON CONFLICT (lifecycle_run_id) DO UPDATE SET status=EXCLUDED.status, finished_at=EXCLUDED.finished_at,
            snapshot=EXCLUDED.snapshot || jsonb_strip_nulls(jsonb_build_object(
                'entryCount', ag_catalog.trading_lifecycle_runs.data_provenance->'entryCount',
                'exitCount', ag_catalog.trading_lifecycle_runs.data_provenance->'exitCount'))
        WHERE ag_catalog.trading_lifecycle_runs.mode='broker_paper'
          AND ag_catalog.trading_lifecycle_runs.status='running' AND EXCLUDED.status='completed'""",
        (run_id, project, deck, card, card_row["current_revision_id"], entry["clientOrderId"],
         "completed" if closed_at else "running",
         json.dumps([symbol]), json.dumps(provenance), json.dumps(dimensions),
         json.dumps(result, default=str, allow_nan=False) if closed_at else None, closed_at))
    return run_id


def read_portfolio_order(project, deck, card, plan_id, revision, *, observer=None):
    scope = _scope(project, deck, card)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        require_evidence_card(cursor, project, deck, card, "trading.get_state")
    key = _plan_key(scope, plan_id, revision)
    api = (observer or _observer()).broker.api
    entry, closes = _booked_orders(api, key)
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        plan, _ = _plan(cursor, project, deck, card, plan_id, revision, historical=entry is not None)
        if plan["draft"].get("paperBotRunId"):
            from app.python_models.workbench_bots import paper_rsi_decision
            from app.python_models.trading_workbench_runs import read_held_jev
            held = bool(entry and Decimal(entry.filled_qty or 0) > sum(Decimal(row.filled_qty or 0) for row in closes))
            try:
                bot_reading = paper_rsi_decision(cursor, project, deck, plan["draft"]["symbol"],
                                                plan["draft"]["paperBotRunId"], held=held)
            except (TradingBoundaryError, ValueError) as error:
                bot_reading = {"action": "UNAVAILABLE", "reason": str(error)}
            rolling_jev = read_held_jev(cursor, project, deck, card, plan_id, revision, bot_reading) if entry else []
        else:
            bot_reading = None
            rolling_jev = []
    if entry is None:
        return {"mode": "paper", "status": "not_found", "entry": None, "closes": [], "paperBot": bot_reading}
    review = _review_for_plan(project, deck, card, plan["draft"])
    remaining = Decimal(entry.filled_qty or 0) - sum(Decimal(row.filled_qty or 0) for row in closes)
    management_status = ("broker_position_mismatch" if remaining < 0 else "open" if remaining > 0
                         else "closed" if Decimal(entry.filled_qty or 0) > 0 else "no_fill")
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
    can_close = management_status == "open" and all(_enum(order.status) in _TERMINAL for order in [entry, *closes])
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
            "closes": [_receipt(row) for row in closes], "openQuantity": float(remaining),
            "managementStatus": management_status,
            "paperBot": bot_reading if management_status != "closed" else None,
            "rollingJev": rolling_jev,
            "nextCloseRequestId": _close_request(key, len(closes)) if can_close else None,
            "realizedPnlBeforeFeesUsd": _realized_before_fees(entry, closes, review),
            "planId": plan_id, "revision": revision, "quoteReference": review["reference"] if review else None,
            "sourceRefs": plan["draft"].get("sourceRefs", []), "entryThesis": plan["draft"].get("thesis")}
    settled = [row for row in closes if Decimal(row.filled_qty or 0) > 0]
    if (management_status == "closed" and entry.filled_at and settled
            and all(row.filled_at for row in settled)
            and all(_enum(row.status) in _TERMINAL for row in [entry, *closes])):
        result["closedAt"] = max(row.filled_at for row in settled)
        with connect_postgres(autocommit=False) as connection, connection.cursor(row_factory=dict_row) as cursor:
            result["closedTradeId"] = _retain_paper_run(cursor, project, deck, card, plan["draft"]["symbol"],
                                                        result, result["closedAt"])
            connection.commit()
    elif management_status == 'no_fill' and result['status'] in {'canceled', 'cancelled', 'expired', 'rejected'}:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("""UPDATE ag_catalog.trading_lifecycle_runs SET status='failed',
                error_code=%s, finished_at=now() WHERE project_id=%s AND deck_id=%s AND card_id=%s
                AND idempotency_key=%s AND mode='broker_paper' AND status='running'""",
                (f"entry_{result['status']}_without_fill", project, deck, card, key))
    return result


def reconcile_paper_closures(project, deck, card):
    if not paper_order_enabled(project):
        return []
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT data_provenance FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND mode='broker_paper' AND status='running'
            ORDER BY started_at DESC LIMIT 10""", (project, deck, card))
        open_runs = cursor.fetchall()
    closed = []
    for row in open_runs:
        data = row['data_provenance']
        try:
            receipt = read_portfolio_order(project, deck, card, data['planId'], data['revision'])
        except (TradingBoundaryError, APIError, OSError):
            continue
        if receipt.get('closedTradeId'):
            closed.append(receipt['closedTradeId'])
    return closed
