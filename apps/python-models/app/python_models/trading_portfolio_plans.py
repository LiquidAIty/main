# Entity: Trading
# Relationship: Reads exact historical Portfolio revisions for existing broker records and previously cited option evidence.

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_option_quotes import read_option_review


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


def _exact_plan(cursor, project_id, deck_id, reference):
    """Load one retired plan revision solely to interpret already recorded evidence or a broker order."""
    card = reference.get("portfolioCardId")
    revision = reference.get("expectedRevision")
    if not card or type(revision) is not int or revision < 1:
        raise TradingBoundaryError("portfolio_plan_identity_invalid")
    target = _id(reference.get("planId"))
    settings = _portfolio_settings(cursor, project_id, deck_id, card)
    cursor.execute("""SELECT item.value AS plan FROM ag_catalog.agent_cards c
        JOIN ag_catalog.agent_card_revisions r ON r.project_id=c.project_id AND r.deck_id=c.deck_id AND r.card_id=c.card_id
        CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(r.runtime_extension_config #> '{configuration,trading,portfolioPlans}')='array'
            THEN r.runtime_extension_config #> '{configuration,trading,portfolioPlans}' ELSE '[]'::jsonb END) item
        WHERE c.project_id=%s AND c.deck_id=%s AND c.card_id=%s AND item.value->>'planId'=%s
          AND item.value->>'revision'=%s AND item.value->>'kind'='plan'
        ORDER BY r.revision_number LIMIT 1""", (project_id, deck_id, card, target, str(revision)))
    retained = cursor.fetchone()
    if not retained:
        raise TradingBoundaryError("portfolio_plan_revision_conflict")
    try:
        plan = SavedPortfolioPlan.model_validate(retained["plan"]).model_dump(mode="json")
    except ValidationError:
        raise TradingBoundaryError("portfolio_plan_terms_invalid") from None
    return plan, settings
