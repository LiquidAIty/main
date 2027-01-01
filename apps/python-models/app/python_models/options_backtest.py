"""Historical option-structure backtests through the existing Alpaca market-data credential."""
# Entity: Trading
# Relationship: Runs bounded option-structure simulations from historical Alpaca option bars and retains the exact legs and prices as Trading backtest evidence.

from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from app.application_tool_error import ApplicationToolError
from app.python_models import alpaca_market_data as alpaca
from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_jobs import _execution_reference

OPTION_BACKTEST_STRUCTURES = frozenset({
    "credit-condor", "unequal-condor", "reverse-condor", "put-credit", "call-credit",
    "iron-fly", "reverse-fly", "balanced-fly", "broken-fly", "straddle",
    "long-put", "long-call", "bull", "call-backspread", "call-ratio", "bear",
    "put-backspread", "put-ratio", "put-fly", "bull-broken", "bear-broken",
    "long-condor", "synthetic-long", "long-strangle", "short-condor", "synthetic-short",
    "short-strangle", "short-straddle", "replacement",
})


def _entry_and_exit(series: list[dict[str, Any]], entry_day: str, end_ts: str):
    entry = next((row for row in series if str(row.get("t", ""))[:10] == entry_day), None)
    exits = [row for row in series if str(row.get("t", ""))[:10] >= entry_day and str(row.get("t", "")) < end_ts]
    exit_row = max(exits, key=lambda row: str(row.get("t", ""))) if exits else None
    if not entry or not exit_row:
        return None
    try:
        entry_price, exit_price = float(entry["c"]), float(exit_row["c"])
    except (KeyError, TypeError, ValueError):
        return None
    if entry_price <= 0 or exit_price < 0:
        return None
    return entry_price, exit_price, entry["t"], exit_row["t"]


def load_option_backtest_chain(symbol: str, start: str, end: str, expiry: str):
    """Load the listed chain and close-only historical bars for one bounded window."""
    try:
        first, last, expiry_day = (date.fromisoformat(value) for value in (start, end, expiry))
    except (TypeError, ValueError):
        raise ApplicationToolError("option_backtest_dates_require_YYYY_MM_DD") from None
    if (last - first).days < 7 or (last - first).days > 366:
        raise ApplicationToolError("option_backtest_requires_7_to_366_days")
    if expiry_day < last or last > datetime.now(ZoneInfo("America/New_York")).date():
        raise ApplicationToolError("option_backtest_expiry_or_end_invalid")
    if len(symbol) > 15 or not symbol.replace(".", "").isalnum():
        raise ApplicationToolError("option_backtest_symbol_invalid")
    instrument = alpaca.AlpacaInstrumentRef(symbol.upper())
    underlying = alpaca.get_historical_bars(
        instrument, "1Day", start=f"{first.isoformat()}T00:00:00Z",
        end=f"{last.isoformat()}T00:00:00Z", limit=1000,
    )
    if underlying.status != "available" or not underlying.bars:
        raise TradingBoundaryError("option_backtest_underlying_bars_unavailable")
    entry_bar = underlying.bars[0]
    entry_day = str(entry_bar.timestamp)[:10]
    spot = float(entry_bar.close)
    contracts = alpaca.read_option_open_interest(
        instrument, strike_low=round(spot * .9, 2), strike_high=round(spot * 1.1, 2),
        first_expiration=expiry, last_expiration=expiry, deliverables=True, page_size=500, page_budget=8,
    )
    if contracts.get("status") != "available" or not contracts.get("rows"):
        raise TradingBoundaryError("option_backtest_contracts_unavailable")
    rows = [row for row in contracts["rows"]
            if row.get("expiration_date") == expiry and row.get("type") in {"call", "put"}]
    prices: dict[str, dict[str, Any]] = {}
    for offset in range(0, len(rows), 100):
        symbols = [str(row["symbol"]) for row in rows[offset:offset + 100]]
        bars = alpaca.read_option_bars(symbols, start=str(entry_bar.timestamp),
                                       end=f"{last.isoformat()}T00:00:00Z")
        if bars.get("status") not in {"available", "empty"}:
            raise TradingBoundaryError("option_backtest_option_bars_incomplete")
        for symbol_name, series in (bars.get("rows") or {}).items():
            quote = _entry_and_exit(series, entry_day, f"{last.isoformat()}T00:00:00Z")
            if quote:
                prices[symbol_name] = {"entry": quote[0], "exit": quote[1], "entryAt": quote[2],
                                       "exitAt": quote[3], "bars": len(series)}
    chain_rows = []
    for row in rows:
        contract = str(row["symbol"])
        price = prices.get(contract)
        if price is None:
            continue
        chain_rows.append({
            **row,
            "contract": contract,
            "right": row["type"],
            "expiry": row["expiration_date"],
            "strike": float(row["strike_price"]),
            "multiplier": int(row["multiplier"]),
            "style": row.get("style"),
            "deliverables": row.get("deliverables"),
            "rootSymbol": row.get("root_symbol"),
            "bid": price["entry"],
            "ask": price["entry"],
            "latestQuoteAt": price["entryAt"],
        })
    if not chain_rows:
        raise TradingBoundaryError("option_backtest_option_bars_unavailable")
    return {"symbol": symbol.upper(), "underlyingPrice": spot, "expiry": expiry, "contracts": chain_rows,
            "quoteFeed": "historical_option_bar_close_proxy"}, {
        "first": first, "last": last, "expiry": expiry, "entryBar": entry_bar,
        "prices": prices, "underlying": underlying, "contracts": contracts,
    }


def available_option_strategies(symbol: str, start: str, end: str, expiry: str) -> dict:
    from app.python_models.count_condor import strategy_library
    chain, context = load_option_backtest_chain(symbol, start, end, expiry)
    library = strategy_library(chain, date.fromisoformat(str(context["entryBar"].timestamp)[:10]))
    compatible = [{key: row.get(key) for key in ("id", "family", "label", "legs", "grossPremium")}
                  for row in library if row.get("legs")]
    return {"symbol": symbol.upper(), "start": start, "endExclusive": end, "expiry": expiry,
            "quoteBasis": chain["quoteFeed"],
            "compatibleStrategies": compatible,
            "unavailableStrategies": [{"id": row["id"], "reason": row.get("reason")}
                                      for row in library if not row.get("legs")]}


def _simulate(chain: dict, context: dict, strategy: dict, capital: float, fee_bps: float):
    prices = context["prices"]
    contracts = {row["contract"]: row for row in chain["contracts"]}
    legs = strategy["legs"]
    fills, pnl_before_fees = [], 0.0
    entry_notional, exit_notional = 0.0, 0.0
    for leg in legs:
        price = prices[leg["contract"]]
        multiplier = float(contracts[leg["contract"]]["multiplier"])
        quantity = float(leg["quantity"])
        sign = 1.0 if leg["side"] == "buy" else -1.0
        leg_pnl = sign * (price["exit"] - price["entry"]) * multiplier * quantity
        pnl_before_fees += leg_pnl
        entry_notional += abs(price["entry"] * multiplier * quantity)
        exit_notional += abs(price["exit"] * multiplier * quantity)
        fills.append({"contract": leg["contract"], "right": leg["right"], "strike": leg["strike"],
                      "side": leg["side"], "quantity": leg["quantity"], "multiplier": multiplier,
                      "entryPrice": price["entry"], "exitPrice": price["exit"],
                      "entryAt": price["entryAt"], "exitAt": price["exitAt"],
                      "pnlBeforeFees": round(leg_pnl, 6)})
    fees = (entry_notional + exit_notional) * fee_bps / 10000
    pnl = pnl_before_fees - fees
    ending = capital + pnl
    total_return = pnl / capital
    drawdown = min(0.0, total_return)
    now = datetime.now(timezone.utc).isoformat()
    result = {
        "bot": "option/" + strategy["id"], "symbols": [chain["symbol"]],
        "start": context["first"].isoformat(), "endExclusive": context["last"].isoformat(),
        "initialCapital": capital, "endingPortfolioValue": ending,
        "equity": [{"session": context["first"].isoformat(), "portfolio_value": capital},
                   {"session": context["last"].isoformat(), "portfolio_value": ending}],
        "orders": fills, "fills": fills, "decisions": [],
        "botSettings": {"strategyId": strategy["id"], "expiry": context["expiry"]},
        "parameters": {"expiry": context["expiry"], "quoteBasis": "historical option-bar close as bid/ask proxy",
                       "legs": [{key: leg[key] for key in ("contract", "side", "quantity", "strike", "right")
                                 if key in leg} for leg in legs]},
        "metrics": {"total_return": total_return, "pnl": pnl, "pnlBeforeFees": pnl_before_fees,
                    "fees": fees, "trades": 1, "legs": len(legs),
                    "max_drawdown": {"date": None, "drawdown": drawdown}},
        "strategy": {key: strategy.get(key) for key in ("id", "family", "label", "legs", "grossPremium")},
        "eligibleStrategies": [row["id"] for row in strategy["available"]],
        "costs": {"feeBpsPerSide": fee_bps}, "engine": "Alpaca historical option bars",
        "mode": "historical_simulation_only", "brokerOrdersSubmitted": False,
        "limitations": [
            "Historical option trades use the daily bar close as the bid/ask proxy; no historical NBBO spread or historical Greeks are fabricated.",
            "P&L is mark-to-market at the last available option bar before the exclusive end date; no option order is submitted.",
            "Only option structures whose complete legs have Alpaca historical bars are executable.",
        ],
        "sources": [{"provider": "Alpaca", "kind": "historical_option_bars",
                     "options": "v1beta1/options/bars"}],
        "inputSnapshotSha256": hashlib.sha256(json.dumps(
            {"request": [chain["symbol"], context["first"].isoformat(), context["last"].isoformat(),
                         context["expiry"], strategy["id"]], "legs": fills}, sort_keys=True).encode()).hexdigest(),
        "computeSeconds": 0.0, "startedAt": now, "completedAt": now,
    }
    return result


def run_option_backtest(project_id: str, deck_id: str, card_id: str, execution: dict,
                        symbol: str, start: str, end: str, expiry: str, bot: str,
                        capital: float = 100000.0, fee_bps: float = 0.0) -> dict:
    from app.python_models.count_condor import strategy_library
    from app.python_models.trading_backtest import _public_backtest, _retain_backtest
    if type(capital) not in (int, float) or not 0 < capital <= 1_000_000:
        raise ApplicationToolError("option_backtest_capital_invalid")
    if type(fee_bps) not in (int, float) or not 0 <= fee_bps <= 1000:
        raise ApplicationToolError("option_backtest_fee_invalid")
    strategy_id = bot[7:] if bot.startswith("option/") else bot
    chain, context = load_option_backtest_chain(symbol, start, end, expiry)
    library = strategy_library(chain, date.fromisoformat(str(context["entryBar"].timestamp)[:10]))
    available = [row for row in library if row.get("legs")]
    selected = next((row for row in available if row.get("id") == strategy_id), None)
    if selected is None:
        raise TradingBoundaryError("option_backtest_strategy_unavailable_or_no_quoted_legs")
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT card.current_revision_id, revision.runtime_profile
               FROM ag_catalog.agent_cards card
               JOIN ag_catalog.agent_card_revisions revision ON revision.revision_id=card.current_revision_id
               WHERE card.project_id=%s AND card.deck_id=%s AND card.card_id=%s
                 AND revision.runtime_kind='hermes' AND revision.runtime_mode='delegate' AND revision.enabled
                 AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g
                             WHERE g.revision_id=card.current_revision_id AND g.grant_kind='tool'
                               AND g.grant_id='trading.options_backtest')""",
            (project_id, deck_id, card_id),
        )
        card = cursor.fetchone()
        if not card or card["runtime_profile"] not in {"quant-analyst", "trading"}:
            raise TradingBoundaryError("option_backtest_card_grant_required")
        execution = _execution_reference(execution, card["runtime_profile"])
        request = dict(bot="option/" + strategy_id, symbols=[chain["symbol"]], start=start, end=end,
                       expiry=expiry, capital=capital, fee_bps=fee_bps)
        key = hashlib.sha256(json.dumps([execution, request], sort_keys=True).encode()).hexdigest()
        cursor.execute("""SELECT * FROM ag_catalog.trading_lifecycle_runs
            WHERE project_id=%s AND deck_id=%s AND card_id=%s AND idempotency_key=%s
              AND mode='local_backtest' ORDER BY created_at LIMIT 1""", (project_id, deck_id, card_id, key))
        existing = cursor.fetchone()
        if existing:
            if existing["snapshot"].get("request") != request:
                raise ApplicationToolError("option_backtest_execution_reference_conflict")
            return _public_backtest(existing)
    selected = dict(selected, available=available)
    result = _simulate(chain, context, selected, float(capital), float(fee_bps))
    snapshot = {"request": request, "result": result, "inputSnapshot": {
        "entryBar": dict(vars(context["entryBar"])), "expiry": expiry,
        "optionPrices": {leg["contract"]: context["prices"][leg["contract"]] for leg in selected["legs"]},
        "contractCount": len(chain["contracts"]),
    }}
    provenance = {"sources": result["sources"], "inputSnapshotSha256": result["inputSnapshotSha256"],
                  "dataCutoffExclusive": result["endExclusive"]}
    try:
        return _retain_backtest(project_id, deck_id, card_id, card, execution, key,
                                [chain["symbol"]], request, result, snapshot, provenance, str(uuid4()))
    except psycopg.Error:
        return {**result, "producerCardId": card_id, "cardRevisionId": str(card["current_revision_id"]),
                "sourceExecution": execution,
                "persistence": {"status": "unconfirmed", "reason": "Option simulation done; retention not confirmed."}}
