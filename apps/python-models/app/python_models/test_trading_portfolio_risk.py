# Entity: Trading
# Relationship: Tests aligned shocks, comparable downside summaries and exact saved option valuation in Quant risk.

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from app import mcp_auth
from app.python_models import trading_evidence, trading_portfolio_risk, trading_run
from app.python_models.test_trading_evidence_operations import call
from app.python_models.test_trading_proposals import proposal
from app.python_models.trading_portfolio_risk import _joint_shocks, _proposal_pnl, _summaries


def test_saved_choices_show_original_quote_and_cutoff_without_filling_missing_terms(monkeypatch):
    connection = Mock()
    connection.cursor.return_value = nullcontext(Mock())
    monkeypatch.setattr(trading_portfolio_risk, "connect_postgres", lambda: nullcontext(connection))
    monkeypatch.setattr(trading_portfolio_risk, "_quant_reader", Mock())
    row = {"card_id": "designer", "author": "Designer", "proposal_id": "one",
           "created_at": datetime(2026, 11, 24, tzinfo=timezone.utc),
           "proposal": {"underlying": "RKLB", "asset_class": "equity", "side": "long"}}
    cutoff, observed = "2026-11-24T01:00:00Z", "2026-11-23T17:09:00Z"
    dated = dict(row, proposal_id="two", proposal=dict(row["proposal"], analystForecastId="book",
                 information_cutoff=cutoff, quote={"observed_at": observed}, round_trip_cost=0))
    monkeypatch.setattr(trading_portfolio_risk, "_proposals", lambda *_: [row, dated])
    old, saved = trading_portfolio_risk.list_risk_proposals("project", "deck", "quant")
    assert old["analystForecastId"] is old["quoteObservedAt"] is old["informationCutoff"] is None
    assert not old["costRecorded"] and saved["costRecorded"]
    assert (saved["analystForecastId"], saved["quoteObservedAt"], saved["informationCutoff"]) == ("book", observed, cutoff)


def test_joint_shocks_keep_non_overlapping_shared_scenarios():
    stock = np.array([100, 101, 110, 105, 99])
    hedge = np.array([200, 198, 190, 196, 209])
    np.testing.assert_allclose(_joint_shocks(stock, 2), [.1, -.1])
    np.testing.assert_allclose(_joint_shocks(hedge, 2), [-.05, .1])
    scenarios = _joint_shocks(stock, 2) + _joint_shocks(hedge, 2)
    np.testing.assert_allclose(scenarios, [.05, 0], atol=1e-12)


def test_common_bins_and_loss_tail_keep_cash_zero():
    series = [{"values": np.zeros(20)}, {"values": np.array([-50] + [10] * 19)}, {"reason": "missing terms"}]
    edges = _summaries(series)
    assert edges[0] == -50 and edges[-1] == 10
    assert sum(series[0]["bins"]) == sum(series[1]["bins"]) == 20
    assert series[0]["historicalLossFraction"] == 0
    assert series[1]["historicalLossFraction"] == .05
    assert series[1]["tailMeanUsd"] == -50 and "bins" not in series[2]


def test_option_repricing_uses_saved_premium_multiplier_and_cost_at_expiry():
    saved = {"expiry": "2026-12-18", "assumptions": {"rate": .04, "dividendYield": 0},
        "legs": [{"contract": "X261218C00100000", "right": "call", "side": "buy", "strike": 100,
                  "quantity": 1, "multiplier": 100, "premium": 2, "style": "american", "volatility": .25}]}
    loaded = (SimpleNamespace(round_trip_cost=3), {}, saved)
    values, exposure = _proposal_pnl(loaded, np.array([-.1, .1]), 100., datetime(2026, 12, 18))
    np.testing.assert_allclose(values, [-203, 797])
    assert exposure == 203
    before, _ = _proposal_pnl(loaded, np.array([0.]), 100., datetime(2026, 12, 11))
    assert before[0] > -203
    with pytest.raises(ValueError, match="past expiration"):
        _proposal_pnl(loaded, np.array([0.]), 100., datetime(2026, 12, 21))






