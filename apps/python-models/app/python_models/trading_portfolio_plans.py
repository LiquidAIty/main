# Entity: Trading
# Relationship: Retains editable Portfolio sleeves and plans with revision checks and references to their existing Trading evidence.

from datetime import date
from math import gcd, isfinite
from typing import Literal
from uuid import UUID

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.python_models.postgres import connect_postgres
from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_option_quotes import option_quote_preflight, quote_time_preflight, read_option_review


OPERATIONAL_OUTCOMES = {"NEEDS_DATA", "BLOCKED", "ERROR"}
QUANT_SELECTION_VERSION = "net-edge-per-dollar-of-downside.v2"


def selection_details(inputs, proposal, plan, draft, settings, broker):
    """Validate the selected quantity and score relative to a named baseline."""
    fields = {"proposalId", "baseline", "expectedNetUsd", "baselineNetUsd", "maximumLossUsd", "limitPrice"}
    if not isinstance(inputs, dict) or set(inputs) != fields:
        raise TradingBoundaryError("quant_selection_terms_required")
    if not isinstance(inputs["baseline"], str) or not 1 <= len(inputs["baseline"].strip()) <= 120:
        raise TradingBoundaryError("quant_selection_baseline_required")
    if any(type(inputs[key]) not in {int, float} or not isfinite(inputs[key])
           for key in fields - {"proposalId", "baseline"}):
        raise TradingBoundaryError("quant_selection_nonfinite_score_input")
    terms = proposal["proposal"]
    quote = terms.get("quote") or {}
    loss, limit = inputs["maximumLossUsd"], inputs["limitPrice"]
    if (draft["options"] or terms["asset_class"] != "equity" or terms["market"].upper() != "US"
            or terms["side"] != "long" or terms["instrument_identifier"] != draft["symbol"]):
        raise TradingBoundaryError("quant_selection_execution_requires_us_long_equity")
    if draft.get("status") == "WAIT":
        raise TradingBoundaryError("quant_selection_deferred_plan_requires_new_revision")
    if (terms.get("round_trip_cost") is None or not quote.get("ask") or not 0 < limit <= quote["ask"]
            or type(plan.get("quantity")) is not int or plan["quantity"] <= 0
            or terms["quantity"] != plan["quantity"]):
        raise TradingBoundaryError("quant_selection_exact_priced_quantity_required")
    # A stop is conditional and need not fill at its trigger. Use fully funded loss.
    principal = limit * plan["quantity"]
    if loss < principal + terms["round_trip_cost"] - 1e-8 or principal > draft["budgetUsd"]:
        raise TradingBoundaryError("quant_selection_loss_or_plan_budget_exceeded")
    from app.python_models.portfolio_policy import allocation_view, pending_entry_capital
    portfolio = allocation_view(settings.get("allocationPolicy"), broker, reserved_capital=pending_entry_capital(broker))
    cash = portfolio.get("availableUnreservedCashUsd")
    capital = broker.get("account", {}).get("portfolioValueUsd")
    policy = portfolio["policy"]
    if cash is None or loss > cash:
        raise TradingBoundaryError("quant_selection_unreserved_capital_unavailable")
    for cap in ("maximumPositionLossPercent", "maximumPositionWeightPercent"):
        maximum = policy.get(cap)
        if maximum is not None and (type(capital) not in {int, float} or loss > capital * maximum / 100):
            raise TradingBoundaryError("quant_selection_saved_position_limit_exceeded")
    return {**inputs, "version": QUANT_SELECTION_VERSION,
            "score": round((inputs["expectedNetUsd"] - inputs["baselineNetUsd"]) / loss, 8),
            "instrument": draft["symbol"], "quantity": plan["quantity"], "side": "buy",
            "dataCutoff": terms["information_cutoff"], "quoteObservedAt": quote["observed_at"],
            "expiresAt": terms["horizon_end"], "policyHash": portfolio["policyHash"],
            **({"paperBotRunId": draft["paperBotRunId"]} if draft.get("paperBotRunId") else {})}


class OptionsPlanLeg(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    contract: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9]+$")
    right: Literal["call", "put"]
    side: Literal["buy", "sell"]
    quantity: int = Field(gt=0, le=10000)
    strike: float = Field(gt=0, le=1e6)


class OptionsPlanTerms(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    strategy: Literal["call", "put", "bull", "bear", "custom"]
    expiry: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    legs: list[OptionsPlanLeg] = Field(min_length=1, max_length=4)
    hedge: OptionsPlanLeg | None = None
    quoteBasis: Literal["market", "mid"] = "market"
    feesPerContract: float = Field(ge=0, le=1e5)
    valuationDate: str = Field(default="", max_length=10)
    ratePct: str = Field(default="", max_length=18)
    dividendPct: str = Field(default="", max_length=18)
    ivPct: dict[str, str] = Field(default_factory=dict, max_length=5)
    quoteSnapshot: str | None = Field(default=None, max_length=6500)

    @model_validator(mode="after")
    def valid_dates(self):
        date.fromisoformat(self.expiry)
        if self.valuationDate:
            date.fromisoformat(self.valuationDate)
        return self


class PlanGroups(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    industry: str | None = Field(default=None, max_length=80)
    theme: str | None = Field(default=None, max_length=80)
    holdingPeriod: str | None = Field(default=None, max_length=80)
    strategy: str | None = Field(default=None, max_length=80)


class PortfolioDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False)
    title: str = Field(min_length=1, max_length=100)
    symbol: str = Field(default="", max_length=32, pattern=r"^[A-Z0-9.\-/]*$")
    thesis: str = Field(default="", max_length=3000)
    sourceRefs: list[str] = Field(default_factory=list, max_length=15)
    budgetUsd: float = Field(default=2500, ge=0, le=1e8)
    sleeveId: str | None = None
    watch: list[str] = Field(default_factory=list, max_length=12)
    status: Literal["watch", "draft", "WAIT", "OPEN"] = "draft"
    reason: str = Field(default="", max_length=1200)
    options: OptionsPlanTerms | None = None
    stopPrice: float | None = Field(default=None, gt=0, le=1e8)
    takeProfitPrice: float | None = Field(default=None, gt=0, le=1e8)
    paperBotRunId: str | None = None
    groups: PlanGroups | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def clean_refs(self):
        if any(not ref.strip() or len(ref) > 250 for ref in self.sourceRefs):
            raise ValueError("Invalid evidence reference.")
        if any(not item or len(item) > 32 or not item.replace(".", "").replace("-", "").isalnum() for item in self.watch):
            raise ValueError("Invalid watch symbol.")
        if (self.stopPrice is None) != (self.takeProfitPrice is None) or (self.options and self.stopPrice is not None):
            raise ValueError("Equity protection requires both a stop and a take-profit price.")
        if self.paperBotRunId and (self.options or str(UUID(self.paperBotRunId)) != self.paperBotRunId):
            raise ValueError("The paper RSI bot requires an exact Workbench run and an equity plan.")
        return self


class SavedPortfolioPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    planId: str
    revision: int = Field(ge=1)
    kind: Literal["plan", "sleeve"]
    draft: PortfolioDraft


def _id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise TradingBoundaryError("portfolio_plan_identity_invalid") from None


def normalize_portfolio_plans(value):
    if not isinstance(value, list) or len(value) > 35:
        raise TradingBoundaryError("portfolio_plans_invalid")
    ids = set()
    records = []
    for item in value:
        try:
            plan = SavedPortfolioPlan.model_validate(item)
        except ValidationError:
            raise TradingBoundaryError("portfolio_plan_terms_invalid") from None
        key = _id(plan.planId)
        if key in ids or (plan.kind == "sleeve" and
                (plan.draft.symbol or plan.draft.options or plan.draft.sleeveId or plan.draft.stopPrice
                 or plan.draft.paperBotRunId or plan.draft.budgetUsd <= 0)):
            raise TradingBoundaryError("portfolio_plan_terms_invalid")
        if plan.kind == "plan" and (not plan.draft.symbol or plan.draft.status == "OPEN"):
            raise TradingBoundaryError("portfolio_plan_symbol_required")
        ids.add(key)
        record = plan.model_dump(mode="json")
        record["planId"] = key
        records.append(record)
    sleeves = {row["planId"] for row in records if row["kind"] == "sleeve"}
    if any(item["draft"]["sleeveId"] and item["draft"]["sleeveId"] not in sleeves for item in records):
        raise TradingBoundaryError("portfolio_sleeve_not_found")
    return records


def _review_for_plan(project, deck, card, draft):
    terms = draft.get("options")
    if not terms or not terms.get("quoteSnapshot"):
        return None
    review = read_option_review(project, deck, card, terms["quoteSnapshot"])
    draft_legs = [*terms["legs"], terms["hedge"]] if terms.get("hedge") else terms["legs"]
    if (review["symbol"] != draft["symbol"] or review["expiry"] != terms["expiry"] or review["basis"] != terms["quoteBasis"]
            or review["feesPerContract"] != terms["feesPerContract"] or len(review["legs"]) != len(draft_legs)
            or any(any(row[key] != leg[key] for key in ("contract", "side", "quantity", "right", "strike"))
                   or row["hedge"] != (index >= len(terms["legs"]))
                   for index, (row, leg) in enumerate(zip(review["legs"], draft_legs)))):
        raise TradingBoundaryError("portfolio_option_quote_does_not_match_plan")
    return review


def _portfolio_settings(cursor, project, deck, card_id):
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.trading_jobs import require_trading_card

    require_evidence_card(cursor, project, deck, card_id, "trading.get_state")
    return require_trading_card(cursor, project, deck, card_id)["configuration"]["trading"]


def portfolio_plan_owners(cursor, project_id, deck_id):
    cursor.execute("""SELECT c.card_id FROM ag_catalog.agent_cards c
        JOIN ag_catalog.agent_card_revisions r ON r.revision_id=c.current_revision_id
        WHERE c.project_id=%s AND c.deck_id=%s AND r.enabled
          AND r.runtime_kind='hermes' AND r.runtime_mode='delegate' AND r.runtime_profile<>''
          AND jsonb_typeof(r.runtime_extension_config #> '{configuration,trading,portfolioPlans,0}')='object'
          AND EXISTS (SELECT 1 FROM ag_catalog.card_capability_grants g
                      WHERE g.revision_id=r.revision_id AND g.grant_kind='tool' AND g.grant_id='trading.get_state')
        ORDER BY c.card_id""", (project_id, deck_id))
    return [row["card_id"] for row in cursor.fetchall()]


def read_portfolio_plans(*, project_id, deck_id, portfolio_card_id, reader_card_id=None, plan_id=None, broker=None):
    from app.python_models.trading_evidence import require_evidence_card
    from app.python_models.portfolio_policy import options_sizing_guidance, option_plan_sizing
    from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        settings = _portfolio_settings(cursor, project_id, deck_id, portfolio_card_id)
        records = settings.get("portfolioPlans") or []
        related_plans = [record for record in records if record["kind"] == "plan"]
        if reader_card_id and reader_card_id != portfolio_card_id:
            require_evidence_card(cursor, project_id, deck_id, reader_card_id, "trading.read_evidence")
        if plan_id:
            records = [record for record in records if record["planId"] == _id(plan_id)]
            if not records:
                raise TradingBoundaryError("portfolio_plan_not_found")
        if records:
            cursor.execute("""SELECT a.assessment_id, a.content, link.value->'portfolioPlan' AS reference
                FROM ag_catalog.trading_assessments a
                CROSS JOIN LATERAL jsonb_array_elements(a.content->'evidence_references') link
                WHERE a.project_id=%s AND a.deck_id=%s AND a.kind IN ('quant_initial','quant_comparison')
                  AND link.value->'portfolioPlan'->>'portfolioCardId'=%s
                ORDER BY a.created_at DESC, a.assessment_id DESC LIMIT 200""",
                (project_id, deck_id, portfolio_card_id))
            reviews = {}
            for row in cursor.fetchall():
                key = (row["reference"]["planId"], row["reference"]["expectedRevision"])
                reviews.setdefault(key, row)
        else:
            reviews = {}
    guidance = options_sizing_guidance(settings, broker if broker is not None else read_lumibot_paper_snapshot())
    for record in records:
        assessment = reviews.get((record["planId"], record["revision"]))
        record["assessmentId"] = str(assessment["assessment_id"]) if assessment else None
        if assessment:
            outcome = assessment["content"]["recommendation"]
            record["assessment"] = {
                "outcome": None if outcome in OPERATIONAL_OUTCOMES else outcome,
                "reason": assessment["content"]["summary"],
                **{key: assessment["reference"][key] for key in ("rank", "quantity", "exposureUsd") if key in assessment["reference"]},
            }
            if outcome in OPERATIONAL_OUTCOMES:
                record["operationalStatus"] = {"status": outcome, "reason": assessment["content"]["summary"]}
        try:
            quote = _review_for_plan(project_id, deck_id, portfolio_card_id, record["draft"])
        except TradingBoundaryError as err:
            record["quoteStatus"] = str(err)
            record.setdefault("operationalStatus", {"status": "ERROR", "reason": str(err)})
            continue
        if quote:
            record["draft"]["modeledRiskUsd"] = (quote["scenario"]["combined"] or quote["scenario"]["idea"])["maxLoss"]
            record["quotePreflight"] = option_quote_preflight(quote, settings["staleDataSeconds"])
            if record["quotePreflight"]["status"] != "indicative":
                record.setdefault("operationalStatus", {"status": "NEEDS_DATA",
                                                        "reason": record["quotePreflight"]["reason"]})
            record["sizingImpact"] = option_plan_sizing(guidance, quote)
            current = record["draft"]
            record["sizingImpact"]["relatedPlans"] = [
                {"planId": other["planId"], "title": other["draft"]["title"], "symbol": other["draft"]["symbol"],
                 "sharedUnderlying": other["draft"]["symbol"] == current["symbol"],
                 "sharedSleeve": bool(current["sleeveId"] and other["draft"]["sleeveId"] == current["sleeveId"])}
                for other in related_plans if other["planId"] != record["planId"] and (
                    other["draft"]["symbol"] == current["symbol"] or
                    (current["sleeveId"] and other["draft"]["sleeveId"] == current["sleeveId"]))]
            if plan_id:
                record["quoteReview"] = quote
    return {"portfolioCardId": portfolio_card_id, "plans": records, "optionsSizing": guidance}


def _exact_plan(cursor, project_id, deck_id, plan):
    card = plan.get("portfolioCardId")
    revision = plan.get("expectedRevision")
    if not card or type(revision) is not int or revision < 1:
        raise TradingBoundaryError("portfolio_plan_identity_invalid")
    target = _id(plan.get("planId"))
    settings = _portfolio_settings(cursor, project_id, deck_id, card)
    current = next((record for record in (settings.get("portfolioPlans") or [])
                    if record["planId"] == target and record["revision"] == revision and record["kind"] == "plan"), None)
    if not current:
        raise TradingBoundaryError("portfolio_plan_revision_conflict")
    return current, settings


def validate_proposal_plan(cursor, project_id, deck_id, proposal):
    reference = proposal.portfolioPlan.model_dump(mode="json")
    current, settings = _exact_plan(cursor, project_id, deck_id, reference)
    if proposal.asset_class == "option":
        review = _review_for_plan(project_id, deck_id, reference["portfolioCardId"], current["draft"])
        if not review or proposal.instrument_identifier not in {leg["contract"] for leg in review["legs"]}:
            return {"status": "NEEDS_DATA", "reason": "Save and reopen the exact Options leg quotes on this plan."}
        quote = option_quote_preflight(review, settings["staleDataSeconds"])
        if quote["status"] == "indicative":
            return {"status": "quote_current", "reason": quote["reason"]}
    elif proposal.asset_class == "equity" and proposal.market.upper() == "US":
        quote = quote_time_preflight(proposal.instrument_identifier,
                                     proposal.quote.observed_at.isoformat() if proposal.quote else None,
                                     settings["staleDataSeconds"])
        if quote["status"] == "within_policy":
            return {"status": "quote_current", "reason": quote["reason"]}
    else:
        return {"status": "BLOCKED", "reason": "This instrument is outside the supported Alpaca equity and option paper route."}
    return {"status": "NEEDS_DATA", "reason": quote["reason"]}


def validate_plan_assessment(cursor, project_id, deck_id, plan, recommendation, proposals=()):
    current, settings = _exact_plan(cursor, project_id, deck_id, plan)
    card = plan["portfolioCardId"]
    for row in proposals:
        link = row["proposal"].get("portfolioPlan")
        if link and any(link[key] != plan[key] for key in ("portfolioCardId", "planId", "expectedRevision")):
            raise TradingBoundaryError("portfolio_plan_proposal_revision_mismatch")
    if recommendation not in {"RECOMMEND", "WATCH", "NO_TRADE", "WAIT", *OPERATIONAL_OUTCOMES}:
        raise TradingBoundaryError("portfolio_plan_assessment_recommendation_invalid")
    if "selection" in plan and recommendation != "RECOMMEND":
        raise TradingBoundaryError("quant_selection_requires_recommendation")
    for key in ("quantity", "exposureUsd"):
        value = plan.get(key)
        if value is not None and (type(value) not in {int, float} or not isfinite(value) or value <= 0):
            raise TradingBoundaryError("portfolio_plan_assessment_size_invalid")
    rank = plan.get("rank")
    if rank is not None and (type(rank) is not int or not 1 <= rank <= 100):
        raise TradingBoundaryError("portfolio_plan_assessment_rank_invalid")
    if recommendation in OPERATIONAL_OUTCOMES and any(plan.get(key) is not None for key in ("rank", "quantity", "exposureUsd")):
        raise TradingBoundaryError("portfolio_plan_unfinished_cannot_be_ranked_or_sized")
    if recommendation == "WAIT":
        if not plan.get("comparedWith"):
            raise TradingBoundaryError("portfolio_plan_wait_requires_compared_alternatives")
        if current["draft"]["options"]:
            review = _review_for_plan(project_id, deck_id, card, current["draft"])
            quoted = review and option_quote_preflight(review, settings["staleDataSeconds"])["status"] == "indicative"
        else:
            quoted = any(
                row["proposal"]["asset_class"] == "equity"
                and row["proposal"]["instrument_identifier"] == current["draft"]["symbol"]
                and quote_time_preflight(current["draft"]["symbol"],
                    (row["proposal"].get("quote") or {}).get("observed_at"),
                    settings["staleDataSeconds"])["status"] == "within_policy"
                for row in proposals
            )
        if not quoted:
            raise TradingBoundaryError("portfolio_plan_wait_requires_priced_comparison_use_needs_data")
    if recommendation == "RECOMMEND":
        quantity = plan.get("quantity")
        exposure = plan.get("exposureUsd")
        if not rank or type(quantity) is not int or not exposure:
            raise TradingBoundaryError("portfolio_plan_sized_recommendation_required")
        if current["draft"]["options"]:
            review = _review_for_plan(project_id, deck_id, card, current["draft"])
            if not review:
                raise TradingBoundaryError("portfolio_plan_quote_snapshot_required")
            verdict = option_quote_preflight(review, settings["staleDataSeconds"])
            if verdict["status"] != "indicative":
                raise TradingBoundaryError(verdict["reason"])
            if quantity != gcd(*(leg["quantity"] for leg in review["legs"])):
                raise TradingBoundaryError("portfolio_plan_quantity_does_not_match_saved_legs")
            payoff = review["scenario"]["combined"] or review["scenario"]["idea"]
            minimum_exposure = payoff["maxLoss"]
        else:
            symbol = current["draft"]["symbol"]
            equity = next((row["proposal"] for row in proposals if row["proposal"]["asset_class"] == "equity"
                           and row["proposal"]["instrument_identifier"] == symbol), None)
            quote = equity.get("quote") if equity else None
            verdict = quote_time_preflight(symbol, quote.get("observed_at") if quote else None, settings["staleDataSeconds"])
            if verdict["status"] != "within_policy":
                raise TradingBoundaryError(verdict["reason"])
            ask = quote.get("ask")
            minimum_exposure = round(ask * quantity, 2) if type(ask) in {int, float} and ask > 0 else None
        if minimum_exposure is None or exposure < minimum_exposure:
            raise TradingBoundaryError("portfolio_plan_exposure_does_not_cover_saved_terms")
        from app.python_models.trading_broker_observation import read_lumibot_paper_snapshot
        broker = read_lumibot_paper_snapshot()
        capacity = "optionsBuyingPowerUsd" if current["draft"]["options"] else "buyingPowerUsd"
        buying_power = broker.get("account", {}).get(capacity)
        if broker.get("connection", {}).get("status") != "available" or type(buying_power) not in {int, float}:
            raise TradingBoundaryError("portfolio_plan_buying_power_unavailable")
        if exposure > buying_power:
            raise TradingBoundaryError("portfolio_plan_insufficient_buying_power")
        if "selection" in plan:
            inputs = plan["selection"]
            if not isinstance(inputs, dict):
                raise TradingBoundaryError("quant_selection_terms_required")
            selected = next((row for row in proposals if str(row["proposal_id"]) == inputs.get("proposalId")), None)
            if selected is None:
                raise TradingBoundaryError("quant_selection_proposal_unlinked")
            selected_quote = (selected["proposal"].get("quote") or {}).get("observed_at")
            if quote_time_preflight(current["draft"]["symbol"], selected_quote,
                                    settings["staleDataSeconds"])["status"] != "within_policy":
                raise TradingBoundaryError("quant_selection_proposal_quote_stale")
            return selection_details(inputs, selected, plan, current["draft"], settings, broker)
