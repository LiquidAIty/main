"""Historical recent-fit research utilities and shared path-quality diagnostics."""
# Entity: Trading
# Relationship: Preserves historical recent-fit research calculations and supplies the shared valid-path quality check for forecast evaluation.

from datetime import datetime, timedelta, timezone
from dataclasses import asdict
import hashlib
import json
import math

from app.python_models.trading_statistics import price_prediction_metrics


ALTERNATIVE_CONTEXT = {"15Min": 80, "1Hour": 64, "2Hour": 60, "4Hour": 90, "1Day": 40, "1Week": 32}
FIT_RULE_VERSION = "terminal_wick_trend_v2"
SCORING_RULE = (
    "Maximum five candidates: current, context, temperature, top-p, then sample count only "
    "when current-ensemble validity or terminal-mean sampling stability warrants it. "
    "Alternatives change one factor from current settings. Non-48 contexts compare against "
    "the preserved Balanced48 context; no full preset is applied. Top-k is zero, seed and H "
    "are fixed. Stop only when output is adequate, terminal direction is correct and non-flat, "
    ">50% of predicted mean closes lie inside the actual target candle's low/high range or within "
    "the frozen max(tick, 0.5*observed Wilder ATR14) allowance outside its wicks, "
    "same-timestamp close-series Pearson IC is at least 0.5 (at least three targets), "
    "and whole-window MAE is strictly below the unchanged-origin-close baseline. "
    "The IC cutoff is a provisional local trend-fit heuristic, not 50% accuracy or a paper-prescribed threshold. "
    "Terminal moves within one quote tick are flat; a flat actual move is inconclusive. "
    "Step direction is diagnostic only: actual-flat steps are excluded, predicted-flat moves are misses. "
    "Adequacy requires existing path validity and at least 75% of requested paths (a provisional "
    "cohort-quality guard, not a probability). Price tolerance is an operating heuristic, not guaranteed accuracy. "
    "Among passing candidates rank by descending direction fraction, ascending terminal return "
    "error, price MAE, descending valid fraction, then attempt order. The first-pass stop normally "
    "leaves one passing candidate. Best failed diagnostics never authorize a forward run. "
    "These are recent-fit selection results, not proof of future predictive accuracy."
)


def candidate_configurations(timeframe: str, current: dict) -> list[tuple[str, dict]]:
    context = 48 if current["historyLimit"] != 48 else ALTERNATIVE_CONTEXT[timeframe]
    temperature = round(current["temperature"] - .1, 10) if current["temperature"] > .1 else round(current["temperature"] + .1, 10)
    limit = 64 if current["modelVariant"] == "mini" else 16
    return [
        ("current", dict(current)),
        ("historyLimit", {**current, "historyLimit": context}),
        ("temperature", {**current, "temperature": max(.1, temperature)}),
        ("topP", {**current, "topP": .9 if current["topP"] != .9 else .75}),
        ("sampleCount", {**current, "sampleCount": min(limit, current["sampleCount"] * 2)}),
    ]


def fit_tolerance(history: list[dict]) -> dict:
    """Freeze observed ATR and the supported US-equity quote increment at the cutoff."""
    from app.python_models.trading_chart_context import supertrend
    from app.python_models.trading_forecast import TradingForecastError
    atr = supertrend(history, length=14)
    if atr["status"] != "available":
        raise TradingForecastError("recent_fit_atr_history_unavailable")
    # Alpaca US-equity quoting precision: 2 decimals at/above $1, 4 below $1.
    # https://docs.alpaca.markets/us/docs/orders-at-alpaca (sub-penny increments).
    # SEC 34-105656 defers the amended half-cent regime until November 2027.
    tick = .01 if history[-1]["close"] >= 1 else .0001
    value = atr["points"][-1]["atr"]
    return {"atr14": value, "priceTolerance": max(tick, .5 * value), "flatTolerance": tick,
            "tickSize": tick, "tickSource": "Alpaca US-equity quote increment at origin price",
            "historyBars": len(history), "cutoff": history[-1]["availableAfter"],
            "basis": "Wilder ATR14 over frozen completed observed history; no target or predicted data"}


def recent_fit_metrics(predicted: list[float], actual: list[float], origin: float,
                       price_tolerance: float, flat_tolerance: float, *, actual_ranges: list[tuple[float, float]]) -> dict:
    import numpy as np
    metrics = price_prediction_metrics(predicted, actual, origin)
    sign = lambda value: 0 if abs(value) <= flat_tolerance or math.isclose(abs(value), flat_tolerance, rel_tol=1e-12, abs_tol=1e-12) else (1 if value > 0 else -1)
    predicted_moves = [p - previous for p, previous in zip(predicted, [origin, *predicted[:-1]])]
    actual_moves = [a - previous for a, previous in zip(actual, [origin, *actual[:-1]])]
    comparable = [(p, a) for p, a in zip(predicted_moves, actual_moves) if sign(a) != 0]
    matches = sum(sign(p) == sign(a) for p, a in comparable)
    direction_fraction = matches / len(comparable) if comparable else None
    baseline = price_prediction_metrics([origin] * len(actual), actual, origin)["priceMae"]
    improvement = 1 - metrics["priceMae"] / baseline if baseline else None
    actual_direction, predicted_direction = sign(actual[-1] - origin), sign(predicted[-1] - origin)
    direction_correct = predicted_direction == actual_direction if actual_direction else None
    if len(actual_ranges) != len(actual) or any(not (math.isfinite(lo) and math.isfinite(hi) and 0 < lo <= a <= hi)
            for (lo, hi), a in zip(actual_ranges, actual)):
        raise ValueError("Actual wick ranges must be valid and aligned with every target close.")
    distances = [max(lo-p, p-hi, 0.) for p, (lo, hi) in zip(predicted, actual_ranges)]
    matches_price = sum(d <= price_tolerance or math.isclose(d, price_tolerance, rel_tol=1e-12, abs_tol=1e-12) for d in distances)
    price_match_fraction = matches_price / len(actual)
    baseline_pass = metrics["priceMae"] < baseline
    curve_ic = float(np.corrcoef(predicted, actual)[0, 1]) if len(actual) >= 3 and np.ptp(predicted) > 0 and np.ptp(actual) > 0 else None
    curve_pass = curve_ic is not None and math.isfinite(curve_ic) and curve_ic >= .5
    return {**metrics, "directionMatches": matches, "comparableDirections": len(comparable),
            "excludedFlatSteps": len(actual) - len(comparable), "bars": len(actual),
            "directionFitFraction": direction_fraction, "unchangedCloseMae": baseline,
            "absoluteImprovementFraction": improvement, "terminalDirectionCorrect": direction_correct,
            "actualDirection": actual_direction, "predictedDirection": predicted_direction,
            "priceMatches": matches_price, "priceMatchFraction": price_match_fraction,
            "priceMatchBasis": "actual_low_high_plus_frozen_ATR_allowance",
            "priceTolerance": price_tolerance, "flatTolerance": flat_tolerance, "baselinePass": baseline_pass,
            "curveIC": curve_ic, "curvePass": curve_pass,
            "fitPass": bool(direction_correct and price_match_fraction > .5 and baseline_pass and curve_pass)}


def rejection_reasons(metrics: dict | None) -> list[str]:
    if metrics is None:
        return ["No aligned usable mean-close comparison."]
    reasons = []
    if metrics["terminalDirectionCorrect"] is not True:
        reasons.append("Actual terminal move is flat/inconclusive." if not metrics["actualDirection"]
                       else "Overall terminal direction is opposite or predicted flat.")
    if metrics["priceMatchFraction"] <= .5:
        reasons.append("No more than half the mean closes match actual wick ranges plus the frozen allowance.")
    if not metrics["baselinePass"]:
        reasons.append("Whole-window MAE does not beat unchanged-origin price.")
    if not metrics["curvePass"]:
        reasons.append("Same-timestamp curve agreement is below IC 0.5 or is inconclusive.")
    return reasons


def recheck_fit(record: dict) -> dict:
    """Derive current acceptance from retained inputs/outputs, never old accepted flags."""
    from app.python_models.trading_forecast import _timestamp, _valid_bar, _future_timestamps, _bar_windows
    answer = {"rule": FIT_RULE_VERSION, "status": "unavailable", "reasons": []}
    try:
        replay = record["recentReplay"]
        prior, actual = replay["forecast"], replay["actual"]
        fit = record.get("recentFit", {})
        first = next((c["forecast"]["history"] for c in fit.get("candidates", [])
                      if c.get("forecast", {}).get("history")), prior["history"])
        observed = fit.get("toleranceHistory") or first
        origin = prior["history"][-1]
        cutoff = _timestamp(origin["availableAfter"])
        canonical = dict(_bar_windows(_timestamp(prior['history'][0]['timestamp']),cutoff,record['marketData']['timeframe']))
        if any(canonical.get(_timestamp(row['timestamp']),cutoff+timedelta(days=1)) > cutoff for row in prior['history']):
            raise ValueError('Saved input was not complete at its declared provider-session cutoff.')
        if (observed[-1] != origin or any(_timestamp(row["availableAfter"]) > cutoff
                or _timestamp(row["timestamp"]) > _timestamp(origin["timestamp"]) for row in [*observed, *prior["history"]])
                or _timestamp(prior["cutoff"]) != cutoff):
            raise ValueError("Frozen tolerance/history cutoff mismatch.")
        tolerance = fit_tolerance(observed)
        horizon = record["horizon"]
        expected = list(_future_timestamps(origin["timestamp"], record["marketData"]["timeframe"], horizon))
        steps = prior["chart"]["steps"]
        if (len(actual) != horizon or len(steps) != horizon or any(not _valid_bar(row) for row in actual)
                or [_timestamp(row["timestamp"]) for row in actual] != expected
                or [_timestamp(row["timestamp"]) for row in steps] != expected
                or actual[-1]["timestamp"] != record["history"][-1]["timestamp"]
                or any(prior["marketData"][key] != record["marketData"][key] for key in ("symbol", "timeframe"))):
            raise ValueError("Replay origin/targets/market mismatch.")
        fields = ("historyLimit", "sampleCount", "seed", "temperature", "topP", "topK", "modelVariant")
        if any(key not in prior["parameters"] or key not in record["parameters"]
               or prior["parameters"][key] != record["parameters"][key] for key in fields):
            raise ValueError("Historical and forward model settings differ.")
        if any(not prior.get(key) or prior.get(key) != record.get(key) for key in ("modelRef", "modelRevision")):
            raise ValueError("Historical and forward checkpoints differ or are unknown.")
        metrics = recent_fit_metrics([step["mean"] for step in steps], [row["close"] for row in actual],
                                     origin["close"], tolerance["priceTolerance"], tolerance["flatTolerance"],
                                     actual_ranges=[(row["low"], row["high"]) for row in actual])
        quality = sample_quality(prior)
        reasons = rejection_reasons(metrics)
        if quality["status"] != "available": reasons.append(quality["reason"])
        return {**answer, "status": "rejected" if reasons else "accepted", "metrics": metrics,
                "tolerance": tolerance, "parameters": prior["parameters"], "reasons": reasons}
    except (KeyError, TypeError, ValueError, IndexError) as error:
        return {**answer, "reasons": [str(error)]}


def sample_quality(record: dict) -> dict:
    chart = record.get("chart", {})
    requested = record.get("parameters", {}).get("sampleCount", 0)
    valid = chart.get("validPaths", 0)
    fraction = valid / requested if requested else 0.
    adequate = (chart.get("status") == "available" and chart.get("quality") == "available"
                and fraction >= .75 and len(chart.get("steps", [])) == record.get("horizon"))
    return {"status": "available" if adequate else "unavailable", "validPaths": valid,
            "requestedPaths": requested, "validPathFraction": fraction,
            "reason": None if adequate else chart.get("reason") or
                f"Only {valid}/{requested} requested paths passed existing validity; at least 75% and existing cohort quality are required."}


def sampling_stability(record: dict) -> dict:
    import numpy as np
    paths = record.get("chart", {}).get("trajectories", [])
    if len(paths) < 2:
        return {"sampleIncreaseWarranted": True, "reason": "Too few valid paths to assess ensemble sampling stability."}
    closes = [path["points"][-1]["close"] for path in paths]
    standard_error = float(np.std(closes, ddof=1) / math.sqrt(len(closes)))
    move = abs(float(np.mean(closes)) - record["history"][-1]["close"])
    unstable = move <= standard_error
    poor_quality = sample_quality(record)["status"] != "available"
    return {"sampleIncreaseWarranted": bool(unstable or poor_quality),
            "terminalMeanStandardError": standard_error, "terminalMeanMove": move,
            "reason": "Inadequate valid cohort or terminal mean move within one Monte Carlo standard error."
                if unstable or poor_quality else "Current valid ensemble is adequate and terminal mean direction is sampling-stable.",
            "basis": "Monte Carlo mean stability only; not a future-price confidence interval or GARCH volatility."}


def candidate_rank(candidate: dict) -> tuple:
    metrics = candidate["metrics"]
    direction = metrics["directionFitFraction"]
    return (-(direction if direction is not None else -1), metrics["terminalReturnError"],
            metrics["priceMae"], -candidate["validPathFraction"], candidate["attempt"])


def recent_fit_forecast(symbol: str, timeframe: str, *, start=None, end=None,
                        history_limit=None, horizon=None, model_variant="mini", sample_count=None,
                        seed=443, temperature=.6, top_p=None, top_k=0, include_volatility=True,
                        include_replay=True, horizon_mode="manual", garch_returns=200) -> dict:
    from app.python_models.trading_forecast import (
        TradingForecastError, _MODELS, _timestamp, _read_completed_pool, _prepare_history,
        _future_timestamps, _forecast_market_bars, _forecast_window,
        _validate_forecast_parameters, forecast_presentation, price_forecast_defaults,
    )
    defaults = price_forecast_defaults(timeframe)
    history_limit = defaults["history_limit"] if history_limit is None else history_limit
    horizon = defaults["horizon"] if horizon is None else horizon
    sample_count = defaults["sample_count"] if sample_count is None else sample_count
    top_p = defaults["top_p"] if top_p is None else top_p
    _validate_forecast_parameters(timeframe, history_limit, horizon, model_variant, sample_count,
        seed, temperature, top_p, top_k, garch_returns, horizon_mode)
    if timeframe not in ALTERNATIVE_CONTEXT:
        raise TradingForecastError("recent_fit_timeframe_unsupported")
    if top_k != 0:
        raise TradingForecastError("recent_fit_requires_top_k_zero")
    now = datetime.now(timezone.utc)
    cutoff = _timestamp(end or now.isoformat())
    if cutoff > now:
        raise TradingForecastError("trading_forecast_cutoff_in_future")
    current = {"historyLimit": history_limit, "temperature": temperature, "topP": top_p,
               "topK": top_k, "sampleCount": sample_count, "seed": seed, "modelVariant": model_variant,
               "horizon": horizon, "garchReturns": garch_returns}
    configurations = candidate_configurations(timeframe, current)
    count = max(*(config["historyLimit"] for _, config in configurations),
                garch_returns + 1 if include_volatility else 0) + 64
    begin = _timestamp(start) if start else cutoff - timedelta(days=count * (8 if timeframe == "1Week" else 3) + 14)
    bars = _read_completed_pool(symbol, timeframe, begin, cutoff, count)
    if bars.status != "available":
        raise TradingForecastError(bars.diagnostics or bars.status)
    snapshot_hash = hashlib.sha256(json.dumps([asdict(row) for row in bars.bars], sort_keys=True).encode()).hexdigest()
    latest, _ = _prepare_history(bars, cutoff, 1)
    targets, bridge, _ = _forecast_window(latest[-1]["timestamp"], timeframe, cutoff, horizon, horizon_mode)
    if bridge:
        raise TradingForecastError("recent_fit_requires_adjacent_forward_targets")
    horizon = len(targets)
    for _, config in configurations:
        config["horizon"] = horizon
        if config["historyLimit"] + horizon > _MODELS[model_variant][4]:
            raise TradingForecastError("trading_forecast_model_context_exceeded")
    window, _ = _prepare_history(bars, cutoff, horizon + 1)
    origin, actual = window[0], window[1:]
    replay_cutoff = origin["availableAfter"]
    tolerance_history, tolerance = [], None
    try:
        tolerance_history, _ = _prepare_history(bars, _timestamp(replay_cutoff), history_limit, require_full_window=False)
        tolerance = fit_tolerance(tolerance_history)
    except TradingForecastError:
        pass  # Retain failed attempts below; never run a candidate without a frozen observed tolerance.
    expected = list(_future_timestamps(origin["timestamp"], timeframe, horizon))
    if expected != [_timestamp(row["timestamp"]) for row in actual]:
        raise TradingForecastError("recent_fit_target_calendar_gaps")
    def run(config, at):
        return _forecast_market_bars(symbol, timeframe, end=at, history_limit=config["historyLimit"],
            horizon=horizon, model_variant=config["modelVariant"], sample_count=config["sampleCount"],
            seed=config["seed"], temperature=config["temperature"], top_p=config["topP"], top_k=config["topK"],
            include_volatility=include_volatility, include_replay=False, horizon_mode="manual",
            garch_returns=garch_returns, _bars=bars)
    candidates, skipped = [], []
    stability = {"sampleIncreaseWarranted": False, "reason": "No current ensemble available."}
    winner = None
    for attempt, (factor, config) in enumerate(configurations, 1):
        if factor == "sampleCount" and (config["sampleCount"] == sample_count or not stability["sampleIncreaseWarranted"]):
            skipped.append({"factor": factor, "configuration": config,
                "reason": "Model sample-count limit reached." if config["sampleCount"] == sample_count else stability["reason"]})
            continue
        trial = {**config, "attempt": attempt, "factor": factor, "eligible": False, "acceptable": False,
                 "metrics": None, "validPaths": 0, "requestedPaths": config["sampleCount"],
                 "validPathFraction": 0., "rejectionReasons": []}
        candidates.append(trial)
        trial["identity"] = hashlib.sha256(json.dumps({"snapshot": snapshot_hash, "symbol": symbol,
            "timeframe": timeframe, "checkpoint": _MODELS[model_variant][:4], "parameters": config,
            "cutoff": replay_cutoff, "fitRule": FIT_RULE_VERSION}, sort_keys=True).encode()).hexdigest()
        if tolerance is None:
            trial.update(modelExecution="not_attempted", rejectionReasons=["Completed observed ATR history unavailable."])
            continue
        try:
            inputs, _ = _prepare_history(bars, _timestamp(replay_cutoff), config["historyLimit"])
            if inputs[-1]["timestamp"] != origin["timestamp"]:
                raise TradingForecastError("recent_fit_origin_mismatch")
        except TradingForecastError as error:
            trial.update(modelExecution="not_attempted", rejectionReasons=[str(error)])
            continue
        replay = run(config, replay_cutoff)
        trial["forecast"] = replay
        trial["modelExecution"] = replay["modelExecution"]
        chart, quality = replay["chart"], sample_quality(replay)
        aligned = ([_timestamp(row["timestamp"]) for row in replay["points"]] == expected
                   and replay.get("lastObservedAt") == origin["timestamp"])
        metrics = recent_fit_metrics([row["mean"] for row in chart["steps"]],
            [row["close"] for row in actual], origin["close"], tolerance["priceTolerance"],
            tolerance["flatTolerance"], actual_ranges=[(row["low"], row["high"]) for row in actual]) if aligned and chart.get("status") == "available" else None
        trial.update(eligible=aligned and quality["status"] == "available", metrics=metrics,
                     validPaths=quality["validPaths"], validPathFraction=quality["validPathFraction"])
        trial["acceptable"] = bool(trial["eligible"] and metrics and metrics["fitPass"])
        if not aligned: trial["rejectionReasons"].append(replay.get("diagnostics") or "Origin/target alignment failed.")
        if quality["reason"]: trial["rejectionReasons"].append(quality["reason"])
        trial["rejectionReasons"].extend(rejection_reasons(metrics))
        if factor == "current":
            stability = sampling_stability(replay)
        if trial["acceptable"]:
            winner = min((row for row in candidates if row["acceptable"]), key=candidate_rank)
            break
    fit = {"scoringRule": SCORING_RULE, "attemptBudget": 5, "attemptsUsed": len(candidates),
           "ruleVersion": FIT_RULE_VERSION, "snapshotSha256": snapshot_hash,
           "cutoff": replay_cutoff, "origin": origin, "actual": actual, "candidates": candidates,
           "tolerance": tolerance, "toleranceHistory": tolerance_history,
           "skippedCandidates": skipped, "samplingStability": stability,
           "requestedConfiguration": current, "selectedConfiguration": None,
           "selectedHistoryLimit": None, "bestFailedAttempt": None}
    if winner is None:
        eligible = [row for row in candidates if row["eligible"] and row["metrics"]]
        fit["bestFailedAttempt"] = min(eligible, key=candidate_rank)["attempt"] if eligible else None
        return {"schemaVersion": "trading.forecast.v1", "status": "recent_fit_unavailable",
            "generatedAt": now.isoformat(), "cutoff": cutoff.isoformat(), "modelRef": _MODELS[model_variant][0],
            "parameters": current, "points": [], "history": [], "horizon": horizon,
            "marketData": {"symbol": symbol, "timeframe": timeframe, "feed": bars.feed},
            "diagnostics": "No recent fit: terminal direction, price matches, baseline error and sample quality must all pass; no forward forecast was run.",
            "recentFit": fit}
    selected = {key: winner[key] for key in current}
    forward = run(selected, cutoff.isoformat())
    forward["parameters"].update(selectRecentFit=True, includeReplay=True)
    fit.update(selectedConfiguration=selected, selectedHistoryLimit=selected["historyLimit"],
               selectedTemperature=selected["temperature"], selectedAttempt=winner["attempt"])
    forward["recentFit"] = fit
    forward["recentReplay"] = {"status": winner["forecast"]["status"], "forecast": winner["forecast"],
                              "actual": actual, "kind": "recent_fit_selection"}
    forward["forwardQuality"] = sample_quality(forward)
    result = forecast_presentation(forward)
    result['fitAcceptance'] = recheck_fit(result)
    result['forwardQuality'] = sample_quality(result)
    return result
