"""Focused contracts for the independent, configurable swing screen."""
from datetime import date, timedelta

import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models.stock_discovery import _technical_measures
from app.python_models.swing_screener import (
    DEFAULT_SWING_CONFIG, METHODOLOGY_VERSION, assess_swing, normalize_swing_config, rank_swing,
)


def _candidate(symbol="AAA", **overrides):
    discovery = {
        "relativeVolume": 2.0, "atrPercent": 6.0, "averageDollarVolume": 50_000_000.0,
        "spreadBps": 10.0, "return1": 0.01, "return5": 0.06, "return20": 0.14,
        "relative5": 0.04, "relative20": 0.10, "breakoutDistance": 0.01,
    }
    swing = {
        "lastPrice": 30.0, "averageDailyRangePercent": 6.0, "sma20": 28.0, "sma50": 25.0,
        "weeklyClose": 31.0, "weeklySma10": 29.0, "weeklySma10Prior": 27.0,
        "atrContractionRatio": 0.6, "breakoutDistance": 0.01,
    }
    for key, value in overrides.items():
        (swing if key in swing else discovery)[key] = value
    return {"symbol": symbol, "discovery": discovery, "swingMetrics": swing,
            "swingMetadata": {"sector": "Technology", "marketCapUsd": 20_000_000_000.0}}


def test_default_config_is_balanced_and_unknown_or_future_timeframes_fail():
    config = normalize_swing_config()
    assert config["timeframe"] == "1Day"
    assert sum(config["weights"].values()) == 100
    assert set(config["weights"]) >= {"atrPercent", "averageDailyRangePercent", "volatilityContraction", "breakout"}
    with pytest.raises(ApplicationToolError, match="swing_timeframe_unsupported"):
        normalize_swing_config({"timeframe": "5Min"})
    with pytest.raises(ApplicationToolError, match="swing_config_unknown"):
        normalize_swing_config({"bogus": True})
    with pytest.raises(ApplicationToolError, match="swing_config_invalid:weights"):
        normalize_swing_config({"weights": {key: 0 for key in DEFAULT_SWING_CONFIG["weights"]}})


def test_illiquid_and_wide_spread_names_are_rejected_before_ranking():
    illiquid = _candidate("LOW", averageDollarVolume=1_000_000.0)
    wide = _candidate("WIDE", spreadBps=150.0)
    good = _candidate("GOOD")
    result = rank_swing([illiquid, wide, good], normalize_swing_config())
    assert result["shortlist"] == ["GOOD"]
    by_symbol = {row["symbol"]: row for row in result["candidates"]}
    assert by_symbol["LOW"]["swing"]["rank"] is None
    assert "minAverageDollarVolume_below" in by_symbol["LOW"]["swing"]["rejections"]
    assert "maxSpreadBps_exceeded" in by_symbol["WIDE"]["swing"]["rejections"]
    assert by_symbol["GOOD"]["swing"]["rank"] == 1
    assert result["methodology"]["version"] == METHODOLOGY_VERSION


def test_atr_and_volatility_contraction_are_separate_configurable_factors():
    normal = _candidate("NORM", atrPercent=6.0, atrContractionRatio=0.9)
    coil = _candidate("COIL", atrPercent=6.0, atrContractionRatio=0.6)
    config = normalize_swing_config()
    plain = rank_swing([normal, coil], config)
    assert plain["shortlist"][0] == "COIL"
    zero_atr = normalize_swing_config({"weights": {"atrPercent": 0}})
    zero_contraction = normalize_swing_config({"weights": {"volatilityContraction": 0}})
    assert rank_swing([normal], zero_atr)["candidates"][0]["swing"]["factors"]["atrPercent"] == 100.0
    assert rank_swing([normal], zero_contraction)["candidates"][0]["swing"]["factors"]["volatilityContraction"] == 25.0
    assert rank_swing([normal], zero_atr)["candidates"][0]["swing"]["score"] != rank_swing([normal], zero_contraction)["candidates"][0]["swing"]["score"]


def test_both_direction_mode_finds_a_valid_short_setup_without_a_new_strategy():
    short = _candidate("SHRT", return1=-0.01, return5=-0.06, return20=-0.14, relative5=-0.04,
                           relative20=-0.10, sma20=32.0, sma50=35.0, weeklyClose=29.0,
                           weeklySma10=31.0, weeklySma10Prior=33.0)
    short["discovery"]["breakoutDistance"] = -0.06
    short["swingMetrics"]["breakdownDistance"] = -0.02
    long = _candidate("LONG")
    result = rank_swing([short, long], normalize_swing_config({"direction": "both"}))
    by_symbol = {row["symbol"]: row for row in result["candidates"]}
    assert by_symbol["SHRT"]["swing"]["direction"] == "short"
    assert by_symbol["LONG"]["swing"]["direction"] == "long"
    assert by_symbol["SHRT"]["swing"]["eligible"] is True
    short_only = rank_swing([short, long], normalize_swing_config({"direction": "short"}))
    assert short_only["candidates"][0]["swing"]["direction"] == "short"
    assert short_only["shortlist"][0] == "SHRT"


def test_metadata_filters_and_diversification_apply_to_ranked_universe():
    names = [_candidate(symbol) for symbol in ("ONE", "TWO", "THREE")]
    for name in names:
        name["swingMetadata"] = {"sector": "Technology", "marketCapUsd": 15_000_000_000.0}
    config = normalize_swing_config({"diversification": {"maxPerSector": 2, "maxCandidates": 3}})
    result = rank_swing(names, config)
    assert len(result["shortlist"]) == 2 and set(result["shortlist"]) <= {"ONE", "TWO", "THREE"}
    assert sum(row["swing"]["diversifiedOut"] for row in result["candidates"]) == 1
    small = _candidate("SMALL")
    small["swingMetadata"] = {"sector": "Healthcare", "marketCapUsd": 100_000_000.0}
    filtered = rank_swing([small], normalize_swing_config({"filters": {"minMarketCap": 1_000_000_000, "sectors": ["technology"]}}))
    assert filtered["shortlist"] == []
    assert "sector_not_selected" in filtered["candidates"][0]["swing"]["rejections"]


def test_optional_options_checks_reject_before_the_final_rank():
    checks = {"AAA": {"status": "available", "contractCount": 5, "totalOpenInterest": 250},
              "BBB": {"status": "unavailable"}}
    config = normalize_swing_config({"options": {"requireAvailable": True, "minContracts": 4, "minOpenInterest": 100}})
    result = rank_swing([_candidate("AAA"), _candidate("BBB")], config, lambda row: checks[row["symbol"]])
    assert result["shortlist"] == ["AAA"]
    assert "options_unavailable" in next(row for row in result["candidates"] if row["symbol"] == "BBB")["swing"]["rejections"]


def test_existing_bars_supply_adr_weekly_and_contraction_without_new_data_source():
    rows = []
    start = date(2025, 8, 1)
    for i in range(150):
        close = 50 + i * 0.1
        rows.append({"t": (start + timedelta(days=i)).isoformat() + "T00:00:00Z", "o": close,
                     "h": close + 1.0, "l": close - 1.0, "c": close, "v": 1000 + i})
    result = _technical_measures(rows, rows[-1]["t"][:10])
    assert result["lastPrice"] == rows[-1]["c"]
    assert result["averageDailyRangePercent"] > 1.5
    assert result["sma20"] > result["sma50"]
    assert "atrContractionRatio" in result and result["weeklySma10"] > 0
    assert "breakoutDistance" in result and "breakdownDistance" in result


def test_discover_and_pick_mcp_schemas_publish_the_same_methodology():
    from app.python_models.trading_tool_operations import trading_tool_operation_definitions
    ops = {op.canonical_id: op for op in trading_tool_operation_definitions()}
    for name in ("trading.discover_stocks", "trading.pick_stocks"):
        schema = ops[name].parameters_schema["properties"]
        assert schema["methodology"]["enum"] == ["jev", "swing", "combined"]
        assert set(schema["swing"]["properties"]["weights"]["properties"]) == set(DEFAULT_SWING_CONFIG["weights"])
        assert schema["swing"]["properties"]["filters"]["properties"]["maxSpreadBps"]
    assert "technical swing factors" in ops["trading.discover_stocks"].description


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
