"""Kronos forecasts: model output, never broker orders or sourced Knows."""
# Entity: Trading
# Relationship: Runs market forecasts and stock classifications and retains fixed-profile results through the existing Card-authorized forecast receipt.

from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
from threading import Lock
from time import perf_counter
from typing import Any
from uuid import uuid4

from app.application_tool_error import ApplicationToolError
from app.python_models.alpaca_market_data import (
    STATUS_AVAILABLE, AlpacaInstrumentRef, HistoricalBars, get_historical_bars,
)

KRONOS_MODEL_REF = "NeoQuasar/Kronos-mini"
KRONOS_TOKENIZER_REF = "NeoQuasar/Kronos-Tokenizer-2k"
KRONOS_SOURCE_REVISION = "67b630e67f6a18c9e9be918d9b4337c960db1e9a+relative-import"
_MODELS = {
    "mini": (KRONOS_MODEL_REF, "f4e68697d9d5aed55cef5c96aabc3376bcad9f81", KRONOS_TOKENIZER_REF, "26966d0035065a0cae0ebad7af8ece35bc1fb51c", 2048),
    "small": ("NeoQuasar/Kronos-small", "901c26c1332695a2a8f243eb2f37243a37bea320", "NeoQuasar/Kronos-Tokenizer-base", "0e0117387f39004a9016484a186a908917e22426", 512),
    "base": ("NeoQuasar/Kronos-base", "2b554741eca47781b64468546e77fef3e85130e6", "NeoQuasar/Kronos-Tokenizer-base", "0e0117387f39004a9016484a186a908917e22426", 512),
}
_KRONOS_ROOT = Path(__file__).resolve().parents[4] / "agent-products" / "kronos"
_KRONOS_PACKAGE_NAME = "_liquidaity_kronos_model"
_PREDICTION_LOCK = Lock()
_INTERVALS = {"1Min": 1, "5Min": 5, "15Min": 15, "30Min": 30, "1Hour": 60, "2Hour": 120, "4Hour": 240, "1Day": 0, "1Week": 0, "1Month": 0, "3Month": 0}
# Kronos paper Table 8 (lookback/horizon), Table 6 (price inference). Not fitted winners.
PAPER_PRICE_WINDOWS = {"5Min": (160, 12), "15Min": (160, 32), "30Min": (160, 6), "1Hour": (80, 12), "2Hour": (60, 12), "4Hour": (90, 18), "1Day": (40, 12)}


def price_forecast_defaults(timeframe: str) -> dict[str, Any]:
    paper = timeframe in PAPER_PRICE_WINDOWS
    history, horizon = PAPER_PRICE_WINDOWS.get(timeframe, (48, 5))
    return {"history_limit": history, "horizon": horizon, "temperature": .6,
            "top_p": .9 if paper else .75, "sample_count": 10 if paper else 16}


class TradingForecastError(ValueError):
    """Invalid request or unavailable forecast boundary."""


@lru_cache(maxsize=1)
def _kronos_module() -> Any:
    package_root = _KRONOS_ROOT / "model"
    spec = importlib.util.spec_from_file_location(
        _KRONOS_PACKAGE_NAME, package_root / "__init__.py",
        submodule_search_locations=[str(package_root)],
    )
    if spec is None or spec.loader is None:
        raise TradingForecastError("kronos_source_unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_KRONOS_PACKAGE_NAME] = module
    aliases = {}
    try:
        # The pinned checkout imports model.module by its upstream absolute name.
        # Bind it only during initialization so other model packages keep their namespaces.
        native_module = importlib.import_module(f"{_KRONOS_PACKAGE_NAME}.module")
        for name, native in (("model",module),("model.module",native_module)):
            aliases[name] = sys.modules.get(name)
            sys.modules[name] = native
        spec.loader.exec_module(module)
    except Exception:
        for name in list(sys.modules):
            if name == _KRONOS_PACKAGE_NAME or name.startswith(f"{_KRONOS_PACKAGE_NAME}."):
                sys.modules.pop(name, None)
        raise
    finally:
        for name, previous in aliases.items():
            if previous is None:
                sys.modules.pop(name,None)
            else:
                sys.modules[name] = previous
    return module


@lru_cache(maxsize=2)
def _kronos_predictor(model_variant: str = "mini") -> Any:
    module = _kronos_module()
    model_ref, revision, tokenizer_ref, tokenizer_revision, context = _MODELS[model_variant]
    tokenizer = module.KronosTokenizer.from_pretrained(tokenizer_ref, revision=tokenizer_revision)
    model = module.Kronos.from_pretrained(model_ref, revision=revision)
    tokenizer.eval()
    model.eval()
    return module.KronosPredictor(model, tokenizer, device="cpu", max_context=context)


def _timestamp(value: str) -> Any:
    import pandas as pd
    try:
        stamp = pd.Timestamp(value)
        if stamp.tzinfo is None or pd.isna(stamp):
            raise ValueError()
        return stamp.tz_convert("UTC")
    except (ValueError, TypeError):
        raise TradingForecastError("trading_forecast_timestamp_invalid") from None


@lru_cache(maxsize=16)
def _daily_windows(year):
    """Keep only exchange dates and completion times, never instrument observations."""
    import pandas as pd
    import pandas_market_calendars as calendars
    sessions = calendars.get_calendar("NYSE").valid_days(f"{year}-01-01", f"{year}-12-31")
    midnight = pd.DatetimeIndex(sessions.date).tz_localize("America/New_York")
    # Daily aggregates include post-market prints. Preserve the 20:00 local cutoff.
    return tuple(zip(sessions.date, midnight.tz_convert("UTC"), midnight + pd.Timedelta(hours=20)))


def _bar_windows(start: Any, end: Any, timeframe: str, *, include_extended: bool = False) -> list[tuple[Any, Any]]:
    """IEX provider buckets and availability, including early closes/DST.

    Model labels overlap regular trading; profile sources may include the full
    IEX session. IEX closes at 17:00 ET normally and 14:00 on 13:00 early closes.
    A native aggregate includes post-market prints even when its label overlaps
    regular trading. Daily/weekly conservative completion remains unchanged.
    """
    import pandas as pd
    import pandas_market_calendars as calendars
    if timeframe not in _INTERVALS:
        raise TradingForecastError("trading_forecast_timeframe_unsupported")
    if timeframe in {"1Week", "1Month", "3Month"}:
        def period(stamp):
            local = stamp.tz_convert("America/New_York").normalize()
            if timeframe == "1Week":
                return local - pd.DateOffset(days=local.weekday())
            month = local.month if timeframe == "1Month" else (local.month - 1) // 3 * 3 + 1
            return local.replace(month=month, day=1)
        offset = pd.DateOffset(weeks=1) if timeframe == "1Week" else pd.DateOffset(months=1 if timeframe == "1Month" else 3)
        schedule = calendars.get_calendar("NYSE").schedule(start_date=period(start).date(),
            end_date=(period(end) + offset - pd.Timedelta(days=1)).date())
        periods = {}
        for day in schedule.index:
            local = pd.Timestamp(day.date()).tz_localize("America/New_York")
            periods[period(local).tz_convert("UTC")] = local + pd.Timedelta(hours=20)
        return list(periods.items())
    if timeframe == "1Day":
        first = start.tz_convert("America/New_York").date()
        last = end.tz_convert("America/New_York").date()
        return [(label, close) for year in range(first.year, last.year + 1)
                for day, label, close in _daily_windows(year) if first <= day <= last]
    schedule = calendars.get_calendar("NYSE").schedule(
        start_date=start.tz_convert("America/New_York").date(),
        end_date=end.tz_convert("America/New_York").date(),
    )
    windows = []
    for day, row in schedule.iterrows():
        step = pd.Timedelta(minutes=_INTERVALS[timeframe])
        provider_close = row.market_close + pd.Timedelta(hours=1)
        provider_open = pd.Timestamp(day.date()).tz_localize("America/New_York") + pd.Timedelta(hours=8)
        first = provider_open if include_extended else row.market_open
        last = provider_close if include_extended else row.market_close
        label = first.tz_convert("UTC").floor(f"{_INTERVALS[timeframe]}min")
        while label < last:
            windows.append((label, min(label + step, provider_close)))
            label += step
    return windows


def _future_timestamps(last_timestamp: str, timeframe: str, horizon: int) -> Any:
    import pandas as pd
    last = _timestamp(last_timestamp)
    days = max(60, horizon * {"1Day": 2, "1Week": 7, "1Month": 32, "3Month": 93}.get(timeframe, 1) + 40)
    future = [label for label, _ in _bar_windows(last, last + pd.Timedelta(days=days), timeframe) if label > last]
    if len(future) < horizon:
        raise TradingForecastError("trading_forecast_calendar_unavailable")
    return pd.Series(future[:horizon])


def _forecast_window(last_timestamp: str, timeframe: str, cutoff: Any, horizon: int, mode: str) -> tuple[Any, int, dict]:
    """Native target labels, retaining every intervening model step before a full-session target."""
    import pandas as pd
    import pandas_market_calendars as calendars
    if mode not in {"manual", "adaptive"}:
        raise TradingForecastError("trading_forecast_horizon_mode_invalid")
    if mode == "manual":
        count = horizon
        future = _future_timestamps(last_timestamp, timeframe, count)
        description = "Explicit future bar count"
        return future, 0, {"mode": mode, "targetBars": count, "bridgeBars": 0, "modelBars": count,
            "firstTarget": future.iloc[0].isoformat(), "lastTarget": future.iloc[-1].isoformat(), "description": description}
    if timeframe not in {"15Min", "1Hour", "1Day", "1Week"}:
        raise TradingForecastError("trading_forecast_adaptive_timeframe_unsupported")
    future = _future_timestamps(last_timestamp, timeframe, 64)
    schedule = calendars.get_calendar("NYSE").schedule(start_date=cutoff.tz_convert("America/New_York").date(),
        end_date=(cutoff + pd.Timedelta(days=80)).date())
    if timeframe in {"15Min", "1Hour", "1Day"}:
        upcoming = schedule[schedule.market_open >= cutoff]
        if upcoming.empty:
            raise TradingForecastError("trading_forecast_calendar_unavailable")
        first_session = upcoming.iloc[0]
        if timeframe in {"15Min", "1Hour"}:
            start = first_session.market_open.floor(f"{_INTERVALS[timeframe]}min")
            end = first_session.market_close
            description = ("Next complete regular session; provider-aligned bars (normally "
                           + ("26 quarter-hour" if timeframe == "15Min" else "7 hourly") + ", fewer on early closes).")
        else:
            start = pd.Timestamp(upcoming.index[0].date()).tz_localize("America/New_York").tz_convert("UTC")
            end = start + pd.DateOffset(days=7)
            description = "One trading week: scheduled sessions in the 7-calendar-day window starting with the next complete session."
    else:
        # Start at a week whose first actual session has not opened, including Monday holidays.
        first_by_week = {}
        full_schedule = calendars.get_calendar("NYSE").schedule(start_date=(cutoff - pd.Timedelta(days=7)).date(),
            end_date=(cutoff + pd.Timedelta(days=80)).date())
        for day, session in full_schedule.iterrows():
            local = pd.Timestamp(day.date()).tz_localize("America/New_York")
            week = (local - pd.DateOffset(days=local.weekday())).tz_convert("UTC")
            first_by_week.setdefault(week, session.market_open)
        weeks = [week for week, opened in first_by_week.items() if opened >= cutoff and week > _timestamp(last_timestamp)]
        if not weeks:
            raise TradingForecastError("trading_forecast_calendar_unavailable")
        start = weeks[0]
        end = (start.tz_convert("America/New_York") + pd.DateOffset(months=1)).tz_convert("UTC")
        description = "Weekly starts within one calendar month from the next complete trading week (4Ã¢â‚¬â€œ5 bars)."
    selected = [index for index, timestamp in enumerate(future) if start <= timestamp < end]
    if not selected or selected != list(range(selected[0], selected[-1] + 1)):
        raise TradingForecastError("trading_forecast_target_window_unsupported")
    offset, finish = selected[0], selected[-1] + 1
    return future.iloc[:finish].reset_index(drop=True), offset, {"mode": mode, "targetBars": len(selected),
        "bridgeBars": offset, "modelBars": finish, "firstTarget": future.iloc[offset].isoformat(),
        "lastTarget": future.iloc[finish - 1].isoformat(), "description": description,
        "calendar": "NYSE", "windowStart": start.isoformat(), "windowEndExclusive": end.isoformat()}


def _valid_bar(bar: dict[str, Any]) -> bool:
    values = [bar.get(k) for k in ("open", "high", "low", "close", "volume")]
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in values):
        return False
    o, h, l, c, v = values
    return 0 < l <= min(o, c) <= max(o, c) <= h and v >= 0


def _prepare_history(bars: HistoricalBars, cutoff: Any, history_limit: int, *, require_full_window: bool = True) -> tuple[list[dict[str, Any]], list[str]]:
    if bars.diagnostics:
        raise TradingForecastError("trading_forecast_history_incomplete")
    rows = [asdict(bar) for bar in bars.bars]
    if any(not _valid_bar(row) for row in rows):
        raise TradingForecastError("trading_forecast_invalid_observed_bar")
    rows.sort(key=lambda row: _timestamp(row["timestamp"]))
    stamps = [_timestamp(row["timestamp"]) for row in rows]
    if len(set(stamps)) != len(stamps):
        raise TradingForecastError("trading_forecast_duplicate_observed_timestamp")
    windows = dict(_bar_windows(stamps[0] if stamps else cutoff, cutoff, bars.timeframe))
    completed = [{**row, "availableAfter": windows[stamp].isoformat()} for row, stamp in zip(rows, stamps) if stamp in windows and windows[stamp] <= cutoff]
    warnings = ["Alpaca raw IEX bars; not consolidated SIP. Provider aggregates may include extended-hours prints.",
                "Historical archives fetched today may contain later corrections; cutoff filtering is not proof of an as-known-at-the-time data vintage.",
                "Model output is not a calibrated probability or an order. Amount is estimated from OHLC mean Ãƒâ€” volume."]
    if len(completed) != len(rows):
        warnings.append("Incomplete or out-of-session bar labels excluded before inference.")
    if len(completed) < (history_limit if require_full_window else 16):
        raise TradingForecastError(f"trading_forecast_insufficient_history:{len(completed)}/{history_limit}")
    return completed[-history_limit:], warnings


def read_forecast_history(project_id: str, deck_id: str, card_id: str, symbol: str, timeframe: str,
                          end: str | None = None, *, context: bool = False, forecast_id: str | None = None,
                          current_window: int = 1, higher_window: int = 1, profile_window: int | None = None) -> dict[str, Any]:
    from app.python_models.trading_forecast_store import require_forecast_card
    require_forecast_card(project_id, deck_id, card_id)
    if timeframe not in _INTERVALS:
        raise TradingForecastError("trading_forecast_timeframe_unsupported")
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    cutoff = _timestamp(end) if end else now
    if cutoff > now:
        raise TradingForecastError("trading_forecast_cutoff_in_future")
    if context and forecast_id:
        from app.python_models.trading_forecast_store import read_forecasts
        saved = read_forecasts(project_id, deck_id, card_id, forecast_id)
        if saved["marketData"]["symbol"] != symbol or saved["marketData"]["timeframe"] != timeframe:
            raise TradingForecastError("trading_forecast_context_mismatch")
        if saved.get('kind') == 'study':
            from app.python_models.trading_chart_context import read_chart_context, supertrend
            frozen = saved.get('studyData', {}).get('indicatorHistory', [])
            if not frozen:
                return {'status':'unavailable','history':[], 'diagnostics':'Study has no observed context.'}
            if any(_timestamp(row['availableAfter']) > _timestamp(saved['cutoff']) for row in frozen):
                raise TradingForecastError('study_context_after_cutoff')
            context = read_chart_context(frozen,symbol,timeframe,saved['marketData']['feed'],
                lambda higher,at:read_forecast_history(project_id,deck_id,card_id,symbol,higher,end=at),
                current_window=current_window,higher_window=higher_window,profile_window=profile_window)
            context['supertrend'] = supertrend(frozen,forecast_rows=saved.get('chart',{}).get('candles',[]))
            return {'status':'available','history':saved.get('history',[]),'contextHistory':frozen,
                    'feed':saved['marketData']['feed'],'symbol':symbol,'timeframe':timeframe,
                    'forecastId':forecast_id,'chartContext':context}
        if not saved.get("history") or not saved.get("points"):
            raise TradingForecastError("forecast_has_no_forward_output")
        from app.python_models.trading_chart_context import read_chart_context, supertrend
        # Read-only context for panning before the immutable model input window.
        # It never becomes an input to the saved model or its reference calculations.
        try:
            preceding = read_forecast_history(project_id, deck_id, card_id, symbol, timeframe, end=saved["cutoff"])
        except TradingForecastError as error:
            preceding = {"history": [], "diagnostics": str(error)}
        frozen = saved["history"]
        rows = {row["timestamp"]: row for row in preceding.get("history", [])
                if _timestamp(row["timestamp"]) <= _timestamp(saved["history"][-1]["timestamp"])}
        rows.update({row["timestamp"]: row for row in frozen})
        indicator_history = sorted(rows.values(), key=lambda row: _timestamp(row["timestamp"]))
        return {"status": "available", "history": saved["history"], "feed": saved["marketData"]["feed"],
                "contextHistory": preceding.get("history", []),
                "contextHistoryReason": preceding.get("diagnostics"),
                "symbol": symbol, "timeframe": timeframe, "forecastId": forecast_id,
                "chartContext": {**read_chart_context(saved["history"], symbol, timeframe, saved["marketData"]["feed"],
                    lambda higher, at: read_forecast_history(project_id, deck_id, card_id, symbol, higher, end=at),
                    current_window=current_window, higher_window=higher_window, profile_window=profile_window),
                    "supertrend": supertrend(indicator_history, forecast_rows=saved.get("chart", {}).get("candles", []))}}
    days = max(1214, 400 * {"1Week": 8, "1Month": 32, "3Month": 93}.get(timeframe, 1))
    bars = _read_completed_pool(symbol, timeframe, cutoff - timedelta(days=days), cutoff, 400)
    if bars.status != STATUS_AVAILABLE:
        return {"status": bars.status, "history": [], "diagnostics": bars.diagnostics}
    history, warnings = _prepare_history(bars, cutoff, 400, require_full_window=False)
    result = {"status": "available", "history": history, "warnings": warnings, "symbol": bars.symbol,
              "timeframe": timeframe, "fetchedAt": bars.fetchedAt, "feed": bars.feed, "cutoff": cutoff.isoformat()}
    if context:
        from app.python_models.trading_chart_context import read_chart_context, supertrend
        result["chartContext"] = read_chart_context(history, symbol, timeframe, bars.feed,
            lambda higher, at: read_forecast_history(project_id, deck_id, card_id, symbol, higher, end=at),
            current_window=current_window, higher_window=higher_window, profile_window=profile_window)
        result["chartContext"]["supertrend"] = supertrend(history)
    return result


def _serialize_prediction(prediction: Any, future: Any) -> list[dict[str, Any]]:
    points = []
    for index, timestamp in enumerate(future):
        point = {key: float(prediction[key].iloc[index]) for key in ("open", "high", "low", "close", "volume", "amount")}
        point["valid"] = _valid_bar(point)
        # JSON cannot represent NaN/Infinity. Retain invalidity, never clamp prices.
        point.update({key: None for key, value in point.items() if isinstance(value, float) and not math.isfinite(value)})
        points.append({"step": index + 1, "timestamp": timestamp.isoformat(), **point})
    return points


def _summarize_paths(paths: list[dict[str, Any]], last_close: float) -> dict[str, Any]:
    import numpy as np
    valid = [path for path in paths if path["valid"]]
    steps = []
    if valid:
        for index, point in enumerate(valid[0]["points"]):
            closes = [path["points"][index]["close"] for path in valid]
            p10, median, p90 = np.quantile(closes, [.1, .5, .9], method="linear")
            steps.append({"timestamp": point["timestamp"], "min": min(closes), "max": max(closes),
                          "p10": float(p10), "median": float(median), "p90": float(p90)})
    terminals = [path["points"][-1]["close"] for path in valid]
    return {"basis": "fully_valid_sample_paths", "sampleCount": len(paths), "validPathCount": len(valid),
            "invalidPathCount": len(paths) - len(valid), "lastObservedClose": last_close,
            "terminalAbove": sum(value > last_close for value in terminals),
            "terminalBelow": sum(value < last_close for value in terminals),
            "terminalUnchanged": sum(value == last_close for value in terminals), "steps": steps}


def forecast_presentation(record: dict[str, Any], *, neutral_return_percent: float = 0.,
                          direction_share_percent: float = 50.) -> dict[str, Any]:
    """Read-only close-distribution projection; never changes model samples or stored study values."""
    import numpy as np
    from app.python_models.trading_statistics import _garch_price_shadow
    if (not math.isfinite(neutral_return_percent) or not 0 <= neutral_return_percent <= 100
            or not math.isfinite(direction_share_percent) or not 50 <= direction_share_percent < 100):
        raise TradingForecastError("forecast_view_threshold_invalid")
    result = dict(record)
    history, points, paths = record.get("history", []), record.get("points", []), record.get("samplePaths", [])
    chart: dict[str, Any] = {"status": "unavailable", "steps": [], "generatedPaths": len(paths),
        "requestedPaths": record.get("parameters", {}).get("sampleCount", len(paths)), "returnedPaths": len(paths),
        "contributingPaths": 0, "flaggedPaths": sum(path.get("valid") is False for path in paths),
        "rejectedPaths": [], "trajectories": [], "quantileMethod": "numpy.linear, axis=paths",
        "basis": "Complete timestamp-aligned paths with finite positive OHLC, low <= open/close <= high and nonnegative volume. Intervening bridge steps must also pass. No return-size or outlier filter.",
        "limitations": "Model-sample statistics, not calibrated probabilities. Percentiles interpolate the retained sample count; small samples give coarse tails. The pointwise median need not be a sampled trajectory."}
    result["chart"] = chart
    if not history or not points or not paths:
        chart["reason"] = "Retained individual paths and an observed forecast origin are required; no quantiles were fabricated from the average."
    else:
        anchor = history[-1]["close"]
        try:
            target_times = [_timestamp(point["timestamp"]) for point in points]
            if target_times != sorted(set(target_times)) or target_times[0] <= _timestamp(history[-1]["timestamp"]):
                raise TradingForecastError("invalid target sequence")
        except (TradingForecastError, KeyError):
            chart["reason"] = "Saved target timestamps are invalid; raw result is unchanged."
            return result
        usable = []
        issues: dict[str, int] = {}
        for path in paths:
            rows = path.get("points", [])
            reasons = []
            if len(rows) != len(points):
                reasons.append("missing or extra forecast steps")
            else:
                try:
                    if [_timestamp(row["timestamp"]) for row in rows] != target_times:
                        reasons.append("target timestamp mismatch")
                except (TradingForecastError, KeyError):
                    reasons.append("invalid target timestamp")
            bridge = record.get("bridge", {})
            bridge_rows = next((item["points"] for item in bridge.get("samplePaths", []) if item.get("sampleIndex") == path.get("sampleIndex")), [])
            if bridge.get("points"):
                try:
                    if [_timestamp(row["timestamp"]) for row in bridge_rows] != [_timestamp(row["timestamp"]) for row in bridge["points"]]:
                        reasons.append("missing or misaligned intervening steps")
                except (TradingForecastError, KeyError):
                    reasons.append("invalid intervening timestamp")
            for index, row in enumerate([*bridge_rows, *rows]):
                if not _valid_bar(row):
                    values = [row.get(key) for key in ("open", "high", "low", "close", "volume")]
                    if any(not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) for value in values):
                        issues["nonfinite or missing OHLCV"] = issues.get("nonfinite or missing OHLCV", 0) + 1
                        reasons.append(f"model step {index + 1}: nonfinite or missing OHLCV")
                        continue
                    for label, failed in (("low above open/close", row["low"] > min(row["open"], row["close"])),
                        ("high below open/close", row["high"] < max(row["open"], row["close"])),
                        ("nonpositive price", min(values[:4]) <= 0), ("negative volume", row["volume"] < 0)):
                        if failed:
                            issues[label] = issues.get(label, 0) + 1
                            reasons.append(f"model step {index + 1}: {label}")
            if reasons:
                chart["rejectedPaths"].append({"sampleIndex": path.get("sampleIndex"), "reasons": reasons})
            else:
                usable.append(path)
        chart["qualityIssues"] = issues
        chart["contributingPaths"] = len(usable)
        chart["validPaths"], chart["excludedPaths"] = len(usable), len(paths) - len(usable)
        chart["quality"] = "unavailable" if not usable else "degraded" if len(usable) < 2 and chart["requestedPaths"] > 1 else "available"
        chart["qualityRule"] = "Zero valid paths: unavailable. Fewer than two valid paths when multiple were requested: degraded. Other exclusions are counted in Data; no extreme-return filter."
        if not usable:
            chart["reason"] = "No complete coherent sampled-close trajectories; raw flagged outputs remain inspectable."
        else:
            closes = np.asarray([[row["close"] for row in path["points"]] for path in usable], dtype=float)
            quantiles = np.quantile(closes, [.1, .25, .5, .75, .9], axis=0, method="linear")
            use_retained_mean = (len(usable) == len(paths)
                and record.get("aggregation") in {"sample", "arithmetic_mean_of_samples"}
                and all(isinstance(point.get("close"), (float, int)) and not isinstance(point["close"], bool)
                        and math.isfinite(point["close"]) and point["close"] > 0 for point in points))
            # predict_batch retains one draw per identical input. Its adapter already averages
            # that ensemble once. Reuse the returned aggregate when its cohort is unchanged;
            # otherwise exclude failed paths and take one mean over the surviving draws.
            means = np.asarray([point["close"] for point in points]) if use_retained_mean else np.mean(closes, axis=0)
            chart["meanSource"] = "retained_model_ensemble_mean" if use_retained_mean else "arithmetic_mean_of_valid_kronos_paths"
            chart["primary"] = "ensemble_mean"
            chart.update(status="available", anchorPrice=anchor, anchorTimestamp=history[-1]["timestamp"],
                steps=[{"timestamp": point["timestamp"], "step": index + 1, "mean": float(means[index]),
                        "meanMedianAbs": float(abs(means[index] - quantiles[2, index])),
                        "meanMedianPercent": float(100 * abs(means[index] - quantiles[2, index]) / quantiles[2, index]),
                        **{key: float(quantiles[q, index]) for q, key in enumerate(("p10", "p25", "median", "p75", "p90"))}}
                       for index, point in enumerate(points)])
            # Same cohort and arithmetic ensemble rule for optional forward OHLC rendering.
            # These are predicted OHLC means, not sampled-close quantiles or volatility bounds.
            chart["candles"] = [{"timestamp": point["timestamp"], "valid": True,
                **{field: (point[field] if use_retained_mean else float(np.mean([
                    path["points"][index][field] for path in usable])))
                   for field in ("open", "high", "low", "volume")},
                "close": float(means[index])} for index, point in enumerate(points)]
            from app.python_models.observed_trend import price_chart_indicators
            chart["priceIndicators"] = price_chart_indicators(history, chart["candles"])
            # Every actual aligned trajectory stays intact; there is no rank-based path mixing or thinning.
            chart["uniqueTrajectories"] = len({tuple(row["close"] for row in path["points"]) for path in usable})
            chart["trajectories"] = [{"sampleIndex": path["sampleIndex"],
                "terminalDirection": "up" if path["points"][-1]["close"] > anchor else "down" if path["points"][-1]["close"] < anchor else "unchanged",
                "points": [{"timestamp": row["timestamp"], "close": row["close"]} for row in path["points"]]} for path in usable]
            terminal = chart["steps"][-1]
            above, below = int(np.sum(closes[:, -1] > anchor)), int(np.sum(closes[:, -1] < anchor))
            projected = 100 * (terminal["mean"] / anchor - 1)
            tendency = ("Bullish tendency" if projected > neutral_return_percent and 100 * above / len(usable) > direction_share_percent
                        else "Bearish tendency" if projected < -neutral_return_percent and 100 * below / len(usable) > direction_share_percent else "Neutral or mixed")
            chart["summary"] = {"terminalMean": terminal["mean"], "meanReturnPercent": projected,
                "terminalMedian": terminal["median"], "medianReturnPercent": 100 * (terminal["median"] / anchor - 1),
                "pathsAbove": above, "pathsBelow": below, "pathsUnchanged": len(usable) - above - below,
                "aboveFraction": above / len(usable), "belowFraction": below / len(usable),
                "terminalRange80": terminal["p90"] - terminal["p10"], "terminalRange50": terminal["p75"] - terminal["p25"],
                "meanMedianAvgPercent": sum(step["meanMedianPercent"] for step in chart["steps"]) / len(points),
                "meanMedianMaxPercent": max(step["meanMedianPercent"] for step in chart["steps"]),
                "tendency": tendency, "neutralReturnPercent": neutral_return_percent, "directionSharePercent": direction_share_percent}
            volatility = record.get("volatilityComparison", {})
            variances = volatility.get("varianceForecast", [])
            if (volatility.get("status") == "available" and volatility.get("timeframe") == record["marketData"]["timeframe"]
                    and volatility.get("varianceUnits") == "squared percent log returns per bar"
                    and volatility.get("lastObservedAt")
                    and _timestamp(volatility["lastObservedAt"]) == _timestamp(history[-1]["timestamp"])):
                chart["haze"] = _garch_price_shadow(history[-1], [point["timestamp"] for point in points], variances,
                                                    [step["mean"] for step in chart["steps"]])
                if chart["haze"]["status"] == "available":
                    sigmas = [point["volatilityPercentPerBar"] for point in chart["haze"]["points"]]
                    chart["summary"].update(volatilityMin=min(sigmas), volatilityMax=max(sigmas))
            else:
                chart["haze"] = {"status": "unavailable", "reason": volatility.get("reason") or "No aligned per-step GARCH variance with known log-return units."}
    replay = record.get("recentReplay", {})
    if replay.get("forecast"):
        prior = forecast_presentation(replay["forecast"], neutral_return_percent=neutral_return_percent,
                                       direction_share_percent=direction_share_percent)
        result["recentReplay"] = {**replay, "forecast": prior}
        actual, pc = replay.get("actual", []), prior["chart"]
        if pc["status"] == "available" and len(actual) == len(pc["steps"]) and all(
                _timestamp(row["timestamp"]) == _timestamp(step["timestamp"]) and _valid_bar(row)
                for row, step in zip(actual, pc["steps"])):
            anchor, previous_actual, previous_mean = pc["anchorPrice"], pc["anchorPrice"], pc["anchorPrice"]
            errors, median_errors, matches, comparable, inside80, inside50, inside_garch = [], [], 0, 0, 0, 0, 0
            haze = pc.get("haze", {})
            for index, (step, row) in enumerate(zip(pc["steps"], actual)):
                error = step["mean"] - row["close"]
                predicted_move, actual_move = step["mean"] - previous_mean, row["close"] - previous_actual
                if predicted_move != 0 and actual_move != 0:
                    comparable += 1
                    matches += (predicted_move > 0) == (actual_move > 0)
                inside80 += step["p10"] <= row["close"] <= step["p90"]
                inside50 += step["p25"] <= row["close"] <= step["p75"]
                actual_return = 100 * math.log(row["close"] / previous_actual)
                sigma = haze["points"][index]["volatilityPercentPerBar"] if haze.get("status") == "available" else None
                if sigma is not None:
                    inside_garch += haze["points"][index]["low"] <= row["close"] <= haze["points"][index]["high"]
                step.update(actualClose=row["close"], meanError=error, medianError=step["median"] - row["close"], actualLogReturnPercent=actual_return,
                    absoluteActualLogReturnPercent=abs(actual_return), volatilityPercentPerBar=sigma,
                    actualMagnitudeInSigma=abs(actual_return) / sigma if sigma else None)
                errors.append(abs(error))
                median_errors.append(abs(step["median"] - row["close"]))
                previous_actual, previous_mean = row["close"], step["mean"]
            predicted_return = pc["summary"]["meanReturnPercent"]
            actual_return = 100 * (actual[-1]["close"] / anchor - 1)
            pc["replayMetrics"] = {"bars": len(actual), "meanMae": sum(errors) / len(errors),
                "medianMae": sum(median_errors) / len(median_errors), "directionBasis": "ensemble_mean_step_to_step; zero moves excluded",
                "terminalPredictedReturnPercent": predicted_return, "terminalActualReturnPercent": actual_return,
                "terminalDirectionCorrect": (predicted_return > 0) == (actual_return > 0) if predicted_return != 0 and actual_return != 0 else None,
                "directionMatches": matches, "directionComparable": comparable, "directionFlatSteps": len(actual) - comparable,
                "directionHitRate": matches / comparable if comparable else None, "inside80": inside80, "inside50": inside50,
                "insideGarchDisplay": inside_garch if haze.get("status") == "available" else None}
    return result


def _predict_history(history: list[dict[str, Any]], future: Any, model_variant: str, sample_count: int, seed: int,
                     *, temperature: float = 0.6, top_p: float = 0.75, top_k: int = 0) -> dict[str, Any]:
    import numpy as np
    import pandas as pd
    import torch
    frame = pd.DataFrame(history)
    observed = pd.Series(pd.to_datetime(frame.pop("timestamp"), utc=True))
    with _PREDICTION_LOCK, torch.random.fork_rng(devices=[]):
        # Loading weights initializes modules and consumes RNG. Seed only after
        # loading so a cold model and a cached model produce the same draws.
        predictor = _kronos_predictor(model_variant)
        torch.manual_seed(seed)
        # The public batch API preserves one output per input series. Repeating
        # this exact history with ONE sample per series retains actual draws
        # without changing upstream's internal sample-averaging implementation.
        predictions = predictor.predict_batch(
            df_list=[frame] * sample_count, x_timestamp_list=[observed] * sample_count,
            y_timestamp_list=[future] * sample_count, pred_len=len(future),
            T=temperature, top_p=top_p, top_k=top_k, sample_count=1, verbose=False,
        )
    fields = ["open", "high", "low", "close", "volume", "amount"]
    paths, shaped = [], []
    for index, prediction in enumerate(predictions):
        if len(prediction) != len(future) or len(prediction.columns) != len(fields) or set(prediction.columns) != set(fields):
            paths.append({"sampleIndex": index + 1, "valid": False, "points": [],
                "diagnostics": "kronos_sample_shape_mismatch", "rawPrediction": json.loads(prediction.to_json(orient="split"))})
            continue
        points = _serialize_prediction(prediction, future)
        paths.append({"sampleIndex": index + 1, "valid": all(point["valid"] for point in points), "points": points})
        shaped.append(prediction[fields])
    # Preserve raw OHLC averaging separately from the valid-path chart projection.
    # An invalid shape cannot enter an array mean; retain its exact returned matrix above.
    mean = pd.DataFrame(np.mean(np.stack([row.to_numpy(dtype=float) for row in shaped]), axis=0), columns=shaped[0].columns) if shaped else None
    mean_points = _serialize_prediction(mean, future) if mean is not None else [
        {"timestamp": stamp.isoformat(), "step": i + 1, "valid": False,
         **{key: None for key in ("open", "high", "low", "close", "volume", "amount")}} for i, stamp in enumerate(future)]
    return {"points": mean_points, "samplePaths": paths, "returnedSampleCount": len(predictions),
            "aggregation": "sample" if len(shaped) == 1 and sample_count == 1 else "arithmetic_mean_of_samples" if len(shaped) == sample_count else "arithmetic_mean_of_dimensionally_complete_samples",
            "distribution": _summarize_paths(paths, history[-1]["close"])}


def _read_completed_pool(symbol: str, timeframe: str, begin: Any, cutoff: Any, count: int) -> HistoricalBars:
    """Bounded older pages when session filtering leaves too few completed bars."""
    # Large multi-hour aggregate requests can exhaust the provider's ten-page allowance.
    # Fetch smaller pages through the same reader, preserving the required completed count.
    page_limit = min(400, count + 1)
    bars = get_historical_bars(AlpacaInstrumentRef(symbol=symbol), timeframe,
        start=begin.isoformat(), end=cutoff.isoformat(), limit=page_limit, feed="iex", sort="desc")
    for _ in range(3):
        if bars.status != STATUS_AVAILABLE or bars.diagnostics or not bars.truncated or not bars.bars:
            break
        try:
            _prepare_history(bars, cutoff, count)
            break
        except TradingForecastError as error:
            if not str(error).startswith("trading_forecast_insufficient_history"):
                break
        import pandas as pd
        older_end = min(_timestamp(row.timestamp) for row in bars.bars) - pd.Timedelta(microseconds=1)
        if older_end <= begin:
            break
        page = get_historical_bars(AlpacaInstrumentRef(symbol=symbol), timeframe,
            start=begin.isoformat(), end=older_end.isoformat(), limit=page_limit, feed="iex", sort="desc")
        if page.status != STATUS_AVAILABLE or page.diagnostics:
            return replace(bars, diagnostics=page.diagnostics or page.status)
        bars = replace(bars, bars=[*bars.bars, *page.bars], truncated=page.truncated)
    return bars


def _validate_forecast_parameters(timeframe, history_limit, horizon, model_variant, sample_count, seed,
                                  temperature, top_p, top_k, garch_returns, horizon_mode):
    for value, lo, hi, field in ((history_limit, 16, 400, "history_limit"), (horizon, 1, 64, "horizon"),
                                (garch_returns, 100, 999, "garch_returns"),
                                (sample_count, 1, 64 if model_variant == "mini" else 16, "sample_count"),
                                (seed, 0, 2**31-1, "seed")):
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise TradingForecastError(f"trading_forecast_{field}_invalid")
    for value, field in ((temperature, "temperature"), (top_p, "top_p")):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise TradingForecastError(f"trading_forecast_{field}_invalid")
    if top_p > 1:
        raise TradingForecastError("trading_forecast_top_p_invalid")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
        raise TradingForecastError("trading_forecast_top_k_invalid")
    if model_variant not in _MODELS or timeframe not in _INTERVALS:
        raise TradingForecastError("trading_forecast_model_or_timeframe_invalid")
    if horizon_mode not in {"manual", "adaptive"}:
        raise TradingForecastError("trading_forecast_horizon_mode_invalid")


def _forecast_market_bars(symbol: str, timeframe: str, *, start: str | None = None, end: str | None = None,
                          history_limit: int | None = None, horizon: int | None = None, model_variant: str = "mini",
                          sample_count: int | None = None, seed: int = 443, temperature: float = 0.6,
                          top_p: float | None = None, top_k: int = 0, include_volatility: bool = False,
                          include_replay: bool = False, horizon_mode: str = "manual",
                          garch_returns: int = 200, _bars: HistoricalBars | None = None) -> dict[str, Any]:
    defaults = price_forecast_defaults(timeframe)
    history_limit = defaults["history_limit"] if history_limit is None else history_limit
    horizon = defaults["horizon"] if horizon is None else horizon
    sample_count = defaults["sample_count"] if sample_count is None else sample_count
    top_p = defaults["top_p"] if top_p is None else top_p
    _validate_forecast_parameters(timeframe, history_limit, horizon, model_variant, sample_count, seed,
                                  temperature, top_p, top_k, garch_returns, horizon_mode)
    now = datetime.now(timezone.utc)
    cutoff = _timestamp(end or now.isoformat())
    if cutoff > now:
        raise TradingForecastError("trading_forecast_cutoff_in_future")
    days_per_bar = {"1Week": 8, "1Month": 32, "3Month": 93}.get(timeframe, 3)
    volatility_limit = garch_returns + 1
    fetch_count = max(history_limit, volatility_limit if include_volatility else 0)
    if include_replay:
        fetch_count = max(fetch_count, 65)
    begin = _timestamp(start) if start else cutoff - timedelta(days=fetch_count * days_per_bar + 14)
    if begin >= cutoff:
        raise TradingForecastError("trading_forecast_window_invalid")
    started = perf_counter()
    bars = _bars if _bars is not None else _read_completed_pool(symbol, timeframe, begin, cutoff, fetch_count)
    model_ref, revision, tokenizer_ref, tokenizer_revision, _ = _MODELS[model_variant]
    result: dict[str, Any] = {
        "schemaVersion": "trading.forecast.v1", "status": bars.status, "model": "kronos", "modelExecution": "not_attempted",
        "modelRef": model_ref, "modelRevision": revision, "tokenizerRef": tokenizer_ref,
        "tokenizerRevision": tokenizer_revision, "sourceRevision": KRONOS_SOURCE_REVISION,
        "generatedAt": now.isoformat(), "cutoff": cutoff.isoformat(), "horizon": horizon,
        "parameters": {"historyLimit": history_limit, "sampleCount": sample_count, "seed": seed,
                       "temperature": temperature, "topP": top_p, "topK": top_k, "horizonMode": horizon_mode,
                       "modelVariant": model_variant},
        "aggregation": "sample" if sample_count == 1 else "arithmetic_mean_of_samples",
        "marketData": {"provider": bars.provider, "feed": bars.feed, "adjustment": "raw", "calendar": "NYSE",
                       "symbol": bars.symbol, "timeframe": timeframe, "fetchedAt": bars.fetchedAt},
        "history": [], "points": [], "samplePaths": [], "warnings": [], "diagnostics": bars.diagnostics,
        "runtime": {"device": "cpu", "seconds": None},
    }
    if bars.status != STATUS_AVAILABLE:
        return result
    future, bridge_count = None, 0
    try:
        history, warnings = _prepare_history(bars, cutoff, history_limit)
        future, bridge_count, window = _forecast_window(history[-1]["timestamp"], timeframe, cutoff, horizon, horizon_mode)
        if history_limit + len(future) > _MODELS[model_variant][4]:
            raise TradingForecastError("trading_forecast_model_context_exceeded")
        horizon = len(future) - bridge_count
        result.update(horizon=horizon, forecastWindow=window)
        result.update(history=history, warnings=warnings, lastObservedAt=history[-1]["timestamp"],
                      inputSha256=hashlib.sha256(json.dumps(history, sort_keys=True).encode()).hexdigest())
        prediction = _predict_history(history, future, model_variant, sample_count, seed,
                                      temperature=temperature, top_p=top_p, top_k=top_k)
        if bridge_count:
            # These are real intervening autoregressive outputs, not skipped or relabeled future prices.
            result["bridge"] = {"points": prediction["points"][:bridge_count],
                "samplePaths": [{**path, "points": path["points"][:bridge_count]} for path in prediction["samplePaths"]]}
            prediction["points"] = prediction["points"][bridge_count:]
            prediction["samplePaths"] = [{**path, "points": path["points"][bridge_count:]} for path in prediction["samplePaths"]]
            prediction["distribution"] = _summarize_paths(prediction["samplePaths"], history[-1]["close"])
        result["modelExecution"] = "completed"
        valid = all(point["valid"] for point in prediction["points"]) and all(path["valid"] for path in prediction["samplePaths"])
        result.update(status="available" if valid else "invalid_prediction", **prediction,
                      diagnostics=None if valid else "Raw model output contains invalid OHLCV; not suitable for risk calculations.")
        result["samplingMethod"] = "upstream_predict_batch_one_draw_per_identical_history"
        if top_k:
            result["warnings"].append("Positive top-k replaces top-p filtering in Kronos. Top-k 1 is greedy: repeated paths do not represent independent scenarios.")
        result["warnings"].append("Sample ranges and up/down counts describe these model draws, not calibrated probabilities. The mean is not a most-likely path; invalid paths are retained but excluded from range and direction summaries.")
        closes = [row["close"] for row in history]
        result["observedIndicators"] = {"lastClose": closes[-1], "sma20": sum(closes[-20:]) / 20 if len(closes) >= 20 else None}
    except TradingForecastError as error:
        result.update(status="invalid_history", diagnostics=str(error))
    except (ImportError, OSError) as error:
        result.update(status="model_unavailable", modelExecution="unavailable", diagnostics=f"kronos_model_unavailable:{type(error).__name__}")
    except Exception as error:
        result.update(status="model_error", modelExecution="failed", diagnostics=f"kronos_model_error:{type(error).__name__}")
    if include_volatility:
        from app.python_models.trading_statistics import volatility_comparison
        result["parameters"].update(includeVolatility=True, volatilityHistoryLimit=volatility_limit,
                                    garchReturns=garch_returns)
        unavailable = {"model": "GARCH(1,1)", "status": "unavailable", "timeframe": timeframe,
                       "requestedCloses": volatility_limit, "executionAuthorized": False}
        if future is None:
            result["volatilityComparison"] = {**unavailable, "reason": "No valid observed origin/calendar targets are available."}
        else:
            try:
                volatility_history, _ = _prepare_history(bars, cutoff, volatility_limit)
                expected = _future_timestamps(volatility_history[0]["timestamp"], timeframe, garch_returns)
                if list(expected) != [_timestamp(row["timestamp"]) for row in volatility_history[1:]]:
                    raise TradingForecastError("garch_observed_calendar_gaps: no irregular intervals substituted")
            except TradingForecastError as error:
                result["volatilityComparison"] = {**unavailable, "reason": str(error)}
            else:
                volatility = volatility_comparison(volatility_history, len(future), timeframe)
                volatility["targetTimestamps"] = [stamp.isoformat() for stamp in future.iloc[bridge_count:]]
                volatility["historyPolicy"] = "Independent completed same-timeframe returns; overnight gaps are part of consecutive observed bar returns."
                if timeframe == "1Week":
                    volatility["historyPolicy"] = "weekly-return fit. Daily-to-weekly variance aggregation is not implemented; no daily variance is labeled weekly."
                if bridge_count and volatility["status"] == "available":
                    volatility["interveningSteps"] = {"timestamps": [stamp.isoformat() for stamp in future.iloc[:bridge_count]],
                        "varianceForecast": volatility["varianceForecast"][:bridge_count]}
                    volatility["varianceForecast"] = volatility["varianceForecast"][bridge_count:]
                    volatility["volatilityPercentPerBar"] = volatility["volatilityPercentPerBar"][bridge_count:]
                result["volatilityComparison"] = {**volatility, "marketData": dict(result["marketData"])}
    if include_replay and future is not None:
        result["parameters"]["includeReplay"] = True
        try:
            observed, _ = _prepare_history(bars, cutoff, horizon + 1)
            replay_origin, actual = observed[0], observed[1:]
            expected = _future_timestamps(replay_origin["timestamp"], timeframe, horizon)
            if list(expected) != [_timestamp(bar["timestamp"]) for bar in actual]:
                raise TradingForecastError("replay_target_calendar_gaps")
            # Reuse the real forecast owner at an earlier completed cutoff. This child
            # calculation is never independently saved and cannot recursively replay.
            replay = _forecast_market_bars(symbol, timeframe, start=start, end=replay_origin["availableAfter"],
                history_limit=history_limit, horizon=horizon, model_variant=model_variant, sample_count=sample_count,
                seed=seed, temperature=temperature, top_p=top_p, top_k=top_k,
                include_volatility=include_volatility, include_replay=False, garch_returns=garch_returns,
                _bars=_bars)
            if not replay["points"]:
                raise TradingForecastError(replay.get("diagnostics") or replay["status"])
            if replay["lastObservedAt"] != replay_origin["timestamp"] or [
                    _timestamp(point["timestamp"]) for point in replay["points"]] != list(expected):
                raise TradingForecastError("replay_origin_or_targets_mismatch")
            result["recentReplay"] = {"status": replay["status"], "forecast": replay, "actual": actual,
                "kind": "retrospective_holdout", "note": "Recomputed from currently retrieved history using only observations completed by the earlier cutoff. Not a forecast recorded at that past time."}
        except (TradingForecastError, KeyError) as error:
            result["recentReplay"] = {"status": "unavailable", "reason": str(error)}
    result["completedAt"] = datetime.now(timezone.utc).isoformat()
    result["runtime"]["seconds"] = round(perf_counter() - started, 3)
    return forecast_presentation(result)


async def forecast_market_bars(symbol: str, timeframe: str, end: str | None = None, *,
                               projectId: str, deckId: str, _callerCardId: str,
                               component: str = 'kronos-mini.ohlc', operation: str = 'current',
                               horizon: int | None = None, offset: int = 1, workbenchRunId: str | None = None,
                               countPathHorizon: int | None = None,
                               candidates: list[str] | None = None, benchmark: str | None = None,
                               levels: dict[str, float] | None = None,
                               evidenceRefs: dict[str, list[str]] | None = None,
                               simulatedPosition: dict | None = None,
                               paperPlan: dict | None = None, paperExecutionId: str | None = None) -> dict[str, Any]:
    from app.python_models.trading_forecast_store import require_forecast_card, save_forecast
    from app.python_models.forecast_workbench import COMPONENTS, FRAMES, run_component
    from app.python_models.forecast_components import active_forecast_model, forecast_tool_id, INTRADAY_FRAMES

    if component not in {'jev.trade_setup','jev.position_review'} and not active_forecast_model(component,options=True,intraday=timeframe in INTRADAY_FRAMES):
        raise TradingForecastError('Forecast model is archived or unsupported for new forecasts.')

    if component in {'jev.trade_setup', 'jev.position_review'}:
        grant = 'trading.review_position' if paperExecutionId or paperPlan else None
    elif operation == 'backtest':
        grant = 'backtest_market_bars'
    elif component == 'jev.relative' and candidates is not None:
        grant = 'trading.forecast_relative_basket'
    else:
        grant = forecast_tool_id(component,intraday=timeframe in INTRADAY_FRAMES)
        if not grant:
            spec = COMPONENTS.get(component)
            raise TradingForecastError(spec.reason if spec and spec.reason else 'Unsupported forecast model.')
    card = await asyncio.to_thread(require_forecast_card, projectId, deckId, _callerCardId, grant=grant)
    if paperExecutionId and paperPlan:
        raise ApplicationToolError('Provide one broker execution reference.')
    paper_reference = {"executionId": paperExecutionId} if paperExecutionId else paperPlan
    if component in {'jev.trade_setup', 'jev.position_review'}:
        import re
        from app.python_models.jev_trade_cc import paper_position, review

        cutoff = _timestamp(end or datetime.now(timezone.utc).isoformat())
        if timeframe != '1Day' or operation != 'current' or workbenchRunId or levels or cutoff > datetime.now(timezone.utc):
            raise ApplicationToolError('Upstream Jev classification uses an observed daily session cutoff.')
        symbol = symbol.strip().upper()
        names = [value.strip().upper() for value in candidates or []]
        if not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', value) for value in [symbol, *names]):
            raise ApplicationToolError('Provide valid US equity symbols.')
        if card['runtime_profile'] not in {'quant-analyst', 'trading'} or names or benchmark is not None:
            raise ApplicationToolError('The saved Quant or Trader requires one symbol for a setup or position review.')
        position = simulatedPosition
        if paper_reference is not None:
            if card['runtime_profile'] != 'trading' or component != 'jev.position_review' or position is not None or end:
                raise ApplicationToolError('A live paper position review requires Trader and the current market cutoff.')
            position = await asyncio.to_thread(paper_position, projectId, deckId, _callerCardId, paper_reference, symbol)
        if (position is None) != (component == 'jev.trade_setup'):
            raise ApplicationToolError('Position review requires a simulated position or exact open paper execution.')
        h = 5 if horizon is None else horizon
        if type(h) is not int or not 1 <= h <= 64:
            raise ApplicationToolError('Invalid review horizon.')
        result = await asyncio.to_thread(review, symbol, cutoff, h, position)
        result.update(kind='jev_trade_cc_review', positionMode='paper' if paper_reference else 'simulation' if position else None)
        result.update(forecastId=str(uuid4()), component=component)
        await asyncio.to_thread(save_forecast, projectId, deckId, _callerCardId, result,
                               str(card['current_revision_id']), grant=grant)
        return result
    if simulatedPosition is not None or paper_reference is not None:
        raise ApplicationToolError('Position references are accepted only by Jev position review.')
    relative_basket=component=='jev.relative' and candidates is not None and operation=='current'
    if timeframe not in FRAMES or (component not in COMPONENTS and not relative_basket) or operation not in ('current','backtest'):
        raise ApplicationToolError('Unsupported model, timeframe or operation.')
    h = price_forecast_defaults(timeframe)['horizon'] if horizon is None else horizon
    if type(h) is not int or not 1<=h<=64 or type(offset) is not int or not 1<=offset<=24:
        raise ApplicationToolError('Invalid forecast horizon or historical offset.')
    if end and _timestamp(end) > datetime.now(timezone.utc):
        raise ApplicationToolError('trading_forecast_cutoff_in_future; omit end to use invocation time.')
    settings = {}
    if relative_basket:
        settings['relative_basket'] = True
    if benchmark is not None:
        if component != 'jev.relative':
            raise ApplicationToolError('A benchmark parameter requires the Jev relative model.')
        settings['benchmark'] = benchmark
    if levels is not None:
        if component != 'jev.barrier':
            raise ApplicationToolError('Explicit price levels require the Jev first-hit model.')
        settings['levels'] = levels
    def evaluate_and_retain(instrument, anchor, refs=None):
        import psycopg
        from app.python_models.trading_contract import TradingBoundaryError
        from app.python_models.trading_workbench_runs import forecast_slot, retain_slot, trade_qualification_slot

        slot=forecast_slot(component,operation,offset)
        frame,horizon=timeframe,h
        model_settings=dict(settings)
        if countPathHorizon is not None:
            if component!='kronos-mini.ohlc' or operation!='current' or horizon!=1:
                raise TradingForecastError('A Count path applies to a current, one-candle Kronos forecast.')
            model_settings['count_path_horizon']=countPathHorizon
        choice=None
        if workbenchRunId:
            choice=trade_qualification_slot(projectId,deckId,_callerCardId,workbenchRunId,slot=slot,
                instrument=instrument,anchor=anchor,component=component)
            if choice:
                if 'result' in choice:
                    return dict(choice['result'],workbenchRunId=workbenchRunId,runRetention='already_saved')
                frame,horizon=choice['timeframe'],choice['horizon']
                question=choice['recipe'].get('marketQuestion') or {}
                model_settings.update(benchmark=question.get('benchmark','SPY'),levels=question.get('levels'),
                                      lead_directions=bool(choice['recipe'].get('countEvidence')),
                                      frozen_market=choice.get('marketDataset'))
        if choice and choice.get('marketDataset'):
            from app.python_models.trading_trade_qualification import bootstrap_receipts

            identity=dict(symbol=instrument.strip().upper(),timeframe=frame,horizon=horizon,component=component)
            frozen=choice['marketDataset']
            receipts=bootstrap_receipts(identity,frozen,choice,saved=choice.get('savedIssues'))
            if receipts:
                latest=receipts[-1]
                result=dict(identity,**latest['forecast'],status='complete',phase='backtest',
                    cutoff=latest['cutoff'],issuedAt=latest['issuedAt'],actual=latest['actual'],
                    evidenceMode='reconstructed',qualificationOffset=offset,fitnessReceipts=receipts,
                    seedWindowsRequested=next(iter(choice['criteria'].values()))['fitWindow'],
                    bootstrapThrough=frozen['series'][identity['symbol']]['rows'][-1]['availableAfter'])
            else:
                result=dict(identity,status='unavailable',reason='No issued answers could be resolved on the frozen observations.')
        else:
            result=run_component(instrument,frame,horizon,component,operation,anchor,offset,**model_settings)
        if refs:
            result['evidenceRefs'] = refs
        slot_scope=dict(slot=forecast_slot(component,operation,offset),symbol=instrument,timeframe=frame,horizon=horizon,end=anchor)
        if result['status']=='complete':
            forecast_id=str(uuid4())
            result.update(kind='workbench')
            result.setdefault('marketData',dict(symbol=instrument.strip().upper(),timeframe=timeframe,feed='iex',adjustment='raw'))
            saved={**result,'forecastId':forecast_id}
            status=retain_slot(projectId,deckId,_callerCardId,workbenchRunId,**slot_scope,result=saved,insert_forecast=True)
            if status=='saved':
                result.update(forecastId=forecast_id,persistence=dict(status='saved'))
            elif status!='already_saved':
                try:
                    save_forecast(projectId,deckId,_callerCardId,saved,str(card['current_revision_id']), grant=grant)
                except TradingBoundaryError:
                    raise
                except (psycopg.Error,ValueError,TypeError):
                    result['persistence']=dict(status='unconfirmed',reference=forecast_id)
                else:
                    result.update(forecastId=forecast_id,persistence=dict(status='saved'))
        else:
            status=retain_slot(projectId,deckId,_callerCardId,workbenchRunId,**slot_scope,result=result)
        if status:
            result.update(workbenchRunId=workbenchRunId,runRetention=status)
        return result
    def current_option_path():
        from app.python_models.postgres import connect_postgres
        from app.python_models.trading_workbench_runs import forecast_slot, retain_slot

        instrument = symbol.strip().upper()
        cutoff = end
        if not cutoff:
            from app.python_models.trading_market_evidence import option_underlying
            bar, _ = option_underlying(instrument)
            if not bar:
                raise TradingForecastError('A completed daily underlying candle is required.')
            cutoff = bar['availableAfter']
        instant = _timestamp(cutoff).isoformat()
        # An expiry or option contract never changes the underlying forecast identity.
        identity = '/'.join((projectId, deckId, _callerCardId, component, instrument, instant, '64'))
        with connect_postgres() as connection, connection.transaction(), connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (identity,))
            cursor.execute("""
                SELECT payload FROM ag_catalog.trading_forecasts
                WHERE project_id=%s AND deck_id=%s AND card_id=%s
                  AND payload->>'component'=%s AND payload->'marketData'->>'symbol'=%s
                  AND payload->'marketData'->>'timeframe'='1Day' AND payload->>'horizon'='64'
                  AND payload->>'phase'='current' AND payload->>'status'='complete'
                  AND payload->>'evidenceMode'='issued' AND (payload->>'cutoff')::timestamptz=%s::timestamptz
                  AND jsonb_array_length(payload->'native'->'candles'->'samplePaths') > 0
                ORDER BY created_at, forecast_id LIMIT 1
            """, (projectId, deckId, _callerCardId, component, instrument, instant))
            prior = cursor.fetchone()
            if not prior:
                return evaluate_and_retain(instrument, cutoff)
            result = prior[0]
            status = retain_slot(projectId, deckId, _callerCardId, workbenchRunId,
                slot=forecast_slot(component,operation,offset),symbol=instrument,timeframe=timeframe,
                horizon=h,end=cutoff,result=result)
            return dict(result, persistence=dict(status='already_saved'), workbenchRunId=workbenchRunId,
                        runRetention=status)

    if (candidates is None and component == 'kronos-base.ohlc' and operation == 'current'
            and timeframe == '1Day' and h == 64 and countPathHorizon is None):
        return await asyncio.to_thread(current_option_path)
    if candidates is None:
        return await asyncio.to_thread(evaluate_and_retain,symbol,end)
    import re
    names = [str(value).strip().upper() for value in candidates]
    peer = (benchmark or '').strip().upper()
    if (component != 'jev.relative' or operation != 'current' or workbenchRunId or not 2 <= len(names) <= 8
            or len(set(names)) != len(names) or peer in names
            or not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}', item) for item in [*names, peer])):
        raise ApplicationToolError('Provide two to eight distinct US equity candidates and a separate benchmark.')
    refs = evidenceRefs or {}
    if (set(refs) - set(names) or any(len(values) > 12 or any(
            not ref.strip() or len(ref) > 350 for ref in values) for values in refs.values())):
        raise ApplicationToolError('Candidate evidence references must be bounded and keyed by candidate symbol.')
    anchor = _timestamp(end or datetime.now(timezone.utc).isoformat()).isoformat()
    limit = asyncio.Semaphore(3)

    async def pick(instrument):
        async with limit:
            return await asyncio.to_thread(evaluate_and_retain,instrument,anchor,refs.get(instrument))

    rows = await asyncio.gather(*(pick(instrument) for instrument in names))
    groups = {'OUTPERFORM': [], 'NEITHER': [], 'UNDERPERFORM': [], 'UNAVAILABLE': []}
    for result in rows:
        group = result.get('normalized', {}).get('outcome') if result['status'] == 'complete' else 'UNAVAILABLE'
        groups[group].append(result['symbol'])
    cutoffs = {row['cutoff'] for row in rows if row['status'] == 'complete'}
    return {'status': 'available' if len(cutoffs) == 1 else 'unavailable',
            'benchmark': peer, 'timeframe': timeframe, 'horizon': h,
            'cutoff': next(iter(cutoffs)) if len(cutoffs) == 1 else None, 'groups': groups,
            'rankingBasis': 'Outcome classes only; no ranking within a class.',
            'candidates': [{**row, 'history': row.get('history', [])[-26:]} for row in rows]}
