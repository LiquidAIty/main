"""Trading state and decision Python tool handlers and definitions."""
# Entity: Trading
# Relationship: Publishes current-run proposal handoffs, paper execution and independently retained Trading evidence.

from __future__ import annotations

import asyncio
from hashlib import sha256
from typing import Any

import psycopg

from app.application_tool_error import ApplicationToolError
from app.python_models.operation_definition import OperationDefinition
from app.python_models.trading_contract import TradingBoundaryError, quant_diagnostic
from app.python_models.trading_forecast import TradingForecastError, forecast_market_bars
from app.python_models.trading_backtest import CARD_BACKTEST_BOTS, trading_list_bots, trading_backtest, trading_get_backtest
from app.python_models import trading_evidence
from app.python_models.trading_run import RunProposal, SelectionTerms
from app.python_models.trading_lumibot_tools import research_definitions


async def _evidence_call(function, arguments):
    try:
        return await asyncio.to_thread(function, **arguments)
    except TradingBoundaryError as error:
        raise ApplicationToolError(str(error)) from None


def _signed_reference(primary, alternative):
    return {field: sha256(token.encode()).hexdigest() for field, token in
            (("primaryTokenSha256", primary), ("alternativeTokenSha256", alternative)) if isinstance(token, str)}


def _pair_reference(reference, pair):
    if pair:
        reference.update(workflowId=pair[0]["runId"], contributionIds=[p["contributionId"] for p in pair])


_ENTRY_PRICES_SCHEMA = {"type": "object", "maxProperties": 2,
                        "additionalProperties": {"type": "number", "exclusiveMinimum": 0, "maximum": 1e9},
                        "description": "Documented conditional equity entry limits keyed by exact contribution IDs."}


async def trading_forecast_tool(**arguments):
    try:
        result = await forecast_market_bars(**arguments)
    except (TradingBoundaryError, TradingForecastError, ApplicationToolError, OSError, psycopg.Error) as error:
        reference = {key: arguments[key] for key in ("component", "symbol", "timeframe", "horizon", "end", "workbenchRunId")
                     if key in arguments}
        return quant_diagnostic("forecast_market_bars", error, reference,
                                "Check the model and completed bars for this scope, then retry the forecast.")
    if result.get("kind") == "stock_discovery":
        eligible = set(result.get("fundamentalCandidates", ()))
        fields = ("symbol", "return20", "relative20", "relative5", "relativeVolume", "averageDollarVolume")
        candidates = []
        for row in result["candidates"]:
            if row["symbol"] in eligible or len(candidates) < 4:
                metrics = {"symbol": row["symbol"], **row["discovery"]}
                candidates.append({key: metrics[key] for key in fields})
        return {key: value for key, value in result.items() if key not in {"candidates", "shortlist"}} | {
            "candidates": candidates,
        }
    if result.get("kind") == "analyst_fundamental_screen":
        return {key: result[key] for key in ("status", "kind", "source", "forecastId", "candidateBookId", "benchmark",
                "cutoff", "asOf", "shortlist") if key in result} | {
            "candidates": [{key: row[key] for key in ("symbol", "status", "reason", "sector", "cik", "peerCount")
                            if key in row} for row in result["candidates"]],
        }
    return result


async def trading_prepare_proposal_tool(proposal, primaryToken=None, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_run import prepare_proposal
    return await _evidence_call(prepare_proposal, dict(project=projectId, deck=deckId,
        card=_callerCardId, execution=_sourceExecution, proposal=proposal, primary=primaryToken))


async def trading_prepare_selection_tool(primaryToken, alternativeToken, selection,
                                          *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_run import prepare_selection
    try:
        return await asyncio.to_thread(prepare_selection, project=projectId, deck=deckId, card=_callerCardId,
            execution=_sourceExecution, primary=primaryToken, alternative=alternativeToken, selection=selection)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        fields = ("choice", "quantity", "allocationUsd", "referencePrice", "workbenchRunId", "countContext")
        reference = {**_signed_reference(primaryToken, alternativeToken),
                     "selection": {key: selection[key] for key in fields if key in selection}}
        return quant_diagnostic("trading.prepare_selection", error, reference,
                                "Verify the signed pair, referenced evidence and selection terms before retrying.")


async def trading_read_evidence_tool(proposalId=None, decisionId=None, assessmentId=None, jobId=None, forecastId=None,
                                     candidateId=None, underlying=None,
                                     assetClass=None, limit=50, offset=0, forecastView='full', workbenchRunId=None, countContext=None,
                                     quoteSnapshot=None, closedTradeId=None, eventMarket=None, candidateBookId=None,
                                     latestCandidateBook=False,
                                     proposalToken=None, selectionToken=None,
                                     *, projectId, deckId, _callerCardId):
    inputs = dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, proposal_id=proposalId, decision_id=decisionId, assessment_id=assessmentId,
        job_id=jobId, forecast_id=forecastId, candidate_id=candidateId,
        underlying=underlying, asset_class=assetClass, limit=limit, offset=offset, forecast_view=forecastView,
        workbench_run_id=workbenchRunId, count_context=countContext, quote_snapshot=quoteSnapshot,
        closed_trade_id=closedTradeId, event_market=eventMarket, candidate_book_id=candidateBookId,
        latest_candidate_book=latestCandidateBook, proposal_token=proposalToken,
        selection_token=selectionToken, exact_only=True)
    if countContext is None:
        return await _evidence_call(trading_evidence.read_evidence, inputs)
    try:
        return await asyncio.to_thread(trading_evidence.read_evidence, **inputs)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic("trading.read_evidence", error, {"countContext": countContext},
                                "Use an exact completed cutoff and the saved Count settings, then retry.")


async def trading_read_closed_trade_tool(closedTradeId=None, *, projectId, deckId, _callerCardId):
    if not closedTradeId:
        raise ApplicationToolError("paper_closed_trade_id_required")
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


async def trading_execute_selection_tool(selectionToken, limitPrice, *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_paper_orders import execute_quant_selection
    return await _evidence_call(execute_quant_selection, dict(project=projectId, deck=deckId, card=_callerCardId,
        selection_token=selectionToken, execution=_sourceExecution, limit_price=limitPrice))


async def trading_read_execution_tool(executionId, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_paper_orders import read_portfolio_order
    return await _evidence_call(read_portfolio_order, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution_id=executionId))


async def trading_close_execution_tool(executionId, quantity, limitPrice, requestId, *, projectId, deckId, _callerCardId,
                                       _sourceExecution):
    from app.python_models.trading_paper_orders import manage_execution
    return await _evidence_call(manage_execution, dict(project=projectId, deck=deckId, card=_callerCardId,
        execution_id=executionId, quantity=quantity, limit_price=limitPrice, request_id=requestId))


async def trading_compare_proposals_tool(underlyingPrices, originalId=None, opposingId=None, portfolioCardId=None,
                                         allocationLane=None, alternativeUnderlyingPrices=None, primaryToken=None,
                                         alternativeToken=None, proposedEntryPrices=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_run import current_pair
    reference = {"originalId": originalId, "opposingId": opposingId, "underlyingPrices": underlyingPrices,
                 "alternativeUnderlyingPrices": alternativeUnderlyingPrices, "proposedEntryPrices": proposedEntryPrices,
                 **_signed_reference(primaryToken, alternativeToken)}

    try:
        pair = (await asyncio.to_thread(current_pair, projectId, deckId, primaryToken, alternativeToken)
                if primaryToken is not None or alternativeToken is not None else None)
        _pair_reference(reference, pair)
        return await asyncio.to_thread(trading_evidence.compare_scenarios, project_id=projectId, deck_id=deckId, card_id=_callerCardId,
            original_id=originalId, opposing_id=opposingId, underlying_prices=underlyingPrices,
            portfolio_card_id=portfolioCardId, allocation_lane=allocationLane, alternative_prices=alternativeUnderlyingPrices,
            prepared_pair=pair, proposed_entry_prices=proposedEntryPrices)

    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic("trading.compare_proposals", error, reference,
                                "Check the proposal references and supply matched scenario prices and documented entry limits.")


async def portfolio_optimize_tool(portfolioCardId, symbols, allocationLanes, start, end,
                                  maximumTurnoverPercent, costBps, idempotencyKey,
                                  *, projectId, deckId, _callerCardId, _sourceExecution):
    from app.python_models.trading_statistics import optimize_portfolio
    return await _evidence_call(optimize_portfolio, dict(project_id=projectId, deck_id=deckId,
        card_id=_callerCardId, source_execution=_sourceExecution, portfolio_card_id=portfolioCardId,
        symbols=symbols, allocation_lanes=allocationLanes, start=start, end=end,
        maximum_turnover_percent=maximumTurnoverPercent, cost_bps=costBps, idempotency_key=idempotencyKey))


async def portfolio_risk_tool(portfolioCardId, proposalIds=None, primaryToken=None, alternativeToken=None,
                              proposedEntryPrices=None, *, projectId, deckId, _callerCardId):
    from app.python_models.trading_portfolio_risk import portfolio_risk
    from app.python_models.trading_run import current_pair
    reference = {"portfolioCardId": portfolioCardId, "proposalIds": proposalIds or [],
                 "proposedEntryPrices": proposedEntryPrices, **_signed_reference(primaryToken, alternativeToken)}

    try:
        pair = (await asyncio.to_thread(current_pair, projectId, deckId, primaryToken, alternativeToken)
                if primaryToken is not None or alternativeToken is not None else None)
        _pair_reference(reference, pair)
        return await asyncio.to_thread(portfolio_risk, projectId, deckId, _callerCardId, portfolioCardId, proposalIds or [],
                                       prepared_pair=pair, proposed_entry_prices=proposedEntryPrices)
    except (TradingBoundaryError, ApplicationToolError, OSError, psycopg.Error) as error:
        return quant_diagnostic("portfolio.risk_distribution", error, reference,
                                "Verify the signed pair, broker holdings and shared historical bars, then retry.")


def _evidence_definitions():
    proposal = RunProposal.model_json_schema()
    proposal["properties"].pop("portfolioPlan", None)
    selection = SelectionTerms.model_json_schema()
    nested = {"prepare_proposal": proposal.pop("$defs", {}), "prepare_selection": selection.pop("$defs", {})}
    uuid = {"type": "string", "format": "uuid"}
    key = {"type": "string", "minLength": 1, "maxLength": 160}
    run_token = {"type": "string", "minLength": 1, "maxLength": 62000}
    limit_price = {"type": "number", "minimum": -1e8, "maximum": 1e8, "not": {"const": 0}}
    event_market = {"query": key, "marketSlug": {"type": "string", "minLength": 1, "maxLength": 220}}
    definitions = [
        ("prepare_proposal", trading_prepare_proposal_tool, False,
         "Attest Designer or Hedger terms in the current Hermes run. Hedger passes the primaryToken and chooses another instrument from that same Analyst book. Forward only the token needed by the next Card. No proposal is saved.",
         {"proposal": proposal, "primaryToken": run_token}, ["proposal"]),
        ("prepare_selection", trading_prepare_selection_tool, False,
         "Quant selects and sizes one current-run proposal using comparable payoff, downside, portfolio exposure and available strategy and forecast evidence. Use exact raw forecast receipts as direct evidence even when qualified Count has no votes. Missing optional evidence affects uncertainty and sizing. A failed required calculation is ERROR. If the two completed comparisons favor neither entry, return their numerical findings for the next evaluation. Forward the actual selectionToken to Trader. Nothing is saved at this stage.",
         {"primaryToken": run_token, "alternativeToken": run_token, "selection": selection},
         ["primaryToken", "alternativeToken", "selection"]),
        ("read_execution", trading_read_execution_tool, True,
         "Read the exact broker order and position from a submitted paper execution.",
         {"executionId": uuid}, ["executionId"]),
        ("close_execution", trading_close_execution_tool, False,
         "Reduce or exit an existing paper execution using its recorded position and the exact current close request ID.",
         {"executionId": uuid, "quantity": {"type": "integer", "minimum": 1}, "limitPrice": limit_price, "requestId": uuid},
         ["executionId", "quantity", "limitPrice", "requestId"]),
        ("read_evidence", trading_read_evidence_tool, True,
         "Read existing Project/deck evidence by one proposalId, decisionId, jobId, assessmentId, forecastId or workbenchRunId, or search by candidateId/underlying. "
         "Use candidateBookId with limit and offset for Analyst's ranked fundamental picks, cutoff, model, and source references. "
         "Use latestCandidateBook=true to discover the newest saved Analyst book, including its status. "
         "Use proposalToken for the exact current Designer or Hedger terms from the ongoing workflow. "
         "Trader can use selectionToken to read the exact signed Quant selection without submitting an order. "
         "An exact receipt ID returns that event. Use a separate explicit lookup for another receipt. "
         "Use quoteSnapshot by itself to open the exact Options picker review code and read its frozen leg quotes and payoff. Do not substitute a market refresh. "
         "Use closedTradeId for an actual broker-paper closure. Use eventMarket with a marketSlug to independently reopen Predictor's exact public event reference. Use countContext to read qualified Count for the exact horizon and completed cutoff. For stored Jev relative forecasts, forecastView=counts includes the outcome and probabilities without the full history. Use forecastView=full only when raw forecast data is needed. Producer identity remains intact.",
         {"proposalId": uuid, "decisionId": uuid, "assessmentId": uuid, "jobId": uuid, "forecastId": uuid, "workbenchRunId": uuid,
          "candidateBookId": uuid, "latestCandidateBook": {"type": "boolean"},
          "proposalToken": run_token, "selectionToken": run_token,
          "closedTradeId": uuid,
          "eventMarket": {"type": "object", "properties": event_market, "additionalProperties": False},
          "quoteSnapshot": {"type": "string", "minLength": 1, "maxLength": 6500},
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
         "Read one exact broker-paper close for a learning review. Includes actual fills and broker IDs, before-fee result, and Count inputs when recorded.",
         {"closedTradeId": uuid}, ["closedTradeId"]),
        ("event_markets", trading_event_markets_tool, True,
         "Find public Polymarket event markets by query, or read one exact marketSlug. Results are indicative context with resolution rules and sources. Compare to independent evidence. No account, wagering, or order operations.",
         event_market, []),
        ("compare_proposals", trading_compare_proposals_tool, True,
         "Calculate conditional payoff for Designer's primaryToken and Hedger's alternativeToken. For older terms without a structured equity limit, supply the documented limit by contribution ID in proposedEntryPrices. For different underlyings supply matched scenario prices for both. Use archived IDs only for historical research. Report required calculation failures as ERROR with their diagnostic.",
         {"originalId": uuid, "opposingId": uuid, "primaryToken": run_token, "alternativeToken": run_token,
          "proposedEntryPrices": _ENTRY_PRICES_SCHEMA,
          "underlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
             "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "alternativeUnderlyingPrices": {"type": "array", "minItems": 1, "maxItems": 20,
              "items": {"type": "number", "minimum": 0, "maximum": 1e12}},
          "portfolioCardId": key, "allocationLane": {"type": "string", "enum": [
              "options", "day_trading", "swing_trading", "microcaps", "core", "defensive", "crypto", "prediction_markets"]}},
         ["underlyingPrices"]),
    ]
    return [OperationDefinition(canonical_id=f"trading.{name}", title=name.replace("_", " ").capitalize(),
        description=description, parameters_schema={"type": "object", "properties": properties,
        "required": required, "additionalProperties": False, **({"$defs": nested[name]} if nested.get(name) else {})},
        output_schema={"type": "object"}, handler=handler, available=True, publishers=frozenset({"internal-plugin"}),
        access="read" if read else "write", namespace="trading", grant_eligible=True, external_source_id="python_runtime",
        dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"} | (set() if read else {"_sourceExecution"})),
        annotations=_annotations(read_only=read, destructive=False, idempotent=True, open_world=False))
        for name, handler, read, description, properties, required in definitions]

async def trading_get_state_tool(
    limit: int = 10, offset: int = 0, *, projectId: str, deckId: str, _callerCardId: str,
) -> dict[str, Any]:
    from app.python_models.trading_jobs import read_portfolio_context

    if type(limit) is not int or not 1 <= limit <= 20 or type(offset) is not int or offset < 0:
        raise ApplicationToolError("trading_state_invalid_page")
    state = await asyncio.to_thread(
        read_portfolio_context,
        project_id=projectId,
        deck_id=deckId,
        card_id=_callerCardId,
        include_broker_state=True,
    )
    allocation = state["allocation"]
    positions, orders = state["positions"], state["workingOrders"]
    return {
        "cardId": state["cardId"], "paperOnly": True, "connection": state["connection"],
        "portfolio": {key: value for key, value in state["portfolio"].items() if key != "equityCurve"},
        "allocation": {key: allocation[key] for key in ("policyHash", "policySaved",
            "allocationComplete", "reservedCapitalUsd", "minimumLiquidReserveUsd", "availableUnreservedCashUsd")},
        "positions": positions[offset:offset + limit],
        "workingOrders": orders[offset:offset + limit] if orders is not None else None,
        "managedExecutions": state["managedExecutions"][offset:offset + limit],
        "page": {"offset": offset, "limit": limit, "positionCount": len(positions),
                 "workingOrderCount": len(orders) if orders is not None else None,
                 "managedExecutionCount": len(state["managedExecutions"]),
                 "nextOffset": offset + limit if max(len(positions), len(orders or []), len(state["managedExecutions"]))
                    > offset + limit else None},
    }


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
            canonical_id="trading.execute_selection", title="Submit the current Quant selection in paper",
            description="Submit a current-run selectionToken from Quant using Trader's limit price and return the broker receipt. An exact retry reopens the existing broker receipt.",
            parameters_schema={"type": "object", "properties": {"selectionToken": {"type": "string", "maxLength": 62000},
                               "limitPrice": {"type": "number", "minimum": -1e8, "maximum": 1e8, "not": {"const": 0}}},
                               "required": ["selectionToken", "limitPrice"], "additionalProperties": False},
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
            description="Compare both current-run proposals against one observed portfolio snapshot using the signed pair. "
                        "For older signed equities supply documented limits by contribution ID in proposedEntryPrices. Use saved IDs "
                        "for historical research. Returns shared historical shocks, sample counts and downside. Excludes pending orders. "
                        "Required calculation failures return ERROR diagnostics.",
            parameters_schema={"type": "object", "properties": {
                "portfolioCardId": {"type": "string", "minLength": 1, "maxLength": 160},
                "proposalIds": {"type": "array", "maxItems": 2, "uniqueItems": True,
                                "items": {"type": "string", "format": "uuid"}},
                "primaryToken": {"type": "string", "maxLength": 62000},
                "alternativeToken": {"type": "string", "maxLength": 62000},
                "proposedEntryPrices": _ENTRY_PRICES_SCHEMA,
            }, "required": ["portfolioCardId"], "additionalProperties": False},
            output_schema={"type": "object"}, handler=portfolio_risk_tool,
            available=True, publishers=internal, access="read", namespace="portfolio",
            grant_eligible=True, grant_profiles=frozenset({"quant-analyst"}), external_source_id="python_runtime",
            annotations=_annotations(read_only=True, destructive=False, idempotent=True, open_world=True),
            dispatcher_context_arguments=frozenset({"projectId", "deckId", "_callerCardId"}),
        ),
        OperationDefinition(
            canonical_id="portfolio.optimize", title="Compare classical portfolio allocation",
            description="Retain a bounded long-only minimum-variance comparison against actual same-Project holdings. Uses 1–5 US stocks/ETFs and 90–366 historical days (end exclusive), exact calendar-aligned raw IEX bars, saved category/position limits and explicit assumed costs/turnover. Produces an attributed assessment receipt.",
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
                "Read current account capital, allocation headroom, broker positions and working orders for Trader. "
                "Active plan references identify the exact broker plan and Quant selection to reopen. "
                "Positions, orders, and plan references are paged. Use trading.read_evidence to open a specific revision."
            ),
            parameters_schema={"type": "object", "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                "offset": {"type": "integer", "minimum": 0},
            }, "required": [], "additionalProperties": False},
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
                "benchmark symbol. Use market.discovery on 1Day with a benchmark and no candidate symbols to discover "
                "stocks from Alpaca's most-active and mover lists and compare their completed daily price and volume data. "
                "Discovery is observed market data. Feed selected names into jev.fundamental to update the existing Opportunity Book. "
                "Quant and Trader can use jev.trade_setup for an observed setup or "
                "jev.position_review with an explicitly simulated position. Trader can pass paperExecutionId for an exact open paper position."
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
                    "paperExecutionId": {"type": "string", "format": "uuid"},
                },
                "required": ["symbol", "timeframe"],
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            handler=trading_forecast_tool,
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
