# Entity: Trading
# Relationship: Verifies payoff aggregation, fee treatment and early-exit modeling for the Options workbench.

import pytest
from pydantic import ValidationError

from app.python_models.trading_option_scenarios import ScenarioDraft, ScenarioLeg, forecast_expiry_scenarios, option_scenarios


def leg(right='call', side='buy', strike=45, premium=5.33, quantity=1, multiplier=100, volatility=None):
    return ScenarioLeg(right=right, side=side, strike=strike, premium=premium, quantity=quantity,
                       multiplier=multiplier, style='american', volatility=volatility)


def draft(legs, **kwargs):
    return ScenarioDraft(projectId='project', deckId='deck', cardId='designer',
                         expiry='2026-12-18', legs=legs,
                         **{'feesPerContract': 0, **kwargs})


def test_kronos_base_is_selectable_for_candles_without_a_count_vote():
    from app.python_models.forecast_components import COMPONENTS, forecast_tool_id, supports_position_count

    base='kronos-base.ohlc'
    assert forecast_tool_id(base)=='trading.forecast_candles'
    assert not supports_position_count(COMPONENTS[base])
    assert supports_position_count(COMPONENTS['kronos-mini.ohlc'])


@pytest.mark.parametrize(('component','model'),[('kronos-mini.ohlc','Kronos Mini'),('kronos-base.ohlc','Kronos Base')])
def test_saved_paths_keep_unknown_touches_and_terminal_validity_separate(component,model):
    request=draft([leg(strike=50,premium=2)],underlying='SPY',feesPerContract=1)
    targets=['2026-12-17T05:00:00+00:00','2026-12-18T05:00:00+00:00']
    def cell(step,low,close,high):
        return dict(step=step,timestamp=targets[step-1],low=low,open=close,close=close,high=high)
    forecast=dict(status='complete',component=component,marketData=dict(symbol='SPY',timeframe='1Day'),
                  targets=targets,native=dict(candles=dict(samplePaths=[
                      dict(points=[cell(1,45,46,49),cell(2,46,48,49)]),
                      dict(points=[cell(1,45,47,49)]),
                      dict(points=[cell(2,48,53,54)]),
                  ])))
    result=forecast_expiry_scenarios(request,forecast,option_scenarios(request))
    assert result['model']==model
    assert result['samples']==3 and result['completeRangeSamples']==1 and result['validTerminalSamples']==2
    assert result['touches']==[dict(right='call',strike=50.,observed=1,unknown=1)]
    assert result['expiryPayoffs']==[-201.,99.]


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




def test_historical_rklb_quote_is_stale_under_the_current_quote_policy():
    from datetime import datetime, timezone
    from app.python_models.trading_option_quotes import quote_time_preflight

    result = quote_time_preflight("RKLB", "2026-11-20T20:59:59Z", 900,
                                  now=datetime(2026, 11, 22, tzinfo=timezone.utc))
    assert result["status"] == "stale"





