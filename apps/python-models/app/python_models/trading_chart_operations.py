"""Named local chart contexts backed by LiquidAIty's existing trading evidence."""

# Entity: Trading
# Relationship: Builds owner-scoped chart contexts from completed LiquidAIty candles, existing indicator calculations and retained backtest fills, and exposes bounded notes and local-only rendered images through MCP.

from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import RLock
from typing import Any, get_args

from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import ValidationError
from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from app.python_models.chart_lines import ChartLine, ChartRequest, chart_lines
from app.python_models.operation_definition import OperationDefinition
from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError, utc_now_text
from app.python_models.trading_evidence import require_evidence_card
from app.python_models.trading_forecast import (
    TradingForecastError,
    _INTERVALS,
    _prepare_history,
    _read_completed_pool,
    _timestamp,
)


_CHART_PROFILES = frozenset({"quant-analyst", "trading", "signal-analyst", "agent-gjt2ed"})
_MAX_CONTEXTS = 64
_CONTEXT_LOCK = RLock()
_CONTEXTS: "OrderedDict[tuple[str, str, str, str, str], dict[str, Any]]" = OrderedDict()
_RENDERER = Path(__file__).resolve().parents[4] / "integrations" / "tradingview-mcp" / "local-render.mjs"
_TIMEFRAMES = tuple(_INTERVALS)
_LINE_IDS = get_args(ChartLine.model_fields["id"].annotation)
_PRICE_OVERLAYS = frozenset({
    "ema", "sma", "rma", "wma", "vwma", "hma", "dema", "tema", "bands",
    "donchian", "supertrend",
})
_CONTEXT_ID = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"}
_SYMBOL = {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9.]{0,14}$"}
_TIMESTAMP = {"type": "string", "minLength": 10, "maxLength": 40,
              "description": "ISO-8601 date or date-time. Date-only start/end values cover that UTC day."}
_INDICATOR = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "enum": list(_LINE_IDS)},
        "source": {"type": "string", "enum": ["price", "volume"], "default": "price"},
        "length": {"type": "integer", "minimum": 2, "maximum": 120, "default": 20},
        "multiplier": {"type": "number", "minimum": 0, "maximum": 10, "default": 2},
    },
    "required": ["id"],
    "additionalProperties": False,
}
_BASE_COLORS = {
    "ema9": ("EMA 9", "#e6c568", 2, "line"),
    "vwap": ("Anchored VWAP", "#54e1ca", 3, "line"),
    "bollingerUpper": ("Upper band", "#8db5d0", 1, "line"),
    "bollingerMiddle": ("Middle band", "#7199b6", 1, "line"),
    "bollingerLower": ("Lower band", "#8db5d0", 1, "line"),
    "bollingerMacdMeanPrice": ("Bollinger / MACD", "#9fb7c9", 1, "line"),
    "macd": ("MACD", "#efac63", 2, "line"),
    "macdSignal": ("Signal", "#65b9e8", 2, "line"),
    "macdHistogram": ("MACD histogram", "#efac63", 1, "histogram"),
}
_LINE_COLORS = ("#c19aed", "#efac63", "#65b9e8", "#54e1ca", "#ef9950", "#e6c568")


def _clear_chart_contexts_for_tests() -> None:
    with _CONTEXT_LOCK:
        _CONTEXTS.clear()


def _require_chart_grant(project_id: str, deck_id: str, card_id: str, operation: str) -> None:
    try:
        with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
            require_evidence_card(cursor, project_id, deck_id, card_id, operation)
    except TradingBoundaryError as error:
        raise ApplicationToolError(str(error)) from None


def _safe_number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _parse_time(value: str | None, *, end: bool = False) -> Any | None:
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text = text + ("T23:59:59.999999Z" if end else "T00:00:00Z")
    try:
        return _timestamp(text)
    except (TradingForecastError, ValueError, TypeError):
        raise ApplicationToolError("trading_chart_timestamp_invalid") from None


def _epoch_seconds(stamp: Any) -> int:
    return int(_timestamp(str(stamp)).timestamp())


def _context_key(project_id: str, deck_id: str, card_id: str,
                 conversation_id: str, context_id: str) -> tuple[str, str, str, str, str]:
    return (project_id, deck_id, card_id, conversation_id, context_id)


def _store_context(key: tuple[str, str, str, str, str], value: dict[str, Any]) -> dict[str, Any]:
    with _CONTEXT_LOCK:
        previous = _CONTEXTS.get(key)
        value["revision"] = int(previous.get("revision", 0)) + 1 if previous else 1
        value["updatedAt"] = utc_now_text()
        _CONTEXTS[key] = value
        _CONTEXTS.move_to_end(key)
        while len(_CONTEXTS) > _MAX_CONTEXTS:
            _CONTEXTS.popitem(last=False)
    return value


def _get_context(key: tuple[str, str, str, str, str]) -> dict[str, Any] | None:
    with _CONTEXT_LOCK:
        value = _CONTEXTS.get(key)
        if value is not None:
            _CONTEXTS.move_to_end(key)
        return value


def _history_for_range(symbol: str, timeframe: str, start: Any | None, end: Any | None,
                       max_bars: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    cutoff = end if end is not None else now
    if cutoff > now:
        raise ApplicationToolError("trading_chart_end_in_future")
    if start is not None and start >= cutoff:
        raise ApplicationToolError("trading_chart_range_invalid")
    days = max(1214, 400 * {"1Week": 8, "1Month": 32, "3Month": 93}.get(timeframe, 1))
    bars = _read_completed_pool(symbol, timeframe, cutoff - timedelta(days=days), cutoff, 400)
    if bars.status != "available" or bars.diagnostics:
        raise ApplicationToolError(
            "trading_chart_history_unavailable:" + (bars.diagnostics or bars.status or "unknown")
        )
    try:
        history, warnings = _prepare_history(bars, cutoff, 400, require_full_window=False)
    except TradingForecastError as error:
        raise ApplicationToolError(str(error)) from None
    loaded = [{**row, "timestamp": row["timestamp"], "availableAfter": row["availableAfter"]}
              for row in history]
    original_count = len(loaded)
    if start is not None:
        loaded = [row for row in loaded if _timestamp(row["timestamp"]) >= start]
    if not loaded:
        raise ApplicationToolError("trading_chart_range_empty")
    limited = len(loaded) > max_bars
    if limited:
        loaded = loaded[-max_bars:]
    range_clipped = bool(getattr(bars, "truncated", False) and start is not None
                         and original_count and _timestamp(history[0]["timestamp"]) > start)
    return loaded, {
        "cutoff": cutoff.isoformat(), "feed": bars.feed or "",
        "source": f"LiquidAIty completed bars · Alpaca {str(bars.feed or 'provider').upper()}",
        "warnings": list(warnings) + (
            ["Requested start precedes the bounded 400-bar source window."]
            if range_clipped else []
        ),
        "limitedToMaxBars": limited,
        "rangeClipped": range_clipped,
        "availableHistoryCount": original_count,
    }


def _validate_indicators(indicators: list[dict[str, Any]]) -> list[ChartLine]:
    parsed: list[ChartLine] = []
    try:
        for raw in indicators:
            item = dict(raw)
            if "multiplier" in item and isinstance(item["multiplier"], int):
                item["multiplier"] = float(item["multiplier"])
            parsed.append(ChartLine.model_validate(item))
        if len({item.id for item in parsed}) != len(parsed):
            raise ValueError("Duplicate indicator selection.")
    except (ValidationError, ValueError, TypeError) as error:
        raise ApplicationToolError(f"trading_chart_indicators_invalid:{type(error).__name__}") from None
    return parsed


def _finite_series(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    result = []
    for row in rows:
        value = _safe_number(row.get(key))
        if value is None:
            continue
        result.append({"time": _epoch_seconds(row["timestamp"]), "value": value})
    return result


def _custom_series_from_indicators(lines: list[ChartLine], response: dict[str, Any],
                                    history: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    series: list[dict[str, Any]] = []
    summary: list[dict[str, Any]] = []
    values_by_id: dict[str, list[dict[str, Any]]] = {}
    for line in response.get("lines", []):
        values = line.get("values") or []
        key = str(line.get("id") or "")
        values_by_id.setdefault(key, []).append({
            "name": str(line.get("name") or key),
            "source": str(line.get("source") or "price"),
            "values": values,
        })
    for index, line in enumerate(lines):
        labels = values_by_id.get(line.id, [])
        for subindex, label in enumerate(labels):
            values = label["values"]
            if not isinstance(values, list) or len(values) != len(history):
                continue
            points = []
            for row, value in zip(history, values):
                number = _safe_number(value)
                if number is not None:
                    points.append({"time": _epoch_seconds(row["timestamp"]), "value": number})
            if not points:
                continue
            pane = ("price" if line.id in _PRICE_OVERLAYS and line.source == "price"
                    else "cvd" if line.source == "volume" else "oscillator")
            color = _LINE_COLORS[(index * 2 + subindex) % len(_LINE_COLORS)]
            series.append({
                "id": f"indicator-{index}-{subindex}",
                "kind": "line", "label": label["name"][:80], "pane": pane,
                "color": color, "lineWidth": 2, "lineStyle": "solid", "data": points,
            })
    for line in lines:
        labels = values_by_id.get(line.id, [])
        summary.append({
            "id": line.id, "source": line.source, "length": line.length,
            "multiplier": line.multiplier,
            "lines": [{
                "name": label["name"],
                "pointCount": sum(1 for value in label["values"] if _safe_number(value) is not None),
                "last": next((_safe_number(value) for value in reversed(label["values"])
                              if _safe_number(value) is not None), None),
            } for label in labels],
        })
    return series, summary


def _backtest_overlay(project_id: str, deck_id: str, backtest_id: str, symbol: str,
                      timeframe: str, history: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from app.python_models.trading_backtest import read_backtest
    try:
        payload = read_backtest(project_id, deck_id, backtest_id)
    except (ApplicationToolError, TradingBoundaryError) as error:
        raise ApplicationToolError(str(error)) from None
    stored_symbols = [str(value).upper() for value in payload.get("symbols", [])]
    if symbol not in stored_symbols:
        raise ApplicationToolError("trading_chart_backtest_symbol_mismatch")
    stored_frame = str(payload.get("timeframe") or payload.get("interval") or "")
    if stored_frame and stored_frame != timeframe:
        raise ApplicationToolError("trading_chart_backtest_timeframe_mismatch")
    bar_times = [_epoch_seconds(row["timestamp"]) for row in history]
    marker_times = {time for time in bar_times}
    markers = []
    fills = payload.get("fills") if isinstance(payload.get("fills"), list) else []
    matched = 0
    for ordinal, fill in enumerate(fills):
        if not isinstance(fill, dict) or str(fill.get("symbol") or "").upper() != symbol:
            continue
        timestamp = str(fill.get("timestamp") or fill.get("session") or "").strip()
        if not timestamp:
            continue
        try:
            stamp = _timestamp(timestamp + ("T12:00:00Z" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", timestamp) else ""))
        except TradingForecastError:
            continue
        epoch = int(stamp.timestamp())
        if epoch not in marker_times:
            earlier = [value for value in bar_times if value <= epoch]
            if not earlier:
                continue
            epoch = earlier[-1]
            if epoch not in marker_times:
                continue
        side = str(fill.get("side") or "").lower()
        if side not in {"buy", "sell"}:
            continue
        quantity = _safe_number(fill.get("quantity"))
        label = side.upper() + (f" {quantity:g}" if quantity is not None else "")
        markers.append({
            "id": f"bt-{ordinal + 1}-{len(markers) + 1}", "time": epoch,
            "position": "belowBar" if side == "buy" else "aboveBar",
            "shape": "arrowUp" if side == "buy" else "arrowDown",
            "color": "#22c55e" if side == "buy" else "#ef4444",
            "text": label[:120],
        })
        matched += 1
    sells = sum(1 for marker in markers if marker["shape"] == "arrowDown")
    decisions = payload.get("decisions") if isinstance(payload.get("decisions"), list) else []
    return {
        "backtestId": str(payload.get("backtestId") or backtest_id),
        "bot": payload.get("bot"),
        "mode": payload.get("mode"),
        "fillCount": matched, "entryMarkers": len(markers) - sells, "exitMarkers": sells,
        "decisionCount": len(decisions),
        "omittedFills": len(fills) - matched,
    }, markers


def _build_chart_context(project_id: str, deck_id: str, card_id: str, conversation_id: str,
                         context_id: str, symbol: str, timeframe: str, *,
                         start: Any | None = None, end: Any | None = None,
                         max_bars: int = 160, indicators: list[dict[str, Any]] | None = None,
                         backtest_id: str | None = None, theme: str = "dark") -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9.]{0,14}", normalized):
        raise ApplicationToolError("trading_chart_symbol_invalid")
    if timeframe not in _INTERVALS:
        raise ApplicationToolError("trading_chart_timeframe_unsupported")
    lines = _validate_indicators(indicators or [])
    history, coverage = _history_for_range(normalized, timeframe, start, end, max_bars)
    try:
        response = chart_lines(ChartRequest(
            projectId=project_id, deckId=deck_id, cardId=card_id,
            history=history, lines=lines,
        ))
    except (ValueError, TypeError, KeyError, IndexError) as error:
        raise ApplicationToolError(f"trading_chart_indicators_unavailable:{type(error).__name__}") from error
    points = response.get("points") if isinstance(response.get("points"), list) else []
    latest = {key: _safe_number(points[-1].get(key)) for key in
              ("ema9", "vwap", "bollingerUpper", "bollingerMiddle", "bollingerLower",
               "bollingerMacdMeanPrice", "macd", "macdSignal", "macdHistogram")} if points else {}
    base_series = []
    if points:
        for key, (label, color, width, kind) in _BASE_COLORS.items():
            data = _finite_series(points, key)
            if not data:
                continue
            base_series.append({
                "id": f"baseline-{key}", "kind": kind, "label": label,
                "pane": "oscillator" if key.startswith("macd") else "price",
                "color": color, "lineWidth": width, "lineStyle": "solid", "data": data,
            })
    requested_series, indicator_summary = _custom_series_from_indicators(lines, response, history)
    signals, markers = (None, [])
    if backtest_id:
        signals, markers = _backtest_overlay(
            project_id, deck_id, backtest_id, normalized, timeframe, history
        )
    context = {
        "projectId": project_id, "deckId": deck_id, "contextId": context_id,
        "symbol": normalized, "timeframe": timeframe, "theme": theme,
        "feed": coverage["feed"], "source": coverage["source"],
        "cutoff": coverage["cutoff"], "warnings": coverage["warnings"],
        "limitedToMaxBars": coverage["limitedToMaxBars"], "rangeClipped": coverage["rangeClipped"],
        "maxBars": max_bars, "requestedStart": start.isoformat() if start is not None else None,
        "requestedEnd": end.isoformat() if end is not None else None,
        "history": history, "baselineLatest": latest,
        "indicatorSummary": indicator_summary,
        "customSeries": base_series + requested_series, "markers": markers, "signals": signals,
        "createdAt": utc_now_text(),
    }
    return _store_context(
        _context_key(project_id, deck_id, card_id, conversation_id, context_id), context
    )


def _summary(context: dict[str, Any]) -> dict[str, Any]:
    history = context["history"]
    first, last = history[0], history[-1]
    indicators = {
        "engine": "LiquidAIty existing chart calculations",
        "baselineSettings": {
            "ema": 9, "bollinger": 20, "bollingerStdDev": 2,
            "macd": [12, 26, 9], "vwap": "latest confirmed pivot anchor",
        },
        "latest": context.get("baselineLatest") or {},
        "requested": context.get("indicatorSummary") or [],
    }
    return {
        "status": "ready", "contextId": context["contextId"],
        "revision": context["revision"], "symbol": context["symbol"],
        "timeframe": context["timeframe"], "feed": context["feed"],
        "source": context["source"], "cutoff": context["cutoff"],
        "range": {
            "firstBarAt": first["timestamp"], "lastBarAt": last["timestamp"],
            "barCount": len(history), "requestedStart": context.get("requestedStart"),
            "requestedEnd": context.get("requestedEnd"),
            "limitedToMaxBars": context["limitedToMaxBars"],
            "rangeClipped": context["rangeClipped"],
        },
        "lastCandle": {key: last.get(key) for key in
                       ("timestamp", "availableAfter", "open", "high", "low", "close", "volume")},
        "indicators": indicators,
        "signals": context.get("signals"),
        "warnings": context.get("warnings") or [],
        "isolation": "Project + Card/profile + Hermes conversation + contextId",
        "evidenceActions": ["trading.chart_candles", "trading.chart_image"],
    }


async def trading_chart_inspect(
    contextId: str, symbol: str | None = None, timeframe: str | None = None,
    start: str | None = None, end: str | None = None, maxBars: int = 160,
    indicators: list[dict[str, Any]] | None = None, backtestId: str | None = None,
    theme: str = "dark", *, projectId: str = "", deckId: str = "",
    _callerCardId: str = "", conversationId: str = "",
) -> dict[str, Any]:
    _require_chart_grant(projectId, deckId, _callerCardId, "trading.chart_inspect")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", contextId):
        raise ApplicationToolError("trading_chart_context_id_invalid")
    key = _context_key(projectId, deckId, _callerCardId, conversationId, contextId)
    if symbol is None and timeframe is None:
        existing = _get_context(key)
        if existing is None:
            raise ApplicationToolError("trading_chart_context_not_found")
        return _summary(existing)
    if not symbol or not timeframe:
        raise ApplicationToolError("trading_chart_symbol_and_timeframe_required")
    if type(maxBars) is not int or not 20 <= maxBars <= 400:
        raise ApplicationToolError("trading_chart_max_bars_invalid")
    if theme not in {"dark", "light"}:
        raise ApplicationToolError("trading_chart_theme_invalid")
    parsed_start, parsed_end = _parse_time(start), _parse_time(end, end=True)
    context = await asyncio.to_thread(
        _build_chart_context, projectId, deckId, _callerCardId, conversationId,
        contextId, symbol, timeframe, start=parsed_start, end=parsed_end,
        max_bars=maxBars, indicators=indicators or [], backtest_id=backtestId, theme=theme,
    )
    return _summary(context)


async def trading_chart_candles(
    contextId: str, offset: int = 0, limit: int = 60, *, projectId: str = "",
    deckId: str = "", _callerCardId: str = "", conversationId: str = "",
) -> dict[str, Any]:
    _require_chart_grant(projectId, deckId, _callerCardId, "trading.chart_candles")
    if type(offset) is not int or not 0 <= offset <= 10_000:
        raise ApplicationToolError("trading_chart_page_invalid")
    if type(limit) is not int or not 1 <= limit <= 120:
        raise ApplicationToolError("trading_chart_page_invalid")
    context = _get_context(_context_key(projectId, deckId, _callerCardId, conversationId, contextId))
    if context is None:
        raise ApplicationToolError("trading_chart_context_not_found")
    history = context["history"]
    end = len(history) - offset
    if end <= 0:
        raise ApplicationToolError("trading_chart_page_out_of_range")
    start = max(0, end - limit)
    rows = [{key: row.get(key) for key in
             ("timestamp", "availableAfter", "open", "high", "low", "close", "volume")}
            for row in history[start:end]]
    covered = end - start
    return {
        "contextId": context["contextId"], "revision": context["revision"],
        "symbol": context["symbol"], "timeframe": context["timeframe"],
        "totalBars": len(history), "offset": offset, "limit": limit,
        "returned": len(rows), "nextOffset": offset + covered if start > 0 else None,
        "order": "ascending within page, newest page first",
        "candles": rows,
    }


def _render_input(context: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    bars = []
    for row in context["history"]:
        bar = {"time": _epoch_seconds(row["timestamp"]),
               "open": float(row["open"]), "high": float(row["high"]),
               "low": float(row["low"]), "close": float(row["close"])}
        volume = _safe_number(row.get("volume"))
        if volume is not None:
            bar["volume"] = volume
        bars.append(bar)
    return {
        "bars": bars, "symbol": context["symbol"], "timeframe": context["timeframe"],
        "source": context["source"][:120], "theme": context.get("theme", "dark"),
        "customSeries": context.get("customSeries", []), "levels": [],
        "zones": [], "markers": context.get("markers", []),
        "width": width, "height": height,
    }


def _render_local_chart(context: dict[str, Any], width: int, height: int) -> tuple[bytes, dict[str, Any]]:
    node = shutil.which("node")
    if node is None:
        raise ApplicationToolError("trading_chart_renderer_node_unavailable")
    if not _RENDERER.is_file():
        raise ApplicationToolError("trading_chart_renderer_unavailable")
    temporary = tempfile.TemporaryDirectory(prefix="liquidaity-chart-")
    output = Path(temporary.name) / "chart.png"
    payload = _render_input(context, width, height)
    payload["outputPath"] = str(output)
    try:
        result = subprocess.run(
            [node, str(_RENDERER)], input=json.dumps(payload, allow_nan=False),
            capture_output=True, text=True, encoding="utf-8", timeout=75,
            cwd=str(_RENDERER.parent), check=False,
        )
        if result.returncode != 0 or not output.is_file():
            detail = (result.stderr or result.stdout or "").strip()[-500:]
            raise ApplicationToolError(
                "trading_chart_render_failed" + (":" + detail if detail else "")
            )
        png = output.read_bytes()
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ApplicationToolError("trading_chart_render_invalid")
        detail = json.loads(result.stdout.strip().splitlines()[-1])
        return png, detail
    except subprocess.TimeoutExpired:
        raise ApplicationToolError("trading_chart_render_timeout") from None
    except (OSError, ValueError, json.JSONDecodeError):
        raise ApplicationToolError("trading_chart_render_invalid") from None
    finally:
        temporary.cleanup()


async def trading_chart_image(
    contextId: str, width: int = 1440, height: int = 900, *, projectId: str = "",
    deckId: str = "", _callerCardId: str = "", conversationId: str = "",
) -> CallToolResult:
    _require_chart_grant(projectId, deckId, _callerCardId, "trading.chart_image")
    if type(width) is not int or not 640 <= width <= 2400:
        raise ApplicationToolError("trading_chart_image_size_invalid")
    if type(height) is not int or not 480 <= height <= 1600:
        raise ApplicationToolError("trading_chart_image_size_invalid")
    context = _get_context(_context_key(projectId, deckId, _callerCardId, conversationId, contextId))
    if context is None:
        raise ApplicationToolError("trading_chart_context_not_found")
    png, _ = await asyncio.to_thread(_render_local_chart, context, width, height)
    summary = {
        "contextId": context["contextId"], "revision": context["revision"],
        "symbol": context["symbol"], "timeframe": context["timeframe"],
        "barCount": len(context["history"]), "width": width, "height": height,
        "mimeType": "image/png", "bytes": len(png),
        "sha256": hashlib.sha256(png).hexdigest(),
        "renderer": "local-only tradingview-mcp Lightweight Charts viewer",
        "marketDataSource": context["source"],
    }
    return CallToolResult(
        content=[
            TextContent(type="text", text=json.dumps(summary, ensure_ascii=False)),
            ImageContent(type="image", data=base64.b64encode(png).decode("ascii"), mimeType="image/png"),
        ],
        structuredContent=summary, isError=False,
    )


def trading_chart_operation_definitions() -> list[OperationDefinition]:
    annotations = {"readOnlyHint": True, "destructiveHint": False,
                   "idempotentHint": True, "openWorldHint": False}
    internal = frozenset({"internal-plugin"})
    context = frozenset({"projectId", "deckId", "_callerCardId", "conversationId"})
    common = {
        "output_schema": {"type": "object"}, "available": True, "publishers": internal,
        "access": "read", "namespace": "trading", "grant_eligible": True,
        "grant_profiles": _CHART_PROFILES, "external_source_id": "python_runtime",
        "annotations": annotations, "dispatcher_context_arguments": context,
    }
    return [
        OperationDefinition(
            canonical_id="trading.chart_inspect",
            title="Create or inspect a named local chart context",
            description=(
                "Create or replace one isolated named chart context from LiquidAIty's completed "
                "Alpaca bars and existing chart indicators, or inspect it when only contextId is given. "
                "Supply symbol and timeframe (for example 1Day) and optional ISO date range. "
                "Date-only start/end cover the whole UTC day; zoned timestamps are also accepted. "
                "end cannot be in the future and must be after start. maxBars is 20..400 and the "
                "underlying completed-bar window is bounded to 400 bars; check rangeClipped, "
                "limitedToMaxBars, cutoff, source and warnings before treating a chart as complete. "
                "The first call example is {contextId:'spy-daily', symbol:'SPY', timeframe:'1Day', "
                "maxBars:160}. Reuse that contextId for pagination. Optional indicators reuse the "
                "existing chart indicator library and parameters. Optional backtestId maps saved "
                "backtest fills to entry/exit markers. Returns a bounded summary; use "
                "trading.chart_candles for pages and trading.chart_image for a local PNG. "
                "Contexts are isolated by Project, Card/profile, Hermes conversation and contextId. "
                "This is read-only historical research, not a live quote and not an order."
            ),
            parameters_schema={"type": "object", "properties": {
                "contextId": _CONTEXT_ID, "symbol": _SYMBOL,
                "timeframe": {"type": "string", "enum": list(_TIMEFRAMES)},
                "start": _TIMESTAMP, "end": _TIMESTAMP,
                "maxBars": {"type": "integer", "minimum": 20, "maximum": 400, "default": 160},
                "indicators": {"type": "array", "maxItems": 24, "items": _INDICATOR},
                "backtestId": {"type": "string", "format": "uuid"},
                "theme": {"type": "string", "enum": ["dark", "light"], "default": "dark"},
            }, "required": ["contextId"], "additionalProperties": False},
            handler=trading_chart_inspect, **common,
        ),
        OperationDefinition(
            canonical_id="trading.chart_candles",
            title="Read bounded numerical candles from a chart context",
            description=(
                "Return an ascending page of completed OHLCV candles from one named isolated chart "
                "context. offset=0 starts at the newest bar; nextOffset reads older bars. "
                "Use the same contextId returned by trading.chart_inspect; optional limit is 1..120 "
                "(default 60), offset 0..10000. Example: {contextId:'spy-daily', offset:0, limit:60}, "
                "then if nextOffset is non-null call again with offset:nextOffset. null means there "
                "are no older bars; do not invent a page token or loop on the same offset. "
                "This returns numbers, not an image."
            ),
            parameters_schema={"type": "object", "properties": {
                "contextId": _CONTEXT_ID,
                "offset": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 120, "default": 60},
            }, "required": ["contextId"], "additionalProperties": False},
            handler=trading_chart_candles, **common,
        ),
        OperationDefinition(
            canonical_id="trading.chart_image",
            title="Render an isolated chart context to a PNG image",
            description=(
                "Render the named isolated LiquidAIty chart context with the pinned local-only "
                "Lightweight Charts viewer and return a PNG image plus compact identity metadata. "
                "Uses only the context's LiquidAIty bars and computed overlays; opens no TradingView "
                "account, desktop or market-data connection. Use trading.chart_inspect first; "
                "width is 640..2400 and height is 480..1600. For an updated or panned range, "
                "recreate the context with chart_inspect using a new contextId or explicit bounds. "
                "The PNG is a visual of the returned historical snapshot, not fresh market data."
            ),
            parameters_schema={"type": "object", "properties": {
                "contextId": _CONTEXT_ID,
                "width": {"type": "integer", "minimum": 640, "maximum": 2400, "default": 1440},
                "height": {"type": "integer", "minimum": 480, "maximum": 1600, "default": 900},
            }, "required": ["contextId"], "additionalProperties": False},
            handler=trading_chart_image, **common,
        ),
    ]
