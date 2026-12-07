"""Observed chart context; never model input, a forecast, or an order."""
# Entity: Trading
# Relationship: Builds Donchian liquidity highlights, structural liquidity measurements, volume profiles, observed extrema and Supertrend for charts.

from __future__ import annotations

from dataclasses import asdict
from bisect import bisect_left
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import math
from os import getenv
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
LIQUIDITY_WINDOWS = {"higher": 8, "current": 30, "lower": 30}
LIQUIDITY_ATR_LENGTH = 10
LIQUIDITY_SOURCE_TIMEFRAME = "5Min"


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
             "volume": 0., "upVolume": 0., "downVolume": 0., "occupiedIntervals": 0}
            for left in range(bottom, bottom + span, ticks_per_row)]
    for row in rows:
        direction = "upVolume" if row["close"] >= row["open"] else "downVolume"
        if row["high"] == row["low"]:
            index = min(len(bins) - 1, max(0, int((Decimal(str(row["close"])) / tick - bottom) // ticks_per_row)))
            bins[index]["volume"] += row["volume"]
            bins[index][direction] += row["volume"]
            bins[index]["occupiedIntervals"] += int(row["volume"] > 0)
        else:
            for bucket in bins:
                overlap = max(0., min(bucket["high"], row["high"]) - max(bucket["low"], row["low"]))
                volume = row["volume"] * overlap / (row["high"] - row["low"])
                bucket["volume"] += volume
                bucket[direction] += volume
                bucket["occupiedIntervals"] += int(volume > 0)
    total = sum(bucket["volume"] for bucket in bins)
    source_total = sum(row["volume"] for row in rows)
    if not math.isclose(total, source_total, rel_tol=1e-9, abs_tol=1e-6):
        return {"status": "unavailable", "reason": "Allocated profile volume does not reconcile with source volume."}
    if not total:
        return {"status": "unavailable", "reason": "No observed volume in this window."}
    poc = max(range(len(bins)), key=lambda index: bins[index]["volume"])
    for bucket in bins:
        bucket["estimatedDelta"] = bucket["upVolume"] - bucket["downVolume"]
        occupied = bucket["occupiedIntervals"]
        bucket["intensity"] = bucket["volume"] / (occupied * (bucket["high"] - bucket["low"])) if occupied else 0.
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


def _structural_level(rows: list[dict[str, Any]], timeframe: str, count: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from app.python_models.trading_forecast import _timestamp, _valid_bar
    if len(rows) < count:
        return ({"status": "unavailable", "timeframe": timeframe, "requestedBars": count,
                 "reason": f"Requires {count} completed structural bars; {len(rows)} available. No substitute window."}, [])
    selected = rows[-count:]
    times = [_timestamp(row["timestamp"]) for row in selected]
    if times != sorted(set(times)) or any(not _valid_bar(row) or not row.get("availableAfter") for row in selected):
        return ({"status": "unavailable", "timeframe": timeframe, "requestedBars": count,
                 "reason": "Structural bars must be valid, completed, ordered and unique."}, [])
    return ({"status": "available", "timeframe": timeframe, "requestedBars": count, "barsUsed": count,
             "firstTimestamp": selected[0]["timestamp"], "timestamp": selected[-1]["timestamp"],
             "availableAfter": selected[-1]["availableAfter"], "high": max(row["high"] for row in selected),
             "low": min(row["low"] for row in selected)}, selected)


def _read_liquidity_source(symbol: str, feed: str, start: Any, end: Any) -> dict[str, Any]:
    import pandas as pd
    from app.python_models.trading_forecast import _timestamp
    cursor, rows = _timestamp(start), []
    end = _timestamp(end)
    for _ in range(10):
        page = get_historical_bars(AlpacaInstrumentRef(symbol), LIQUIDITY_SOURCE_TIMEFRAME,
                                   start=cursor.isoformat(), end=(end - pd.Timedelta(microseconds=1)).isoformat(),
                                   limit=1000, feed=feed, sort="asc")
        if page.status not in {"available", "empty"} or page.diagnostics:
            return {"status": "unavailable", "reason": page.diagnostics or page.status,
                    "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed}}
        batch = [asdict(row) for row in page.bars]
        stamps = [_timestamp(row["timestamp"]) for row in batch]
        if stamps != sorted(set(stamps)) or any(stamp < cursor or stamp >= end for stamp in stamps):
            return {"status": "unavailable", "reason": "Five-minute source bars were duplicate, unordered or outside the requested window.",
                    "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed}}
        for row, stamp in zip(batch, stamps, strict=True):
            complete = stamp + pd.Timedelta(minutes=5)
            if complete <= end:
                rows.append({**row, "availableAfter": complete.isoformat()})
        if not page.truncated:
            if not rows:
                return {"status": "unavailable", "reason": "No completed five-minute observations cover the structural window.",
                        "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed}}
            return {"status": "available", "rows": rows,
                    "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed, "barCount": len(rows),
                               "start": _timestamp(start).isoformat(), "end": end.isoformat(),
                               "firstTimestamp": rows[0]["timestamp"], "lastTimestamp": rows[-1]["timestamp"],
                               "lastAvailableAfter": rows[-1]["availableAfter"], "fetchedAt": page.fetchedAt}}
        if not stamps:
            return {"status": "unavailable", "reason": "The five-minute provider returned an incomplete empty page.",
                    "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed}}
        cursor = stamps[-1] + pd.Timedelta(microseconds=1)
    return {"status": "unavailable", "reason": "The structural five-minute window exceeds 10,000 source bars; no substitute timeframe is used.",
            "source": {"timeframe": LIQUIDITY_SOURCE_TIMEFRAME, "feed": feed}}


def measure_liquidity_intervals(rows: list[dict[str, Any]], intervals: list[dict[str, Any]], *,
                                include_visits: bool = False) -> dict[str, Any]:
    if not intervals:
        return {"status": "unavailable", "reason": "No structural intervals were supplied.", "candles": []}
    ordered = sorted(enumerate(intervals), key=lambda item: (item[1]["low"], item[1]["high"], item[0]))
    if any(left["high"] > right["low"] and not math.isclose(left["high"], right["low"], abs_tol=1e-9)
           for (_, left), (_, right) in zip(ordered, ordered[1:])):
        return {"status": "unavailable", "reason": "Structural intervals overlap; source prices were not reordered.", "candles": []}
    measured = [{**interval, "volume": 0., "upVolume": 0., "downVolume": 0.,
                 "occupiedIntervals": 0, "weightedPrice": 0.} for interval in intervals]
    edges = {side: [row for row in intervals if row["side"] == side] for side in ("upper", "lower")}
    bounds = {side: (min(row["low"] for row in group), max(row["high"] for row in group))
              for side, group in edges.items() if group}
    floor, ceiling = ordered[0][1]["low"], ordered[-1][1]["high"]
    # Both regions use the same cent-aligned price grid. Only the portion inside an edge is eligible.
    bin_width = max(.01, math.ceil(ceiling - floor) / 100)
    grid = math.floor(floor / bin_width) * bin_width
    bins: dict[str, dict[int, float]] = {"upper": {}, "lower": {}}

    def add_bins(side, low, high, volume):
        first = math.floor((low - grid) / bin_width)
        if high == low:
            edge_low, edge_high = bounds[side]
            if low == edge_high:
                first = max(math.floor((edge_low - grid) / bin_width), math.ceil((low - grid) / bin_width) - 1)
            bins[side][first] = bins[side].get(first, 0.) + volume
            return
        for index in range(first, math.ceil((high - grid) / bin_width)):
            left = grid + index * bin_width
            overlap = max(0., min(high, left + bin_width) - max(low, left))
            if overlap:
                bins[side][index] = bins[side].get(index, 0.) + volume * overlap / (high - low)

    source_total = allocated_total = outside = 0.
    for row in rows:
        if (not all(isinstance(row.get(key), (int, float)) and math.isfinite(row[key])
                    for key in ("open", "high", "low", "close", "volume"))
                or row["high"] < row["low"] or row["volume"] < 0):
            return {"status": "unavailable", "reason": "Valid completed five-minute OHLCV bars are required.", "candles": []}
        source_total += row["volume"]
        direction = "upVolume" if row["close"] >= row["open"] else "downVolume"
        allocated = 0.
        if row["high"] == row["low"]:
            price = row["close"]
            candidate = next((original for position, (original, interval) in enumerate(ordered)
                              if (interval["low"] <= price < interval["high"]
                                  and not (interval["id"] == "upper-breakout" and price == interval["low"]))
                              or (price == interval["high"] and (position == len(ordered) - 1
                                  or ordered[position + 1][1]["id"] == "upper-breakout"
                                  and price == ordered[position + 1][1]["low"]))), None)
            if candidate is not None:
                bucket = measured[candidate]
                bucket["volume"] += row["volume"]
                bucket[direction] += row["volume"]
                bucket["occupiedIntervals"] += 1
                bucket["weightedPrice"] += row["volume"] * price
                allocated = row["volume"]
                add_bins(bucket["side"], price, price, allocated)
            elif price < floor or price > ceiling:
                outside += row["volume"]
        else:
            price_per_unit = row["volume"] / (row["high"] - row["low"])
            outside += price_per_unit * (max(0., min(row["high"], floor) - row["low"])
                                         + max(0., row["high"] - max(row["low"], ceiling)))
            for bucket in measured:
                low, high = max(bucket["low"], row["low"]), min(bucket["high"], row["high"])
                overlap = max(0., high - low)
                if not overlap:
                    continue
                volume = row["volume"] * overlap / (row["high"] - row["low"])
                bucket["volume"] += volume
                bucket[direction] += volume
                bucket["occupiedIntervals"] += 1
                bucket["weightedPrice"] += volume * (low + high) / 2
                allocated += volume
                add_bins(bucket["side"], low, high, volume)
        if allocated > row["volume"] and not math.isclose(allocated, row["volume"], rel_tol=1e-9, abs_tol=1e-6):
            return {"status": "unavailable", "reason": "Structural allocation exceeded source volume.", "candles": []}
        allocated_total += min(allocated, row["volume"])
    edge_volume = sum(bucket["volume"] for bucket in measured)
    if not edge_volume and not (include_visits and any(row["occupiedIntervals"] for row in measured)):
        return {"status": "unavailable", "reason": "No five-minute volume occupied the valid structural intervals.", "candles": []}
    candles = []
    for bucket in measured:
        volume, occupied = bucket["volume"], bucket["occupiedIntervals"]
        if not occupied or not (volume or include_visits):
            continue
        candles.append({key: bucket[key] for key in ("id", "side", "low", "high")} | {
            "price": bucket["weightedPrice"] / volume if volume else None,
            "volume": volume, "upVolume": bucket["upVolume"], "downVolume": bucket["downVolume"],
            "delta": (bucket["upVolume"] - bucket["downVolume"]) / volume if volume else None,
            "occupiedIntervals": occupied, "intensity": volume / (occupied * (bucket["high"] - bucket["low"])),
        })
    excluded = source_total - allocated_total
    def point_of_control(side):
        if not bins[side]:
            return None
        index = max(bins[side], key=lambda index: (bins[side][index], -index))
        low, high = bounds[side]
        left = grid + index * bin_width
        return (max(left, low) + min(left + bin_width, high)) / 2

    return {"status": "available", "candles": candles, "intervalCount": len(intervals),
            "availableIntervals": len(candles), "sourceVolume": source_total,
            "allocatedEdgeVolume": allocated_total, "excludedVolume": excluded,
            "upperVolume": sum(row["volume"] for row in candles if row["side"] == "upper"),
            "lowerVolume": sum(row["volume"] for row in candles if row["side"] == "lower"),
            "middleVolume": max(0., excluded - outside) if "upper" in bounds and "lower" in bounds else None,
            "outsideVolume": outside, "allocationDifference": allocated_total - edge_volume,
            "highPoc": point_of_control("upper"), "lowPoc": point_of_control("lower"), "pocBinWidth": bin_width,
            "allocationMethod": "Five-minute OHLCV price-overlap allocation; zero-range bars use one half-open interval.",
            "deltaMethod": "Estimated up/down split from five-minute close >= open versus close < open; not aggressor flow.",
            "occupancyMethod": "Distinct completed five-minute bars visiting each structural interval.",
            "intensityMethod": "Allocated volume divided by occupied five-minute bars and structural price width."}


def _current_chart_zones(rows: list[dict[str, Any]], current: dict[str, Any],
                         approach_atr: float | None) -> list[dict[str, Any]]:
    if not rows:
        return []
    try:
        percent = float(getenv("QUANT_LIQUIDITY_APPROACH_PERCENT", "25"))
    except ValueError:
        percent = 25.
    if not 0 < percent <= 100:
        percent = 25.
    try:
        split = float(getenv("QUANT_LIQUIDITY_APPROACH_SPLIT", ".50"))
    except ValueError:
        split = .50
    if not 0 < split < 1:
        split = .50
    low, high = current["low"], current["high"]
    floor = min(row["low"] for row in rows)
    ceiling = max(row["high"] for row in rows)
    intervals = []
    if floor < low:
        intervals.append(dict(id="lower-breakout", side="lower", low=floor, high=low))
    if ceiling > high:
        intervals.append(dict(id="upper-breakout", side="upper", low=high, high=ceiling))
    if approach_atr is not None and math.isfinite(approach_atr):
        depth = approach_atr * percent / 100
        if 0 < 2 * depth < high - low:
            lower_split, upper_split = low + depth * split, high - depth * split
            intervals.extend([
                dict(id="lower-harvest", side="lower", low=lower_split, high=low + depth),
                dict(id="lower-liquidity", side="lower", low=low, high=lower_split),
                dict(id="upper-harvest", side="upper", low=high - depth, high=upper_split),
                dict(id="upper-liquidity", side="upper", low=upper_split, high=high),
            ])
    return [zone | {"timeframe": current["timeframe"]}
            for zone in measure_liquidity_intervals(rows, intervals, include_visits=True)["candles"]]


def read_liquidity_candles(current_rows: list[dict[str, Any]], higher_rows: list[dict[str, Any]], symbol: str,
                           timeframe: str, feed: str, timeframe_history: Any, cutoff: str | None,
                           *, read_source=None, include_profile: bool = False, include_chart_zones: bool = False) -> dict[str, Any]:
    from app.python_models.trading_forecast import _timestamp
    if not cutoff:
        return {"status": "unavailable", "reason": "A completed chart cutoff is required.", "candles": []}
    current, current_selected = _structural_level(current_rows, timeframe, LIQUIDITY_WINDOWS["current"])
    if current["status"] != "available":
        return {"status": "unavailable", "reason": current["reason"], "candles": [], "current": current}
    def chart_zones(source=None):
        if not include_chart_zones:
            return {}
        start = current["firstTimestamp"]
        if source is None or source["status"] != "available":
            source = (read_source or _read_liquidity_source)(symbol, feed, start, cutoff)
        if source["status"] != "available":
            return {"zoneReason": source["reason"]}
        volatility = supertrend(current_selected, length=LIQUIDITY_ATR_LENGTH)
        atr = volatility["points"][-1]["atr"] if volatility["status"] == "available" else None
        zones = _current_chart_zones(source["rows"], current, atr)
        return {"zones": zones} if zones else {"zones": [], "zoneReason": "No measured volume or occupancy at the current channel edges."}

    higher_frame, lower_frame = NEXT_TIMEFRAME.get(timeframe), PROFILE_TIMEFRAME.get(timeframe)
    if not higher_frame or not lower_frame:
        return {"status": "unavailable", "reason": "This chart timeframe has no complete higher/current/lower structural ladder.",
                "candles": [], "current": current, **chart_zones()}
    higher, higher_selected = _structural_level(higher_rows, higher_frame, LIQUIDITY_WINDOWS["higher"])
    if higher["status"] != "available":
        return {"status": "unavailable", "reason": higher["reason"], "candles": [], "current": current, "higher": higher,
                **chart_zones()}
    def load_source(lower_selected):
        start = min((*current_selected, *higher_selected, *lower_selected),
                    key=lambda row: _timestamp(row["timestamp"]))["timestamp"]
        return (read_source or _read_liquidity_source)(symbol, feed, start, cutoff)

    try:
        lower_result = timeframe_history(lower_frame, cutoff)
        lower_rows = lower_result.get("history", [])
    except (KeyError, TypeError, ValueError) as error:
        return {"status": "unavailable", "reason": str(error), "candles": [], "current": current, "higher": higher,
                **chart_zones()}
    lower, lower_selected = _structural_level(lower_rows, lower_frame, LIQUIDITY_WINDOWS["lower"])
    if lower["status"] != "available":
        return {"status": "unavailable", "reason": lower["reason"], "candles": [],
                "current": current, "higher": higher, "lower": lower, **chart_zones()}
    atr_result = supertrend(lower_selected, length=LIQUIDITY_ATR_LENGTH)
    if atr_result["status"] != "available":
        return {"status": "unavailable", "reason": atr_result["reason"], "candles": [],
                "current": current, "higher": higher, "lower": lower, **chart_zones()}
    atr = atr_result["points"][-1]["atr"]
    upper_cap, lower_cap = lower["high"] - atr, lower["low"] + atr
    nested = (higher["high"] >= current["high"] >= lower["high"] > upper_cap > lower_cap
              > lower["low"] >= current["low"] >= higher["low"])
    if not nested:
        return {"status": "unavailable", "reason": "Completed structural levels are non-nested or the inward ATR caps leave no clear middle.",
                "candles": [], "current": current, "higher": higher, "lower": lower, "atr": atr,
                "atrLength": LIQUIDITY_ATR_LENGTH, "atrCoefficient": 1,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": upper_cap > lower_cap,
                **chart_zones()}
    candidates = [
        ("upper-outer", "upper", current["high"], higher["high"]),
        ("upper-middle", "upper", lower["high"], current["high"]),
        ("upper-inward-atr", "upper", upper_cap, lower["high"]),
        ("lower-outer", "lower", higher["low"], current["low"]),
        ("lower-middle", "lower", current["low"], lower["low"]),
        ("lower-inward-atr", "lower", lower["low"], lower_cap),
    ]
    collapsed, intervals = [], []
    for identity, side, low, high in candidates:
        if math.isclose(low, high, abs_tol=1e-9):
            collapsed.append(identity)
        else:
            intervals.append({"id": identity, "side": side, "low": low, "high": high})
    if not intervals:
        return {"status": "unavailable", "reason": "Every structural interval collapsed to zero height.", "candles": [],
                "current": current, "higher": higher, "lower": lower, "atr": atr,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": True,
                "collapsedIntervals": collapsed, **chart_zones()}
    source = load_source(lower_selected)
    if source["status"] != "available":
        return {"status": "unavailable", "reason": source["reason"], "candles": [], "source": source.get("source"),
                "current": current, "higher": higher, "lower": lower, "atr": atr,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": True,
                "collapsedIntervals": collapsed, **chart_zones(source)}
    source_rows = source["rows"]
    measured = measure_liquidity_intervals(source_rows, intervals)
    measured.update(chart_zones(source))
    if include_profile:
        measured["profile"] = volume_profile(source_rows)
    if measured["status"] != "available":
        return {**measured, "source": source["source"], "current": current, "higher": higher, "lower": lower,
                "atr": atr, "atrLength": LIQUIDITY_ATR_LENGTH, "atrCoefficient": 1,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": True,
                "collapsedIntervals": collapsed}
    status = "available" if measured["availableIntervals"] == len(intervals) else "partial"
    return {**measured, "status": status, "source": source["source"],
            "current": current, "higher": higher, "lower": lower,
            "atr": atr, "atrLength": LIQUIDITY_ATR_LENGTH, "atrSmoothing": "Wilder RMA", "atrCoefficient": 1,
            "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": True,
            "collapsedIntervals": collapsed}


def read_chart_context(history: list[dict[str, Any]], symbol: str, timeframe: str, feed: str,
                       timeframe_history: Any, *, current_window: int = 1, higher_window: int = 1,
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
        extended = timeframe_history(timeframe, cutoff)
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
    higher_rows: list[dict[str, Any]] = []
    try:
        result = timeframe_history(higher, history[-1]["availableAfter"]) if higher and history else {}
        higher_rows = result.get("history", [])
        higher_levels = levels(higher_rows, higher or "unavailable", higher_window)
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
    liquidity = (read_liquidity_candles(observed, higher_rows, symbol, timeframe, feed, timeframe_history, cutoff,
                                       include_chart_zones=True)
                 if read_profile else {"status": "unavailable", "reason": "Liquidity measurements were not saved with this backtest.", "candles": []})
    return {"current": current, "higher": higher_levels, "profile": profile, "priceEvidence": profile_price_evidence(profile),
            "liquidity": liquidity, "referenceClose": history[-1]["close"] if history else None}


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
