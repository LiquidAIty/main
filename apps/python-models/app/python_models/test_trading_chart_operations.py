"""Focused tests for isolated LiquidAIty chart contexts and local renders.

# Entity: Trading
# Relationship: Proves named chart contexts stay separate by Card/conversation, reuse the existing indicator library and expose bounded candle pages plus MCP image content.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import json

import pytest
from mcp.types import ImageContent, TextContent

from app.application_tool_error import ApplicationToolError
from app.python_models import trading_chart_operations as charts


def _history(count: int = 45) -> list[dict]:
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        close = 100.0 + index + (index % 3) * 0.4
        stamp = start + timedelta(days=index)
        rows.append({
            "timestamp": stamp.isoformat(), "availableAfter": (stamp + timedelta(days=1)).isoformat(),
            "open": close - 0.5, "high": close + 1.2, "low": close - 1.3, "close": close,
            "volume": 1000.0 + index * 10,
        })
    return rows


@pytest.fixture
def no_grant(monkeypatch):
    monkeypatch.setattr(charts, "_require_chart_grant", lambda *args: None)


@pytest.fixture
def fake_history(monkeypatch):
    rows = _history()

    def history_for_range(symbol, timeframe, start, end, max_bars):
        return rows[-max_bars:], {
            "cutoff": rows[-1]["availableAfter"], "feed": "iex",
            "source": "LiquidAIty test fixture bars", "warnings": [],
            "limitedToMaxBars": False, "rangeClipped": False, "availableHistoryCount": len(rows),
        }

    monkeypatch.setattr(charts, "_history_for_range", history_for_range)
    return rows


def test_chart_operations_publish_read_only_exact_role_grants():
    definitions = {item.canonical_id: item for item in charts.trading_chart_operation_definitions()}
    assert set(definitions) == {
        "trading.chart_inspect", "trading.chart_candles", "trading.chart_image",
    }
    assert {item.access for item in definitions.values()} == {"read"}
    assert all(item.grant_eligible for item in definitions.values())
    assert all(item.grant_profiles == charts._CHART_PROFILES for item in definitions.values())
    assert definitions["trading.chart_inspect"].parameters_schema["properties"]["symbol"]["pattern"]
    assert set(definitions["trading.chart_image"].parameters_schema["properties"]) == {
        "contextId", "width", "height",
    }
    assert set(definitions["trading.chart_candles"].parameters_schema["properties"]) == {
        "contextId", "offset", "limit",
    }
    assert "conversationId" in definitions["trading.chart_inspect"].dispatcher_context_arguments


def test_same_context_id_is_isolated_by_card_and_conversation(no_grant, fake_history):
    charts._clear_chart_contexts_for_tests()
    async def call(card: str, conversation: str, symbol: str):
        return await charts.trading_chart_inspect(
            "shared-name", symbol, "1Day", indicators=[{"id": "ema", "length": 9}],
            projectId="project-a", deckId="deck-a", _callerCardId=card,
            conversationId=conversation,
        )
    quant = asyncio.run(call("quant", "conversation-a", "AAPL"))
    designer = asyncio.run(call("designer", "conversation-a", "MSFT"))
    quant_again = asyncio.run(charts.trading_chart_inspect(
        "shared-name", projectId="project-a", deckId="deck-a",
        _callerCardId="quant", conversationId="conversation-a",
    ))
    assert quant["contextId"] == designer["contextId"] == "shared-name"
    assert quant["symbol"] == quant_again["symbol"] == "AAPL"
    assert designer["symbol"] == "MSFT"
    assert quant["revision"] == designer["revision"] == 1
    assert quant["indicators"]["requested"][0]["length"] == 9
    assert "priceIndicators" not in json.dumps(quant)
    other_conversation = asyncio.run(call("quant", "conversation-b", "NVDA"))
    assert other_conversation["revision"] == 1
    assert asyncio.run(charts.trading_chart_inspect(
        "shared-name", projectId="project-a", deckId="deck-a",
        _callerCardId="quant", conversationId="conversation-a",
    ))["symbol"] == "AAPL"


def test_candles_are_bounded_newest_first_pages(no_grant, fake_history):
    charts._clear_chart_contexts_for_tests()
    common = dict(projectId="project-a", deckId="deck-a", _callerCardId="quant",
                  conversationId="conversation-a")
    asyncio.run(charts.trading_chart_inspect(
        "spy", "SPY", "1Day", maxBars=25, **common,
    ))
    first = asyncio.run(charts.trading_chart_candles(
        "spy", offset=0, limit=10, **common,
    ))
    second = asyncio.run(charts.trading_chart_candles(
        "spy", offset=10, limit=10, **common,
    ))
    last = asyncio.run(charts.trading_chart_candles(
        "spy", offset=20, limit=10, **common,
    ))
    assert first["totalBars"] == 25
    assert first["returned"] == 10 and first["nextOffset"] == 10
    assert second["returned"] == 10 and second["nextOffset"] == 20
    assert last["returned"] == 5 and last["nextOffset"] is None
    assert first["candles"][0]["timestamp"] < first["candles"][-1]["timestamp"]
    assert first["candles"][-1]["timestamp"] == fake_history[-1]["timestamp"]
    assert second["candles"][-1]["timestamp"] < first["candles"][0]["timestamp"]
    assert all(set(row) == {"timestamp", "availableAfter", "open", "high", "low", "close", "volume"}
               for row in first["candles"])
    with pytest.raises(ApplicationToolError, match="context_not_found"):
        asyncio.run(charts.trading_chart_candles(
            "missing", **common,
        ))


def test_backtest_fills_become_entry_exit_markers(monkeypatch, fake_history):
    monkeypatch.setattr("app.python_models.trading_backtest.read_backtest", lambda *args: {
        "backtestId": "bt-1", "bot": "fixture", "mode": "historical_simulation_only",
        "symbols": ["SPY"], "timeframe": "1Day", "decisions": [{"eligibleAction": "ENTER"}],
        "fills": [
            {"symbol": "SPY", "side": "buy", "quantity": 2, "timestamp": fake_history[5]["timestamp"]},
            {"symbol": "SPY", "side": "sell", "quantity": 2, "timestamp": fake_history[12]["timestamp"]},
            {"symbol": "MSFT", "side": "buy", "quantity": 1, "timestamp": fake_history[12]["timestamp"]},
        ],
    })
    signals, markers = charts._backtest_overlay(
        "project-a", "deck-a", "bt-1", "SPY", "1Day", fake_history,
    )
    assert signals["fillCount"] == 2
    assert signals["entryMarkers"] == 1 and signals["exitMarkers"] == 1
    assert [marker["shape"] for marker in markers] == ["arrowUp", "arrowDown"]
    assert all(marker["time"] in {charts._epoch_seconds(row["timestamp"]) for row in fake_history}
               for marker in markers)


def test_chart_image_returns_real_mcp_image_content(no_grant, fake_history, monkeypatch):
    charts._clear_chart_contexts_for_tests()
    common = dict(projectId="project-a", deckId="deck-a", _callerCardId="analyst",
                  conversationId="conversation-a")
    asyncio.run(charts.trading_chart_inspect("a-name", "SPY", "1Day", maxBars=30, **common))
    png = b"\x89PNG\r\n\x1a\n" + b"fixture-image"
    monkeypatch.setattr(charts, "_render_local_chart", lambda *args: (png, {"ok": True}))
    result = asyncio.run(charts.trading_chart_image("a-name", width=1200, height=800, **common))
    assert result.is_error is False
    assert isinstance(result.content[0], TextContent)
    assert isinstance(result.content[1], ImageContent)
    assert result.content[1].mime_type == "image/png"
    assert base64.b64decode(result.content[1].data) == png
    assert result.structured_content["contextId"] == "a-name"
    assert result.structured_content["bytes"] == len(png)
    assert result.structured_content["renderer"].startswith("local-only")
