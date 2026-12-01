"""Observed chart context; never model input, a forecast, or an order."""
# Entity: Trading
# Relationship: Builds lower-timeframe volume profiles, profile-derived price evidence, observed extrema and Supertrend on the shared chart scale.

from __future__ import annotations

from dataclasses import asdict
from bisect import bisect_left
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import math
from typing import Any

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars

# Public methodology, not TradingView's proprietary indicator implementation:
# https://www.tradingview.com/support/solutions/43000480324-fixed-range-volume-profile-indicator/
# https://www.tradingview.com/support/solutions/43000502040-volume-profile-indicators-basic-concepts/
# https://www.tradingview.com/charting-library-docs/latest/trading_terminal/session-volume-profile/
# Source resolution is an owner-selected policy, not TradingView's automatic policy.
PROFILE_TIMEFRAME = {"5Min": "1Min", "15Min": "5Min", "1Hour": "15Min",
                     "2Hour": "1Hour", "4Hour": "2Hour", "1Day": "1Hour", "1Week": "1Day", "1Month": "1Week"}
NEXT_TIMEFRAME = dict(zip(
    ("1Min", "5Min", "15Min", "1Hour", "1Day", "1Week", "1Month"),
    ("5Min", "15Min", "1Hour", "1Day", "1Week", "1Month", "3Month"),
))
NEXT_TIMEFRAME.update({"2Hour": "4Hour", "4Hour": "1Day"})


def volume_profile(rows: list[dict[str, Any]], row_count: int = 64, price_increment: float = .01) -> dict[str, Any]:
    """Tick-aligned rows, price-overlap allocation and adjacent-row value area."""
    from app.python_models.trading_forecast import _valid_bar
    if not rows or any(not _valid_bar(row) for row in rows):
        return {"status": "unavailable", "reason": "Valid observed OHLCV bars are required."}
    if row_count < 2 or row_count > 100 or not math.isfinite(price_increment) or price_increment <= 0:
        raise ValueError("volume_profile_row_parameters_invalid")
    tick = Decimal(str(price_increment))
    bottom = int((Decimal(str(min(row["low"] for row in rows))) / tick).to_integral_value(rounding=ROUND_FLOOR))
    top = int((Decimal(str(max(row["high"] for row in rows))) / tick).to_integral_value(rounding=ROUND_CEILING))
    span = max(1, top - bottom)
    ideal = span / row_count
    candidates = {max(1, math.floor(ideal)), max(1, math.ceil(ideal))}
    ticks_per_row = min(candidates, key=lambda size: (abs(math.ceil(span / size) - row_count), size))
    bins = [{"low": float(tick * left), "high": float(tick * (left + ticks_per_row)),
             "volume": 0., "upVolume": 0., "downVolume": 0.}
            for left in range(bottom, bottom + span, ticks_per_row)]
    for row in rows:
        direction = "upVolume" if row["close"] >= row["open"] else "downVolume"
        if row["high"] == row["low"]:
            index = min(len(bins) - 1, max(0, int((Decimal(str(row["close"])) / tick - bottom) // ticks_per_row)))
            bins[index]["volume"] += row["volume"]
            bins[index][direction] += row["volume"]
        else:
            for bucket in bins:
                overlap = max(0., min(bucket["high"], row["high"]) - max(bucket["low"], row["low"]))
                volume = row["volume"] * overlap / (row["high"] - row["low"])
                bucket["volume"] += volume
                bucket[direction] += volume
    total = sum(bucket["volume"] for bucket in bins)
    source_total = sum(row["volume"] for row in rows)
    if not math.isclose(total, source_total, rel_tol=1e-9, abs_tol=1e-6):
        return {"status": "unavailable", "reason": "Allocated profile volume does not reconcile with source volume."}
    if not total:
        return {"status": "unavailable", "reason": "No observed volume in this window."}
    poc = max(range(len(bins)), key=lambda index: bins[index]["volume"])
    for bucket in bins:
        bucket["estimatedDelta"] = bucket["upVolume"] - bucket["downVolume"]
    first = last = poc
    included = bins[poc]["volume"]
    target = total * .7
    while first > 0 or last < len(bins) - 1:
        adjacent = ([first - 1] if first > 0 else []) + ([last + 1] if last < len(bins) - 1 else [])
        # Equal volume: nearest POC first, then the row above it.
        selected = min(adjacent, key=lambda index: (-bins[index]["volume"], abs(index - poc), -index))
        if included + bins[selected]["volume"] > target:
            break
        included += bins[selected]["volume"]
        first, last = min(first, selected), max(last, selected)
    return {"status": "available", "bins": bins, "maximum": bins[poc]["volume"], "totalVolume": total,
            "sourceTotalVolume": source_total, "allocationDifference": total - source_total,
            "allocationMethod": "Estimated price-overlap allocation of lower-timeframe OHLCV volume; not trade-price reconstruction.",
            "deltaMethod": "Estimated Delta: source-bar close >= open versus close < open; not classified aggressor flow.",
            "pocIndex": poc, "maximumAbsoluteDelta": max(abs(bucket["estimatedDelta"]) for bucket in bins),
            "rowCount": len(bins), "requestedRows": row_count, "priceIncrement": price_increment,
            "ticksPerRow": ticks_per_row, "valueAreaPercent": 70,
            "levels": [{"label": "POC", "price": (bins[poc]["low"] + bins[poc]["high"]) / 2},
                       {"label": "VAH 70%", "price": bins[last]["high"]},
                       {"label": "VAL 70%", "price": bins[first]["low"]}]}


def read_volume_profile(history: list[dict[str, Any]], symbol: str, timeframe: str, feed: str) -> dict[str, Any]:
    import pandas as pd
    from app.python_models.trading_forecast import _bar_windows, _timestamp
    resolution = PROFILE_TIMEFRAME.get(timeframe)
    if resolution is None:
        return {"status": "unavailable", "reason": "A 1-minute chart needs second-level source bars; this provider does not supply them. No substitute timeframe is used."}
    if not history or not history[-1].get("availableAfter"):
        return {"status": "unavailable", "reason": "The observed window has no completed-bar boundary."}
    start, end = _timestamp(history[0]["timestamp"]), _timestamp(history[-1]["availableAfter"])
    if end <= start:
        return {"status": "unavailable", "reason": "The profile window is empty."}
    provenance = {"symbol": symbol, "chartTimeframe": timeframe, "feed": feed,
                  "start": start.isoformat(), "end": end.isoformat(), "adjustment": "raw",
                  "method": "fixed_lower_timeframe_volume_profile", "timeframe": resolution,
                  "resolutionPolicy": "explicit_lower_timeframe_ladder", "priceGrid": "chart USD 0.01 increment",
                  "session": "Provider observations within the input window; extended-hours prints included when supplied."}
    period_windows = dict(_bar_windows(start, end, resolution, include_extended=True)) if resolution in {"1Day", "1Week", "2Hour"} else None
    cursor = min(start, min(period_windows)) if period_windows else start
    rows: list[dict[str, Any]] = []
    excluded = 0
    last_complete = None
    # At most 10,000 source bars. A size limit is never permission to change resolution.
    for _ in range(10):
        page = get_historical_bars(AlpacaInstrumentRef(symbol), resolution, start=cursor.isoformat(),
                                  end=(end - pd.Timedelta(microseconds=1)).isoformat(),
                                  limit=1000, feed=feed, sort="asc")
        if page.status not in {"available", "empty"} or page.diagnostics:
            return {"status": "unavailable", "reason": page.diagnostics or page.status, "source": provenance}
        batch = [asdict(bar) for bar in page.bars]
        stamps = [_timestamp(bar["timestamp"]) for bar in batch]
        if any(not cursor <= stamp < end for stamp in stamps) or stamps != sorted(set(stamps)):
            return {"status": "unavailable", "reason": "Duplicate, unordered or out-of-window source bars.", "source": provenance}
        for row, stamp in zip(batch, stamps):
            complete = period_windows.get(stamp) if period_windows is not None else stamp + pd.Timedelta(minutes={"1Min": 1, "5Min": 5, "15Min": 15, "1Hour": 60, "2Hour": 120}[resolution])
            if complete is None:
                return {"status": "unavailable", "reason": "Source period has no exchange-calendar boundary.", "source": provenance}
            if stamp < start or complete > end:
                excluded += 1
                continue
            rows.append(row)
            last_complete = complete
        if not page.truncated:
            if not rows:
                return {"status": "unavailable", "reason": "No complete lower-timeframe observations in this window.", "source": provenance}
            source_times = [_timestamp(row["timestamp"]) for row in rows]
            if any(bisect_left(source_times, _timestamp(parent["timestamp"])) == bisect_left(source_times, _timestamp(parent["availableAfter"]))
                   for parent in history):
                return {"status": "unavailable", "reason": "Lower-timeframe observations do not cover every input period.", "source": provenance}
            profile = volume_profile(rows)
            return {**profile, "source": {**provenance, "barCount": len(rows),
                    "firstTimestamp": rows[0]["timestamp"], "lastTimestamp": rows[-1]["timestamp"],
                    "lastAvailableAfter": last_complete.isoformat(), "excludedBoundaryBars": excluded,
                    "fetchedAt": page.fetchedAt, "truncated": False}}
        if not stamps:
            return {"status": "unavailable", "reason": "The source returned an incomplete empty page.", "source": provenance}
        cursor = stamps[-1] + pd.Timedelta(microseconds=1)
    return {"status": "unavailable", "reason": "The required lower-timeframe window exceeds 10,000 source bars; no substitute timeframe is used.", "source": provenance}


def profile_price_evidence(profile: dict[str, Any]) -> dict[str, Any]:
    if profile['status'] != 'available':
        return dict(status='unavailable', reason=profile.get('reason'), levels=[])
    from statistics import median
    bins = profile['bins']
    middle = median(row['volume'] for row in bins)
    levels = [dict(label=item['label'], low=item['price'], high=item['price'], price=item['price'],
                   dependencyGroup='volume-profile') for item in profile['levels']]
    for high, label in ((True, 'High-volume node'), (False, 'Low-volume node')):
        candidates = []
        for index in range(1, len(bins) - 1):
            row = bins[index]
            volume = row['volume']
            adjacent = (bins[index - 1]['volume'], bins[index + 1]['volume'])
            if index != profile['pocIndex'] and volume > 0 and (
                (high and volume > max(middle, *adjacent)) or (not high and volume < min(middle, *adjacent))
            ):
                candidates.append(row)
        for row in sorted(candidates, key=lambda item: (-item['volume'] if high else item['volume'], item['low']))[:2]:
            levels.append(dict(label=label, low=row['low'], high=row['high'], price=(row['low'] + row['high']) / 2,
                               volume=row['volume'], dependencyGroup='volume-profile'))
    return dict(status='available', kind='calculated', quality='estimated-price-allocation', levels=levels,
                method=profile['allocationMethod'], priceIncrement=profile['priceIncrement'], source=profile.get('source'))


def read_chart_context(history: list[dict[str, Any]], symbol: str, timeframe: str, feed: str,
                       higher_history: Any, *, current_window: int = 1, higher_window: int = 1,
                       profile_window: int | None = None, read_profile: bool = True) -> dict[str, Any]:
    from app.python_models.trading_forecast import _timestamp, TradingForecastError
    for value in (current_window, higher_window, profile_window):
        if value is not None and (type(value) is not int or not 1 <= value <= 400):
            raise TradingForecastError("chart_reference_window_invalid")
    cutoff = history[-1].get("availableAfter") if history else None
    requested_profile = profile_window if profile_window is not None else len(history)
    observed = history
    # A larger reference window may read older completed bars, never newer ones.
    if cutoff and max(current_window, requested_profile) > len(history):
        extended = higher_history(timeframe, cutoff)
        rows = {row["timestamp"]: row for row in extended.get("history", [])
                if row.get("availableAfter") and _timestamp(row["availableAfter"]) <= _timestamp(cutoff)}
        rows.update({row["timestamp"]: row for row in history})  # Saved input wins on overlap.
        observed = sorted(rows.values(), key=lambda row: _timestamp(row["timestamp"]))
    def levels(rows: list[dict[str, Any]], interval: str, count: int) -> dict[str, Any]:
        if len(rows) < count:
            return {"status": "unavailable", "timeframe": interval, "requestedBars": count,
                    "reason": f"Requires {count} completed reference bars; {len(rows)} available. No substitute window."}
        selected = rows[-count:]
        bar = selected[-1]
        return {"status": "available", "timeframe": interval, "timestamp": bar["timestamp"],
                "firstTimestamp": selected[0]["timestamp"], "requestedBars": count, "barsUsed": len(selected),
                "availableAfter": bar.get("availableAfter"), "high": max(row["high"] for row in selected),
                "low": min(row["low"] for row in selected), "feed": feed}
    current = levels(observed, timeframe, current_window)
    higher = NEXT_TIMEFRAME.get(timeframe)
    try:
        result = higher_history(higher, history[-1]["availableAfter"]) if higher and history else {}
        higher_levels = levels(result.get("history", []), higher or "unavailable", higher_window)
        if result.get("diagnostics"):
            higher_levels["reason"] = result["diagnostics"]
    except ValueError as error:
        higher_levels = {"status": "unavailable", "timeframe": higher, "reason": str(error)}
    if not read_profile:
        profile = {"status": "unavailable", "reason": "Lower-timeframe volume was not saved with this backtest."}
    elif requested_profile and len(observed) >= requested_profile:
        profile = read_volume_profile(observed[-requested_profile:], symbol, timeframe, feed)
    else:
        profile = {"status": "unavailable", "reason": f"Requires {requested_profile} completed profile reference bars; {len(observed)} available. No substitute window."}
    profile["referenceBars"] = requested_profile
    return {"current": current, "higher": higher_levels, "profile": profile, "priceEvidence": profile_price_evidence(profile),
            "referenceClose": history[-1]["close"] if history else None}


def supertrend(history: list[dict[str, Any]], length: int = 10, multiplier: float = 3.,
               forecast_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """TradingView's published Supertrend recurrence with Wilder/RMA ATR.
    https://www.tradingview.com/support/solutions/43000634738-supertrend/
    https://www.tradingview.com/support/solutions/43000501823-average-true-range-atr/
    """
    from app.python_models.trading_forecast import _valid_bar, _timestamp
    if len(history) < length or any(not _valid_bar(row) or not row.get("availableAfter") for row in history):
        return {"status": "unavailable", "points": [], "reason": "Completed actual OHLC and ATR warm-up required."}
    times = [_timestamp(row["timestamp"]) for row in history]
    if times != sorted(set(times)):
        return {"status": "unavailable", "points": [], "reason": "Actual bars must be ordered and unique."}
    projected = forecast_rows or []
    projection_reason = None
    projected_times = [_timestamp(row["timestamp"]) for row in projected]
    if projected and (any(not _valid_bar(row) for row in projected)
            or projected_times != sorted(set(projected_times)) or projected_times[0] <= times[-1]):
        projection_reason = "Forecast OHLC must be valid, ordered and strictly after actual history."
        projected = []
    rows = [*history, *projected]
    ranges, points = [], []
    upper = lower = atr = None
    direction = "down"
    for index, row in enumerate(rows):
        previous = rows[index - 1]["close"] if index else row["close"]
        tr = max(row["high"] - row["low"], abs(row["high"] - previous), abs(row["low"] - previous))
        ranges.append(tr)
        if index < length - 1:
            continue
        atr = sum(ranges[:length]) / length if atr is None else (atr * (length - 1) + tr) / length
        midpoint = (row["high"] + row["low"]) / 2
        basic_upper, basic_lower = midpoint + multiplier * atr, midpoint - multiplier * atr
        upper = basic_upper if upper is None or basic_upper < upper or previous > upper else upper
        lower = basic_lower if lower is None or basic_lower > lower or previous < lower else lower
        if points:
            direction = ("up" if row["close"] > upper else "down") if direction == "down" else ("down" if row["close"] < lower else "up")
        points.append({"timestamp": row["timestamp"], "value": lower if direction == "up" else upper,
                       "direction": direction, "atr": atr})
    observed_count = len(history) - length + 1
    actual_points, forecast_points = points[:observed_count], points[observed_count:]
    return {"status": "available", "atrLength": length, "multiplier": multiplier, "atrSmoothing": "Wilder RMA",
            "direction": actual_points[-1]["direction"], "lastObservedAt": history[-1]["timestamp"],
            "informationCutoff": history[-1]["availableAfter"], "points": actual_points,
            "projection": forecast_points, "projectionReason": projection_reason,
            "projectionSource": "Kronos valid-ensemble OHLC; same ATR and trend recurrence, not an independent forecast" if forecast_points else None}
