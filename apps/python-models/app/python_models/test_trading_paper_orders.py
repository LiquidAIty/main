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


@pytest.mark.parametrize(("side", "duration", "purpose"), [("buy", "day", "open"), ("sell", "gtc", "short")])
def test_opening_order_uses_selected_terms_without_enforcing_allocation_estimate(monkeypatch, side, duration, purpose):
    cursor = Mock()
    cursor.fetchall.return_value = [{"card_id": "trader"}]
    connection = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(paper, "connect_postgres", lambda **_: nullcontext(connection))
    monkeypatch.setattr(paper, "require_evidence_card", lambda *_: {"runtime_profile": "quant-analyst"})
    monkeypatch.setattr(paper, "_execution_reference", lambda *_: {"sessionId": "session", "turnId": "turn"})
    monkeypatch.setattr(paper, "_scope", Mock())
    api = Mock()
    api.get_all_positions.return_value = []
    api.get_account.return_value = Record(status="ACTIVE", account_blocked=False, trading_blocked=False,
                                          buying_power="3000", shorting_enabled=True)
    api.get_asset.return_value = Record(symbol="FSLR", tradable=True, asset_class="us_equity",
                                        shortable=True, easy_to_borrow=True)
    observer = Record(broker=Record(api=api))
    monkeypatch.setattr(paper, "_observer", lambda: observer)
    monkeypatch.setattr(paper, "_lookup", lambda *_: None)
    monkeypatch.setattr(paper, "_recent", lambda *_: [])
    settings = Mock()
    monkeypatch.setattr(paper, "_portfolio_settings", settings)
    submit = Mock(return_value={"status": "accepted"})
    monkeypatch.setattr(paper, "_send", submit)
    retain = Mock(return_value="execution")
    monkeypatch.setattr(paper, "_retain_paper_run", retain)
    equity = Mock(wraps=paper._equity)
    monkeypatch.setattr(paper, "_equity", equity)

    result = paper.submit_opening_order("project", "deck", "quant", {}, "FSLR", 17, 147.68, 2500,
                                        side=side, time_in_force=duration)

    assert result == {"status": "accepted", "executionId": "execution"}
    assert submit.call_args.args[1] == paper.Ticket("FSLR", 17, side, Decimal("147.68"), duration)
    assert equity.call_args.args[2] == purpose
    settings.assert_not_called()
    retained = retain.call_args.args[-1]["executedPlan"]
    assert retained["allocationUsd"] == 2510.56
    assert retained["allocationEstimateUsd"] == 2500


def test_pyramid_uses_recorded_strategy_and_broker_without_a_budget_veto(monkeypatch):
    from app.python_models import workbench_bots

    cursor = Mock()
    cursor.fetchone.return_value = {"lifecycle_events": [
        {"kind": "entry_signal_observed", "reading": {"volatilityUnit": 2.0}},
    ]}
    connection = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(paper, "connect_postgres", lambda **_: nullcontext(connection))
    monkeypatch.setattr(paper, "_scope", Mock())
    monkeypatch.setattr(paper, "require_evidence_card", Mock())
    monkeypatch.setattr(paper, "_executed_trade", lambda *_: {"idempotency_key": "entry", "selection": {
        "instrument": "FSLR", "assetClass": "equity", "allocationUsd": 200, "workbenchRunId": "tested-strategy",
    }})
    entry = Record(order_class="simple", qty="2", filled_qty="2", status="filled",
                   filled_avg_price="100", filled_at=datetime.now(timezone.utc))
    monkeypatch.setattr(paper, "_booked_orders", lambda *_: ([entry], []))
    monkeypatch.setattr(paper, "_lookup", lambda *_: None)
    monkeypatch.setattr(paper, "_recent", lambda *_: [])
    cutoff = '2026-11-24T21:00:00Z'
    decision = Mock(return_value={"action": "PYRAMID", "cutoff": cutoff})
    monkeypatch.setattr(workbench_bots, "paper_rsi_decision", decision)
    api = Mock()
    api.get_all_positions.return_value = [Record(symbol="FSLR", qty="2")]
    api.get_asset.return_value = Record(symbol="FSLR", tradable=True, asset_class="us_equity")
    api.get_account.return_value = Record(status="ACTIVE", account_blocked=False, trading_blocked=False, buying_power="3000")
    submit = Mock(return_value={"status": "accepted"})
    monkeypatch.setattr(paper, "_send", submit)

    result = paper.submit_portfolio_order("project", "deck", "trader", None, None, "pyramid", 2, "112",
        paper._pyramid_request("entry", cutoff), side="buy", observer=Record(broker=Record(api=api)), execution_id="execution")

    assert result == {"status": "accepted"}
    assert decision.call_args.kwargs["add_basis"] == (100.0, 1, 2.0)
    assert submit.call_args.args[1] == paper.Ticket("FSLR", 2, "buy", Decimal("112.00"))


def test_daily_rsi_tick_only_closes_its_own_filled_position_with_fresh_quote(monkeypatch):
    from app.python_models import alpaca_market_data, workbench_bots

    row = {'card_id': 'trader', 'deck_id': 'deck', 'data_provenance': {'planId': PLAN, 'revision': 2, 'staleDataSeconds': 90}}
    observer = Record(broker=Record(api=Record(get_clock=lambda: Record(is_open=True))))
    reading = {'paperBot': {'action': 'SELL', 'symbol': 'RKLB', 'forecastIds': ['actual-ref']},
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
    assert submit.call_args.kwargs['exit_strategy']['action'] == 'SELL'
