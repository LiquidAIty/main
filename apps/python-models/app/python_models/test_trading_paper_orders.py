# Entity: Trading
# Relationship: Exercises authorized paper order transport, stable broker identity, and position reconciliation with isolated broker responses.

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as Record
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alpaca.common.exceptions import APIError
from lumibot.brokers import Alpaca
from lumibot.entities import Asset, Order

from app.python_models import trading_paper_orders as paper
from app.python_models.trading_contract import TradingBoundaryError


PLAN = "00000000-0000-4000-8000-000000000001"
LEGS = ("RKLB261218C00045000", "RKLB261218C00050000")


class PaperAPI:
    def __init__(self):
        self.orders = {}
        self.requests = []
        self.positions = {}
        self.account = Record(status="ACTIVE", account_blocked=False, trading_blocked=False, shorting_enabled=True,
                              options_trading_level=3, options_buying_power="100000", buying_power="100000")
        self.drop_ack = False

    def get_account(self):
        return self.account

    def get_asset(self, symbol):
        return Record(symbol=symbol, asset_class="us_equity", tradable=True, shortable=True)

    def get_option_contract(self, symbol):
        return Record(symbol=symbol, tradable=True, status="active", expiration_date="2026-12-18", size="100",
                      underlying_symbol="RKLB", type="call", strike_price=45 if symbol == LEGS[0] else 50)

    def get_all_positions(self):
        return [Record(symbol=symbol, qty=str(quantity)) for symbol, quantity in self.positions.items()]

    def get_orders(self, request):
        return [row for row in self.orders.values() if request.status == "all" or row.status not in paper._TERMINAL]

    def get_order_by_client_id(self, key):
        if key in self.orders:
            return self.orders[key]
        raise APIError("missing", Record(response=Record(status_code=404)))

    def submit_order(self, *, order_data):
        data = order_data.to_request_fields()
        self.requests.append(data)
        qty = int(Decimal(str(data["qty"])))
        order = self._order(data, qty, client_id=data["client_order_id"], limit=Decimal(str(data["limit_price"])),
                            order_class=data.get("order_class", "simple"))
        for leg in data.get("legs") or []:
            fields = leg if isinstance(leg, dict) else leg.model_dump()
            order.legs.append(self._order(fields, qty * int(fields["ratio_qty"])))
        if data.get("order_class") == "bracket":
            close = {"symbol": data["symbol"], "side": "sell" if data["side"] == "buy" else "buy"}
            stop = self._order(close, qty)
            stop.stop_price = data["stop_loss"]["stop_price"]
            stop.type = "stop"
            target = self._order(close, qty, limit=data["take_profit"]["limit_price"])
            order.legs = [stop, target]
        self.orders[order.client_order_id] = order
        if self.drop_ack:
            raise OSError("response lost after acceptance")
        return order

    @staticmethod
    def _order(data, qty, *, client_id="", limit=None, order_class="simple"):
        intent = data.get("position_intent")
        return Record(id=uuid4(), client_order_id=client_id, symbol=data.get("symbol"),
                      side=data.get("side") or (intent.split("_")[0] if intent else None),
                      qty=str(qty), limit_price=str(limit) if limit is not None else None, status="accepted",
                      filled_qty="0", filled_avg_price=None, submitted_at=None, filled_at=None, legs=[],
                      order_class=order_class, type="limit", time_in_force=data.get("time_in_force", "day"),
                      position_intent=intent)

    def fill(self, client_id, status, quantity, *prices):
        order = self.orders[client_id]
        order.status = status
        order.filled_qty = str(quantity)
        if quantity:
            order.filled_at = datetime(2026, 11, 20, 20, 0, tzinfo=timezone.utc)
        for leg, price in zip(order.legs or [order], prices):
            units = quantity * int(leg.qty) // int(order.qty)
            leg.filled_qty = str(units)
            leg.filled_avg_price = str(price)
            direction = 1 if leg.side == "buy" else -1
            self.positions[leg.symbol] = self.positions.get(leg.symbol, 0) + direction * units


@pytest.fixture
def runtime(monkeypatch):
    api = PaperAPI()
    broker = object.__new__(Alpaca)
    broker.api = api
    broker._unprocessed_orders = []
    broker.is_paper = True
    broker._parse_broker_order = Mock(return_value=Record(identifier="parent"))
    broker._position_for_order = lambda order: Record(quantity=api.positions.get(LEGS[0], 0))
    broker.get_active_tracked_orders = lambda *_: []
    observer = Record(broker=broker, name="paper-fixture",
        create_order=lambda asset, quantity, side, **kwargs: Order(strategy="paper-fixture",
            asset=Asset(asset) if isinstance(asset, str) else asset, quantity=quantity, side=side, **kwargs))
    cursor = Mock()
    monkeypatch.setattr(paper, "connect_postgres", lambda **_: nullcontext(Record(cursor=lambda **_: nullcontext(cursor), commit=Mock())))
    monkeypatch.setattr(paper, "require_evidence_card", lambda *_: {"current_revision_id": str(uuid4())})
    api.cursor = cursor
    monkeypatch.setenv("ALPACA_PAPER_ORDER_PROJECT_ID", "space")
    monkeypatch.setenv("ALPACA_PAPER_ORDER_BUDGET_USD", "2500")
    return observer, api


def opening(runtime, key, symbol="RKLB", quantity=20, price="251.25"):
    return paper.submit_opening_order("space", "deck", "trader", symbol, quantity, price, key, observer=runtime[0])


def test_opening_order_preserves_legacy_identity_and_reconciles_a_lost_ack(runtime):
    observer, api = runtime
    api.drop_ack = True
    key = str(uuid4())
    order = opening(runtime, key)
    assert order["clientOrderId"] == paper._legacy_id("space", "deck", "trader", key)
    assert api.requests[0]["time_in_force"] == "opg"
    assert order["status"] == "accepted" and order["filledQuantity"] == 0
    assert opening(runtime, key) == order and len(api.requests) == 1
    api.fill(order["clientOrderId"], "partially_filled", 5, "250.5")
    assert paper.read_opening_order("space", "deck", "trader", key, observer=observer)["filledQuantity"] == 5
    api.fill(order["clientOrderId"], "canceled", 0)
    assert paper.read_opening_order("space", "deck", "trader", key, observer=observer)["status"] == "canceled"
    with pytest.raises(TradingBoundaryError, match="idempotency_conflict"):
        opening(runtime, key, price="252")


def test_opening_rejects_wrong_project_option_symbols_and_broker_buying_power(runtime):
    observer, api = runtime
    api.account.buying_power = "5000"
    with pytest.raises(TradingBoundaryError, match="insufficient_buying_power"):
        opening(runtime, str(uuid4()))
    with pytest.raises(TradingBoundaryError, match="invalid_equity_quantity"):
        opening(runtime, str(uuid4()), symbol=LEGS[0])
    with pytest.raises(TradingBoundaryError, match="project_not_configured"):
        paper.submit_opening_order("foreign", "deck", "trader", "RKLB", 1, "51", str(uuid4()), observer=observer)
    assert api.requests == []


def option_plan(monkeypatch, *, spread):
    legs = [{"contract": LEGS[0], "right": "call", "side": "buy", "strike": 45,
              "quantity": 100, "deliverableShares": 100, "premium": 3.0 if spread else 1.5}]
    if spread:
        legs.append({"contract": LEGS[1], "right": "call", "side": "sell", "strike": 50,
                     "quantity": 100, "deliverableShares": 100, "premium": 1.5})
    review = {"legs": legs, "symbol": "RKLB", "expiry": "2026-12-18", "reference": "verified",
              "scenario": {"combined": None, "idea": {"maxLoss": 15_000}}}
    plan = {"draft": {"symbol": "RKLB", "options": True, "status": "draft", "sourceRefs": ["forecast-ref"]}}
    monkeypatch.setattr(paper, "_plan", lambda *_, **__: (plan, {"staleDataSeconds": 900}))
    monkeypatch.setattr(paper, "_review_for_plan", lambda *_: review)
    monkeypatch.setattr(paper, "option_quote_preflight", lambda *_: {"status": "indicative"})
    return review


def portfolio(runtime, action="open", quantity=100, limit="1.50", request=None, *, side=None):
    if action == "close" and request is None:
        request = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2,
            observer=runtime[0])["nextCloseRequestId"]
    return paper.submit_portfolio_order("space", "deck", "trader", PLAN, 2, action, quantity, limit,
                                        request or str(uuid4()), side=side, observer=runtime[0])


def test_single_option_100_contracts_at_150_is_15000_not_150(runtime, monkeypatch):
    option_plan(monkeypatch, spread=False)
    observer, api = runtime
    api.account.options_buying_power = "14999.99"
    with pytest.raises(TradingBoundaryError, match="insufficient_buying_power"):
        portfolio(runtime)
    assert api.requests == []
    api.account.options_buying_power = "15000"
    opened = portfolio(runtime)
    assert opened["quantity"] == 100
    request = api.requests[0]
    assert (request["symbol"], request["position_intent"], request["time_in_force"]) == (LEGS[0], "buy_to_open", "day")
    api.fill(opened["clientOrderId"], "filled", 100, "1.50")
    closed = portfolio(runtime, "close", 100, "1.25")
    assert api.requests[1]["position_intent"] == "sell_to_close"
    api.fill(closed["clientOrderId"], "filled", 100, "1.25")
    read = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2, observer=observer)
    assert read["openQuantity"] == 0 and read["realizedPnlBeforeFeesUsd"] == -2500
    assert read['closedTradeId'] == paper.read_portfolio_order('space', 'deck', 'trader', PLAN, 2,
        observer=observer)['closedTradeId']
    assert any('broker_paper' in call.args[0] and 'completed' in call.args[1] for call in api.cursor.execute.call_args_list)


def test_atomic_spread_recovers_exact_size_and_partial_close(runtime, monkeypatch):
    option_plan(monkeypatch, spread=True)
    observer, api = runtime
    api.account.options_trading_level = 2
    with pytest.raises(TradingBoundaryError, match="permission_level_3"):
        portfolio(runtime)
    assert api.requests == []
    api.account.options_trading_level = 3
    api.drop_ack = True
    opened = portfolio(runtime)
    assert portfolio(runtime) == opened
    request = api.requests[0]
    assert (request["order_class"], request["qty"], request["limit_price"]) == ("mleg", 100, 1.50)
    assert request.get("symbol") is None and len(api.requests) == 1
    assert [(row["symbol"], row["ratio_qty"], row["position_intent"]) for row in request["legs"]] == [
        (LEGS[0], 1, "buy_to_open"), (LEGS[1], 1, "sell_to_open")]
    api.fill(opened["clientOrderId"], "filled", 100, "3.00", "1.50")
    request_id = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2,
        observer=observer)["nextCloseRequestId"]
    closed = portfolio(runtime, "close", 40, "-2.00", request_id)
    assert portfolio(runtime, "close", 40, "-2.00", request_id) == closed
    assert api.requests[1]["qty"] == 40 and api.requests[1]["limit_price"] == -2
    assert [leg["position_intent"] for leg in api.requests[1]["legs"]] == ["sell_to_close", "buy_to_close"]
    api.fill(closed["clientOrderId"], "filled", 40, "3.50", "1.50")
    read = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2, observer=observer)
    assert read["openQuantity"] == 60 and read["realizedPnlBeforeFeesUsd"] == 2000
    with pytest.raises(TradingBoundaryError, match="close_exceeds_plan_fill"):
        portfolio(runtime, "close", 61, "-2.00")
    assert len(api.requests) == 2


def test_stale_spread_never_reaches_broker_submission(runtime, monkeypatch):
    option_plan(monkeypatch, spread=True)
    monkeypatch.setattr(paper, "option_quote_preflight", lambda *_: {"status": "stale", "reason": "Refresh expired quote"})
    with pytest.raises(TradingBoundaryError, match="Refresh expired quote"):
        portfolio(runtime)
    assert runtime[1].requests == []


def test_equity_bracket_keeps_limit_and_reconciles_broker_triggered_exit(runtime, monkeypatch):
    observer, api = runtime
    plan = {"draft": {"symbol": "RKLB", "options": None, "status": "draft",
                      "stopPrice": 46, "takeProfitPrice": 54}}
    monkeypatch.setattr(paper, "_plan", lambda *_, **__: (plan, {"staleDataSeconds": 900}))
    order = portfolio(runtime, quantity=10, limit="50.00", side="buy")
    request = api.requests[0]
    assert (request["type"], request["order_class"], request["limit_price"]) == ("limit", "bracket", "50.0")
    pending = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2, observer=observer)
    assert pending["lifecycleStatus"] == "PENDING" and pending["entry"]["filledQuantity"] == 0
    parent = api.orders[order["clientOrderId"]]
    parent.status, parent.filled_qty, parent.filled_avg_price = "filled", "10", "50"
    api.positions["RKLB"] = 10
    active = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2, observer=observer)
    assert active["lifecycleStatus"] == "FILLED"
    assert active["managementStatus"] == "broker_protection_active" and active["nextCloseRequestId"] is None
    stop, target = parent.legs
    stop.status, stop.filled_qty, stop.filled_avg_price = "filled", "10", "45.90"
    target.status = "canceled"
    api.positions.clear()
    closed = paper.read_portfolio_order("space", "deck", "trader", PLAN, 2, observer=observer)
    assert closed["lifecycleStatus"] == "CLOSED"
    assert closed["managementStatus"] == "closed" and closed["realizedPnlBeforeFeesUsd"] == -41
    assert len(api.requests) == 1


def test_paper_order_with_saved_rsi_count_rule_rechecks_before_submitting(runtime, monkeypatch):
    from app.python_models import workbench_bots

    plan = {"draft": {"symbol": "RKLB", "options": None, "status": "draft", "paperBotRunId": PLAN}}
    monkeypatch.setattr(paper, '_plan', lambda *_, **__: (plan, {"staleDataSeconds": 900}))
    decision = {"action": "WAIT", "reason": "Qualified Count comparison failed"}
    check = Mock(return_value=decision)
    monkeypatch.setattr(workbench_bots, 'paper_rsi_decision', check)
    with pytest.raises(TradingBoundaryError, match='paper_rsi_entry_wait'):
        portfolio(runtime, quantity=1, limit='46.50', side='buy')
    assert runtime[1].requests == []
    decision.update(action='ENTRY_CONDITION', signedCount=2, forecastIds=['exact-forecast'])
    entry = portfolio(runtime, quantity=1, limit='46.50', side='buy')
    assert entry['status'] == 'accepted'
    assert any('"entryCount"' in str(call.args[1]) for call in runtime[1].cursor.execute.call_args_list)


def test_selected_plan_reopens_exact_paper_order_without_second_submit(runtime, monkeypatch):
    from app.python_models import alpaca_market_data, trading_evidence
    from app.python_models.portfolio_policy import normalize_allocation_policy, policy_hash
    from app.python_models.trading_portfolio_plans import QUANT_SELECTION_VERSION

    observer, api = runtime
    monkeypatch.setattr(paper, '_observer', lambda: observer)
    monkeypatch.setattr(trading_evidence, 'require_evidence_card', lambda *_: {'runtime_profile': 'trading'})
    monkeypatch.setattr(paper, '_plan', lambda *_, **__: (
        {'draft': {'symbol': 'RKLB', 'options': None, 'status': 'draft'}}, {'staleDataSeconds': 60}))
    quote = Record(status='available', latestQuoteBid=45, latestQuoteAsk=46,
                   quoteObservedAt=datetime.now(timezone.utc).isoformat())
    monkeypatch.setattr(alpaca_market_data, 'get_market_snapshot', lambda _: quote)
    api.cursor.fetchone.return_value = {'selection': {
        'version': QUANT_SELECTION_VERSION, 'portfolioCardId': 'trader', 'planId': PLAN,
        'revision': 1, 'quantity': 2, 'limitPrice': 46, 'side': 'buy',
        'expiresAt': (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
        'policyHash': policy_hash(normalize_allocation_policy(None)),
    }}
    execution = {'runtime': 'hermes', 'profile': 'trading', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}
    first = paper.execute_quant_selection('space', 'deck', 'trader', PLAN, execution)
    quote.quoteObservedAt = '2020-01-01T00:00:00Z'
    api.cursor.fetchone.return_value['selection']['expiresAt'] = '2020-01-01T00:00:00Z'
    retry = paper.execute_quant_selection('space', 'deck', 'trader', PLAN, execution)
    assert first['brokerOrder']['submission'] == 'submitted'
    assert retry['brokerOrder']['submission'] == 'reopened_existing'
    assert first['brokerOrder']['orderId'] == retry['brokerOrder']['orderId']
    assert len(api.requests) == 1 and 'quantSelectionId' in str(api.cursor.execute.call_args_list)


def test_legacy_assessment_cannot_submit_a_paper_order(runtime, monkeypatch):
    from app.python_models import trading_evidence
    monkeypatch.setattr(trading_evidence, 'require_evidence_card', lambda *_: {'runtime_profile': 'trading'})
    runtime[1].cursor.fetchone.return_value = {'selection': None}
    execution = {'runtime': 'hermes', 'profile': 'trading', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}
    with pytest.raises(TradingBoundaryError, match='exact_quant_selection_required'):
        paper.execute_quant_selection('space', 'deck', 'trader', PLAN, execution)
    assert runtime[1].requests == []


def test_daily_rsi_tick_only_closes_its_own_filled_position_with_fresh_quote(monkeypatch):
    from app.python_models import alpaca_market_data, workbench_bots

    row = {'card_id': 'trader', 'deck_id': 'deck', 'data_provenance': {'planId': PLAN, 'revision': 2, 'staleDataSeconds': 90}}
    observer = Record(broker=Record(api=Record(get_clock=lambda: Record(is_open=True))))
    reading = {'paperBot': {'action': 'EXIT_CONDITION', 'symbol': 'RKLB', 'forecastIds': ['actual-ref']},
               'openQuantity': 1, 'nextCloseRequestId': PLAN}
    submit = Mock(return_value={'orderId': 'broker-close'})
    monkeypatch.setattr(workbench_bots, '_authorized_rsi_runs', lambda _: [row])
    monkeypatch.setattr(paper, 'read_portfolio_order', lambda *_, **__: reading)
    monkeypatch.setattr(paper, 'submit_portfolio_order', submit)
    quote = Record(latestQuoteBid=46.20, latestQuoteAsk=46.22, quoteObservedAt='2020-01-01T00:00:00Z')
    monkeypatch.setattr(alpaca_market_data, 'get_market_snapshot', lambda _: quote)
    assert workbench_bots.manage_paper_rsi('space', observer) == []
    submit.assert_not_called()
    quote.quoteObservedAt = datetime.now(timezone.utc).isoformat()
    assert workbench_bots.manage_paper_rsi('space', observer) == [{'orderId': 'broker-close'}]
    assert submit.call_args.args == ('space', 'deck', 'trader', PLAN, 2, 'close', 1, '46.2', PLAN)
    assert submit.call_args.kwargs['exit_count']['forecastIds'] == ['actual-ref']
