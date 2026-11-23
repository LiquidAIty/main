# Entity: Trading
# Relationship: Signs current Hermes contributions and retains their linked ownership and evidence when a paper entry receives broker acknowledgement.

from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid5
import zlib

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_jobs import _execution_reference
from app.python_models.trading_proposals import TradeProposal, economics, parse_proposal


class RunProposal(TradeProposal):
    portfolioPlan: None = Field(default=None, exclude=True)
    analystForecastId: UUID = Field(
        description="Exact candidateBookId from trading.read_evidence for the saved Analyst Opportunity Book. "
                    "A symbol's individual forecastId belongs in evidence references and cannot identify the book.",
    )


PositiveMoney = Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False, strict=True)]


class CountContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    timeframe: Literal["1Hour", "2Hour", "4Hour", "1Day", "1Week"]
    horizon: int = Field(ge=1, le=64)
    cutoff: str
    setup: dict = Field(default_factory=dict)


class SelectionTerms(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    choice: Literal["primary", "alternative"]
    quantity: int = Field(gt=0, le=1000000)
    allocationUsd: PositiveMoney = Field(multiple_of=.01)
    riskBudgetUsd: PositiveMoney = Field(multiple_of=.01)
    score: float = Field(allow_inf_nan=False, description="Quant's measured score for this choice.")
    referencePrice: PositiveMoney
    roundTripCostUsd: float | None = Field(default=None, ge=0, le=1e9, allow_inf_nan=False)
    workbenchRunId: str | None = None
    countContext: CountContext | None = None
    quoteSnapshot: str | None = Field(default=None, max_length=6500)
    stopPrice: PositiveMoney | None = None
    takeProfitPrice: PositiveMoney | None = None
    evidenceRefs: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(default_factory=list, max_length=16)
    rationale: str | None = Field(default=None, max_length=2000)


def _signature(project, deck, kind, payload):
    from app.mcp_auth import INTERNAL_MCP_SECRET

    if len(INTERNAL_MCP_SECRET) < 32:
        raise TradingBoundaryError("trading_handoff_signing_unavailable")
    scope = json.dumps(["current-trading-run.v1", project, deck, kind, payload], separators=(",", ":")).encode()
    return hmac.new(INTERNAL_MCP_SECRET.encode(), scope, sha256).hexdigest()


def _seal(project, deck, kind, value):
    encoded = urlsafe_b64encode(zlib.compress(json.dumps(value, separators=(",", ":"), allow_nan=False).encode())).decode()
    return f"{kind}.{encoded}.{_signature(project, deck, kind, encoded)}"


def _open(project, deck, kind, token):
    if not isinstance(token, str) or len(token) > 62000:
        raise TradingBoundaryError("trading_handoff_invalid")
    version, _, remainder = token.partition(".")
    payload, _, signature = remainder.partition(".")
    if version != kind or not payload or not signature.isascii() or not hmac.compare_digest(
            signature, _signature(project, deck, kind, payload)):
        raise TradingBoundaryError("trading_handoff_invalid")
    try:
        reader = zlib.decompressobj()
        raw = reader.decompress(urlsafe_b64decode(payload), 360000)
        if not reader.eof:
            raise ValueError()
        return json.loads(raw)
    except (ValueError, zlib.error):
        raise TradingBoundaryError("trading_handoff_invalid") from None


def _live(handoff):
    if datetime.fromisoformat(handoff["expiresAt"]) <= datetime.now(timezone.utc):
        raise TradingBoundaryError("trading_run_handoff_expired")


def opportunity_id(project, deck, symbol):
    return str(uuid5(NAMESPACE_URL, json.dumps(["analyst-opportunity", project, deck, symbol.upper()])))


def prepare_proposal(*, project, deck, card, execution, proposal, primary=None):
    from app.python_models.trading_evidence import _analyst_screen, require_evidence_card

    try:
        terms = RunProposal.model_validate(proposal)
    except ValidationError:
        raise TradingBoundaryError("current_trade_proposal_invalid") from None
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        author = require_evidence_card(cursor, project, deck, card, "trading.prepare_proposal")
        profile = author["runtime_profile"]
        if profile not in {"agent-gjt2ed", "bear"}:
            raise TradingBoundaryError("current_trade_proposal_specialist_required")
        source = _execution_reference(execution, profile)
        try:
            _, book = _analyst_screen(cursor, project, deck, str(terms.analystForecastId))
        except TradingBoundaryError as error:
            if str(error) != 'trading_analyst_screen_not_found':
                raise
            raise TradingBoundaryError(
                f"trading_analyst_screen_not_found ({terms.analystForecastId}). "
                "Read the saved Analyst Opportunity Book and use its exact candidateBookId in proposal.analystForecastId."
            ) from error
    if terms.underlying.upper() not in {row["symbol"] for row in book["candidates"]}:
        raise TradingBoundaryError("current_trade_proposal_not_in_analyst_book")
    now = datetime.now(timezone.utc)
    identity = str(uuid5(NAMESPACE_URL, json.dumps(["proposal", project, deck, source], sort_keys=True)))
    payload = {"contributionId": identity, "producerCardId": card, "author": source, "terms": terms.model_dump(mode="json"),
               "producerRevisionId": str(author["current_revision_id"]), "contributedAt": now.isoformat(),
               "opportunityId": opportunity_id(project, deck, terms.underlying),
               "expiresAt": min(now + timedelta(hours=1), terms.horizon_end).isoformat()}
    if profile == "agent-gjt2ed" and primary is None:
        payload["runId"] = str(uuid5(NAMESPACE_URL, json.dumps([project, deck, source], sort_keys=True)))
        payload["kind"] = "primary"
    elif profile == "bear" and primary:
        original = _open(project, deck, "tp1", primary)
        _live(original)
        if (original["kind"] != "primary" or original["terms"]["analystForecastId"] != str(terms.analystForecastId)
                or original["terms"]["underlying"].upper() == terms.underlying.upper()):
            raise TradingBoundaryError("current_trade_alternative_requires_distinct_candidate_from_same_book")
        payload.update(runId=original["runId"], kind="alternative", expiresAt=original["expiresAt"])
    else:
        raise TradingBoundaryError("current_trade_proposal_handoff_required")
    _live(payload)
    return {"runId": payload["runId"], "contributionId": identity, "producerCardId": card, "proposal": payload["terms"],
            "proposalToken": _seal(project, deck, "tp1", payload)}


def current_pair(project, deck, primary, alternative):
    first, second = (_open(project, deck, "tp1", token) for token in (primary, alternative))
    _live(first)
    _live(second)
    if first["kind"] != "primary" or second["kind"] != "alternative" or first["runId"] != second["runId"]:
        raise TradingBoundaryError("current_trade_proposals_require_same_run")
    if not all(item.get("producerRevisionId") and item.get("contributionId") for item in (first, second)):
        raise TradingBoundaryError("current_trade_handoff_requires_linked_contributions")
    return first, second


def read_current_proposal(project, deck, token):
    proposal = _open(project, deck, "tp1", token)
    _live(proposal)
    return {key: proposal[key] for key in ("runId", "kind", "contributionId", "opportunityId", "producerCardId",
            "terms") if key in proposal}


def prepare_selection(*, project, deck, card, execution, primary, alternative, selection):
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.directional_count import DirectionalCountSetup
    from app.python_models.trading_workbench_runs import read_live_count, read_run
    from app.python_models.workbench_bots import paper_rsi_setup

    first, second = current_pair(project, deck, primary, alternative)
    try:
        selected = SelectionTerms.model_validate(selection)
    except ValidationError:
        raise TradingBoundaryError("current_quant_selection_invalid") from None
    choice = first if selected.choice == "primary" else second
    terms = parse_proposal(choice["terms"])
    if terms.market.upper() != "US" or terms.asset_class not in {"equity", "option"}:
        raise TradingBoundaryError("paper_selection_requires_supported_us_instrument")
    if selected.referencePrice * selected.quantity > selected.allocationUsd and terms.asset_class == "equity":
        raise TradingBoundaryError("quant_selection_exceeds_allocation")
    if (selected.stopPrice is None) != (selected.takeProfitPrice is None):
        raise TradingBoundaryError("paper_order_requires_both_protection_prices")
    count, tested = None, None
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        author = require_evidence_card(cursor, project, deck, card, "trading.prepare_selection")
        if author["runtime_profile"] != "quant-analyst":
            raise TradingBoundaryError("current_quant_selection_requires_saved_quant")
        source = _execution_reference(execution, author["runtime_profile"])
        if selected.workbenchRunId:
            run = read_run(cursor, project, deck, selected.workbenchRunId, producer_card_id=card)
            if run["status"] != "completed":
                raise TradingBoundaryError("quant_selection_requires_completed_workbench")
            config = run["configuration"]
            paper_rsi_setup(config, terms.instrument_identifier)
            tested = {key: config[key] for key in ("bot", "setupFingerprint", "botInputs", "symbol", "timeframe", "dataCutoff")}
            count = (run.get("directionalCounts") or {}).get("0")
        if selected.countContext:
            ctx = selected.countContext
            try:
                setup = DirectionalCountSetup.model_validate({**ctx.setup, "enabled": True})
                count = read_live_count(cursor, project, deck, terms.underlying, ctx.timeframe, ctx.horizon, ctx.cutoff, setup)
            except (TypeError, ValueError) as exc:
                raise TradingBoundaryError("trading_count_context_invalid") from exc
    payload = {**selected.model_dump(exclude_none=True), "runId": first["runId"],
               "attemptId": str(uuid5(NAMESPACE_URL, json.dumps([first["runId"], source], sort_keys=True))),
               "instrument": terms.instrument_identifier, "underlying": terms.underlying,
               "assetClass": terms.asset_class, "side": "buy" if terms.side == "long" else "sell",
               "entryConditions": terms.entry_conditions, "exitConditions": terms.exit_conditions,
               "invalidation": terms.invalidation, "thesis": terms.thesis, "quantExecution": source,
               "quantCardId": card, "quantRevisionId": str(author["current_revision_id"]),
               "evaluatedAt": datetime.now(timezone.utc).isoformat(),
               "proposals": {item["kind"]: {key: item[key] for key in
                             ("producerCardId", "producerRevisionId", "author", "terms", "contributionId",
                              "contributedAt", "opportunityId")}
                             for item in (first, second)},
               "candidateBookId": str(terms.analystForecastId), "sourceReferences": terms.source_references,
               "handoffExpiresAt": min(first["expiresAt"], second["expiresAt"]),
               "expiresAt": terms.horizon_end.isoformat(), "testedBot": tested, "count": count}
    if terms.asset_class == "option" and not selected.quoteSnapshot and terms.quoteSnapshot:
        payload["quoteSnapshot"] = terms.quoteSnapshot
    return {"runId": payload["runId"], "attemptId": payload["attemptId"],
            "selectionToken": _seal(project, deck, "ts1", payload),
            "selection": {key: payload[key] for key in ("instrument", "side", "quantity", "allocationUsd", "riskBudgetUsd", "score", "referencePrice")}}


def open_selection(project, deck, token):
    return _open(project, deck, "ts1", token)


def retain_workflow(cursor, project, deck, selection):
    """Insert the original authenticated Card contributions in the broker order transaction."""
    workflow = selection["runId"]
    primary = selection["proposals"]["primary"]
    alternative = selection["proposals"]["alternative"]
    for stage, item, predecessor in (("designer", primary, None),
                                     ("hedger", alternative, primary["contributionId"])):
        terms = item["terms"]
        cursor.execute("""INSERT INTO ag_catalog.trading_proposals
            (proposal_id,project_id,deck_id,card_id,card_revision_id,source_execution,idempotency_key,
             inversion_type,proposal,economics,created_at,workflow_id,work_stage,analyst_forecast_id,
             opportunity_id,opportunity_symbol,designer_contribution_id)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,'original',%s::jsonb,%s::jsonb,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (proposal_id) DO NOTHING""",
            (item["contributionId"], project, deck, item["producerCardId"], item["producerRevisionId"],
             json.dumps(item["author"]), item["contributionId"], json.dumps(terms),
             json.dumps(economics(parse_proposal(terms)), allow_nan=False), item["contributedAt"], workflow,
             stage, terms["analystForecastId"], item["opportunityId"], terms["underlying"].upper(), predecessor))
    proposal_ids = [primary["contributionId"], alternative["contributionId"]]
    choice = primary if selection["choice"] == "primary" else alternative
    analysis = {key: selection[key] for key in
                ("choice", "score", "referencePrice", "roundTripCostUsd", "workbenchRunId",
                 "countContext", "quoteSnapshot", "stopPrice", "takeProfitPrice", "evidenceRefs", "rationale",
                 "testedBot", "handoffExpiresAt") if key in selection}
    if analysis.get("quoteSnapshot") == choice["terms"].get("quoteSnapshot"):
        analysis.pop("quoteSnapshot", None)
    count = selection.get("count")
    cursor.execute("""INSERT INTO ag_catalog.trading_assessments
        (assessment_id,project_id,deck_id,card_id,card_revision_id,source_execution,idempotency_key,
         candidate_id,kind,proposal_ids,content,created_at,workflow_id,designer_contribution_id,
         hedger_contribution_id,selected_contribution_id,selected_quantity,allocation_usd,risk_budget_usd,
         count_cutoff,signed_count,count_snapshot)
        VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,%s,'quant_comparison',%s::uuid[],%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s::jsonb)
        ON CONFLICT (assessment_id) DO NOTHING""",
        (selection["attemptId"], project, deck, selection["quantCardId"], selection["quantRevisionId"],
         json.dumps(selection["quantExecution"]), selection["attemptId"], choice["terms"]["candidate_id"],
         proposal_ids, json.dumps(analysis, allow_nan=False), selection["evaluatedAt"], workflow, *proposal_ids,
         choice["contributionId"], selection["quantity"], selection["allocationUsd"], selection["riskBudgetUsd"],
         count.get("cutoff") if count else None, count.get("signedCount") if count else None,
         json.dumps(count, allow_nan=False) if count else None))


def read_executed_plan(cursor, project, deck, workflow_id, evaluation_id):
    cursor.execute("""SELECT a.*, row_to_json(p) AS "primary", row_to_json(h) AS "alternative"
        FROM ag_catalog.trading_assessments a
        JOIN ag_catalog.trading_proposals p ON p.project_id=a.project_id AND p.deck_id=a.deck_id
          AND p.workflow_id=a.workflow_id AND p.proposal_id=a.designer_contribution_id
        JOIN ag_catalog.trading_proposals h ON h.project_id=a.project_id AND h.deck_id=a.deck_id
          AND h.workflow_id=a.workflow_id AND h.proposal_id=a.hedger_contribution_id
        WHERE a.project_id=%s AND a.deck_id=%s AND a.workflow_id=%s AND a.assessment_id=%s""",
        (project, deck, workflow_id, evaluation_id))
    row = cursor.fetchone()
    if not row:
        raise TradingBoundaryError("paper_execution_workflow_unavailable")
    selection = dict(row["content"])
    choice = row[selection["choice"]]["proposal"]
    selection.update(runId=str(workflow_id), attemptId=str(evaluation_id), quantExecution=row["source_execution"],
        count=row["count_snapshot"],
        quantCardId=row["card_id"], quantRevisionId=str(row["card_revision_id"]), evaluatedAt=row["created_at"].isoformat(),
        quantity=int(row["selected_quantity"]), allocationUsd=float(row["allocation_usd"]), riskBudgetUsd=float(row["risk_budget_usd"]),
        instrument=choice["instrument_identifier"], underlying=choice["underlying"], assetClass=choice["asset_class"],
        side="buy" if choice["side"] == "long" else "sell", entryConditions=choice["entry_conditions"],
        exitConditions=choice["exit_conditions"], invalidation=choice["invalidation"], thesis=choice["thesis"],
        candidateBookId=choice["analystForecastId"], sourceReferences=choice["source_references"],
        expiresAt=choice["horizon_end"], proposals={
            stage: {"contributionId": item["proposal_id"], "producerCardId": item["card_id"],
                    "producerRevisionId": item["card_revision_id"], "author": item["source_execution"],
                    "terms": item["proposal"], "contributedAt": item["created_at"], "opportunityId": item["opportunity_id"]}
            for stage in ("primary", "alternative") if (item := row[stage])
        })
    if choice.get("quoteSnapshot") and not selection.get("quoteSnapshot"):
        selection["quoteSnapshot"] = choice["quoteSnapshot"]
    return selection
