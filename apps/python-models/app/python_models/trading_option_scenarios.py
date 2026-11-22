# Entity: Trading
# Relationship: Calculates expiry payoffs and explicitly modeled early-exit scenarios for an unexecuted same-expiry option draft.

from datetime import date, timedelta
from math import exp, sqrt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.python_models.trading_contract import TradingBoundaryError
from app.python_models.trading_proposals import option_intrinsic


class ScenarioLeg(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    right: Literal['call', 'put']
    side: Literal['buy', 'sell']
    strike: float = Field(gt=0, le=1e6)
    quantity: int = Field(gt=0, le=10000)
    multiplier: int = Field(gt=0, le=10000)
    premium: float = Field(ge=0, le=1e6)
    style: Literal['american', 'european'] | None = None
    volatility: float | None = Field(default=None, gt=0, le=5)
    contract: str | None = Field(default=None, max_length=40)


class ScenarioDraft(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    projectId: str
    deckId: str
    cardId: str
    legs: list[ScenarioLeg] = Field(min_length=1, max_length=4)
    hedge: ScenarioLeg | None = None
    expiry: str
    spot: float | None = Field(default=None, gt=0, le=1e6)
    feesPerContract: float = Field(ge=0, le=1e5)
    asOf: str | None = None
    rate: float | None = Field(default=None, ge=-.5, le=1)
    dividendYield: float | None = Field(default=None, ge=0, le=1)
    underlying: str | None = Field(default=None, max_length=32)
    quoteBasis: Literal['market', 'mid'] | None = None
    quoteProofs: list[str] = Field(default_factory=list, max_length=5)


def _units(leg):
    return leg.quantity * leg.multiplier * (1 if leg.side == 'buy' else -1)


def _modeled_option(leg, spot, days, rate, dividend):
    if days == 0:
        return option_intrinsic(leg.right, leg.strike, spot)
    # Recombining Cox–Ross–Rubinstein tree. American exercise is checked at each node.
    steps = 100
    dt = days / (365 * steps)
    up = exp(leg.volatility * sqrt(dt))
    down = 1 / up
    if up == down:
        raise ValueError('IV is too small for the scenario model.')
    prob = (exp((rate - dividend) * dt) - down) / (up - down)
    if not 0 <= prob <= 1:
        raise ValueError('Rate, dividend yield and IV are incompatible with the scenario model.')
    discount = exp(-rate * dt)
    values = [option_intrinsic(leg.right, leg.strike, spot * up ** (2 * i - steps))
              for i in range(steps + 1)]
    for level in range(steps - 1, -1, -1):
        for i in range(level + 1):
            hold = discount * (prob * values[i + 1] + (1 - prob) * values[i])
            values[i] = max(hold, option_intrinsic(leg.right, leg.strike, spot * up ** (2 * i - level))) if leg.style == 'american' else hold
    return values[0]


def option_scenarios(draft: ScenarioDraft) -> dict:
    try:
        expiry = date.fromisoformat(draft.expiry)
        as_of = date.fromisoformat(draft.asOf) if draft.asOf else None
    except ValueError as exc:
        raise TradingBoundaryError('Enter valid scenario dates.') from exc
    idea = draft.legs
    total = [*idea, draft.hedge] if draft.hedge else idea
    strikes = sorted({leg.strike for leg in total})
    centers = [*strikes, draft.spot] if draft.spot else strikes
    low, high = min(centers) * .65, max(centers) * 1.35

    def debit(legs):
        return sum(leg.premium * _units(leg) for leg in legs)

    def costs(legs):
        return debit(legs) + draft.feesPerContract * sum(leg.quantity for leg in legs)

    def pnl(legs, price):
        return sum(option_intrinsic(leg.right, leg.strike, price) * _units(leg) for leg in legs) - costs(legs)

    def bounds(legs):
        breakpoints = [0, *sorted({leg.strike for leg in legs})]
        values = [pnl(legs, price) for price in breakpoints]
        tail = sum(_units(leg) for leg in legs if leg.right == 'call')
        roots = []
        for x, y, a, b in zip(breakpoints, breakpoints[1:], values, values[1:]):
            if a * b < 0:
                roots.append(x - a * (y - x) / (b - a))
        roots.extend(x for x, y in zip(breakpoints, values) if abs(y) < 1e-8)
        if tail * values[-1] < 0:
            roots.append(breakpoints[-1] - values[-1] / tail)
        return dict(netPremium=debit(legs), entryCost=costs(legs),
                    maxLoss=None if tail < 0 else max(0, -min(values)),
                    maxProfit=None if tail > 0 else max(0, max(values)), breakevens=sorted(set(roots)))

    result = dict(idea=bounds(idea), combined=bounds(total) if draft.hedge else None)
    extremes = [low, high, *result['idea']['breakevens']]
    if result['combined']:
        extremes.extend(result['combined']['breakevens'])
    low, high = max(0, min(extremes) * .95), max(extremes) * 1.05
    prices = sorted({low, high, *centers, *result['idea']['breakevens'],
                     *(result['combined'] or {}).get('breakevens', [])})
    result.update(curve=[dict(price=price, idea=pnl(idea, price),
                             combined=pnl(total, price) if draft.hedge else None) for price in prices], heatmap=None)
    if (not as_of or as_of >= expiry or draft.rate is None or draft.dividendYield is None
            or any(leg.volatility is None or leg.style is None for leg in total)):
        result['heatmapReason'] = 'Pre-expiry modeling requires a date before expiry, each leg’s IV and exercise style, a rate and a dividend yield.'
        return result
    span = (expiry - as_of).days
    if span > 730:
        result['heatmapReason'] = 'The scenario model supports valuation dates within two years of expiry.'
        return result
    dates = [as_of + timedelta(days=offset) for offset in sorted({round(span * i / 6) for i in range(7)})]
    grid_prices = [low + (high - low) * i / 10 for i in range(10, -1, -1)]
    try:
        entry = costs(total)
        result['heatmap'] = dict(dates=[day.isoformat() for day in dates], rows=[dict(price=price, values=[
            sum(_modeled_option(leg, price, (expiry - day).days, draft.rate, draft.dividendYield) * _units(leg)
                for leg in total) - entry for day in dates]) for price in grid_prices])
    except ValueError as error:
        result['heatmapReason'] = str(error)
    return result
