"""Basic general-purpose Python tool handlers and definitions."""
# Entity: Tool Catalog
# Relationship: Defines the grant-scoped UTC clock and calculator for bounded expressions and dated pandas bar calculations.

from __future__ import annotations

import ast
import json
import math
import operator
from datetime import datetime, timezone
from typing import Any, Callable

from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition

_SAFE_BIN_OPS: dict[type[ast.AST], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARY_OPS: dict[type[ast.AST], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_MAX_EXPRESSION_LENGTH = 512
_MAX_EXPRESSION_NODES = 128
_MAX_EXPRESSION_DEPTH = 16
_MAX_ABS_EXPONENT = 1000


def _finite_result(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("calculator_result_nonfinite")
    return number


def _eval_arithmetic(node: ast.AST, depth: int = 0) -> float:
    if depth > _MAX_EXPRESSION_DEPTH:
        raise ValueError("calculator_expression_too_deep")
    if isinstance(node, ast.Expression):
        return _eval_arithmetic(node.body, depth + 1)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return _finite_result(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
        # Python parses a+b+c as ((a+b)+c). Evaluate that flat left spine in
        # order so twenty daily price*volume terms don't look like nested calls.
        if isinstance(node.op, (ast.Add, ast.Sub)):
            terms = []
            while isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
                terms.append((_SAFE_BIN_OPS[type(node.op)], node.right))
                node = node.left
            value = _eval_arithmetic(node, depth + 1)
            for operation, term in reversed(terms):
                value = _finite_result(operation(value, _eval_arithmetic(term, depth + 1)))
            return value
        left = _eval_arithmetic(node.left, depth + 1)
        right = _eval_arithmetic(node.right, depth + 1)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_ABS_EXPONENT:
            raise ValueError("calculator_exponent_too_large")
        return _finite_result(_SAFE_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
        return _finite_result(
            _SAFE_UNARY_OPS[type(node.op)](
                _eval_arithmetic(node.operand, depth + 1)
            )
        )
    raise ValueError(f"calculator_unsupported_expression: {ast.dump(node)}")


def tool_current_datetime() -> str:
    """Return the current UTC date and time in ISO-8601 format."""

    return datetime.now(timezone.utc).isoformat()


def tool_calculator(expression: str) -> str:
    """Evaluate a basic arithmetic expression."""

    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("calculator_expression_required")
    if len(expression) > _MAX_EXPRESSION_LENGTH:
        raise ValueError("calculator_expression_too_long")
    try:
        parsed = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ValueError("calculator_expression_invalid") from error
    if sum(1 for _node in ast.walk(parsed)) > _MAX_EXPRESSION_NODES:
        raise ValueError("calculator_expression_too_complex")
    try:
        return str(_eval_arithmetic(parsed))
    except (OverflowError, RecursionError, ZeroDivisionError) as error:
        raise ValueError("calculator_expression_invalid") from error


def _bar_metrics(bars: list[dict]) -> str:
    """One instrument, one completed bar per session. No execution or provider access."""
    import pandas as pd
    fields = ("high", "low", "close", "volume")
    if not isinstance(bars, list) or not 21 <= len(bars) <= 512:
        raise ApplicationToolError("calculator_requires_21_to_512_completed_bars")
    for row in bars:
        if (not isinstance(row, dict) or not isinstance(row.get("timestamp"), str)
                or any(type(row.get(k)) not in (int, float) or not math.isfinite(row[k]) for k in fields)
                or not 0 < row["low"] <= row["close"] <= row["high"] or row["volume"] < 0):
            raise ApplicationToolError("calculator_invalid_bar")
    frame = pd.DataFrame.from_records(bars, columns=("timestamp", *fields))
    times = pd.to_datetime(frame.timestamp, utc=True, errors="coerce")
    if times.isna().any() or not times.is_monotonic_increasing or times.dt.normalize().duplicated().any():
        raise ApplicationToolError("calculator_requires_distinct_ascending_daily_bars")
    high, low, close, volume = (frame[k].astype(float) for k in fields)
    prior = close.shift()
    true_range = pd.concat([high-low, (high-prior).abs(), (low-prior).abs()], axis=1).max(axis=1).iloc[1:]
    atr = true_range.iloc[:14].mean()
    for value in true_range.iloc[14:]:
        atr += (value-atr)/14
    prior_volume = volume.iloc[-21:-1].mean()
    if prior_volume <= 0:
        raise ApplicationToolError("calculator_missing_positive_prior_volume")
    result = dict(first=bars[0]["timestamp"], last=bars[-1]["timestamp"], bars=len(bars),
                  close=float(close.iloc[-1]), atr14=float(atr), atrPercent=float(100*atr/close.iloc[-1]),
                  meanDollarVolume20=float((close.tail(20)*volume.tail(20)).mean()),
                  priorMeanVolume20=float(prior_volume), relativeVolume=float(volume.iloc[-1]/prior_volume),
                  method="Wilder ATR from prior closes. Dollar volume includes latest bar. RVOL uses preceding 20.")
    if not all(math.isfinite(x) for x in result.values() if isinstance(x,float)):
        raise ApplicationToolError("calculator_result_nonfinite")
    return json.dumps(result,allow_nan=False)


def _calculator_request(expression: str | None = None, bars: list[dict] | None = None) -> str:
    if (expression is None) == (bars is None):
        raise ApplicationToolError("calculator_select_expression_or_bars")
    if bars is not None:
        return _bar_metrics(bars)
    try:
        return tool_calculator(expression)
    except ValueError as error:
        # Keep rejected input distinct from an MCP outage. Never echo the AST.
        reason = str(error).partition(":")[0]
        if not reason.startswith("calculator_"):
            reason = "calculator_expression_invalid"
        raise ApplicationToolError(reason) from error


def _annotations(
    *, read_only: bool, destructive: bool, idempotent: bool, open_world: bool,
) -> dict[str, bool]:
    return {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }
def general_tool_operation_definitions() -> list[OperationDefinition]:
    internal = frozenset({"internal-plugin"})
    read_closed = _annotations(
        read_only=True, destructive=False, idempotent=True, open_world=False,
    )
    return [
        OperationDefinition(
            canonical_id="current_datetime",
            title="Current date and time",
            description="Return the current UTC date and time in ISO-8601 format.",
            parameters_schema={
                "type": "object", "properties": {}, "required": [],
                "additionalProperties": False,
            },
            output_schema={"type": "string", "description": "ISO-8601 UTC datetime"},
            handler=tool_current_datetime,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_closed,
        ),
        OperationDefinition(
            canonical_id="calculator",
            title="Calculator",
            description=("Evaluate one numeric arithmetic expression. Supports +, -, *, /, //, % and ** "
                         "with parentheses, including flat sums of products. No functions or variables. "
                         "Use at most 512 characters and 128 syntax nodes. Split larger sums into subtotals. "
                         "Alternatively pass bars for one symbol in ascending order for pandas Wilder ATR(14), "
                         "ATR percent of close, 20-day mean dollar volume and relative volume vs the prior 20 days."),
            parameters_schema={
                "type": "object",
                "properties": {"expression": {
                    "type": "string", "minLength": 1,
                    "maxLength": _MAX_EXPRESSION_LENGTH,
                }, "bars": {"type":"array", "minItems":21, "maxItems":512, "items":{
                    "type":"object", "required":["timestamp","high","low","close","volume"],
                    "properties":{"timestamp":{"type":"string","minLength":1,"maxLength":48},
                                  **{name:{"type":"number"} for name in ("open","high","low","close","volume")}},
                    "additionalProperties":False}}},
                "oneOf":[{"required":["expression"]},{"required":["bars"]}],
                "additionalProperties": False,
            },
            output_schema={"type": "string", "description": "numeric result as a string"},
            handler=_calculator_request,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_closed,
        ),
    ]
