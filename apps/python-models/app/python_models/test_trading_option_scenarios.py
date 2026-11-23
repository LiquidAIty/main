# Entity: Trading
# Relationship: Verifies payoff aggregation, fee treatment and early-exit modeling for the Options workbench.

import pytest
from pydantic import ValidationError

from app.python_models.trading_option_scenarios import ScenarioDraft, ScenarioLeg, option_scenarios


def leg(right='call', side='buy', strike=45, premium=5.33, quantity=1, multiplier=100, volatility=None):
    return ScenarioLeg(right=right, side=side, strike=strike, premium=premium, quantity=quantity,
                       multiplier=multiplier, style='american', volatility=volatility)


def draft(legs, **kwargs):
    return ScenarioDraft(projectId='project', deckId='deck', cardId='designer',
                         expiry='2026-12-18', legs=legs,
                         **{'feesPerContract': 0, **kwargs})


@pytest.mark.parametrize(('spot', 'pnl'), [(48, -233), (60, 967)])
def test_rklb_saved_call(spot, pnl):
    result = option_scenarios(draft([leg()], spot=spot))
    assert result['idea'] == dict(netPremium=533, entryCost=533, maxLoss=533,
                                  maxProfit=None, breakevens=[50.33])
    assert next(row['idea'] for row in result['curve'] if row['price'] == spot) == pnl
    assert result['heatmap'] is None


@pytest.mark.parametrize(('right', 'sell_strike', 'breakeven'), [('call', 50, 47.2), ('put', 40, 42.8)])
def test_vertical_payoff_includes_both_legs_multiplier_and_fees(right, sell_strike, breakeven):
    idea = [leg(right, strike=45, premium=3, quantity=2, multiplier=10),
            leg(right, 'sell', sell_strike, 1, quantity=2, multiplier=10)]
    result = option_scenarios(draft(idea, feesPerContract=1))
    assert result['idea'] == dict(netPremium=40, entryCost=44, maxLoss=44, maxProfit=56, breakevens=[breakeven])


def test_matched_hedge_uses_total_cost_and_modeled_expiry_matches_intrinsic():
    idea = leg('put', premium=3, volatility=.4)
    hedge = leg(strike=50, premium=2, volatility=.35)
    result = option_scenarios(draft([idea], hedge=hedge, asOf='2026-11-20', rate=.04, dividendYield=0, feesPerContract=1))
    assert result['combined']['maxLoss'] == 502
    assert result['combined']['breakevens'] == pytest.approx([39.98, 55.02])
    assert result['heatmap']['dates'][-1] == '2026-12-18'
    for row in result['heatmap']['rows']:
        price = row['price']
        assert row['values'][-1] == pytest.approx(100 * (max(45-price, 0) + max(price-50, 0)) - 502)
    assert any(row['values'][0] != row['values'][-1] for row in result['heatmap']['rows'])


def test_unavailable_inputs_and_unbounded_short_call_are_explicit():
    result = option_scenarios(draft([leg(side='sell')], asOf='2026-11-20', rate=.04, dividendYield=0))
    assert result['idea']['maxLoss'] is None
    assert result['heatmap'] is None and 'each leg' in result['heatmapReason']
    with pytest.raises(ValidationError):
        leg(quantity=0)


def test_exact_frozen_vertical_is_readable_by_quant_and_rejects_changed_terms(monkeypatch):
    from app.python_models import trading_option_quotes as quotes
    from app.python_models.trading_contract import TradingBoundaryError

    monkeypatch.setattr(quotes, "_key", lambda: b"shared-test-key-for-quote-evidence" * 2)
    market = {
        "symbol": "RKLB", "provider": "Alpaca", "quoteFeed": "indicative", "underlyingPrice": 45.47,
        "underlyingAsOf": "2026-11-20T20:00:00Z", "contracts": [],
    }
    for strike, contract, bid, ask in ((45, "RKLB261218C00045000", 5.01, 5.33),
                                        (50, "RKLB261218C00050000", 2.91, 3.08)):
        market["contracts"].append({
            "strike": strike, "contract": contract, "right": "call", "expiry": "2026-12-18",
            "style": "american", "multiplier": 100, "bid": bid, "ask": ask, "bidSize": 10, "askSize": 20,
            "latestQuoteAt": "2026-11-20T20:59:59Z", "deliverables": [{"symbol": "RKLB", "type": "equity", "amount": "100"}],
        })
    quotes.attest_option_chain("project", "deck", market)
    legs = [leg(premium=5.33).model_copy(update={"contract": market["contracts"][0]["contract"]}),
            leg(side="sell", strike=50, premium=2.91).model_copy(update={"contract": market["contracts"][1]["contract"]})]
    intended = draft(legs, spot=45.47, underlying="RKLB", quoteBasis="market",
                     quoteProofs=[row["quoteProof"] for row in market["contracts"]])
    code = quotes.seal_option_review(intended)
    quant = quotes.read_option_review("project", "deck", "quant", code)
    assert [(row["contract"], row["bid"], row["ask"], row["bidSize"], row["latestQuoteAt"]) for row in quant["legs"]] == [
        (row["contract"], row["bid"], row["ask"], 10, row["latestQuoteAt"]) for row in market["contracts"]
    ]
    assert quant["scenario"]["idea"]["maxLoss"] == pytest.approx(242)
    assert quant["scenario"]["idea"]["maxProfit"] == pytest.approx(258)
    trader = quotes.read_option_review("project", "deck", "trader", code, include_chart=True)
    assert trader["scenario"] == option_scenarios(intended)
    with pytest.raises(TradingBoundaryError, match="Project and deck"):
        quotes.read_option_review("foreign-project", "deck", "quant", code)
    changed = intended.model_copy(update={"legs": [legs[0], legs[1].model_copy(update={"premium": 3.10})]})
    with pytest.raises(TradingBoundaryError, match="does not match"):
        quotes.seal_option_review(changed)


def test_historical_rklb_ask_can_be_watched_but_not_recommended(monkeypatch):
    from datetime import datetime, timezone
    from app.python_models import trading_option_quotes, trading_portfolio_plans
    from app.python_models.trading_contract import TradingBoundaryError

    plan_id = "11111111-a111-4111-8111-111111111111"
    draft_row = {"planId": plan_id, "revision": 1, "kind": "plan",
                 "draft": {"symbol": "RKLB", "options": None, "status": "watch"}}
    sleeve = {"planId": "22222222-a222-4222-8222-222222222222", "revision": 1, "kind": "sleeve",
              "draft": {"status": "OPEN"}}
    settings = {"portfolioPlans": [draft_row, sleeve], "staleDataSeconds": 900}
    monkeypatch.setattr(trading_portfolio_plans, "_portfolio_settings", lambda *_: settings)
    original_check = trading_option_quotes.quote_time_preflight
    monkeypatch.setattr(trading_portfolio_plans, "quote_time_preflight",
                        lambda *args: original_check(*args, now=datetime(2026, 11, 22, tzinfo=timezone.utc)))
    old = [{"proposal": {"asset_class": "equity", "instrument_identifier": "RKLB",
                         "quote": {"ask": 47.86, "observed_at": "2026-11-20T20:59:59+00:00"}}}]
    revision = {"portfolioCardId": "trading", "planId": plan_id, "expectedRevision": 1,
                "rank": 1, "quantity": 30, "exposureUsd": 1435.80}
    with pytest.raises(TradingBoundaryError, match="Refresh or choose a priced alternative"):
        trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", revision, "RECOMMEND", old)
    trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", revision, "WATCH", old)
    trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", revision, "NO_TRADE", [])
    comparison = {"portfolioCardId": "trading", "planId": plan_id, "expectedRevision": 1,
                  "comparedWith": ["cash"]}
    with pytest.raises(TradingBoundaryError, match="use_needs_data"):
        trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", comparison, "WAIT", old)
    for outcome in ("NEEDS_DATA", "BLOCKED", "ERROR"):
        trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", comparison, outcome, old)
        with pytest.raises(TradingBoundaryError, match="unfinished_cannot_be_ranked"):
            trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", revision, outcome, old)
    priced = [{"proposal": {**old[0]["proposal"], "quote": {"ask": 47.86, "observed_at": "2026-11-21T23:59:59Z"}}}]
    trading_portfolio_plans.validate_plan_assessment(None, "project", "deck", comparison, "WAIT", priced)
    assert sleeve["draft"]["status"] == "OPEN"


def test_two_priced_alternatives_keep_exact_size_and_combined_risk(monkeypatch):
    from datetime import datetime, timezone
    from app.python_models import trading_broker_observation, trading_option_quotes as quotes, trading_portfolio_plans as plans
    from app.python_models.trading_contract import TradingBoundaryError

    monkeypatch.setattr(quotes, "_key", lambda: b"test-key-for-two-signed-candidates" * 2)
    monkeypatch.setattr(plans, "option_quote_preflight", lambda review, limit: quotes.option_quote_preflight(
        review, limit, now=datetime(2026, 11, 20, 20, 59, tzinfo=timezone.utc)))
    monkeypatch.setattr(trading_broker_observation, "read_lumibot_paper_snapshot", lambda: {
        "connection": {"status": "available"}, "account": {"portfolioValueUsd": 100_000, "optionsBuyingPowerUsd": 100_000},
    })
    records, references = [], []
    for rank, right, strike, units in ((1, "put", 42, 2), (2, "call", 50, 1)):
        legs = [leg(right, strike=45, premium=4, quantity=units), leg(right, "sell", strike, 2, quantity=units)]
        chain = {"symbol": "RKLB", "provider": "fixture", "quoteFeed": "indicative", "underlyingPrice": 45,
                 "underlyingAsOf": "2026-11-20T20:58:30Z", "contracts": []}
        for idx, item in enumerate(legs):
            contract = f"RKLB261218{right[0].upper()}{int(item.strike * 1000):08}"
            legs[idx] = item.model_copy(update={"contract": contract})
            chain["contracts"].append({"strike": item.strike, "contract": contract, "right": right,
                "expiry": "2026-12-18", "style": "american", "multiplier": 100,
                "bid": item.premium - (0.2 if idx == 0 else 0), "ask": item.premium + (0 if idx == 0 else 0.2),
                "bidSize": 10, "askSize": 15, "latestQuoteAt": "2026-11-20T20:58:31Z",
                "deliverables": [{"symbol": "RKLB", "type": "equity", "amount": "100"}]})
        quotes.attest_option_chain("project", "deck", chain)
        hedge = legs[0].model_copy(update={"quantity": units}) if rank == 1 else None
        sealed = quotes.seal_option_review(draft(legs, hedge=hedge, spot=45, underlying="RKLB", quoteBasis="market",
            quoteProofs=[row["quoteProof"] for row in chain["contracts"]] + ([chain["contracts"][0]["quoteProof"]] if hedge else [])))
        review = quotes.read_option_review("project", "deck", "quant", sealed)
        assert [(row["contract"], row["quoteFeed"], row["askSize"]) for row in review["legs"]] == [
            (item.contract, "indicative", 15) for item in ([*legs, hedge] if hedge else legs)]
        plan_id = f"{rank}1111111-a111-4111-8111-111111111111"
        records.append({"planId": plan_id, "revision": 2, "kind": "plan", "draft": {"symbol": "RKLB", "options": {
            "quoteSnapshot": sealed, "expiry": "2026-12-18", "quoteBasis": "market", "feesPerContract": 0,
            "legs": [item.model_dump() for item in legs], "hedge": hedge.model_dump() if hedge else None}}})
        references.append({"portfolioCardId": "trading", "planId": plan_id, "expectedRevision": 2,
                           "rank": rank, "quantity": units, "exposureUsd": 1200 if hedge else 200})
    monkeypatch.setattr(plans, "_portfolio_settings", lambda *_: {"portfolioPlans": records, "staleDataSeconds": 900})
    for reference in references:
        plans.validate_plan_assessment(None, "project", "deck", reference, "RECOMMEND")
    preferred = references[0]
    for exposure in (2500, 15000):
        plans.validate_plan_assessment(None, "project", "deck", {**preferred, "exposureUsd": exposure}, "RECOMMEND")
    for patch, reason in (({"quantity": 1}, "does_not_match_saved_legs"),
                          ({"exposureUsd": 400}, "does_not_cover_saved_terms"),
                          ({"exposureUsd": 100000.01}, "insufficient_buying_power")):
        with pytest.raises(TradingBoundaryError, match=reason):
            plans.validate_plan_assessment(None, "project", "deck", {**preferred, **patch}, "RECOMMEND")
