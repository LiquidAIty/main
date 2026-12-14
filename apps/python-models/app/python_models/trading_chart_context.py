"""Observed chart context; never model input, a forecast, or an order."""
# Entity: Trading
# Relationship: Measures volume-defined zones, ATR Harvest buffers and fixed-price directional changes for charts, replays and bot decisions.

from __future__ import annotations

from collections import deque
from dataclasses import asdict
from bisect import bisect_left, bisect_right
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import math
from os import getenv
from statistics import median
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


def volume_profile(rows: list[dict[str, Any]], row_count: int = 64, price_increment: float = .01, *,
                   include_wave: bool = False, smoothing_visits: int = 7,
                   include_timeline: bool = False) -> dict[str, Any]:
    """Tick-aligned rows, price-overlap allocation and adjacent-row value area."""
    from app.python_models.trading_forecast import _valid_bar
    if not rows or any(not _valid_bar(row) for row in rows):
        return {"status": "unavailable", "reason": "Valid observed OHLCV bars are required."}
    if row_count < 2 or row_count > 100 or not math.isfinite(price_increment) or price_increment <= 0:
        raise ValueError("volume_profile_row_parameters_invalid")
    if include_wave and (type(smoothing_visits) is not int or smoothing_visits < 1):
        raise ValueError("liquidity_wave_smoothing_invalid")
    if include_timeline and not include_wave:
        raise ValueError("liquidity_wave_timeline_requires_wave")
    if include_wave:
        from app.python_models.trading_forecast import _timestamp
        try:
            stamps = [_timestamp(row["timestamp"]) for row in rows]
            completed = [_timestamp(row["availableAfter"]) for row in rows]
        except (KeyError, TypeError, ValueError):
            return {"status": "unavailable", "reason": "Completed, timestamped bars are required for the liquidity wave."}
        if stamps != sorted(set(stamps)) or any(end <= start for start, end in zip(stamps, completed, strict=True)):
            return {"status": "unavailable", "reason": "Liquidity-wave bars must be ordered, unique, and completed."}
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
    if include_wave:
        for bucket in bins:
            bucket.update(upOccupiedIntervals=0, downOccupiedIntervals=0,
                          upVolumeEma=0., downVolumeEma=0., upOccupancyEma=0., downOccupancyEma=0.,
                          lastAvailableAfter=None)

    def update_wave(bucket, direction, allocated, row):
        if not include_wave or allocated <= 0:
            return
        up = direction == "upVolume"
        bucket["upOccupiedIntervals" if up else "downOccupiedIntervals"] += 1
        alpha = 2 / (smoothing_visits + 1)
        for key, value in (("upVolumeEma", allocated if up else 0.),
                           ("downVolumeEma", 0. if up else allocated),
                           ("upOccupancyEma", 1. if up else 0.),
                           ("downOccupancyEma", 0. if up else 1.)):
            bucket[key] += alpha * (value - bucket[key])
        bucket["lastAvailableAfter"] = row.get("availableAfter")

    timeline = []
    recent_frames = deque()
    recent_bins = [dict(upVolume=0., downVolume=0., upOccupiedIntervals=0, downOccupiedIntervals=0,
                        volume=0., occupiedIntervals=0) for _ in bins] if include_timeline else []
    for row in rows:
        contributions = {}
        direction = "upVolume" if row["close"] >= row["open"] else "downVolume"
        if row["high"] == row["low"]:
            index = min(len(bins) - 1, max(0, int((Decimal(str(row["close"])) / tick - bottom) // ticks_per_row)))
            bins[index]["volume"] += row["volume"]
            bins[index][direction] += row["volume"]
            bins[index]["occupiedIntervals"] += int(row["volume"] > 0)
            update_wave(bins[index], direction, row["volume"], row)
            if include_timeline and row["volume"] > 0:
                contributions[index] = row["volume"]
        else:
            if include_wave:
                first = max(0, int((Decimal(str(row["low"])) / tick - bottom) // ticks_per_row))
                last = min(len(bins), int(((Decimal(str(row["high"])) / tick - bottom) / ticks_per_row)
                                           .to_integral_value(rounding=ROUND_CEILING)))
                candidates_for_bar = bins[first:last]
            else:
                candidates_for_bar = bins
            for index, bucket in enumerate(candidates_for_bar, first if include_wave else 0):
                overlap = max(0., min(bucket["high"], row["high"]) - max(bucket["low"], row["low"]))
                volume = row["volume"] * overlap / (row["high"] - row["low"])
                bucket["volume"] += volume
                bucket[direction] += volume
                bucket["occupiedIntervals"] += int(volume > 0)
                update_wave(bucket, direction, volume, row)
                if include_timeline and volume > 0:
                    contributions[index] = volume
        if include_timeline:
            recent_frames.append((direction, contributions))
            for index, volume in contributions.items():
                bucket = recent_bins[index]
                bucket[direction] += volume
                bucket["volume"] += volume
                bucket["upOccupiedIntervals" if direction == "upVolume" else "downOccupiedIntervals"] += 1
                bucket["occupiedIntervals"] += 1
            if len(recent_frames) > smoothing_visits:
                old_direction, old_contributions = recent_frames.popleft()
                for index, volume in old_contributions.items():
                    bucket = recent_bins[index]
                    bucket[old_direction] -= volume
                    bucket["volume"] -= volume
                    bucket["upOccupiedIntervals" if old_direction == "upVolume" else "downOccupiedIntervals"] -= 1
                    bucket["occupiedIntervals"] -= 1
                    if not bucket["occupiedIntervals"]:
                        bucket.update(upVolume=0., downVolume=0., volume=0.)
            visited = [(index, bucket) for index, bucket in enumerate(recent_bins) if bucket["occupiedIntervals"]]
            max_volume = max((bucket["volume"] for _, bucket in visited), default=0.)
            max_visits = max((bucket["occupiedIntervals"] for _, bucket in visited), default=0)
            max_intensity = max((bucket["volume"] / (bucket["occupiedIntervals"] *
                                 (bins[index]["high"] - bins[index]["low"])) for index, bucket in visited), default=0.)
            cells = []
            for index, bucket in visited:
                visits = bucket["occupiedIntervals"]
                if not visits or not bucket["volume"]:
                    continue
                up, down = bucket["upVolume"], bucket["downVolume"]
                up_visits, down_visits = bucket["upOccupiedIntervals"], bucket["downOccupiedIntervals"]
                volume_delta = (up - down) / (up + down)
                occupancy_delta = (up_visits - down_visits) / visits
                intensity_delta = None
                if up_visits and down_visits:
                    up_intensity, down_intensity = up / up_visits, down / down_visits
                    if up_intensity + down_intensity:
                        intensity_delta = (up_intensity - down_intensity) / (up_intensity + down_intensity)
                available = [volume_delta, occupancy_delta]
                if intensity_delta is not None:
                    available.append(intensity_delta)
                intensity = bucket["volume"] / (visits * (bins[index]["high"] - bins[index]["low"]))
                depth = (bucket["volume"] / max_volume + visits / max_visits + intensity / max_intensity) / 3
                cells.append({"index": index, "net": sum(available) / len(available), "depth": depth,
                              "volumeDelta": volume_delta, "occupancyDelta": occupancy_delta,
                              "intensityDelta": intensity_delta, "visits": visits})
            timeline.append({"timestamp": row["timestamp"], "availableAfter": row["availableAfter"], "cells": cells})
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
    if include_wave:
        # Smooth within observed price rows only: do not create activity in an unvisited row.
        fields = ("upVolumeEma", "downVolumeEma", "upOccupancyEma", "downOccupancyEma")
        values = [{key: bucket[key] for key in fields} for bucket in bins]
        def ratio(positive, negative):
            return (positive-negative)/(positive+negative) if positive+negative else None
        def vote(number):
            return None if number is None else int(number > 0)-int(number < 0)
        for index, bucket in enumerate(bins):
            if not bucket["occupiedIntervals"]:
                continue
            neighbors = [(j, 2 if j == index else 1) for j in (index-1, index, index+1)
                         if 0 <= j < len(bins) and bins[j]["occupiedIntervals"]]
            denominator = sum(weight for _, weight in neighbors)
            bucket["wave"] = {key: sum(values[j][key] * weight for j, weight in neighbors) / denominator
                              for key in fields}
            wave = bucket["wave"]
            width = bucket["high"]-bucket["low"]
            up, down = wave["upVolumeEma"], wave["downVolumeEma"]
            up_visits, down_visits = wave["upOccupancyEma"], wave["downOccupancyEma"]
            up_intensity = up/(up_visits*width) if up_visits else None
            down_intensity = down/(down_visits*width) if down_visits else None
            wave.update(volumeBalance=ratio(up, down), occupancyBalance=ratio(up_visits, down_visits),
                        upIntensity=up_intensity, downIntensity=down_intensity,
                        intensityBalance=ratio(up_intensity, down_intensity)
                            if up_intensity is not None and down_intensity is not None else None)
            enough = bucket["occupiedIntervals"] >= 3
            both_sides = bucket["upOccupiedIntervals"] >= 3 and bucket["downOccupiedIntervals"] >= 3
            wave["researchVotes"] = {"volume": vote(wave["volumeBalance"]) if enough else None,
                                     "occupancy": vote(wave["occupancyBalance"]) if enough else None,
                                     "intensity": vote(wave["intensityBalance"]) if both_sides else None}
    if include_timeline:
        from app.python_models.observed_trend import observed_trend_series, price_chart_indicators
        indicators = price_chart_indicators(rows)
        bands = {band["timestamp"]: band for band in observed_trend_series(rows, "5Min")["bollinger"]}
        for frame, indicator in zip(timeline, indicators, strict=True):
            change = indicator.get("bollingerWidthChange")
            frame["volatility"] = ("expanding" if change > 0 else "contracting" if change < 0 else "unchanged") if change is not None else "unavailable"
            frame["bollinger"] = bands.get(frame["timestamp"])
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
            **({"timeline": timeline, "timelineMethod": f"Rolling {smoothing_visits} completed five-minute bars; chart price grid fixed at the displayed cutoff; estimates only."} if include_timeline else {}),
            **({"waveSmoothing": {"visits": smoothing_visits, "priceKernel": [1, 2, 1],
                                   "basis": "completed price-row visits; unvisited rows remain unmeasured"}}
               if include_wave else {}),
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
            profile["volumeMix"] = _observed_volume_mix(history, rows, timeframe)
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


def _latest_confirmed_pivot(rows: list[dict[str, Any]], edge: str) -> dict[str, Any] | None:
    if edge not in {"high", "low"}:
        raise ValueError("pivot_edge_invalid")
    extreme = max if edge == "high" else min
    for index in range(len(rows) - 3, 1, -1):
        window = [row[edge] for row in rows[index - 2:index + 3]]
        price = rows[index][edge]
        if price == extreme(window) and window.count(price) == 1:
            return {"price": price, "availableAfter": rows[index + 2]["availableAfter"],
                    "pivotTimestamp": rows[index]["timestamp"], "confirmationBars": 2,
                    "windowStart": rows[index - 2]["timestamp"]}
    return None


def opening_memory_levels(memory, previous_bars, overnight, price, previous_close=None):
    """Nearest observable walls, using the same structural sources at the decision clock."""
    result = {}
    for edge, side, nearest in (('high', 1, min), ('low', -1, max)):
        suffix = edge.capitalize()
        candidates = [(row['source'], row['price']) for row in memory.get(
            'upperCandidates' if side > 0 else 'lowerCandidates', ())]
        candidates.extend((name, memory.get(name[0].lower() + name[1:]))
                          for name in ('Yesterday'+suffix, 'Current'+suffix, 'Higher'+suffix))
        if previous_bars:
            extreme = max if side > 0 else min
            candidates.append(('LowerTimeframe'+suffix, extreme(row[edge] for row in previous_bars)))
            swing = _latest_confirmed_pivot(previous_bars, edge)
            if swing:
                candidates.append(('LowerTimeframeSwing'+suffix, swing['price']))
        if overnight:
            extreme = max if side > 0 else min
            candidates.append(('Overnight'+suffix, extreme(row[edge] for row in overnight)))
        elif previous_close is not None:
            candidates.append(('PreviousClose', previous_close))
        valid = [(level, source) for source, level in candidates
                 if isinstance(level, (int, float)) and math.isfinite(level) and side*(level-price)>0]
        level, source = nearest(valid, default=(None, None))
        result[edge] = {'price': level, 'source': source}
    return result


def market_memory_structure(daily_rows: list[dict[str, Any]], weekly_rows: list[dict[str, Any]],
                            hourly_rows: list[dict[str, Any]], cutoff: str, *, timeframe='1Day', previous_session=None,
                            references_only=False) -> dict[str, Any]:
    """Return completed references or the original structural control for historical comparisons."""
    from app.python_models.trading_forecast import _timestamp
    end = _timestamp(cutoff)
    daily = [row for row in daily_rows if _timestamp(row["availableAfter"]) <= end]
    weekly = [row for row in weekly_rows if _timestamp(row["availableAfter"]) <= end]
    hourly = [row for row in hourly_rows if _timestamp(row["availableAfter"]) <= end]
    current, current_selected = _structural_level(daily, timeframe, LIQUIDITY_WINDOWS["current"])
    higher, higher_selected = _structural_level(weekly, NEXT_TIMEFRAME[timeframe], LIQUIDITY_WINDOWS["higher"])
    lower, lower_selected = _structural_level(hourly, PROFILE_TIMEFRAME[timeframe], LIQUIDITY_WINDOWS["lower"])
    if current["status"] != "available" or higher["status"] != "available" or lower["status"] != "available":
        missing = {"current": current, "higher": higher, "lower": lower}
        return {"status": "unavailable", "cutoff": end.isoformat(), "missing": missing,
                "regions": [], "measurementGroups": []}

    atr_result = supertrend(daily, length=LIQUIDITY_ATR_LENGTH)
    atr = atr_result["points"][-1]["atr"] if atr_result.get("status") == "available" else None
    yesterday = current_selected[-1] if timeframe=='1Day' else previous_session
    if not yesterday or not yesterday.get('availableAfter') or _timestamp(yesterday['availableAfter'])>end:
        return dict(status='unavailable',reason='Previous completed session unavailable',regions=[])
    previous_week = higher_selected[-1]
    swing_high = _latest_confirmed_pivot(daily, "high")
    swing_low = _latest_confirmed_pivot(daily, "low")
    current_high, current_low = float(current["high"]), float(current["low"])
    higher_high, higher_low = float(higher["high"]), float(higher["low"])
    lower_high, lower_low = float(lower["high"]), float(lower["low"])
    upper_candidates = [
        {"source": "LowerHigh", "price": lower_high, "availableAfter": lower["availableAfter"]},
        {"source": "YesterdayHigh", "price": float(yesterday["high"]), "availableAfter": yesterday["availableAfter"]},
        ({"source": "ConfirmedSwingHigh", **swing_high} if swing_high else None),
        {"source": "PreviousWeekHigh", "price": float(previous_week["high"]),
         "availableAfter": previous_week["availableAfter"]},
    ]
    lower_candidates = [
        {"source": "LowerLow", "price": lower_low, "availableAfter": lower["availableAfter"]},
        {"source": "YesterdayLow", "price": float(yesterday["low"]), "availableAfter": yesterday["availableAfter"]},
        ({"source": "ConfirmedSwingLow", **swing_low} if swing_low else None),
        {"source": "PreviousWeekLow", "price": float(previous_week["low"]),
         "availableAfter": previous_week["availableAfter"]},
    ]
    upper_candidates = [candidate for candidate in upper_candidates if candidate is not None
        and current_low < candidate["price"] < current_high]
    lower_candidates = [candidate for candidate in lower_candidates if candidate is not None
        and current_low < candidate["price"] < current_high]
    valid_atr = type(atr) in (int, float) and math.isfinite(atr) and atr > 0
    start = min((row["timestamp"] for row in (*current_selected, *higher_selected, *lower_selected)),
                key=_timestamp)
    refs = {"status": "available", "cutoff": end.isoformat(), "timeframe": timeframe,
        "windows": dict(higher=LIQUIDITY_WINDOWS["higher"], current=LIQUIDITY_WINDOWS["current"],
                         lower=LIQUIDITY_WINDOWS["lower"], atr=LIQUIDITY_ATR_LENGTH),
        "current": current, "higher": higher, "lower": lower,
        "currentHigh": current_high, "currentLow": current_low,
        "higherHigh": higher_high, "higherLow": higher_low,
        "lowerHigh": lower_high, "lowerLow": lower_low,
        "yesterdayHigh": float(yesterday["high"]), "yesterdayLow": float(yesterday["low"]),
        "yesterdaySession": yesterday.get("session"),
        "confirmedSwingHigh": swing_high, "confirmedSwingLow": swing_low,
        "previousWeekHigh": float(previous_week["high"]), "previousWeekLow": float(previous_week["low"]),
        "previousWeekAvailableAfter": previous_week["availableAfter"],
        "upperCandidates": upper_candidates, "lowerCandidates": lower_candidates,
        "atr": atr, "atrLength": LIQUIDITY_ATR_LENGTH, "atrSmoothing": "Wilder RMA", "measurementStart": start,
        "sourceEvidence": dict(dailyBars=current["barsUsed"], weeklyBars=higher["barsUsed"],
            hourlyBars=lower["barsUsed"], swingConfirmationBars=2)}
    # The RMA is seeded from the first ten true ranges and consumes every later
    # completed bar. Its actual input can start before the 30-bar channel.
    refs['memoryWindows']={}
    for side,swing in (('upper',swing_high),('lower',swing_low)):
        sources=dict(current=current['firstTimestamp'],higher=higher['firstTimestamp'],
                     lower=lower['firstTimestamp'],previousSession=yesterday['timestamp'],
                     previousHigher=previous_week['timestamp'],atr=daily[0]['timestamp'])
        if swing:
            sources['confirmedSwing']=swing['windowStart']
        refs['memoryWindows'][side]=dict(start=min(sources.values(),key=_timestamp),end=end.isoformat(),
            lastBar=current_selected[-1]['timestamp'],sources=sources,
            atr=dict(timeframe=timeframe,period=LIQUIDITY_ATR_LENGTH,bars=len(daily),ready=valid_atr,
                     seedCompleted=daily[LIQUIDITY_ATR_LENGTH-1]['availableAfter'] if valid_atr else None))
    if references_only:
        return refs if valid_atr else dict(refs,status='unavailable',reason='ATR unavailable',regions=[])
    inner_high = max((candidate["price"] for candidate in upper_candidates), default=None)
    inner_low = min((candidate["price"] for candidate in lower_candidates), default=None)
    valid_inner = inner_high is not None and inner_low is not None
    if not valid_atr or not valid_inner:
        return {"status": "unavailable", "cutoff": end.isoformat(), "current": current,
            "higher": higher, "lower": lower, "atr": atr, "innerHigh": inner_high, "innerLow": inner_low,
            "upperCandidates": upper_candidates, "lowerCandidates": lower_candidates,
            "missing": {"atr": not valid_atr, "innerHigh": inner_high is None, "innerLow": inner_low is None},
            "regions": [], "measurementGroups": []}

    harvest_depth = .25 * float(atr)
    trade_low, trade_high = inner_low + harvest_depth, inner_high - harvest_depth
    regions = []
    def add_region(identity, region_type, side, low, high, sources=(), *, raw_level=None, harvest_entry=None):
        if high > low:
            regions.append({"id": identity, "regionType": region_type, "side": side,
                "zoneType": region_type, "direction": side,
                "low": float(low), "high": float(high), "sources": list(sources),
                "rawLevel": float(raw_level) if raw_level is not None else None,
                "harvestEntryBoundary": float(harvest_entry) if harvest_entry is not None else None})
    if higher_high > current_high:
        add_region("upper-breakout", "breakout", "upper", current_high, higher_high,
                   ("CurrentHigh", "HigherHigh"), raw_level=current_high)
    add_region("upper-liquidity", "liquidity", "upper", inner_high, current_high,
               tuple(candidate["source"] for candidate in upper_candidates if candidate["price"] == inner_high),
               raw_level=inner_high)
    add_region("upper-harvest", "harvest", "upper", inner_high-harvest_depth, inner_high,
               tuple(candidate["source"] for candidate in upper_candidates if candidate["price"] == inner_high),
               raw_level=inner_high,harvest_entry=inner_high-harvest_depth)
    if trade_high > trade_low:
        add_region("trade-zone", "trade-zone", "middle", trade_low, trade_high, ("InnerHigh", "InnerLow"))
    add_region("lower-harvest", "harvest", "lower", inner_low, inner_low+harvest_depth,
               tuple(candidate["source"] for candidate in lower_candidates if candidate["price"] == inner_low),
               raw_level=inner_low,harvest_entry=inner_low+harvest_depth)
    add_region("lower-liquidity", "liquidity", "lower", current_low, inner_low,
               tuple(candidate["source"] for candidate in lower_candidates if candidate["price"] == inner_low),
               raw_level=inner_low)
    if higher_low < current_low:
        add_region("lower-breakout", "breakout", "lower", higher_low, current_low,
                   ("HigherLow", "CurrentLow"),raw_level=current_low)
    measurement_groups = []
    for region in sorted(regions, key=lambda item: (item["low"], item["high"], item["id"])):
        if measurement_groups and region["low"] < measurement_groups[-1]["high"] and not math.isclose(
                region["low"], measurement_groups[-1]["high"], abs_tol=1e-9):
            group = measurement_groups[-1]
            group["high"] = max(group["high"], region["high"])
            group["members"].append(region["id"])
            group["regionTypes"] = sorted(set(group["regionTypes"] + [region["regionType"]]))
            group["directions"] = sorted(set(group["directions"] + [region["side"]]))
            group["sources"] = sorted(set(group["sources"] + region["sources"]))
        else:
            measurement_groups.append({"id": f"memory-union-{len(measurement_groups)}",
                "low": region["low"], "high": region["high"], "members": [region["id"]],
                "regionTypes": [region["regionType"]], "directions": [region["side"]],
                "sources": list(region["sources"])})
    group_for_member = {member: group["id"] for group in measurement_groups for member in group["members"]}
    for region in regions:
        region["measurementGroupId"] = group_for_member[region["id"]]
    widths = (trade_high > trade_low)
    return {**refs,
        "innerHighSources": sorted(candidate["source"] for candidate in upper_candidates
                                    if candidate["price"]==inner_high),
        "innerLowSources": sorted(candidate["source"] for candidate in lower_candidates
                                   if candidate["price"]==inner_low),
        "innerHigh": float(inner_high), "innerLow": float(inner_low),
        "tradeZone": {"status": "available" if widths else "collapsed", "low": float(trade_low),
                      "high": float(trade_high)} if widths else None,
        "tradeZoneExists": bool(widths), "harvestDepth": harvest_depth,
        "regions": regions, "measurementGroups": measurement_groups}


def _density_peak(profile, side, low, high, step):
    """Detect a contiguous peak at half prominence on the existing cent-aligned profile.

    Rank only complete, equal-width bins by total shares per dollar. A missing
    price interval breaks support; it is never treated as an observed zero.
    Require a measured trough on each side and prominence greater than the
    median absolute adjacent change (the local noise floor). The first bin on
    each side below half prominence is outside the zone. No smoothing or fixed
    number of zone bins. Equal maxima separated by a trough are ambiguous.
    """
    bins = sorted((b for b in profile if b['id']==side+'-liquidity'), key=lambda b:b['low'])
    full = [b for b in bins if math.isclose(b['high']-b['low'],step,abs_tol=1e-9)]
    audit = dict(searchRange=[low,high],binWidth=step,completeBins=len(full),
                 excludedPartialBins=len(bins)-len(full),status='unavailable')
    if not full:
        return dict(audit,reason='no-complete-bins')
    y = [b['volume']/step for b in full]
    peak = max(y)
    tied = [i for i,v in enumerate(y) if math.isclose(v,peak,rel_tol=1e-10)]
    a,b = tied[0],tied[-1]
    if len(tied)!=b-a+1 or not math.isclose(full[b]['high']-full[a]['low'],step*len(tied),abs_tol=1e-9):
        return dict(audit,reason='ambiguous-peaks')
    audit.update(peakPrice=(full[a]['low']+full[b]['high'])/2,peakBin=[full[a]['low'],full[b]['high']],
                 peakVolumePerDollar=peak)
    left,right = a,b
    while left>0 and math.isclose(full[left-1]['high'],full[left]['low'],abs_tol=1e-9):
        left-=1
    while right+1<len(full) and math.isclose(full[right]['high'],full[right+1]['low'],abs_tol=1e-9):
        right+=1
    if a==left or b==right:
        return dict(audit,reason='missing-measured-shoulder')
    prominence = peak-max(min(y[left:a]),min(y[b+1:right+1]))
    noise = median(abs(y[i]-y[i-1]) for i in range(left+1,right+1))
    threshold = peak-prominence/2
    audit.update(prominence=prominence,noiseFloor=noise,transitionDensity=threshold)
    if prominence<=noise or math.isclose(prominence,noise,rel_tol=1e-10) or math.isclose(peak,peak-prominence):
        return dict(audit,reason='insufficient-prominence')
    while a>left and y[a-1]>=threshold:
        a-=1
    while b<right and y[b+1]>=threshold:
        b+=1
    return dict(audit,status='available',liquidity=[full[a]['low'],full[b]['high']])


def _volume_regions(refs, rows, price):
    """Use structure to bound the search only. Harvest is applied after both peaks are measured."""
    highs=[refs[k] for k in ('higherHigh','currentHigh','lowerHigh','yesterdayHigh','previousWeekHigh')]
    lows=[refs[k] for k in ('higherLow','currentLow','lowerLow','yesterdayLow','previousWeekLow')]
    if refs['confirmedSwingHigh']:
        highs.append(refs['confirmedSwingHigh']['price'])
    if refs['confirmedSwingLow']:
        lows.append(refs['confirmedSwingLow']['price'])
    low,high=min(lows),max(highs)
    ranges={'upper':(price,high),'lower':(low,price)}
    search=[dict(id=side+'-liquidity',side=side,low=start,high=end) for side,(start,end) in ranges.items()
            if end>start]
    measured=measure_liquidity_intervals(rows,search,include_visits=True)
    profile=measured.get('priceProfile',[])
    peaks={side:_density_peak(profile,side,start,end,measured.get('pocBinWidth'))
           for side,(start,end) in ranges.items()}
    depth=.25*refs['atr']
    regions=[]
    edges={}
    def add(side,kind,left,right,boundary=None):
        if right>left:
            regions.append(dict(id=side+'-'+kind,side=side,direction=side,regionType=kind,zoneType=kind,
                                low=left,high=right,rawLevel=edges[side],harvestEntryBoundary=boundary,
                                sources=['volume-density'],measurementGroupId=side+'-'+kind))
    for side,peak in peaks.items():
        if peak['status']!='available':
            continue
        lo,hi=peak['liquidity']
        upper=side=='upper'
        edges[side]=lo if upper else hi
        entry=lo-depth if upper else hi+depth
        if entry<=0:
            peak.update(status='unavailable',reason='nonpositive-harvest-edge')
            del edges[side]
            continue
        if upper:
            add(side,'breakout',hi,high)
            add(side,'liquidity',lo,hi)
            add(side,'harvest',entry,lo,entry)
        else:
            add(side,'harvest',hi,entry,entry)
            add(side,'liquidity',lo,hi)
            add(side,'breakout',low,lo)
    trade=None
    if len(edges)==2:
        lower,upper=edges['lower']+depth,edges['upper']-depth
        if lower>=upper:
            for peak in peaks.values():
                peak.update(status='unavailable',reason='overlapping-harvest-buffers')
            regions.clear()
            edges.clear()
        else:
            trade=dict(status='available',low=lower,high=upper)
    return dict(refs,referencePrice=price,discovery=peaks,regions=regions,tradeZone=trade,tradeZoneExists=bool(trade),
                profileRange=[low,high],
                harvestDepth=depth,innerHigh=edges.get('upper'),innerLow=edges.get('lower'),
                innerHighSources=['volume-density'] if 'upper' in edges else [],
                innerLowSources=['volume-density'] if 'lower' in edges else [],
                historicalHigh=max([high]+[row['high'] for row in rows]),
                historicalLow=min([low]+[row['low'] for row in rows]),
                measurementGroups=[dict(id=r['id'],low=r['low'],high=r['high'],members=[r['id']],
                                   regionTypes=[r['regionType']],directions=[r['side']],sources=r['sources']) for r in regions])


def market_memory(current_rows, higher_rows, lower_rows, completed, cutoff, *, timeframe="1Day", previous_session=None,
                  structural_control=False):
    """Shared causal indicator. Neither chart coordinates nor archived decisions are inputs."""
    from app.python_models.trading_forecast import _timestamp
    from app.python_models.observed_trend import price_chart_indicators

    end = _timestamp(cutoff)
    def known(rows, count):
        return [r for r in rows if r.get('availableAfter') and _timestamp(r['availableAfter']) <= end][-count:]

    current=known(current_rows,40)
    structure = market_memory_structure(current, known(higher_rows,10), known(lower_rows,32),
                                        cutoff, timeframe=timeframe, previous_session=previous_session,
                                        references_only=not structural_control)
    if structure['status']!='available' or structural_control and not structure['tradeZoneExists']:
        return dict(structure,status='unavailable',reason=structure.get('reason') or 'Incomplete or overlapping structural levels',
                    regions=[],measurements=[],cutoff=cutoff,sourceTimeframe=LIQUIDITY_SOURCE_TIMEFRAME,
                    measurementStatus='unavailable',pressureExecution=False)
    from datetime import datetime
    start = _timestamp(structure['measurementStart']).to_pydatetime()
    through = end.to_pydatetime()
    rows=[]
    last_stamp=None
    for item in completed:
        if not item.get('availableAfter'):
            continue
        stamp=datetime.fromisoformat(item['timestamp'])
        available=datetime.fromisoformat(item['availableAfter'])
        if not start<=stamp<available<=through:
            continue
        if last_stamp is not None and stamp<=last_stamp:
            raise ValueError('Market Memory requires ordered, unique observations.')
        last_stamp=stamp
        rows.append(item)
    if not structural_control:
        # Only the most recent completed observation can split the two searches.
        # Prefer the chart's completed close at identical timestamps.
        mark = current[-1]
        if rows and _timestamp(rows[-1]['availableAfter'])>_timestamp(mark['availableAfter']):
            mark = rows[-1]
        structure=_volume_regions(structure,rows,float(mark['close']))
    regions = [r for r in structure['regions'] if r['regionType'] in ('harvest','liquidity','breakout')]
    if not regions:
        return dict(structure,status='unavailable',reason='No supported two-sided density transition',zones={},
                    regions=[],measurements=[],measurementStatus='unavailable',measurementBars=len(rows),
                    sourceTimeframe=LIQUIDITY_SOURCE_TIMEFRAME,pressureExecution=False)
    measured = measure_liquidity_intervals(rows,regions,include_visits=True,directional_changes=True,
                                           profile_range=structure.get('profileRange'))
    values = {r['id']:r for r in measured['candles']}
    # The last visit uses the original 20-bar ±2 sigma study. Avoid calculating unused
    # studies for every historical bar at every decision.
    bands = {}
    visits = {r.get('lastVisit') for r in values.values()}
    for i, bar in enumerate(rows):
        if i<19 or bar['timestamp'] not in visits:
            continue
        readings = price_chart_indicators(rows[i-19:i+1])
        if readings and readings[-1].get('bollingerUpper') is not None:
            bands[bar['timestamp']] = (readings[-1]['bollingerUpper']-readings[-1]['bollingerLower'])/4
    for region in regions:
        row = values.get(region['id'])
        if row is None:
            region.update(measurementStatus='unvisited' if rows and measured.get('status')=='available' else 'unavailable',
                          volumePerDollar=None,directionalDelta=None,normalizedDirectionalPressure=None,volatility=None)
            continue
        width = region['high'] - region['low']
        region.update(row,measurementStatus='available',volumePerDollar=row['volume']/width,
                      upPerDollar=row['upVolume']/width,downPerDollar=row['downVolume']/width,
                      volatility=bands.get(row.get('lastVisit')))
    def relative(field):
        maximum = max((r.get(field) or 0 for r in regions),default=0)
        return lambda row: (row.get(field) or 0)/maximum if maximum else 0.
    occupancy, intensity = relative('occupiedIntervals'), relative('intensity')
    maximum = max((r.get('volumePerDollar') or 0 for r in regions),default=0)
    for region in regions:
        region.update(upRelative=region.get('upPerDollar',0)/maximum if maximum else 0.,
                      downRelative=region.get('downPerDollar',0)/maximum if maximum else 0.,
                      occupancyRelative=occupancy(region),intensityRelative=intensity(region),
                      density=occupancy(region)*intensity(region))
    strongest = max((r['density'] for r in regions), default=0.)
    comparison = {}
    for side in ('upper','lower'):
        group = [r for r in regions if r['side']==side]
        peak = max((r['volumePerDollar'] or 0 for r in group),default=0)
        leaders = [r['regionType'] for r in group if peak and r['volumePerDollar']==peak]
        discovery = structure.get('discovery',{}).get(side)
        if discovery:
            peak_price = discovery.get('peakPrice') if discovery['status']=='available' else None
        else:
            peak_price = measured.get('highPoc' if side=='upper' else 'lowPoc')
        comparison[side] = dict(strongest=leaders,volumePerDollar=peak if leaders else None,
            peakPrice=peak_price if leaders else None,
            outsideLiquidity='liquidity' not in leaders if leaders else None,
            collapsed=[name for name in ('harvest','liquidity','breakout') if not any(r['regionType']==name for r in group)])
        for region in group:
            region['densityRelative'] = region['density']/strongest if strongest else 0.
            region['concentration'] = region['regionType'] in leaders
    by_id={r['id']:r for r in regions}
    zones={}
    for side in ('upper','lower'):
        if side+'-liquidity' not in by_id:
            continue
        core,buffer=by_id[side+'-liquidity'],by_id[side+'-harvest']
        zones[side]=dict(liquidity=[core['low'],core['high']], harvest=[buffer['low'],buffer['high']],
                         memoryStart=structure['memoryWindows'][side]['start'],memoryEnd=structure['cutoff'],
                         harvestEntry=buffer['harvestEntryBoundary'],peakPrice=comparison[side]['peakPrice'],
                         historicalExtreme=structure.get('historicalHigh' if side=='upper' else 'historicalLow'),
                         breakoutBeyond=core['high'] if side=='upper' else core['low'])
    momentum=price_chart_indicators(rows[-78:]) if len(rows)>=34 else []
    last=momentum[-1] if momentum else {}
    previous=momentum[-2] if len(momentum)>1 else {}
    histogram=last.get('macdHistogram')
    prior=previous.get('macdHistogram')
    return dict(structure,regions=regions,zones=zones,measurements=list(values.values()),concentration=comparison,
                firstObservation=rows[0]['timestamp'] if rows else None,
                pressureWindow=dict(bars=7,minimumDirectionalVisits=3,comparison='fixed-price-edges',estimated=True),
                momentum=dict(macdHistogram=histogram,macdHistogramChange=histogram-prior
                              if histogram is not None and prior is not None else None,
                              bollingerWidth=last.get('bollingerWidthPercent'),widthChange=last.get('bollingerWidthChange')),
                priceProfile=measured.get('priceProfile',[]),
                sourceTimeframe=LIQUIDITY_SOURCE_TIMEFRAME,directionalMethod=measured.get('deltaMethod'),
                measurementStatus=measured['status'],measurementBars=len(rows),pressureExecution=False,
                lastObservation=rows[-1]['availableAfter'] if rows else None)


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


def _directional(up, down, up_visits, down_visits, width):
    """Unsmoothed OHLCV estimates. Three visits per side is the existing intensity eligibility rule."""
    def balance(a,b):
        return (a-b)/(a+b) if a is not None and b is not None and a+b>0 else None

    u = up/(up_visits*width) if up_visits else None
    d = down/(down_visits*width) if down_visits else None
    enough = min(up_visits,down_visits)>=3
    visits=up_visits+down_visits
    return dict(upVolume=up,downVolume=down,upOccupiedIntervals=up_visits,downOccupiedIntervals=down_visits,
                volume=up+down if visits else None,occupiedIntervals=visits,
                intensity=(up+down)/(visits*width) if visits else None,
                directionalDelta=up-down if visits else None,volumeDifference=up-down if visits else None,
                occupancyDifference=up_visits-down_visits if visits else None,
                intensityDifference=u-d if u is not None and d is not None else None,
                upIntensity=u,downIntensity=d,volumeDelta=balance(up,down),
                occupancyDelta=balance(up_visits,down_visits),
                intensityDelta=balance(u,d) if enough else None,intensityEligible=enough)


def _direction_changes(bucket, recent, stamps):
    """Hold today's exact price edges fixed. Never subtract deltas measured on different regions.

    Top-level changes isolate the latest completed bar using the full reference window.
    The trend contains up to seven trailing seven-bar windows; a missing visit is not
    a neutral pressure reading. These are retrospective measurements as of this cutoff.
    """
    width=bucket['high']-bucket['low']
    def change(now,prior):
        for key in ('volumeDelta','occupancyDelta','intensityDelta',
                    'volumeDifference','occupancyDifference','intensityDifference'):
            a,b=now[key],prior.get(key)
            now[key+'Change']=a-b if a is not None and b is not None else None
    up,down=bucket['upVolume'],bucket['downVolume']
    nu,nd=bucket['upOccupiedIntervals'],bucket['downOccupiedIntervals']
    current=_directional(up,down,nu,nd,width)
    incoming=recent.get(len(stamps)-1)
    if incoming:
        direction,volume=incoming
        if direction=='upVolume':
            nu-=1
            up=max(0.,up-volume) if nu else 0.
        else:
            nd-=1
            down=max(0.,down-volume) if nd else 0.
    change(current,_directional(up,down,nu,nd,width))
    frames=[]
    for end in range(max(6,len(stamps)-7),len(stamps)):
        hits=[recent[i] for i in range(end-6,end+1) if i in recent]
        u=[v for key,v in hits if key=='upVolume']
        d=[v for key,v in hits if key=='downVolume']
        frame=_directional(sum(u),sum(d),len(u),len(d),width)
        frame['through']=stamps[end]
        change(frame,frames[-1] if frames else {})
        frames.append(frame)
    return dict(current,pressureTrend=frames)


def measure_liquidity_intervals(rows: list[dict[str, Any]], intervals: list[dict[str, Any]], *,
                                include_visits: bool = False, directional_changes: bool = False,
                                profile_range=None) -> dict[str, Any]:
    if not intervals:
        return {"status": "unavailable", "reason": "No structural intervals were supplied.", "candles": []}
    if any(not all(type(row.get(key)) in (int, float) and math.isfinite(row[key]) for key in ("low", "high"))
           or row["low"] >= row["high"] or row.get("side") not in ("upper", "lower") for row in intervals):
        return {"status": "unavailable", "reason": "Finite, positive-width liquidity intervals are required.", "candles": []}
    ordered = sorted(enumerate(intervals), key=lambda item: (item[1]["low"], item[1]["high"], item[0]))
    if any(left["high"] > right["low"] and not math.isclose(left["high"], right["low"], abs_tol=1e-9)
           for (_, left), (_, right) in zip(ordered, ordered[1:])):
        return {"status": "unavailable", "reason": "Structural intervals overlap; source prices were not reordered.", "candles": []}
    measured = [{**interval, "volume": 0., "upVolume": 0., "downVolume": 0.,
                 "occupiedIntervals": 0, "upOccupiedIntervals": 0, "downOccupiedIntervals": 0,
                 "weightedPrice": 0.} for interval in intervals]
    edges = {side: [row for row in intervals if row["side"] == side] for side in ("upper", "lower")}
    bounds = {side: (min(row["low"] for row in group), max(row["high"] for row in group))
              for side, group in edges.items() if group}
    floor, ceiling = ordered[0][1]["low"], ordered[-1][1]["high"]
    # Both regions use the same cent-aligned price grid. Only the portion inside an edge is eligible.
    # Retain the discovery grid even when only one side has a supported peak.
    origin,limit=profile_range or (floor,ceiling)
    bin_width = max(.01, math.ceil(limit - origin) / 100)
    grid = math.floor(origin / bin_width) * bin_width
    bins: dict[str, dict[int, float]] = {"upper": {}, "lower": {}}

    directional = {}
    recent={}
    stamps=[r.get('availableAfter') for r in rows] if directional_changes else []
    def add_bins(bucket, low, high, volume, direction):
        side,identity=bucket['side'],bucket['id']
        if directional_changes and observation>=len(rows)-13:
            recent.setdefault(identity,{})[observation]=(direction,volume)
        def accumulate(index, amount):
            bins[side][index] = bins[side].get(index, 0.) + amount
            if identity not in ('upper-harvest','upper-liquidity','lower-harvest','lower-liquidity'):
                return
            item = directional.setdefault((identity,index),dict(id=identity,index=index,upVolume=0.,downVolume=0.,
                occupiedIntervals=0,upOccupiedIntervals=0,downOccupiedIntervals=0))
            item[direction] += amount
            item['occupiedIntervals'] += 1
            item['upOccupiedIntervals' if direction=='upVolume' else 'downOccupiedIntervals']+=1
            if directional_changes and observation>=len(rows)-13:
                recent.setdefault((identity,index),{})[observation]=(direction,amount)
        first = math.floor((low - grid) / bin_width)
        if high == low:
            edge_low, _ = bounds[side]
            if low == bucket['high']:
                first = max(math.floor((edge_low - grid) / bin_width), math.ceil((low - grid) / bin_width) - 1)
            accumulate(first,volume)
            return
        for index in range(first, math.ceil((high - grid) / bin_width)):
            left = grid + index * bin_width
            overlap = max(0., min(high, left + bin_width) - max(low, left))
            if overlap:
                accumulate(index,volume * overlap / (high - low))

    source_total = allocated_total = outside = 0.
    for observation,row in enumerate(rows):
        if (not all(isinstance(row.get(key), (int, float)) and math.isfinite(row[key])
                    for key in ("open", "high", "low", "close", "volume"))
                or row["high"] < row["low"] or row["volume"] < 0):
            return {"status": "unavailable", "reason": "Valid completed five-minute OHLCV bars are required.", "candles": []}
        source_total += row["volume"]
        direction = "upVolume" if row["close"] >= row["open"] else "downVolume"
        occupied_direction = "upOccupiedIntervals" if direction == "upVolume" else "downOccupiedIntervals"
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
                bucket[occupied_direction] += 1
                bucket["weightedPrice"] += row["volume"] * price
                bucket["lastVisit"] = row.get("timestamp")
                allocated = row["volume"]
                add_bins(bucket, price, price, allocated,direction)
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
                bucket[occupied_direction] += 1
                bucket["weightedPrice"] += volume * (low + high) / 2
                allocated += volume
                bucket["lastVisit"] = row.get("timestamp")
                add_bins(bucket, low, high, volume,direction)
        if allocated > row["volume"] and not math.isclose(allocated, row["volume"], rel_tol=1e-9, abs_tol=1e-6):
            return {"status": "unavailable", "reason": "Structural allocation exceeded source volume.", "candles": []}
        allocated_total += min(allocated, row["volume"])
    edge_volume = sum(bucket["volume"] for bucket in measured)
    if not edge_volume and not (include_visits and any(row["occupiedIntervals"] for row in measured)):
        return {"status": "unavailable", "reason": "No five-minute volume occupied the valid structural intervals.", "candles": []}
    def balance(positive, negative):
        total = positive + negative
        return (positive - negative) / total if total else None

    candles = []
    for bucket in measured:
        volume, occupied = bucket["volume"], bucket["occupiedIntervals"]
        if not occupied or not (volume or include_visits):
            continue
        width = bucket["high"] - bucket["low"]
        up_occupied, down_occupied = bucket["upOccupiedIntervals"], bucket["downOccupiedIntervals"]
        up_intensity = bucket["upVolume"] / (up_occupied * width) if up_occupied else None
        down_intensity = bucket["downVolume"] / (down_occupied * width) if down_occupied else None
        candles.append({key: bucket[key] for key in ("id", "side", "low", "high")} | {
            "price": bucket["weightedPrice"] / volume if volume else None,
            "volume": volume, "upVolume": bucket["upVolume"], "downVolume": bucket["downVolume"],
            "delta": (bucket["upVolume"] - bucket["downVolume"]) / volume if volume else None,
            "occupiedIntervals": occupied, "intensity": volume / (occupied * width),
            "upOccupiedIntervals": up_occupied, "downOccupiedIntervals": down_occupied,
            "lastVisit": bucket.get("lastVisit"),
            "upIntensity": up_intensity, "downIntensity": down_intensity,
            "directionalDelta": bucket["upVolume"] - bucket["downVolume"],
            "normalizedDirectionalPressure": (bucket["upVolume"] - bucket["downVolume"]) / volume if volume else None,
            "volumeBalance": balance(bucket["upVolume"], bucket["downVolume"]),
            "occupancyBalance": balance(up_occupied, down_occupied),
            "intensityBalance": balance(up_intensity, down_intensity)
                if up_intensity is not None and down_intensity is not None else None,
        })
    if directional_changes:
        for item in candles:
            item.update(_direction_changes(item,recent.get(item['id'],{}),stamps))
    excluded = source_total - allocated_total
    def point_of_control(side):
        if not bins[side]:
            return None
        index = max(bins[side], key=lambda index: (bins[side][index], -index))
        low, high = bounds[side]
        left = grid + index * bin_width
        return (max(left, low) + min(left + bin_width, high)) / 2

    limits = {r['id']:r for r in intervals}
    profile = []
    for item in directional.values():
        zone = limits[item['id']]
        index=item.pop('index')
        edge = grid + index*bin_width
        low,high = max(edge,zone['low']),min(edge+bin_width,zone['high'])
        volume=item['upVolume']+item['downVolume']
        if high>low and volume>0:
            profile.append(dict(item,low=low,high=high,volume=volume,volumePerDollar=volume/(high-low),
                                intensity=volume/(high-low)/item['occupiedIntervals']))
            if directional_changes:
                profile[-1].update(_direction_changes(profile[-1],recent.get((item['id'],index),{}),stamps))
    maximum=max((r['volumePerDollar'] for r in profile),default=0)
    visits=max((r['occupiedIntervals'] for r in profile),default=0)
    strength=max((r['intensity'] for r in profile),default=0)
    for row in profile:
        unit=maximum*(row['high']-row['low'])
        row.update(upRelative=row['upVolume']/unit,downRelative=row['downVolume']/unit,
                   occupancyRelative=row['occupiedIntervals']/visits,intensityRelative=row['intensity']/strength)
    return {"status": "available", "candles": candles, "intervalCount": len(intervals), "priceProfile":profile,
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


def current_liquidity_intervals(current: dict[str, Any], approach_atr: float | None,
                                floor: float, ceiling: float) -> list[dict[str, Any]]:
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
    intervals = []
    if floor < low:
        intervals.append(dict(id="lower-breakout", side="lower", low=floor, high=low))
    if ceiling > high:
        intervals.append(dict(id="upper-breakout", side="upper", low=high, high=ceiling))
    return intervals + donchian_intervals(low, high, approach_atr, percent, split)


def donchian_intervals(low, high, approach_atr, percent=25., split=.50):
    """Two inward regions per channel edge. Chart settings never override the fixed execution defaults."""
    intervals = []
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
    return intervals


def _observed_volume_mix(candles, rows, timeframe):
    from app.python_models.trading_forecast import _timestamp

    measured = sorted((row for row in rows if row.get('availableAfter')), key=lambda row: _timestamp(row['timestamp']))
    starts = [_timestamp(row['timestamp']) for row in measured]
    finishes = [_timestamp(row['availableAfter']) for row in measured]
    vwap = {}
    session = anchor = None
    total = weighted = 0.
    for index, (stamp, row) in enumerate(zip(starts, measured, strict=True)):
        local = stamp.tz_convert('America/New_York')
        if local.date() != session:
            session = local.date()
            anchor = local.replace(hour=9, minute=30, second=0, microsecond=0)
            total = weighted = 0.
            expected = anchor
        if local < anchor or local.hour >= 16:
            continue
        if local != expected:
            continue
        expected = finishes[index]
        volume = row['volume']
        total += volume
        weighted += volume * (row['high'] + row['low'] + row['close']) / 3
        if total > 0:
            vwap[index] = weighted / total
    result = []
    for candle in candles:
        if not candle.get('availableAfter') or candle.get('valid') is False:
            continue
        start, end = _timestamp(candle['timestamp']), _timestamp(candle['availableAfter'])
        if timeframe == '1Day':
            start = end.tz_convert('America/New_York').replace(hour=9, minute=30, second=0, microsecond=0)
        limit = bisect_right(finishes, end)
        pieces = measured[bisect_left(starts, start):limit]
        up = sum(row['volume'] for row in pieces if row['close'] >= row['open'])
        down = sum(row['volume'] for row in pieces if row['close'] < row['open'])
        if up + down > 0:
            up_occupancy = sum(row['volume'] > 0 and row['close'] >= row['open'] for row in pieces)
            down_occupancy = sum(row['volume'] > 0 and row['close'] < row['open'] for row in pieces)
            occupancy = up_occupancy + down_occupancy
            high, low = candle.get('high'), candle.get('low')
            width = high-low if isinstance(high,(int,float)) and isinstance(low,(int,float)) else 0.
            up_intensity = up/(up_occupancy*width) if up_occupancy and width>0 else None
            down_intensity = down/(down_occupancy*width) if down_occupancy and width>0 else None
            result.append(dict(timestamp=candle['timestamp'], upVolume=up, downVolume=down,
                               occupiedIntervals=occupancy,
                               upOccupiedIntervals=up_occupancy, downOccupiedIntervals=down_occupancy,
                               upIntensity=up_intensity, downIntensity=down_intensity,
                               volumeDifference=up-down, occupancyDifference=up_occupancy-down_occupancy,
                               volumeBalance=(up-down)/(up+down),
                               occupancyBalance=(up_occupancy-down_occupancy)/occupancy if occupancy else None,
                               intensityDifference=up_intensity-down_intensity
                                   if up_intensity is not None and down_intensity is not None else None,
                               intensityBalance=(up_intensity-down_intensity)/(up_intensity+down_intensity)
                                   if up_intensity is not None and down_intensity is not None
                                   and up_intensity+down_intensity>0 else None,
                               intensity=(up + down)/(occupancy*width) if occupancy and width>0 else None,
                               anchoredVwap=vwap.get(limit - 1) if finishes[limit - 1] == end else None))
    return result


def _current_chart_zones(rows: list[dict[str, Any]], current: dict[str, Any],
                         approach_atr: float | None, *, separate: bool = False) -> list[dict[str, Any]]:
    from app.python_models.trading_forecast import _timestamp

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
    if separate:
        end = _timestamp(current["availableAfter"])
        observed = [row for row in rows if row.get("availableAfter") and
                    _timestamp(row["timestamp"]) < _timestamp(row["availableAfter"]) <= end]
        readings = measure_liquidity_intervals(observed, intervals, include_visits=True)["candles"] if intervals else []
        return [{**zone, "timeframe": current["timeframe"], "pressureWindow": "completed reference window",
                 "measurementStatus": "available"} for zone in readings]
    combined = []
    for side in ("lower", "upper"):
        members = [zone for zone in intervals if zone["side"] == side]
        if members:
            combined.append(dict(id=side + "-liquidity", side=side,
                                 low=min(zone["low"] for zone in members),
                                 high=max(zone["high"] for zone in members)))
    end = _timestamp(current["availableAfter"])
    observed = [row for row in rows if row.get("availableAfter") and
                _timestamp(row["timestamp"]) < _timestamp(row["availableAfter"]) <= end]
    readings = measure_liquidity_intervals(observed, combined, include_visits=True)["candles"] if combined else []
    by_id = {item["id"]: item for item in readings}
    return [{**zone, **(by_id.get(zone["id"]) or dict(volume=0., upVolume=0., downVolume=0.,
                                                        intensity=0., occupiedIntervals=0)),
             "timeframe": current["timeframe"], "pressureWindow": "completed reference window",
             "measurementStatus": "available" if zone["id"] in by_id else "unmeasured"}
            for zone in combined]


def three_zone_measurements(rows: list[dict[str, Any]], zones: list[dict[str, Any]]) -> dict[str, Any]:
    """Measure the two current liquidity bands and the price area between them."""
    lower = next((zone for zone in zones if zone.get("id") == "lower-liquidity"), None)
    upper = next((zone for zone in zones if zone.get("id") == "upper-liquidity"), None)
    if not lower or not upper or lower["high"] >= upper["low"]:
        return {"status": "unavailable", "reason": "Both non-overlapping liquidity bands are required.", "regions": []}
    intervals = [
        {"id": "lower-liquidity", "side": "lower", "low": lower["low"], "high": lower["high"]},
        {"id": "trade-area", "side": "upper", "low": lower["high"], "high": upper["low"]},
        {"id": "upper-liquidity", "side": "upper", "low": upper["low"], "high": upper["high"]},
    ]
    regions = []
    for interval in intervals:
        reading = measure_liquidity_intervals(rows, [interval], include_visits=True)
        region = next(iter(reading.get("candles", [])), None)
        value = {**interval, **(region or {}),
                 "side": "middle" if interval["id"] == "trade-area" else interval["side"],
                 "measurementStatus": "available" if region else "unmeasured"}
        if region:
            def vote(number):
                return None if number is None else int(number > 0)-int(number < 0)
            enough = region["occupiedIntervals"] >= 3
            both_sides = region["upOccupiedIntervals"] >= 3 and region["downOccupiedIntervals"] >= 3
            votes = {"volume": vote(region["volumeBalance"]) if enough else None,
                     "occupancy": vote(region["occupancyBalance"]) if enough else None,
                     "intensity": vote(region["intensityBalance"]) if both_sides else None}
            value["researchVotes"] = votes
            value["researchCount"] = sum(v for v in votes.values() if v is not None) if any(
                v is not None for v in votes.values()) else None
        regions.append(value)
    return {"status": "available" if all(region["measurementStatus"] == "available" for region in regions) else "partial",
            "regions": regions,
            "method": "Completed five-minute OHLCV allocated by price overlap; directional volume is estimated from candle direction.",
            "countStatus": "Unweighted research votes; intensity requires three visits on each side."}


def liquidity_trend_evidence(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Return completed-bar trend measurements without assigning them to an unvisited zone."""
    from app.python_models.observed_trend import observed_trend_series, price_chart_indicators

    if not rows:
        return {"status": "unavailable", "reason": "Completed five-minute bars are required."}
    indicators = price_chart_indicators(rows)
    if not indicators:
        return {"status": "unavailable", "reason": "Valid, ordered completed five-minute bars are required."}
    current = indicators[-1]
    previous = indicators[-2] if len(indicators) > 1 else {}
    close = float(rows[-1]["close"])
    macd, signal = current.get("macd"), current.get("macdSignal")
    previous_macd, previous_signal = previous.get("macd"), previous.get("macdSignal")
    histogram = macd-signal if macd is not None and signal is not None else None
    prior_histogram = (previous_macd-previous_signal
                       if previous_macd is not None and previous_signal is not None else None)
    histogram_percent = 100*histogram/close if histogram is not None and close > 0 else None
    comparable = []
    for bar, point in zip(rows[-65:-1], indicators[-65:-1], strict=True):
        if point.get("macd") is not None and point.get("macdSignal") is not None and bar["close"] > 0:
            comparable.append(abs(100*(point["macd"]-point["macdSignal"])/bar["close"]))
    macd_relative = None
    if histogram_percent is not None and len(comparable) >= 3:
        rank = (1+sum(value <= abs(histogram_percent) for value in comparable))/(len(comparable)+1)
        macd_relative = (int(histogram_percent > 0)-int(histogram_percent < 0))*rank
    vwap = current.get("vwap")
    bands = observed_trend_series(rows, "5Min")["bollinger"]
    latest_band = bands[-1] if bands else None
    prior_band = bands[-2] if len(bands) > 1 else None
    width = latest_band["upper"]-latest_band["lower"] if latest_band else None
    prior_width = prior_band["upper"]-prior_band["lower"] if prior_band else None
    width_change_percent = (100*(width/latest_band["center"]-prior_width/prior_band["center"])
                            if width is not None and prior_width is not None and latest_band["center"] > 0
                            and prior_band["center"] > 0 else None)
    comparable_width_changes = []
    recent_bands = bands[-66:]
    for before, after in zip(recent_bands[:-2], recent_bands[1:-1], strict=True):
        if before["center"] > 0 and after["center"] > 0:
            change = 100*((after["upper"]-after["lower"])/after["center"]
                          - (before["upper"]-before["lower"])/before["center"])
            comparable_width_changes.append(abs(change))
    width_relative = None
    if width_change_percent is not None and len(comparable_width_changes) >= 3:
        rank = (1+sum(value <= abs(width_change_percent) for value in comparable_width_changes))/(len(comparable_width_changes)+1)
        width_relative = (int(width_change_percent > 0)-int(width_change_percent < 0))*rank
    return {"status": "available" if histogram is not None and vwap is not None and width else "partial",
            "scope": "current completed market bar; not a measurement in every price region",
            "timeframe": "5Min", "availableAfter": rows[-1]["availableAfter"], "close": close,
            "macd": macd, "macdSignal": signal, "macdHistogram": histogram,
            "macdHistogramPercentOfPrice": histogram_percent,
            "macdRelativeMagnitude": macd_relative, "macdReferenceBars": len(comparable),
            "macdHistogramChangePercentOfPrice": 100*(histogram-prior_histogram)/close
                if histogram is not None and prior_histogram is not None and close > 0 else None,
            "anchoredVwap": vwap, "vwapDistancePercent": 100*(close-vwap)/vwap if vwap and vwap > 0 else None,
            "bollinger": latest_band,
            "bollingerPosition": 2*(close-latest_band["center"])/width if width else None,
            "bollingerWidthPercent": 100*width/latest_band["center"] if width and latest_band["center"] > 0 else None,
            "bollingerWidthChange": width-prior_width if width is not None and prior_width is not None else None,
            "bollingerWidthPercentChange": width_change_percent,
            "bollingerRelativeChange": width_relative, "bollingerReferenceBars": len(comparable_width_changes),
            "volatilityState": ("expanding" if width_change_percent > 0 else "contracting" if width_change_percent < 0
                                else "unchanged") if width_change_percent is not None else "unavailable"}


def liquidity_wave_research(measurements: dict[str, Any], trend: dict[str, Any]) -> dict[str, Any]:
    """Compare signed-product and direction-preserving wave ideas without trading on either."""
    results = []
    macd = trend.get("macdRelativeMagnitude")
    for region in measurements.get("regions", []):
        votes = region.get("researchVotes") or {}
        factors = (region.get("volumeBalance"), region.get("occupancyBalance"),
                   region.get("intensityBalance"), macd)
        usable = (all(type(value) in (float, int) and math.isfinite(value) for value in factors)
                  and all(votes.get(name) is not None for name in ("volume", "occupancy", "intensity")))
        item = {"id": region["id"], "factors": dict(zip(("volume", "occupancy", "intensity", "macd"), factors)),
                "status": "available" if usable else "unavailable"}
        if usable:
            directional_votes = [int(value > 0)-int(value < 0) for value in factors]
            direction = int(sum(directional_votes) > 0)-int(sum(directional_votes) < 0)
            magnitude = math.prod(abs(value) for value in factors)
            item.update(signedProduct=math.prod(factors), majoritySignedProduct=direction*magnitude,
                        count=sum(directional_votes))
        results.append(item)
    return {"status": "research", "regions": results,
            "trendScope": "Current completed market bar, not a separate trend measurement at each zone.",
            "method": "Compare the signed product with a direction-preserving majority product; neither changes a trade."}


def liquidity_wave_stacks(measurements: dict[str, Any], trend: dict[str, Any]) -> dict[str, Any]:
    """Keep positive and negative normalized differences separate across the three regions."""
    components = {}
    for name, key in (("volume", "volumeBalance"), ("occupancy", "occupancyBalance"),
                      ("intensity", "intensityBalance")):
        values = [region[key] for region in measurements.get("regions", [])
                  if (region.get("researchVotes") or {}).get(name) is not None
                  and type(region.get(key)) in (int, float) and math.isfinite(region[key])]
        if values:
            components[name] = {"positive": sum(max(value, 0.) for value in values)/len(values),
                                "negative": sum(max(-value, 0.) for value in values)/len(values),
                                "regions": len(values)}
    macd = trend.get("macdRelativeMagnitude")
    if type(macd) in (int, float) and math.isfinite(macd):
        components["macd"] = {"positive": max(macd, 0.), "negative": max(-macd, 0.),
                              "referenceBars": trend.get("macdReferenceBars", 0)}
    volatility = trend.get("bollingerRelativeChange")
    if type(volatility) in (int, float) and math.isfinite(volatility):
        components["volatility"] = {"positive": max(volatility, 0.), "negative": max(-volatility, 0.),
                                    "referenceBars": trend.get("bollingerReferenceBars", 0)}
    return {"status": "available" if components else "unavailable", "components": components,
            "method": "Separate signed normalized differences; activity is averaged across measured regions and MACD is counted once."}


def liquidity_wave_boundary_candidates(measurements: dict[str, Any], bins: list[dict[str, Any]]) -> dict[str, Any]:
    """Prepare reviewable outer-anchored boundaries without changing execution."""
    lower = next((region for region in measurements.get("regions", []) if region["id"] == "lower-liquidity"), None)
    upper = next((region for region in measurements.get("regions", []) if region["id"] == "upper-liquidity"), None)
    if not lower or not upper or lower["high"] >= upper["low"]:
        return {"status": "unavailable", "reason": "Both ordered structural bands are required."}
    center = sorted((bucket for bucket in bins
                     if bucket["high"] > lower["high"] and bucket["low"] < upper["low"]),
                    key=lambda bucket: bucket["low"])
    def extent(method, positive):
        edge = upper["low"] if positive else lower["high"]
        count = 0
        for bucket in reversed(center) if positive else center:
            # Only adjoining measured rows can extend a boundary; never jump
            # across an unmeasured or opposing price interval.
            if bucket["low"] > edge + 1e-9 or bucket["high"] < edge - 1e-9:
                break
            research = (bucket.get("wave") or {}).get("research") or {}
            value = research.get(method)
            if (research.get("status") != "available" or type(value) not in (int, float)
                    or not math.isfinite(value) or (value <= 0 if positive else value >= 0)):
                break
            edge = max(lower["high"], bucket["low"]) if positive else min(upper["low"], bucket["high"])
            count += 1
        return edge, count
    candidates = {}
    for method in ("signedProduct", "majoritySignedProduct"):
        lower_edge, negative_count = extent(method, False)
        upper_edge, positive_count = extent(method, True)
        candidates[method] = {"lowerOuter": lower["low"], "lowerInner": lower_edge,
                              "upperInner": upper_edge, "upperOuter": upper["high"],
                              "tradeAreaStatus": "available" if lower_edge < upper_edge else "collapsed",
                              "positiveRows": positive_count, "negativeRows": negative_count,
                              "lowerWaveStatus": "qualified" if negative_count else "unavailable",
                              "upperWaveStatus": "qualified" if positive_count else "unavailable"}
    return {"status": "research", "anchor": "outer", "candidates": candidates,
            "method": "Extend only through adjoining qualified price rows with the requested sign; comparison only, never applied to trading."}


def read_liquidity_candles(current_rows: list[dict[str, Any]], higher_rows: list[dict[str, Any]], symbol: str,
                           timeframe: str, feed: str, timeframe_history: Any, cutoff: str | None,
                           *, read_source=None, include_profile: bool = False, include_chart_zones: bool = False) -> dict[str, Any]:
    from app.python_models.trading_forecast import _timestamp
    if not cutoff:
        return {"status": "unavailable", "reason": "A completed chart cutoff is required.", "candles": []}
    end = _timestamp(cutoff)
    if include_chart_zones:
        current_rows = [row for row in current_rows if row.get('availableAfter') and _timestamp(row['availableAfter'])<=end]
        higher_rows = [row for row in higher_rows if row.get('availableAfter') and _timestamp(row['availableAfter'])<=end]
    current, current_selected = _structural_level(current_rows, timeframe, LIQUIDITY_WINDOWS["current"])
    if current["status"] != "available":
        return {"status": "unavailable", "reason": current["reason"], "candles": [], "current": current}
    higher_frame, lower_frame = NEXT_TIMEFRAME.get(timeframe), PROFILE_TIMEFRAME.get(timeframe)
    if not higher_frame or not lower_frame:
        return {"status": "unavailable", "reason": "This chart timeframe has no complete higher/current/lower structural ladder.",
                "candles": [], "current": current}
    higher, higher_selected = _structural_level(higher_rows, higher_frame, LIQUIDITY_WINDOWS["higher"])
    if higher["status"] != "available":
        return {"status": "unavailable", "reason": higher["reason"], "candles": [], "current": current, "higher": higher}
    def load_source(lower_selected):
        start = min((*current_selected, *higher_selected, *lower_selected),
                    key=lambda row: _timestamp(row["timestamp"]))["timestamp"]
        return (read_source or _read_liquidity_source)(symbol, feed, start, cutoff)

    try:
        lower_result = timeframe_history(lower_frame, cutoff)
        lower_rows = lower_result.get("history", [])
    except (KeyError, TypeError, ValueError) as error:
        return {"status": "unavailable", "reason": str(error), "candles": [], "current": current, "higher": higher}
    if include_chart_zones:
        lower_rows = [row for row in lower_rows if row.get('availableAfter') and _timestamp(row['availableAfter'])<=end]
    lower, lower_selected = _structural_level(lower_rows, lower_frame, LIQUIDITY_WINDOWS["lower"])
    if lower["status"] != "available":
        return {"status": "unavailable", "reason": lower["reason"], "candles": [],
                "current": current, "higher": higher, "lower": lower}
    if include_chart_zones:
        previous = None
        if timeframe!='1Day':
            sessions = timeframe_history('1Day',cutoff).get('history',[])
            previous = next((r for r in reversed(sessions) if r.get('availableAfter') and _timestamp(r['availableAfter'])<=end),None)
        source = load_source(lower_selected)
        observed = source.get('rows',[]) if source['status']=='available' else []
        memory = market_memory(current_rows,higher_rows,lower_rows,observed,cutoff,
                               timeframe=timeframe,previous_session=previous)
        result = dict(status=memory['status'], current=current,higher=higher,lower=lower,
                      marketMemory=memory,candles=memory['measurements'],source=source.get('source'),
                      reason=memory.get('reason') or source.get('reason'))
        if include_profile and observed:
            result['profile']=volume_profile(observed)
        return result
    # Preserve the separate raw interval report for callers that do not request Market Memory.
    atr_result = supertrend(lower_selected, length=LIQUIDITY_ATR_LENGTH)
    if atr_result["status"] != "available":
        return {"status": "unavailable", "reason": atr_result["reason"], "candles": [],
                "current": current, "higher": higher, "lower": lower}
    atr = atr_result["points"][-1]["atr"]
    upper_cap, lower_cap = lower["high"] - atr, lower["low"] + atr
    nested = (higher["high"] >= current["high"] >= lower["high"] > upper_cap > lower_cap
              > lower["low"] >= current["low"] >= higher["low"])
    if not nested:
        return {"status": "unavailable", "reason": "Completed structural levels are non-nested or the inward ATR caps leave no clear middle.",
                "candles": [], "current": current, "higher": higher, "lower": lower, "atr": atr,
                "atrLength": LIQUIDITY_ATR_LENGTH, "atrCoefficient": 1,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": upper_cap > lower_cap}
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
                "collapsedIntervals": collapsed}
    source = load_source(lower_selected)
    if source["status"] != "available":
        return {"status": "unavailable", "reason": source["reason"], "candles": [], "source": source.get("source"),
                "current": current, "higher": higher, "lower": lower, "atr": atr,
                "upperAtrCap": upper_cap, "lowerAtrCap": lower_cap, "middleClear": True,
                "collapsedIntervals": collapsed}
    source_rows = source["rows"]
    measured = measure_liquidity_intervals(source_rows, intervals)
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
    if profile.get("volumeMix"):
        liquidity["volumeMix"] = profile["volumeMix"]
    from app.python_models.observed_trend import price_chart_indicators
    return {"current": current, "higher": higher_levels, "profile": profile, "priceEvidence": profile_price_evidence(profile),
            "priceIndicators": price_chart_indicators(observed),
            "liquidity": liquidity, "referenceClose": history[-1]["close"] if history else None}


def add_replay_indicators(overlays, history):
    """Attach read-only overlays to retained Kronos paths without rewriting their receipts."""
    from app.python_models.observed_trend import price_chart_indicators
    for item in overlays:
        if not item.get('component', '').startswith('kronos-'):
            continue
        chart = ((item.get('native') or {}).get('candles') or {}).get('chart') or {}
        if chart.get('status') == 'available' and chart.get('candles'):
            chart['priceIndicators'] = price_chart_indicators(history, chart['candles'])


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
