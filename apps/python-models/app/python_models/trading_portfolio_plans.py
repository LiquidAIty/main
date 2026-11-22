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

    @model_validator(mode="after")
    def clean_refs(self):
        if any(not ref.strip() or len(ref) > 250 for ref in self.sourceRefs):
            raise ValueError("Invalid evidence reference.")
        if any(not item or len(item) > 32 or not item.replace(".", "").replace("-", "").isalnum() for item in self.watch):
            raise ValueError("Invalid watch symbol.")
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
                (plan.draft.symbol or plan.draft.options or plan.draft.sleeveId or plan.draft.budgetUsd <= 0)):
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


def read_portfolio_plans(*, project_id, deck_id, portfolio_card_id, reader_card_id=None, plan_id=None):
    from app.python_models.trading_evidence import require_evidence_card
    with connect_postgres() as connection, connection.cursor(row_factory=dict_row) as cursor:
        settings = _portfolio_settings(cursor, project_id, deck_id, portfolio_card_id)
        records = settings.get("portfolioPlans") or []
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
    for record in records:
        assessment = reviews.get((record["planId"], record["revision"]))
        record["assessmentId"] = str(assessment["assessment_id"]) if assessment else None
        if assessment:
            record["assessment"] = {
                "outcome": assessment["content"]["recommendation"], "reason": assessment["content"]["summary"],
                **{key: assessment["reference"][key] for key in ("rank", "quantity", "exposureUsd") if key in assessment["reference"]},
            }
        try:
            quote = _review_for_plan(project_id, deck_id, portfolio_card_id, record["draft"])
        except TradingBoundaryError as err:
            record["quoteStatus"] = str(err)
            continue
        if quote:
            record["draft"]["modeledRiskUsd"] = (quote["scenario"]["combined"] or quote["scenario"]["idea"])["maxLoss"]
            record["quotePreflight"] = option_quote_preflight(quote, settings["staleDataSeconds"])
            record["paperExecution"] = {"status": "simulation_only", "reason":
                "The configured brokerage route currently submits equity opening buys only."}
            if plan_id:
                record["quoteReview"] = quote
    return {"portfolioCardId": portfolio_card_id, "plans": records}


def validate_plan_assessment(cursor, project_id, deck_id, plan, recommendation, proposals=()):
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
    if recommendation not in {"RECOMMEND", "WATCH", "NO_TRADE", "WAIT"}:
        raise TradingBoundaryError("portfolio_plan_assessment_recommendation_invalid")
    for key in ("quantity", "exposureUsd"):
        value = plan.get(key)
        if value is not None and (type(value) not in {int, float} or not isfinite(value) or value <= 0):
            raise TradingBoundaryError("portfolio_plan_assessment_size_invalid")
    rank = plan.get("rank")
    if rank is not None and (type(rank) is not int or not 1 <= rank <= 100):
        raise TradingBoundaryError("portfolio_plan_assessment_rank_invalid")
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
        value = broker.get("account", {}).get("portfolioValueUsd")
        buying_power = broker.get("account", {}).get("buyingPowerUsd")
        if (broker.get("connection", {}).get("status") != "available" or type(value) not in {int, float}
                or type(buying_power) not in {int, float}):
            raise TradingBoundaryError("portfolio_plan_current_risk_limit_unavailable")
        if exposure > min(.05 * value, buying_power):
            raise TradingBoundaryError("portfolio_plan_exposure_ceiling_exceeded")
