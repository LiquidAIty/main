# Entity: Trading
# Relationship: Compares observed holdings and current-run or explicitly archived proposals on shared historical market shocks.

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from math import ceil, isfinite
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from psycopg.rows import dict_row

from app.python_models.alpaca_market_data import AlpacaInstrumentRef, get_historical_bars
from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import QuantCalculationError, TradingBoundaryError
from app.python_models.trading_evidence import identity, require_evidence_card
from app.python_models.trading_forecast import _bar_windows, _timestamp, _valid_bar
from app.python_models.trading_jobs import read_portfolio_context
from app.python_models.trading_option_scenarios import ScenarioLeg, _modeled_option, _units
from app.python_models.trading_option_quotes import read_option_review
from app.python_models.trading_portfolio_plans import _exact_plan, _review_for_plan
from app.python_models.trading_proposals import analysis_entry_prices, analysis_proposal, economics


HORIZONS = (5, 10, 20)
NY = ZoneInfo("America/New_York")


def _quant_reader(cursor, project, deck, card):
    role = require_evidence_card(cursor, project, deck, card, "trading.read_evidence")
    if role["runtime_profile"] != "quant-analyst":
        raise TradingBoundaryError("portfolio_risk_requires_saved_quant")


def _proposals(cursor, project, deck, proposal_ids=None):
    cursor.execute("""SELECT p.proposal_id,p.card_id,p.proposal,p.created_at,r.title AS author
        FROM ag_catalog.trading_proposals p
        JOIN ag_catalog.agent_card_revisions r ON r.revision_id=p.card_revision_id
        WHERE p.project_id=%s AND p.deck_id=%s AND p.original_proposal_id IS NULL
          AND (%s::uuid[] IS NULL OR p.proposal_id=ANY(%s::uuid[]))
        ORDER BY p.created_at DESC,p.proposal_id DESC LIMIT 20""", (project, deck, proposal_ids, proposal_ids))
    return cursor.fetchall()


def list_risk_proposals(project, deck, card):
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _quant_reader(cursor, project, deck, card)
        return [{"proposalId": str(row["proposal_id"]), "cardId": row["card_id"], "author": row["author"],
                 "symbol": row["proposal"]["underlying"], "type": row["proposal"]["asset_class"],
                 "side": row["proposal"]["side"], "createdAt": row["created_at"].isoformat()}
                for row in _proposals(cursor, project, deck)]


def _history(symbol, start, cutoff, expected):
    result = get_historical_bars(AlpacaInstrumentRef(symbol=symbol), "1Day",
        start=start.isoformat(), end=cutoff.isoformat(), limit=1000, feed="iex")
    if result.status != "available" or result.truncated or result.diagnostics:
        raise TradingBoundaryError(f"portfolio_risk_history_unavailable:{symbol}")
    bars = [asdict(bar) for bar in result.bars]
    completed = {stamp: row for row in bars if (stamp := _timestamp(row["timestamp"])) in expected}
    timestamps = [_timestamp(row["timestamp"]) for row in bars]
    if (len(set(timestamps)) != len(timestamps) or set(completed) != set(expected)
            or any(not _valid_bar(row) for row in completed.values())):
        raise TradingBoundaryError(f"portfolio_risk_calendar_or_bar_mismatch:{symbol}")
    return np.array([completed[stamp]["close"] for stamp in expected]), {
        "symbol": symbol, "source": result.provider, "feed": result.feed, "retrievedAt": result.fetchedAt,
    }


def _joint_shocks(prices, horizon, valuation_sessions=None):
    """Calendar-aligned, non-overlapping returns with the newest hindcast ending at the cutoff."""
    ends = np.arange(len(prices) - 1, horizon - 1, -horizon)[::-1]
    starts = ends - horizon
    valuation_ends = ends if valuation_sessions is None else starts + valuation_sessions
    return prices[valuation_ends] / prices[starts] - 1


def _summaries(series):
    modeled = [row["values"] for row in series if "values" in row]
    all_values = np.concatenate(modeled)
    minimum, maximum = min(0., float(all_values.min())), max(0., float(all_values.max()))
    if minimum == maximum:
        minimum, maximum = -1., 1.
    edges = np.linspace(minimum, maximum, 25)
    for row in series:
        if "values" not in row:
            continue
        values = row.pop("values")
        tail_size = max(1, ceil(len(values) * .05))
        row.update(bins=np.histogram(values, bins=edges)[0].tolist(), samples=len(values),
                   expectedPnlUsd=float(values.mean()), downside5Usd=float(np.quantile(values, .05)),
                   tailMeanUsd=float(np.sort(values)[:tail_size].mean()),
                   historicalLossFraction=float(np.mean(values < 0)))
    return edges.tolist()


def _proposal_terms(cursor, project, deck, row, reference_id, proposed_entry_price, *, current):
    proposal = analysis_proposal(row["proposal"], reference_id, proposed_entry_price)
    if proposal.market.upper() != "US":
        raise TradingBoundaryError("A US instrument is required.")
    terms = economics(proposal)
    reference = None
    if proposal.asset_class == "option":
        if proposal.quoteSnapshot:
            reference = read_option_review(project, deck, row["card_id"], proposal.quoteSnapshot)
        elif proposal.portfolioPlan:
            link = proposal.portfolioPlan.model_dump(mode="json")
            plan, _ = _exact_plan(cursor, project, deck, link)
            reference = _review_for_plan(project, deck, link["portfolioCardId"], plan["draft"])
        if not reference or reference["symbol"] != proposal.underlying:
            raise TradingBoundaryError("The option proposal needs matching saved contract legs and observed quotes.")
        if not any(leg["contract"] == proposal.instrument_identifier for leg in reference["legs"]):
            raise TradingBoundaryError("The proposal contract was absent from the saved option legs.")
    elif (proposal.asset_class != "equity" or proposal.underlying != proposal.instrument_identifier
          or terms["entry_price"] is None):
        raise TradingBoundaryError("The equity proposal needs a matching instrument and an entry price.")
    return proposal, terms, reference


def _proposal_pnl(loaded, shock, spot, target, *, gross=False):
    proposal, terms, option = loaded
    cost = 0 if gross else (proposal.round_trip_cost if option else terms["cost_assumption"])
    prices = spot * (1 + shock)
    if option:
        expiry = datetime.fromisoformat(option["expiry"]).date()
        days = (expiry - target.date()).days
        if days < 0:
            raise ValueError("This horizon extends past expiration.")
        assumptions = option["assumptions"]
        legs = [ScenarioLeg(**{key: row[key] for key in
            ("right", "side", "strike", "quantity", "multiplier", "premium", "style", "volatility", "contract")})
            for row in option["legs"]]
        if days and (assumptions["rate"] is None or assumptions["dividendYield"] is None
                     or any(leg.volatility is None or leg.style is None for leg in legs)):
            raise ValueError("Pre-expiry pricing needs saved IV, exercise style, rate, and dividend yield.")
        premium = sum(leg.premium * _units(leg) for leg in legs)
        values = np.array([sum(_modeled_option(leg, float(price), days, assumptions["rate"],
                            assumptions["dividendYield"]) * _units(leg) for leg in legs) - premium - cost
                           for price in prices])
        return values, sum(leg.premium * abs(_units(leg)) for leg in legs) + cost
    quantity = proposal.quantity * (1 if proposal.side == "long" else -1)
    entry = terms["entry_price"]
    if terms["entry_price_basis"] == "proposed_limit":
        prices = entry * (1 + shock)
    return quantity * (prices - entry) - cost, abs(quantity * entry) + cost


def portfolio_risk(project, deck, card, portfolio_card, proposal_ids, *,
                   proposed_entry_prices=None):
    ids = [identity(value) for value in proposal_ids]
    if len(ids) > 2 or len(set(ids)) != len(ids):
        raise TradingBoundaryError("portfolio_risk_requires_at_most_two_distinct_proposals")
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        _quant_reader(cursor, project, deck, card)
        rows = {str(row["proposal_id"]): row for row in _proposals(cursor, project, deck, ids)} if ids else {}
        if set(ids) - set(rows):
            raise QuantCalculationError("portfolio_risk_proposal_reference_unresolved", {"proposalIds": ids},
                                        "Select two retained proposal IDs.")
        if len(rows) != len(ids) or len({row["card_id"] for row in rows.values()}) != len(ids):
            raise TradingBoundaryError("portfolio_risk_requires_independently_authored_project_proposals")
        entries = analysis_entry_prices(proposed_entry_prices, ids)
        proposals = []
        for key in ids:
            row = rows[key]
            item = {"id": key, "label": f'{row["author"]} · {row["proposal"]["underlying"]}'}
            try:
                loaded = _proposal_terms(cursor, project, deck, row, key, entries.get(key))
            except TradingBoundaryError as error:
                proposals.append((item | {"reason": str(error)}, None))
            else:
                terms = loaded[1]
                item.update(entryPrice=terms["entry_price"], entryPriceBasis=terms["entry_price_basis"],
                            entryQuoteObservedAt=terms["entry_quote_observed_at"])
                proposals.append((item, loaded))

    gross = any(loaded and loaded[1]["cost_assumption"] is None for _, loaded in proposals)
    account = read_portfolio_context(project_id=project, deck_id=deck, card_id=portfolio_card, include_broker_state=True)
    if account["connection"]["status"] != "available" or account["allocation"]["portfolioValueUsd"] is None:
        raise TradingBoundaryError("portfolio_risk_broker_holdings_unavailable")
    holdings = []
    for holding in account["positions"]:
        price, quantity = holding["currentPrice"], holding["quantity"]
        if (holding["assetClass"] != "us_equity" or holding["side"] not in {"long", "short"}
                or price is None or quantity is None or price <= 0 or not isfinite(price * quantity)):
            raise TradingBoundaryError("portfolio_risk_holding_cannot_be_modeled:" + holding["symbol"])
        holdings.append((holding["symbol"], price * abs(quantity) * (1 if holding["side"] == "long" else -1)))
    names = sorted({symbol for symbol, _ in holdings} |
                   {loaded[0].underlying for _, loaded in proposals if loaded})
    now = _timestamp(datetime.now(timezone.utc).isoformat())
    start = now.tz_convert(NY).normalize() - pd.DateOffset(days=380)
    start = start.tz_convert("UTC")
    windows = _bar_windows(start, now + pd.Timedelta(days=60), "1Day")
    observed = [(label, end) for label, end in windows if end <= now]
    expected = [label for label, _ in observed]
    future = [end for _, end in windows if end > now]
    if len(expected) < 201 or len(future) < max(HORIZONS):
        raise TradingBoundaryError("portfolio_risk_calendar_coverage_insufficient")
    frames, sources, missing = {}, [], {}
    held_symbols = {symbol for symbol, _ in holdings}
    with ThreadPoolExecutor(max_workers=4) as pool:
        loads = {symbol: pool.submit(_history, symbol, start, now, expected) for symbol in names}
        for symbol, load in loads.items():
            try:
                frames[symbol], source = load.result()
            except TradingBoundaryError as error:
                if symbol in held_symbols:
                    raise
                if current:
                    raise QuantCalculationError(str(error), {"symbol": symbol, "cutoff": now.isoformat()},
                                                "Restore completed historical bars through the shared cutoff and retry.") from error
                missing[symbol] = str(error)
            else:
                sources.append(source)
    slices = []
    for horizon in HORIZONS:
        target = future[horizon - 1].tz_convert(NY)
        shocks = {symbol: _joint_shocks(prices, horizon) for symbol, prices in frames.items()}
        base = np.zeros((len(expected) - 1) // horizon)
        for symbol, exposure in holdings:
            base += exposure * shocks[symbol]
        series = [{"id": "current", "label": "Current portfolio",
                   "exposureUsd": sum(abs(exposure) for _, exposure in holdings), "values": base}]
        increments = []
        for item, loaded in proposals:
            if not loaded:
                series.append(dict(item))
                continue
            symbol = loaded[0].underlying
            if symbol in missing:
                series.append(item | {"reason": missing[symbol]})
                continue
            try:
                proposal, _, option = loaded
                exit_date = proposal.horizon_end.astimezone(NY).date()
                if option:
                    exit_date = min(exit_date, datetime.fromisoformat(option["expiry"]).date())
                valuation_sessions = sum(end.tz_convert(NY).date() <= exit_date for end in future[:horizon])
                if not valuation_sessions:
                    raise ValueError("No modeled exchange close falls within the proposed holding horizon.")
                valuation_at = future[valuation_sessions - 1].tz_convert(NY)
                proposal_shocks = (shocks[symbol] if valuation_sessions == horizon else
                                   _joint_shocks(frames[symbol], horizon, valuation_sessions))
                increment, exposure = _proposal_pnl(loaded, proposal_shocks, frames[symbol][-1], valuation_at, gross=gross)
            except ValueError as error:
                if current:
                    raise QuantCalculationError(str(error), {"contributionId": item["id"], "horizonSessions": horizon},
                                                "Supply pricing assumptions valid for the requested horizon.") from error
                series.append(item | {"reason": str(error)})
            else:
                increments.append((increment, exposure))
                series.append(item | {"values": base + increment, "exposureUsd": series[0]["exposureUsd"] + exposure,
                                      "valuationAt": valuation_at.isoformat(), "valuationSessions": valuation_sessions})
        if len(increments) == 2:
            series.append({"id": "combined", "label": "Portfolio + both",
                           "values": base + increments[0][0] + increments[1][0],
                           "exposureUsd": series[0]["exposureUsd"] + sum(exposure for _, exposure in increments)})
        slices.append({"sessions": horizon, "date": target.date().isoformat(), "edges": _summaries(series),
                       "series": series})
    capital = {key: account["allocation"].get(key) for key in
               ("portfolioValueUsd", "availableUnreservedCashUsd", "reservedCapitalUsd", "minimumLiquidReserveUsd", "policy")}
    return {"status": "available", "model": "joint-historical-windows.v1", "probabilityCalibrated": False,
            "pnlBasis": "gross_before_costs" if gross else "including_supplied_costs",
            "capital": capital, "positionSymbols": [symbol for symbol, _ in holdings],
            "workingOrderSymbols": sorted({order["symbol"] for order in account.get("workingOrders") or [] if order.get("symbol")}),
            "portfolioObservedAt": account["observedAt"], "dataCutoff": observed[-1][1].isoformat(),
            "firstSession": expected[0].tz_convert(NY).date().isoformat(), "sources": sources, "horizons": slices,
            "assumptions": ["Equal-weight, non-overlapping historical shocks on the same exchange dates.",
                "Raw IEX bars, fixed saved option IV, cash yield zero. Pending orders are excluded.",
                "Some costs are unknown. All scenarios are shown before costs." if gross else
                "Proposal scenarios include supplied costs.",
                "A proposed limit is a conditional fill assumption; historical shocks are applied from that limit.",
                "Reference exposure uses gross stock values and gross option premiums, before broker margin.",
                "Proposals ending within a scenario window use the corresponding earlier close on the same historical path. Their P&L is carried to the window end without interest. Existing positions are held and intervening fills or stops are ignored."],
            "executionAuthorized": False}
