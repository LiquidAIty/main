"""Trading state and decision Python tool handlers and definitions."""
# Entity: Trading
# Relationship: Publishes separately grantable Trading proposals, comparisons and work products alongside existing LumiBot and forecast tools without broker order execution.

from __future__ import annotations

import asyncio
from typing import Any

from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_forecast import forecast_market_bars
from app.python_models.trading_backtest import CARD_BACKTEST_BOTS, trading_list_bots, trading_backtest, trading_get_backtest
from app.python_models import trading_evidence
from app.python_models.trading_proposals import TradeProposal
from app.python_models.trading_lumibot_tools import research_definitions


async def _evidence_call(function, arguments):
    try:
        return await asyncio.to_thread(function, **arguments)
    except TradingBoundaryError as error:
        raise ApplicationToolError(str(error)) from None


async def trading_record_proposal_tool(proposal, idempotencyKey, *, projectId, deckId, _callerCardId, _sourceExecution):
    return await _evidence_call(trading_evidence.record_proposal, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, proposal=proposal, idempotency_key=idempotencyKey))


async def trading_invert_proposal_tool(proposalId, alternative=None, *, projectId, deckId, _callerCardId, _sourceExecution):
    return await _evidence_call(trading_evidence.invert_proposal, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, proposal_id=proposalId, alternative=alternative))


async def trading_record_assessment_tool(candidateId, kind, proposalIds, content, idempotencyKey, portfolioPlan=None,
                                         *, projectId, deckId, _callerCardId, _sourceExecution):
    return await _evidence_call(trading_evidence.record_assessment, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, candidate_id=candidateId, kind=kind,
        proposal_ids=proposalIds, content=content, idempotency_key=idempotencyKey, portfolio_plan=portfolioPlan))


async def trading_read_evidence_tool(proposalId=None, decisionId=None, assessmentId=None, jobId=None, forecastId=None,
                                     candidateId=None, underlying=None,
                                     assetClass=None, limit=50, offset=0, forecastView='full', workbenchRunId=None, countContext=None,
                                     quoteSnapshot=None, portfolioPlan=None, closedTradeId=None, eventMarket=None, candidateBookId=None,
                                     *, projectId, deckId, _callerCardId):
    return await _evidence_call(trading_evidence.read_evidence, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, proposal_id=proposalId, decision_id=decisionId, assessment_id=assessmentId,
        job_id=jobId, forecast_id=forecastId, candidate_id=candidateId,
        underlying=underlying, asset_class=assetClass, limit=limit, offset=offset, forecast_view=forecastView,
        workbench_run_id=workbenchRunId, count_context=countContext, quote_snapshot=quoteSnapshot,
        portfolio_plan=portfolioPlan, closed_trade_id=closedTradeId, event_market=eventMarket, candidate_book_id=candidateBookId))


async def trading_read_closed_trade_tool(closedTradeId=None, *, projectId, deckId, _callerCardId):
    return await _evidence_call(trading_evidence.read_paper_closures, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, closed_trade_id=closedTradeId))


async def trading_event_markets_tool(query=None, marketSlug=None, *, projectId, deckId, _callerCardId):
    from app.python_models.prediction_market_evidence import read_event_markets
    return await _evidence_call(read_event_markets, {"query": query, "market_slug": marketSlug})


async def trading_calibrain_evaluate_tool(forecastIds, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.calibrain_evidence import evaluate_forecasts
    return await _evidence_call(evaluate_forecasts, {
        "project_id": projectId, "deck_id": deckId, "card_id": _callerCardId,
        "execution": _sourceExecution, "forecast_ids": forecastIds,
    })


async def trading_execute_selection_tool(selectionId, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_paper_orders import execute_quant_selection
    return await _evidence_call(execute_quant_selection, dict(project=projectId, deck=deckId, card=_callerCardId,
        selection_id=selectionId, execution=_sourceExecution))


async def trading_compare_proposals_tool(originalId, opposingId, underlyingPrices, portfolioCardId=None,
                                         allocationLane=None, alternativeUnderlyingPrices=None, *, projectId, deckId, _callerCardId):
    return await _evidence_call(trading_evidence.compare_scenarios, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, original_id=originalId, opposing_id=opposingId, underlying_prices=underlyingPrices,
        portfolio_card_id=portfolioCardId, allocation_lane=allocationLane, alternative_prices=alternativeUnderlyingPrices))


async def trading_observe_proposals_tool(originalId, opposingId, idempotencyKey, *, projectId, deckId, _callerCardId, _sourceExecution):
    return await _evidence_call(trading_evidence.observe_proposals, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, original_id=originalId,
        opposing_id=opposingId, idempotency_key=idempotencyKey))


async def portfolio_optimize_tool(portfolioCardId, symbols, allocationLanes, start, end,
                                  maximumTurnoverPercent, costBps, idempotencyKey,
                                  *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_statistics import optimize_portfolio
    return await _evidence_call(optimize_portfolio, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, portfolio_card_id=portfolioCardId,
        symbols=symbols, allocation_lanes=allocationLanes, start=start, end=end,
        maximum_turnover_percent=maximumTurnoverPercent, cost_bps=costBps, idempotency_key=idempotencyKey))


async def portfolio_risk_tool(portfolioCardId, proposalIds=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_portfolio_risk import portfolio_risk
    return await _evidence_call(portfolio_risk, dict(project=projectId, deck=deckId, card=_callerCardId,
        portfolio_card=portfolioCardId, proposal_ids=proposalIds or []))


def _evidence_definitions():
    proposal = TradeProposal.model_json_schema()
    nested = proposal.pop("$defs", {})
    uuid = {"type": "string", "format": "uuid"}
    ids = {"type": "array", "items": uuid, "maxItems": 8, "uniqueItems": True}
    key = {"type": "string", "minLength": 1, "maxLength": 160}
    text = {"type": "string", "minLength": 1, "maxLength": 12000}
    event_market = {"query": key, "marketSlug": {"type": "string", "minLength": 1, "maxLength": 220}}
    definitions = [
        ("record_proposal", trading_record_proposal_tool, False,
         "Persist one independently authored Designer or Hedger proposal with saved Card and Hermes provenance. Set analystForecastId to the exact fundamental screen and underlying to the candidate examined. Use the same candidateId and horizon for related alternatives. Supplied quotes retain their sources. Never allocates capital or submits orders.",
         {"proposal": proposal, "idempotencyKey": key}, ["proposal", "idempotencyKey"]),
        ("invert_proposal", trading_invert_proposal_tool, False,
         "Read an exact saved original and persist its mechanical counterparty, separately from an optional supplied defined-risk opposing strategy. Reuses exact terms/cutoff; never invents quotes or borrow. Missing/unsafe terms remain visible. The Contrarian must independently assess this result, not claim the copied original thesis as its own.",
         {"proposalId": uuid, "alternative": proposal}, ["proposalId"]),
        ("record_assessment", trading_record_assessment_tool, False,
         "Retain one specialist work product. Quant can include portfolioPlan.selection with RECOMMEND, the exact plan revision, scored proposal, quantity, exposure, and named benchmark. The result stores a numeric net-edge-per-downside score. Resolve current prices and costs before selection. Only the saved Trader can execute a selected plan through trading.execute_selection.",
         {"candidateId": key, "kind": {"type": "string", "enum": ["opportunity", "research", "contrarian", "quant_initial", "quant_comparison"]},
          "proposalIds": ids, "content": {"type": "object", "properties": {"summary": text, "uncertainty": text,
              "recommendation": text, "evidence_references": {"type": "array", "maxItems": 64, "items": {"type": "object"}}},
              "required": ["summary", "uncertainty", "recommendation", "evidence_references"], "additionalProperties": False},
          "idempotencyKey": key,
          "portfolioPlan": {"type": "object", "properties": {"portfolioCardId": key, "planId": uuid,
            "expectedRevision": {"type":"integer","minimum":1}, "rank": {"type":"integer","minimum":1,"maximum":100},
            "quantity": {"type":"number","exclusiveMinimum":0,"maximum":1e6},
            "exposureUsd": {"type":"number","exclusiveMinimum":0,"maximum":1e8},
            "selection": {"type": "object", "properties": {
                "proposalId": uuid, "baseline": {"type": "string", "minLength": 1, "maxLength": 120},
                "expectedNetUsd": {"type": "number", "minimum": -1e8, "maximum": 1e8},
                "baselineNetUsd": {"type": "number", "minimum": -1e8, "maximum": 1e8},
                "maximumLossUsd": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e8},
                "limitPrice": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e8},
            }, "required": ["proposalId", "baseline", "expectedNetUsd", "baselineNetUsd", "maximumLossUsd", "limitPrice"],
                "additionalProperties": False},
            "comparedWith": {"type":"array","minItems":1,"maxItems":8,"uniqueItems":True,"items":key}},
            "required": ["portfolioCardId", "planId", "expectedRevision"], "additionalProperties": False}},
          ["candidateId", "kind", "proposalIds", "content", "idempotencyKey"]),
        ("read_evidence", trading_read_evidence_tool, True,
         "Read existing Project/deck evidence by one proposalId, decisionId, jobId, assessmentId, forecastId or workbenchRunId, or search by candidateId/underlying. "
         "Use candidateBookId with limit and offset for Analyst's ranked fundamental picks, cutoff, model, and source references. "
         "Use the assessmentId from a scored Quant selection to reopen its compact executable terms. "
         "Use quoteSnapshot by itself to open the exact Options picker review code and read its frozen leg quotes and payoff. Do not substitute a market refresh. "
         "Use portfolioPlan={} to discover saved Portfolio drafts. Use its portfolioCardId and planId to read exact leg quotes and size comparisons. Options sizing and Portfolio draft or sleeve budgets are advisory. Add paperRevision to read that revision's actual broker receipts and before-fee result. "
         "Use closedTradeId for an actual broker-paper closure. Use eventMarket with a marketSlug to independently reopen Predictor's exact public event reference. Use countContext to read qualified Count for a completed cutoff without running a forecast. Producer identity remains intact.",
         {"proposalId": uuid, "decisionId": uuid, "assessmentId": uuid, "jobId": uuid, "forecastId": uuid, "workbenchRunId": uuid,
          "candidateBookId": uuid,
          "closedTradeId": uuid,
          "eventMarket": {"type": "object", "properties": event_market, "additionalProperties": False},
          "quoteSnapshot": {"type": "string", "minLength": 1, "maxLength": 6500},
          "portfolioPlan": {"type": "object", "properties": {"portfolioCardId": key, "planId": uuid,
                             "paperRevision": {"type": "integer", "minimum": 1}},
                            "additionalProperties": False},
          "countContext": {"type":"object","properties":{"symbol":key,"timeframe":key,
                           "horizon":{"type":"integer","minimum":1,"maximum":64},"cutoff":{"type":"string","format":"date-time"},
                           "setup":{"type":"object"}},"required":["symbol","timeframe","horizon","cutoff"],"additionalProperties":False},
          "forecastView": {"type": "string", "enum": ["full", "counts"], "default": "full"},
          "candidateId": key,
          "underlying": {"type": "string", "minLength": 1, "maxLength": 80},
          "assetClass": {"type": "string", "enum": ["equity", "option", "future", "forex", "crypto", "prediction_market"]},
          "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
          "offset": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0}}, []),
        ("read_closed_trade", trading_read_closed_trade_tool, True,
         "Read one broker-paper closed trade or the ten latest closed trades in this Project. Includes real fills, actual broker IDs, before-fee result, and Count inputs if recorded. Use a closedTradeId as evidence for a learning review. No fixture or historical simulation is returned.",
         {"closedTradeId": uuid}, []),
        ("event_markets", trading_event_markets_tool, True,
         "Find public Polymarket event markets by query, or read one exact marketSlug. Results are indicative context with resolution rules and sources. Compare to independent evidence. No account, wagering, or order operations.",
         event_market, []),
        ("compare_proposals", trading_compare_proposals_tool, True,
         "Calculate hypothetical payoff for two retained proposals. For Designer and Hedger proposals on different underlyings, provide one alternativeUnderlyingPrices value for each underlyingPrices value. Supply portfolioCardId and allocationLane together for existing Portfolio and cash context. Options are evaluated at expiration only. No orders or capital changes.",
         {"originalId": uuid, "opposingId": uuid, "underlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
             "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "alternativeUnderlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
              "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "portfolioCardId": key, "allocationLane": {"type": "string", "enum": [
              "options", "day_trading", "swing_trading", "microcaps", "core", "defensive", "crypto", "prediction_markets"]}},
         ["originalId", "opposingId", "underlyingPrices"]),
        ("observe_proposals", trading_observe_proposals_tool, False,
         "After a retained pair's horizon, fetch the exact subsequent completed US-equity daily IEX bar and retain a SHADOW comparison with actual provider data and execution provenance. Not actual/paper fills, portfolio earnings or a strategy backtest. Missing observations remain incomplete; options return unavailable rather than inferred profit. Reuse the key for exact retry.",
         {"originalId": uuid, "opposingId": uuid, "idempotencyKey": key}, ["originalId", "opposingId", "idempotencyKey"]),
    ]
    return [OperationDefinition(canonical_id=f"trading.{name}", title=name.replace("_", " ").capitalize(),
        description=description, parameters_schema={"type": "object", "properties": properties,
        "required": required, "additionalProperties": False, **({"$defs": nested} if name in {"record_proposal", "invert_proposal"} else {})},
        output_schema={"type": "object"}, handler=handler, available=True, publishers=frozenset({"internal-plugin"}),
        access="read" if read else "write", namespace="trading", grant_eligible=True, external_source_id="python_runtime",
        dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"} | (set() if read else {"_sourceExecution"})),
        annotations=_annotations(read_only=read, destructive=False, idempotent=True, open_world=False))
        for name, handler, read, description, properties, required in definitions]

async def trading_get_state_tool(
    *, projectId: str, deckId: str, _callerCardId: str,
) -> dict[str, Any]:
    from app.python_models.trading_jobs import read_trading_state

    return await asyncio.to_thread(
        read_trading_state,
        project_id=projectId,
        deck_id=deckId,
        card_id=_callerCardId,
    )


def _annotations(
    *, read_only: bool, destructive: bool, idempotent: bool, open_world: bool,
) -> dict[str, bool]:
    return {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }
def trading_tool_operation_definitions() -> list[OperationDefinition]:
    internal = frozenset({"internal-plugin"})
    read_closed = _annotations(
        read_only=True, destructive=False, idempotent=True, open_world=False,
    )
    write_closed = _annotations(
        read_only=False, destructive=False, idempotent=True, open_world=False,
    )
    return [
        *_evidence_definitions(),
        *research_definitions(),
        OperationDefinition(
            canonical_id="trading.execute_selection", title="Submit Quant's selected plan in paper",
            description="Submit the exact scored and sized Quant selection, after verifying current terms with Alpaca. "
                        "Use only an authorized paper plan. Returns the actual broker order receipt. "
                        "An exact retry reopens the same order.",
            parameters_schema={"type": "object", "properties": {"selectionId": {"type": "string", "format": "uuid"}},
                               "required": ["selectionId"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_execute_selection_tool,
            available=True, publishers=internal, access="write", namespace="trading", grant_eligible=True,
            grant_profiles=frozenset({"trading"}), external_source_id="python_runtime", annotations={
                "readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
        ),
        OperationDefinition(
            canonical_id="trading.calibrain_evaluate", title="Evaluate saved forecasts with upstream Calibrain",
            description="Run the pinned Calibrain repository's original question validation, independent-window "
                        "selection, calibration fit and multiclass metrics on one bounded set of saved, labeled "
                        "Jev Workbench forecast IDs. The diagnostic receipt is readable by forecastId. No orders "
                        "or Count qualification are performed.",
            parameters_schema={"type": "object", "properties": {"forecastIds": {
                "type": "array", "minItems": 2, "maxItems": 60, "uniqueItems": True,
                "items": {"type": "string", "format": "uuid"},
            }}, "required": ["forecastIds"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_calibrain_evaluate_tool,
            available=True, publishers=internal, access="write", namespace="trading",
            grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            annotations=write_closed,
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
        ),
        OperationDefinition(
            canonical_id="portfolio.risk_distribution", title="Compare portfolio risk across shared scenarios",
            description="Use observed holdings and up to two independently saved proposals. Returns 5-, 10-, and 20-session "
                        "historical shock distributions, sample counts, downside and assumptions. Excludes pending orders "
                        "and does not estimate calibrated probabilities or authorize execution.",
            parameters_schema={"type": "object", "properties": {
                "portfolioCardId": {"type": "string", "minLength": 1, "maxLength": 160},
                "proposalIds": {"type": "array", "maxItems": 2, "uniqueItems": True,
                                "items": {"type": "string", "format": "uuid"}},
            }, "required": ["portfolioCardId"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=portfolio_risk_tool,
            available=True, publishers=internal, access="read", namespace="portfolio",
            grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            annotations=_annotations(read_only=True, destructive=False, idempotent=True, open_world=True),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="portfolio.optimize", title="Compare classical portfolio allocation",
            description="Retain a bounded long-only minimum-variance comparison against actual same-Project holdings, WAIT and cash. Uses 1–5 US stocks/ETFs and 90–366 historical days (end exclusive), exact calendar-aligned raw IEX bars, saved category/position limits and explicit assumed costs/turnover. Requires the complete stock portfolio and saved allocation policy; never substitutes option premiums for stock returns or drops unsupported holdings. Produces an attributed assessment receipt, not allocation changes or orders.",
            parameters_schema={"type": "object", "properties": {
                "portfolioCardId": {"type": "string", "minLength": 1},
                "symbols": {"type": "array", "minItems": 1, "maxItems": 5, "uniqueItems": True, "items": {"type": "string", "minLength": 1}},
                "allocationLanes": {"type": "object", "minProperties": 1, "maxProperties": 5, "additionalProperties": {
                    "type": "string", "enum": ["day_trading", "swing_trading", "microcaps", "core", "defensive"]}},
                "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
                "maximumTurnoverPercent": {"type": "number", "minimum": 0, "maximum": 100},
                "costBps": {"type": "number", "minimum": 0, "maximum": 1000},
                "idempotencyKey": {"type": "string", "minLength": 1, "maxLength": 120},
            }, "required": ["portfolioCardId", "symbols", "allocationLanes", "start", "end", "maximumTurnoverPercent", "costBps", "idempotencyKey"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=portfolio_optimize_tool, available=True,
            publishers=internal, access="write", namespace="trading", grant_eligible=True,
            external_source_id="python_runtime", dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=True, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.list_bots", title="Read available LumiBot strategies",
            description="Inspect the installed, supported LumiBot strategy examples and their exact rules and limits. Does not run a bot or submit orders.",
            parameters_schema={"type": "object", "properties": {}, "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_list_bots, available=True, publishers=internal,
            access="read", namespace="trading", grant_eligible=True, external_source_id="python_runtime", annotations=read_closed,
        ),
        OperationDefinition(
            canonical_id="trading.backtest", title="Backtest a LumiBot strategy",
            description="Run one installed LumiBot example on validated historical US stock/ETF daily Alpaca IEX bars. "
                        "Historical simulation only: no broker connection or orders. Explicit 7-366 day dates, end exclusive. "
                        "Persists the completed result and input snapshot in Trading with actual producing Card/Hermes references. "
                        "Returns a backtestId, native metrics, equity and actual data/cost assumptions; not proof of profitable execution. "
                        "Inspect trading.list_bots before choosing a bot. No background queue or arbitrary code.",
            parameters_schema={"type": "object", "properties": {
                "bot": {"type": "string", "enum": list(CARD_BACKTEST_BOTS)},
                "symbols": {"type": "array", "minItems": 1, "maxItems": 5, "uniqueItems": True,
                            "items": {"type": "string", "minLength": 1}},
                "start": {"type": "string", "format": "date"}, "end": {"type": "string", "format": "date"},
                "capital": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000000},
                "fee_bps": {"type": "number", "minimum": 0, "maximum": 1000, "default": 0},
                "slippage_per_share": {"type": "number", "const": 0, "default": 0},
            }, "required": ["bot", "symbols", "start", "end", "capital"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_backtest, available=True, publishers=internal,
            access="write", namespace="trading", grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId", "_sourceExecution"}),
            annotations=_annotations(read_only=False, destructive=False, idempotent=False, open_world=True),
        ),
        OperationDefinition(
            canonical_id="trading.get_backtest", title="Read a saved backtest",
            description="Read one exact completed Trading backtest in this Project/deck, preserving its producing Card, native execution references, data cutoff, costs, assumptions and actual results. This does not rerun a strategy or submit an order.",
            parameters_schema={"type": "object", "properties": {
                "backtestId": {"type": "string", "format": "uuid"},
            }, "required": ["backtestId"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=trading_get_backtest,
            available=True, publishers=internal, access="read", namespace="trading", grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}),
            external_source_id="python_runtime", annotations=read_closed,
            dispatcher_context_arguments=frozenset({"projectId", "deckId"}),
        ),
        OperationDefinition(
            canonical_id="trading.get_state",
            title="Read paper trading state",
            description=(
                "Read this authenticated Trading Card's current broker positions and account observations, "
                "portfolio allocation policy, actual broker orders, and recorded trade receipts."
            ),
            parameters_schema={"type": "object", "properties": {}, "required": []},
            output_schema={"type": "object"},
            handler=trading_get_state_tool,
            available=True,
            publishers=internal,
            access="read",
            namespace="python",
            grant_eligible=True,
            external_source_id="python_runtime",
            annotations=read_closed,
            dispatcher_context_arguments=frozenset({
                "projectId", "deckId", "_callerCardId",
            }),
        ),
        OperationDefinition(
            canonical_id="forecast_market_bars",
            title="Run a market forecast or forecast backtest",
            description=(
                "Run one selected model use on completed observations with a fixed profile. Backtest uses the same "
                "model at an earlier origin and compares its native output with subsequent realized bars. "
                "Quant can share the retained forecastId with Trader through trading.read_evidence. "
                "An explicit end is a historical information cutoff with a timezone. For a bounded Jev scan use "
                "component=jev.relative, candidates and benchmark. Analyst passes the exact picks, forecast IDs and evidence references "
                "to Designer for the primary trade structure and the saved Hedger for comparison with a different Analyst pick. "
                "Use jev.continuation for trend outcomes or jev.barrier with optional exact lower and upper levels. "
                "For daily upstream stock research, Analyst can use jev.fundamental with a bounded candidate list and "
                "benchmark symbol. Quant and Trader can use jev.trade_setup for an observed setup or "
                "jev.position_review with an explicitly simulated position. Trader can also pass the exact filled paper plan."
            ),
            parameters_schema={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "minLength": 1},
                    "timeframe": {"type": "string", "enum": ["1Hour", "2Hour", "4Hour", "1Day", "1Week"]},
                    "end": {"type": ["string", "null"]},
                    "component": {"type": "string", "description": "Model use from the Forecast workbench catalogue."},
                    "operation": {"type": "string", "enum": ["current", "backtest"]},
                    "horizon": {"type": "integer", "minimum": 1, "maximum": 64},
                    "offset": {"type": "integer", "minimum": 1, "maximum": 24, "description": "Completed horizon windows before the anchor."},
                    "candidates": {"type": "array", "minItems": 2, "maxItems": 8, "items": {"type": "string"}},
                    "benchmark": {"type": "string"},
                    "levels": {"type": "object", "properties": {"lower": {"type": "number"}, "upper": {"type": "number"}},
                               "required": ["lower", "upper"], "additionalProperties": False},
                    "evidenceRefs": {"type": "object", "additionalProperties": {
                        "type": "array", "maxItems": 12, "items": {"type": "string", "maxLength": 350}}},
                    "simulatedPosition": {"type": "object", "properties": {
                        "entryDate": {"type": "string", "format": "date"},
                        **{name: {"type": "number", "exclusiveMinimum": 0} for name in
                           ("entryPrice", "anchorPrice", "stopPrice", "targetPrice")},
                    }, "required": ["entryDate", "entryPrice", "anchorPrice", "stopPrice", "targetPrice"],
                        "additionalProperties": False},
                    "paperPlan": {"type": "object", "properties": {
                        "planId": {"type": "string", "format": "uuid"},
                        "revision": {"type": "integer", "minimum": 1},
                    }, "required": ["planId", "revision"], "additionalProperties": False},
                },
                "required": ["symbol", "timeframe"],
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            handler=forecast_market_bars,
            available=True,
            publishers=internal,
            access="write",
            namespace="trading",
            grant_eligible=True,
            external_source_id="python_runtime",
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
            annotations={
                "readOnlyHint": False,
                "destructiveHint": False,
                "idempotentHint": False,
                "openWorldHint": True,
            },
        ),
    ]
