# Entity: Trading
# Relationship: Scores and filters existing discovered equities with configurable swing factors without adding a strategy or execution runtime.
"""Qullamaggie-inspired daily swing screening over existing market observations.

The scoring and thresholds are independently authored. The MIT reference is
https://github.com/VladPetrariu/Qullamaggie-breakout-scanner (Copyright 2026
Vlad Petrariu); its consolidation/breakout vocabulary informed the factor
separation. The unlicensed Momentum Stock Scanner was consulted only through
its public README for the broad trend/momentum/strength/risk categories.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from math import isfinite
from typing import Any, Callable
from urllib.error import URLError

from app.application_tool_error import ApplicationToolError


METHODOLOGY_VERSION = "swing-v1"
SUPPORTED_TIMEFRAMES = ("1Day",)
FACTOR_KEYS = (
    "relativeVolume", "atrPercent", "averageDailyRangePercent", "momentum",
    "relativeStrength", "dailyTrend", "weeklyTrend", "volatilityContraction",
    "breakout",
)

DEFAULT_SWING_CONFIG: dict[str, Any] = {
    "timeframe": "1Day",
    "direction": "both",
    "filters": {
        "minPrice": 5.0,
        "minAverageDollarVolume": 5_000_000.0,
        "maxSpreadBps": 60.0,
        "minRelativeVolume": None,
        "minAtrPercent": None,
        "maxAtrPercent": None,
        "minAverageDailyRangePercent": None,
        "maxAverageDailyRangePercent": None,
        "minMarketCap": None,
        "maxMarketCap": None,
        "sectors": [],
        "excludeSectors": [],
    },
    "targets": {
        "relativeVolume": 2.0,
        "atrPercent": 6.0,
        "averageDailyRangePercent": 6.0,
        "return5": 0.08,
        "return20": 0.20,
        "relative5": 0.04,
        "relative20": 0.15,
        "breakout": 0.05,
        "contraction": 0.40,
    },
    "weights": {
        "relativeVolume": 15.0,
        "atrPercent": 10.0,
        "averageDailyRangePercent": 10.0,
        "momentum": 15.0,
        "relativeStrength": 15.0,
        "dailyTrend": 10.0,
        "weeklyTrend": 10.0,
        "volatilityContraction": 10.0,
        "breakout": 5.0,
    },
    "diversification": {
        "maxCandidates": 8,
        "maxPerSector": 2,
        "maxPerMarketCapBucket": 3,
    },
    "options": {
        "requireAvailable": False,
        "minContracts": 0,
        "minOpenInterest": 0,
    },
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        return None
    return float(value)


def _clamp(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def _nonnegative(value: Any, name: str, *, maximum: float | None = None) -> float | None:
    if value is None:
        return None
    number = _finite(value)
    if number is None or number < 0 or (maximum is not None and number > maximum):
        name_suffix = f" (0..{maximum:g})" if maximum is not None else " (non-negative)"
        raise ApplicationToolError("swing_config_invalid:" + name + name_suffix)
    return number


def normalize_swing_config(value: Any = None) -> dict[str, Any]:
    """Merge a bounded request over defaults and reject unknown/invalid fields."""
    config = deepcopy(DEFAULT_SWING_CONFIG)
    if value is None:
        return config
    if not isinstance(value, dict):
        raise ApplicationToolError("swing_config_invalid:object_required")
    allowed = set(config)
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ApplicationToolError("swing_config_unknown:" + ",".join(unknown))
    for section in ("filters", "targets", "weights", "diversification", "options"):
        patch = value.get(section)
        if patch is None:
            continue
        if not isinstance(patch, dict) or set(patch) - set(config[section]):
            raise ApplicationToolError("swing_config_invalid:" + section)
        config[section].update(patch)
    if value.get("timeframe") is not None:
        config["timeframe"] = str(value["timeframe"])
    if config["timeframe"] not in SUPPORTED_TIMEFRAMES:
        raise ApplicationToolError("swing_timeframe_unsupported:only_1Day")
    if value.get("direction") is not None:
        config["direction"] = str(value["direction"])
    if config["direction"] not in {"both", "long", "short"}:
        raise ApplicationToolError("swing_direction_invalid")
    filters, targets, weights = config["filters"], config["targets"], config["weights"]
    for key in ("minPrice", "minAverageDollarVolume", "maxSpreadBps", "minRelativeVolume",
                "minAtrPercent", "maxAtrPercent", "minAverageDailyRangePercent",
                "maxAverageDailyRangePercent", "minMarketCap", "maxMarketCap"):
        filters[key] = _nonnegative(filters[key], "filters." + key)
    for key in targets:
        if key == "contraction":
            targets[key] = _nonnegative(targets[key], "targets." + key, maximum=1.0)
            if targets[key] is not None and targets[key] == 0:
                raise ApplicationToolError("swing_config_invalid:targets.contraction")
        else:
            targets[key] = _nonnegative(targets[key], "targets." + key)
            if targets[key] is not None and targets[key] == 0:
                raise ApplicationToolError("swing_config_invalid:targets." + key)
    for key in weights:
        weights[key] = _nonnegative(weights[key], "weights." + key)
    if sum(weights.values()) <= 0:
        raise ApplicationToolError("swing_config_invalid:weights")
    for key in ("sectors", "excludeSectors"):
        entries = filters[key]
        if not isinstance(entries, list) or any(not isinstance(item, str) or len(item.strip()) > 160 for item in entries):
            raise ApplicationToolError("swing_config_invalid:filters." + key)
        filters[key] = sorted({item.strip().casefold() for item in entries if item.strip()})
    for key in ("minMarketCap", "maxMarketCap"):
        if filters[key] is not None and filters[key] == 0:
            filters[key] = None
    for lower, upper in (("minAtrPercent", "maxAtrPercent"), ("minAverageDailyRangePercent", "maxAverageDailyRangePercent"),
                         ("minMarketCap", "maxMarketCap")):
        if filters[lower] is not None and filters[upper] is not None and filters[lower] > filters[upper]:
            raise ApplicationToolError("swing_config_invalid:" + lower + "_greater_than_" + upper)
    diversification = config["diversification"]
    for key, maximum in (("maxCandidates", 24), ("maxPerSector", 24), ("maxPerMarketCapBucket", 24)):
        number = diversification[key]
        if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= maximum:
            raise ApplicationToolError("swing_config_invalid:diversification." + key)
    options = config["options"]
    if type(options["requireAvailable"]) is not bool:
        raise ApplicationToolError("swing_config_invalid:options.requireAvailable")
    for key in ("minContracts", "minOpenInterest"):
        if isinstance(options[key], bool) or not isinstance(options[key], int) or options[key] < 0:
            raise ApplicationToolError("swing_config_invalid:options." + key)
    return config


def _relative_score(value: float | None, target: float | None, direction: str) -> float | None:
    value, target = _finite(value), _finite(target)
    if value is None or target is None or target <= 0:
        return None
    signed = value if direction == "long" else -value
    return _clamp(max(0.0, signed) / target * 100)


def _trend_score(close: float | None, fast: float | None, slow: float | None, side: str) -> float | None:
    if close is None or fast is None or slow is None:
        return None
    if side == "long":
        return 100.0 if close > fast and fast > slow else 60.0 if close > fast else 0.0
    return 100.0 if close < fast and fast < slow else 60.0 if close < fast else 0.0


def _factor_scores(candidate: dict[str, Any], side: str, targets: dict[str, Any]) -> dict[str, float | None]:
    discovery = candidate.get("discovery") if isinstance(candidate.get("discovery"), dict) else {}
    metrics = candidate.get("swingMetrics") if isinstance(candidate.get("swingMetrics"), dict) else {}
    close = _finite(metrics.get("lastPrice"))
    r5, r20 = _finite(discovery.get("return5")), _finite(discovery.get("return20"))
    rel5, rel20 = _finite(discovery.get("relative5")), _finite(discovery.get("relative20"))
    d = "long" if side == "long" else "short"
    momentum = None if r5 is None or r20 is None else round((
        _relative_score(r5, targets["return5"], d) + _relative_score(r20, targets["return20"], d)) / 2, 2)
    strength = None if rel5 is None or rel20 is None else round((
        _relative_score(rel5, targets["relative5"], d) + _relative_score(rel20, targets["relative20"], d)) / 2, 2)
    ratio = _finite(metrics.get("atrContractionRatio"))
    contraction = None if ratio is None else _clamp((1 - ratio) / float(targets["contraction"]) * 100)
    distance = _finite(discovery.get("breakoutDistance") if side == "long"
                       else metrics.get("breakdownDistance"))
    distance = distance if distance is None or side == "long" else -distance
    breakout = None if distance is None else 100.0 if distance >= 0 else _clamp(100 * (1 + distance / float(targets["breakout"])))
    weekly_sma = _finite(metrics.get("weeklySma10"))
    weekly_prior = _finite(metrics.get("weeklySma10Prior"))
    weekly_close = _finite(metrics.get("weeklyClose"))
    weekly = None if weekly_close is None or weekly_sma is None else (
        _trend_score(weekly_close, weekly_sma, weekly_prior, side))
    return {
        "relativeVolume": _relative_score(_finite(discovery.get("relativeVolume")), targets["relativeVolume"], "long"),
        "atrPercent": _relative_score(_finite(discovery.get("atrPercent")), targets["atrPercent"], "long"),
        "averageDailyRangePercent": _relative_score(_finite(metrics.get("averageDailyRangePercent")),
                                                    targets["averageDailyRangePercent"], "long"),
        "momentum": momentum,
        "relativeStrength": strength,
        "dailyTrend": _trend_score(close, _finite(metrics.get("sma20")), _finite(metrics.get("sma50")), side),
        "weeklyTrend": weekly,
        "volatilityContraction": contraction,
        "breakout": breakout,
    }


def _weighted_score(scores: dict[str, float | None], weights: dict[str, float]) -> tuple[float, list[str]]:
    missing = [key for key, weight in weights.items() if weight > 0 and scores.get(key) is None]
    if missing:
        return 0.0, missing
    total = sum(weights.values())
    return round(sum((scores[key] or 0.0) * weights[key] for key in weights) / total, 2), []


def _reject(reasons: list[str], code: str) -> None:
    if code not in reasons:
        reasons.append(code)


def _number_or_reject(reasons: list[str], value: Any, code: str) -> float | None:
    number = _finite(value)
    if number is None:
        _reject(reasons, code)
    return number


def _apply_filters(candidate: dict[str, Any], side: str, filters: dict[str, Any]) -> list[str]:
    discovery = candidate.get("discovery") if isinstance(candidate.get("discovery"), dict) else {}
    metrics = candidate.get("swingMetrics") if isinstance(candidate.get("swingMetrics"), dict) else {}
    reasons: list[str] = []
    minimums = (
        ("minPrice", "lastPrice", metrics, "price_unavailable"),
        ("minAverageDollarVolume", "averageDollarVolume", discovery, "liquidity_unavailable"),
        ("maxSpreadBps", "spreadBps", discovery, "spread_unavailable"),
        ("minRelativeVolume", "relativeVolume", discovery, "relative_volume_unavailable"),
        ("minAtrPercent", "atrPercent", discovery, "atr_unavailable"),
        ("maxAtrPercent", "atrPercent", discovery, "atr_unavailable"),
        ("minAverageDailyRangePercent", "averageDailyRangePercent", metrics, "adr_unavailable"),
        ("maxAverageDailyRangePercent", "averageDailyRangePercent", metrics, "adr_unavailable"),
    )
    for setting, field, source, missing in minimums:
        threshold = filters[setting]
        if threshold is None:
            continue
        value = _number_or_reject(reasons, source.get(field), missing)
        if value is None:
            continue
        if setting.startswith("max") and value > threshold:
            _reject(reasons, setting + "_exceeded")
        elif setting.startswith("min") and value < threshold:
            _reject(reasons, setting + "_below")
    if filters["minMarketCap"] is None and filters["maxMarketCap"] is None and not filters["sectors"] and not filters["excludeSectors"]:
        return reasons
    metadata = candidate.get("swingMetadata") if isinstance(candidate.get("swingMetadata"), dict) else {}
    sector = metadata.get("sector") if isinstance(metadata.get("sector"), str) else None
    market_cap = _finite(metadata.get("marketCapUsd"))
    if filters["minMarketCap"] is not None or filters["maxMarketCap"] is not None:
        if market_cap is None:
            _reject(reasons, "market_cap_unavailable")
        elif filters["minMarketCap"] is not None and market_cap < filters["minMarketCap"]:
            _reject(reasons, "market_cap_below")
        elif filters["maxMarketCap"] is not None and market_cap > filters["maxMarketCap"]:
            _reject(reasons, "market_cap_above")
    if filters["sectors"] or filters["excludeSectors"]:
        if not sector:
            _reject(reasons, "sector_unavailable")
        else:
            folded = sector.casefold()
            if filters["sectors"] and folded not in filters["sectors"]:
                _reject(reasons, "sector_not_selected")
            if folded in filters["excludeSectors"]:
                _reject(reasons, "sector_excluded")
    return reasons


def _cap_bucket(market_cap: float | None) -> str:
    if market_cap is None:
        return "unknown"
    if market_cap >= 200_000_000_000:
        return "mega"
    if market_cap >= 10_000_000_000:
        return "large"
    if market_cap >= 2_000_000_000:
        return "mid"
    if market_cap >= 300_000_000:
        return "small"
    return "micro"


def assess_swing(candidates: list[dict[str, Any]], config: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach factor scores/rejections; returns mutated candidate copies."""
    assessed: list[dict[str, Any]] = []
    for raw in candidates:
        candidate = dict(raw)
        direction_mode = config["direction"]
        sides = ("long", "short") if direction_mode == "both" else (direction_mode,)
        direction_scores: dict[str, float] = {}
        direction_factors: dict[str, dict[str, float | None] | None] = {}
        # Direction filters reject names before ranking. Both evaluates both
        # sides independently; choosing the stronger side never changes a score.
        for side in sides:
            reasons = _apply_filters(candidate, side, config["filters"])
            scores = _factor_scores(candidate, side, config["targets"])
            score, missing = _weighted_score(scores, config["weights"])
            if missing:
                for name in missing:
                    _reject(reasons, "missing_" + name)
            direction_scores[side] = score
            direction_factors[side] = None if reasons else scores
            if side == sides[0]:
                chosen_side, chosen_reasons, chosen_scores = side, reasons, scores
            if direction_mode == "both" and not reasons and score > direction_scores.get(chosen_side, -1):
                chosen_side, chosen_reasons, chosen_scores = side, reasons, scores
            elif direction_mode == "both" and chosen_reasons and not reasons:
                chosen_side, chosen_reasons, chosen_scores = side, reasons, scores
        candidate["swing"] = {
            "version": METHODOLOGY_VERSION, "direction": chosen_side, "eligible": not chosen_reasons,
            "rejections": chosen_reasons, "score": round(direction_scores.get(chosen_side, 0.0), 2),
            "directionScores": direction_scores, "factors": chosen_scores,
            "weights": dict(config["weights"]), "timeframe": config["timeframe"],
            "rank": None, "diversifiedOut": False,
        }
        assessed.append(candidate)
    return assessed


def rank_swing(candidates: list[dict[str, Any]], config: dict[str, Any],
               option_check: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None) -> dict[str, Any]:
    """Reject first, then sort eligible names, apply independent option checks, and diversify."""
    assessed = assess_swing(candidates, config)
    eligible = [row for row in assessed if row["swing"]["eligible"]]
    eligible.sort(key=lambda row: (-row["swing"]["score"], row["symbol"]))
    if option_check is not None:
        require = config["options"]["requireAvailable"]
        min_contracts = config["options"]["minContracts"]
        min_interest = config["options"]["minOpenInterest"]
        if require or min_contracts or min_interest:
            for row in eligible:
                try:
                    evidence = option_check(row) or {}
                except (OSError, ValueError, TypeError, KeyError, URLError) as error:
                    evidence = {"status": "unavailable", "reason": type(error).__name__}
                available = evidence.get("status") == "available"
                contracts = evidence.get("contractCount")
                interest = evidence.get("totalOpenInterest")
                failure = None
                if require and not available:
                    failure = "options_unavailable"
                elif min_contracts and (not isinstance(contracts, int) or contracts < min_contracts):
                    failure = "options_contracts_below"
                elif min_interest and (not isinstance(interest, (int, float)) or interest < min_interest):
                    failure = "options_liquidity_below"
                row["swing"]["options"] = evidence
                if failure:
                    row["swing"]["eligible"] = False
                    _reject(row["swing"]["rejections"], failure)
            eligible = [row for row in eligible if row["swing"]["eligible"]]
            eligible.sort(key=lambda row: (-row["swing"]["score"], row["symbol"]))
    limits = config["diversification"]
    selected: list[dict[str, Any]] = []
    sectors: dict[str, int] = {}
    caps: dict[str, int] = {}
    for row in eligible:
        metadata = row.get("swingMetadata") if isinstance(row.get("swingMetadata"), dict) else {}
        sector = metadata.get("sector") if isinstance(metadata.get("sector"), str) and metadata.get("sector") else None
        market_cap = _finite(metadata.get("marketCapUsd"))
        bucket = _cap_bucket(market_cap) if market_cap is not None else None
        if (sector and sectors.get(sector.casefold(), 0) >= limits["maxPerSector"]) or (
                bucket and caps.get(bucket, 0) >= limits["maxPerMarketCapBucket"]):
            row["swing"]["diversifiedOut"] = True
            continue
        if len(selected) >= limits["maxCandidates"]:
            break
        row["swing"]["rank"] = len(selected) + 1
        if sector:
            sectors[sector.casefold()] = sectors.get(sector.casefold(), 0) + 1
        if bucket:
            caps[bucket] = caps.get(bucket, 0) + 1
        selected.append(row)
    for row in assessed:
        if not row["swing"]["eligible"]:
            row["swing"]["rank"] = None
    return {
        "candidates": assessed,
        "shortlist": [row["symbol"] for row in selected],
        "methodology": {
            "name": "swing", "version": METHODOLOGY_VERSION, "timeframe": config["timeframe"],
            "direction": config["direction"], "weights": dict(config["weights"]),
            "filters": deepcopy(config["filters"]), "targets": dict(config["targets"]),
            "diversification": dict(limits), "options": dict(config["options"]),
            "ranked": len(selected), "eligible": len(eligible), "measured": len(assessed),
            "rejected": sum(not row["swing"]["eligible"] for row in assessed),
        },
    }


def load_company_metadata(symbols: list[str], cutoff: date) -> dict[str, dict[str, Any]]:
    """Read bounded SEC issuer sector/shares metadata; missing data stays missing."""
    from app.python_models.edgar_filing_reads import DATA, TICKERS, _CONTACT, _fetch, _read_json
    from app.python_models.provider_config import sec_edgar_user_agent

    agent = sec_edgar_user_agent()
    if not _CONTACT.search(agent):
        return {}
    metadata: dict[str, dict[str, Any]] = {}
    try:
        directory = _read_json(_fetch, TICKERS, agent).values()
        cik_by_symbol = {}
        for row in directory:
            if isinstance(row, dict) and type(row.get("cik_str")) is int and isinstance(row.get("ticker"), str):
                cik_by_symbol.setdefault(row["ticker"], set()).add(row["cik_str"])
    except (ValueError, URLError, OSError):
        return {}
    for raw in symbols:
        symbol = str(raw)
        ids = cik_by_symbol.get(symbol, set())
        if len(ids) != 1:
            continue
        cik = str(next(iter(ids))).zfill(10)
        try:
            submission = _read_json(_fetch, f"{DATA}/submissions/CIK{cik}.json", agent)
            sector = submission.get("sicDescription")
            item: dict[str, Any] = {"cik": cik, "sector": sector if isinstance(sector, str) and sector.strip() else None,
                                    "sectorSource": "SEC SIC description"}
            try:
                facts = _read_json(_fetch, f"{DATA}/api/xbrl/companyfacts/CIK{cik}.json", agent, 20 * 1024 * 1024)
                shares = []
                for unit, rows in ((facts.get("facts", {}).get("dei", {})
                    .get("EntityCommonStockSharesOutstanding", {}).get("units", {})).items() if isinstance(facts, dict) else []):
                    if not isinstance(rows, list):
                        continue
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        filed, value = row.get("filed"), row.get("val")
                        if isinstance(filed, str) and filed <= cutoff.isoformat() and isinstance(value, (int, float)) and value > 0:
                            shares.append((str(row.get("end") or filed), float(value)))
                if shares:
                    item["sharesOutstanding"] = max(shares)[1]
                    item["sharesObservedAt"] = max(shares)[0]
            except (ValueError, URLError, OSError, TypeError):
                pass
            metadata[symbol] = item
        except (ValueError, URLError, OSError, TypeError):
            continue
    return metadata


def attach_company_metadata(candidates: list[dict[str, Any]], cutoff: date) -> None:
    """Set swingMetadata for candidates from SEC data; compute cap from observed close."""
    metadata = load_company_metadata([row["symbol"] for row in candidates], cutoff)
    for row in candidates:
        item = dict(metadata.get(row["symbol"], {}))
        shares = _finite(item.pop("sharesOutstanding", None))
        close = _finite(item.pop("lastPrice", None))
        if close is None:
            discovery_history = row.get("history")
            if isinstance(discovery_history, list) and discovery_history:
                last = discovery_history[-1]
                close = _finite(last.get("close")) if isinstance(last, dict) else None
        if shares is not None and close is not None:
            item["marketCapUsd"] = round(shares * close, 2)
            item["marketCapSource"] = "SEC shares outstanding x observed raw close (approximate)"
        row["swingMetadata"] = item


def swing_request_schema() -> dict[str, Any]:
    """JSON schema for the optional request-level swing configuration."""
    number = {"anyOf": [{"type": "number", "minimum": 0}, {"type": "null"}]}
    return {
        "type": "object", "additionalProperties": False,
        "properties": {
            "timeframe": {"type": "string", "enum": list(SUPPORTED_TIMEFRAMES), "default": "1Day"},
            "direction": {"type": "string", "enum": ["both", "long", "short"], "default": "both"},
            "filters": {"type": "object", "additionalProperties": False, "properties": {
                "minPrice": number, "minAverageDollarVolume": number, "maxSpreadBps": number,
                "minRelativeVolume": number, "minAtrPercent": number, "maxAtrPercent": number,
                "minAverageDailyRangePercent": number, "maxAverageDailyRangePercent": number,
                "minMarketCap": number, "maxMarketCap": number,
                "sectors": {"type": "array", "items": {"type": "string"}, "maxItems": 40},
                "excludeSectors": {"type": "array", "items": {"type": "string"}, "maxItems": 40},
            }},
            "targets": {"type": "object", "additionalProperties": False,
                        "properties": {key: number for key in DEFAULT_SWING_CONFIG["targets"]}},
            "weights": {"type": "object", "additionalProperties": False,
                        "properties": {key: {"type": "number", "minimum": 0} for key in FACTOR_KEYS}},
            "diversification": {"type": "object", "additionalProperties": False, "properties": {
                "maxCandidates": {"type": "integer", "minimum": 1, "maximum": 24},
                "maxPerSector": {"type": "integer", "minimum": 1, "maximum": 24},
                "maxPerMarketCapBucket": {"type": "integer", "minimum": 1, "maximum": 24},
            }},
            "options": {"type": "object", "additionalProperties": False, "properties": {
                "requireAvailable": {"type": "boolean"}, "minContracts": {"type": "integer", "minimum": 0},
                "minOpenInterest": {"type": "integer", "minimum": 0},
            }},
        },
    }
