"""Focused tests for truthful automation, scheduler and assignment diagnostics."""

# Entity: Trading
# Relationship: Verifies the existing adaptive paper scheduler is reported instead of the unrelated daily RSI flag and that state exposes bounded assignment counts.

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.python_models import adaptive_trade_forecasts as adaptive
from app.python_models import trading_broker_observation as observation
from app.python_models import trading_tool_operations as operations


def test_automation_status_exposes_jobs_next_run_and_paused_state(monkeypatch):
    class Scheduler:
        running = True

        def get_jobs(self):
            return [
                SimpleNamespace(id="ticker-paper-management", next_run_time=None, pending=False),
                SimpleNamespace(id="quarterly-paper-study-mark",
                                next_run_time=SimpleNamespace(isoformat=lambda: "2027-01-01T10:00:00+00:00"),
                                pending=False),
            ]

    monkeypatch.setattr(adaptive, "_automation_scheduler", Scheduler())
    monkeypatch.setattr(adaptive, "_automation_enabled", SimpleNamespace(is_set=lambda: True))
    result = adaptive.automation_status()
    assert result["running"] is True
    assert result["available"] is True and result["schedulerRunning"] is True
    assert [job["id"] for job in result["jobs"]] == ["quarterly-paper-study-mark", "ticker-paper-management"]
    assert result["jobs"][0]["paused"] is False
    assert result["jobs"][0]["nextRunAt"] == "2027-01-01T10:00:00+00:00"
    assert result["jobs"][1]["paused"] is True


def test_lumibot_readiness_follows_adaptive_scheduler_not_paper_rsi(monkeypatch):
    monkeypatch.setattr(adaptive, "automation_status", lambda: {
        "running": True, "available": True, "schedulerRunning": True,
        "jobs": [{"id": "ticker-paper-management", "nextRunAt": None, "paused": True, "pending": False}],
    })
    from app.python_models import workbench_bots
    monkeypatch.setattr(workbench_bots, "paper_rsi_running", lambda: False)
    readiness = observation.lumibot_readiness()
    assert readiness["lifecycle"]["status"] == "running"
    assert readiness["lifecycle"]["scheduler"] == "running"
    assert readiness["lifecycle"]["paperRsiRunning"] is False
    assert readiness["lifecycle"]["jobs"][0]["id"] == "ticker-paper-management"


def test_get_state_reports_scheduler_and_bounded_assignment_counts(monkeypatch):
    import httpx
    from app.python_models import trading_jobs
    state = {
        "cardId": "card_trader", "connection": {"provider": "alpaca"},
        "observedAt": "2027-01-01T00:00:00Z", "paperAccounts": None,
        "allocation": {key: None for key in ("policyHash", "policySaved", "allocationComplete",
                                              "reservedCapitalUsd", "minimumLiquidReserveUsd",
                                              "availableUnreservedCashUsd")},
        "portfolio": {"cashUsd": 10, "equityCurve": [{"value": 1}]},
        "positions": [], "workingOrders": [], "managedExecutions": [],
    }
    monkeypatch.setattr(trading_jobs, "read_portfolio_context", lambda **kwargs: state)
    monkeypatch.setenv("ALPACA_PAPER_ORDER_PROJECT_ID", "project")
    monkeypatch.setenv("PYTHON_RAILS_URL", "http://rails:8003")

    def read(url, *, params, **kwargs):
        assert url == "http://rails:8003/trading/automation"
        assert params == {"projectId": "project", "deckId": "deck", "cardId": "card_trader"}
        return httpx.Response(200, request=httpx.Request("GET", url), json={
            "running": True, "available": True, "schedulerRunning": True, "jobs": [],
            "assignments": [{"status": "open", "running": True}, {"status": "open", "running": True},
                            {"status": "waiting_for_entry", "running": False}],
        })

    monkeypatch.setattr(httpx, "get", read)
    result = asyncio.run(operations.trading_get_state_tool(
        projectId="project", deckId="deck", _callerCardId="card_main", limit=1,
    ))
    assert result["engine"]["lifecycle"]["activeStrategies"] == 2
    assert result["automation"]["assignments"] == {
        "total": 3, "active": 2, "paused": 1,
        "statuses": {"open": 2, "waiting_for_entry": 1},
        "reportedBy": "trading/automation",
    }
    assert result["automation"]["nextAssignmentOffset"] == 1
    assert result["automation"]["observedAt"]
    assert "equityCurve" not in result["portfolio"]


def test_unreachable_scheduler_has_unknown_running_state(monkeypatch):
    import httpx

    monkeypatch.setenv("ALPACA_PAPER_ORDER_PROJECT_ID", "project")
    monkeypatch.setenv("PYTHON_RAILS_URL", "http://rails:8003")

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("fixture outage")

    monkeypatch.setattr(httpx, "get", unavailable)
    automation, assignments = operations._read_portfolio_automation("project", "deck", "card_trader")
    assert automation["configured"] is True
    assert automation["status"] == "unavailable"
    assert automation["running"] is None and automation["schedulerRunning"] is None
    assert assignments is None
