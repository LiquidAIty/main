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


@pytest.fixture
def signed_t_and_wmt(monkeypatch):
    from app import mcp_catalog_runtime

    workflow = '91d34efd-0298-5cdc-8458-710a99a817a7'
    t_id = 'b67045dc-22af-574b-982e-55f6935e1f81'
    wmt_id = 'c4c269fb-97bb-5a72-b422-d103eae86958'
    terms = dict(analystForecastId='8d28fc22-f9e7-4f14-8882-602116753596', quantity=10,
                 information_cutoff='2026-11-23T07:26:00Z', horizon_end='2027-02-23T21:00:00Z',
                 round_trip_cost=None)
    # Replay the authored economics with test signatures; the original delivery tokens expire.
    pair = [dict(contributionId=t_id, kind='primary', producerCardId='designer', terms=proposal(**terms,
                underlying='T', instrument_identifier='T', entry_conditions='Conditional limit at 22.31.',
                quote=dict(bid=21.33, ask=23.69, observed_at='2026-11-20T21:00:00Z', source_reference='Recorded T quote.'))),
            dict(contributionId=wmt_id, kind='alternative', producerCardId='hedger', terms=proposal(**terms,
                 underlying='WMT', instrument_identifier='WMT', entry_conditions='Conditional limit at 128.04.', quote=None))]
    grants = ['trading.compare_proposals', 'portfolio.risk_distribution', 'trading.backtest', 'trading.read_evidence']
    monkeypatch.setattr(mcp_auth, 'INTERNAL_MCP_SECRET', 'test-signing-key-' * 3)
    monkeypatch.setattr(mcp_auth, 'authenticated_project_context', lambda: dict(projectId='project', deckId='deck',
        callerCardId='quant', conversationId='conversation', grantedTools=grants))
    monkeypatch.setattr(mcp_auth, 'internal_mcp_principal', lambda: {'kind': 'card-runtime', 'profile': 'quant-analyst'})
    monkeypatch.setattr(mcp_catalog_runtime, 'published_mcp_tool_names', lambda: frozenset(grants))
    tokens = [trading_run._seal('project', 'deck', 'tp1', item | dict(runId=workflow, producerRevisionId='fixture',
              expiresAt=(datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat())) for item in pair]
    cursor = Mock()
    cursor.fetchall.return_value = []
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    for owner in (trading_evidence, trading_portfolio_risk):
        monkeypatch.setattr(owner, 'connect_postgres', lambda: nullcontext(connection))
        monkeypatch.setattr(owner, 'require_evidence_card', lambda *args: {'runtime_profile': 'quant-analyst'})
    return (dict(primaryToken=tokens[0], alternativeToken=tokens[1], proposedEntryPrices={t_id: 22.31, wmt_id: 128.04}),
            [t_id, wmt_id], workflow, cursor)


def test_t_and_wmt_match_proposed_limits_and_one_portfolio_snapshot(signed_t_and_wmt, monkeypatch):
    request, ids, workflow, cursor = signed_t_and_wmt
    compare = call('trading.compare_proposals', request | {'underlyingPrices': [20, 22.31, 24.50],
                   'alternativeUnderlyingPrices': [120, 128.04, 136]})
    assert not compare['isError']
    payoff = compare['structuredContent']
    assert payoff['workflowId'] == workflow and not payoff['execution_authorized']
    assert (payoff['original_proposal_id'], payoff['opposing_proposal_id']) == tuple(ids)
    assert [row['original']['gross_pnl'] for row in payoff['scenarios']] == pytest.approx([-23.10, 0, 21.90])
    assert [row['opposing']['gross_pnl'] for row in payoff['scenarios']] == pytest.approx([-80.40, 0, 79.60])
    for name, price, downside in [('primary', 22.31, 223.10), ('alternative', 128.04, 1280.40)]:
        basis = payoff['proposalEvidence'][name]['economics']
        assert basis['entry_price'] == price and basis['entry_price_basis'] == 'proposed_limit'
        assert basis['maximum_loss']['gross'] == pytest.approx(downside)
        assert basis['maximum_loss']['including_assumed_costs'] is None
    assert payoff['proposalEvidence']['primary']['terms']['quote']['ask'] == 23.69
    assert payoff['proposalEvidence']['alternative']['terms']['quote'] is None

    now = pd.Timestamp.now(tz='UTC').normalize()
    windows = [(stamp, stamp + pd.Timedelta(hours=1)) for stamp in
               pd.date_range(now - pd.Timedelta(days=240), periods=280, freq='D')]
    monkeypatch.setattr(trading_portfolio_risk, '_bar_windows', lambda *_: windows)
    returns = {'T': 1.002, 'WMT': .999, 'SPY': 1.001}
    monkeypatch.setattr(trading_portfolio_risk, '_history', lambda symbol, start, end, dates:
        (100 * returns[symbol] ** np.arange(len(dates)), {'symbol': symbol}))
    portfolio = Mock(return_value={'connection': {'status': 'available'}, 'observedAt': 'broker-snapshot',
        'positions': [dict(symbol='SPY', assetClass='us_equity', side='long', quantity=2, currentPrice=600)],
        'allocation': {'portfolioValueUsd': 100_000}})
    monkeypatch.setattr(trading_portfolio_risk, 'read_portfolio_context', portfolio)
    risk = call('portfolio.risk_distribution', request | {'portfolioCardId': 'trader', 'proposalIds': ids})
    assert not risk['isError']
    result = risk['structuredContent']
    assert result['workflowId'] == workflow and result['portfolioObservedAt'] == 'broker-snapshot'
    assert result['pnlBasis'] == 'gross_before_costs' and not result['executionAuthorized']
    for horizon in result['horizons']:
        base, t, wmt, combined = horizon['series']
        n = horizon['sessions']
        assert [t['id'], wmt['id']] == ids
        assert [base['samples']] * 3 == [t['samples'], wmt['samples'], combined['samples']]
        assert t['expectedPnlUsd'] - base['expectedPnlUsd'] == pytest.approx(223.10 * (1.002**n - 1))
        assert wmt['expectedPnlUsd'] - base['expectedPnlUsd'] == pytest.approx(1280.40 * (.999**n - 1))
        assert combined['expectedPnlUsd'] == pytest.approx(t['expectedPnlUsd'] + wmt['expectedPnlUsd'] - base['expectedPnlUsd'])
    portfolio.assert_called_once_with(project_id='project', deck_id='deck', card_id='trader', include_broker_state=True)
    cursor.execute.assert_not_called()


def test_required_operations_return_exact_error_instead_of_a_comparison(signed_t_and_wmt, monkeypatch):
    request, ids, workflow, _ = signed_t_and_wmt
    compare = call('trading.compare_proposals', request | {'underlyingPrices': [22.31],
        'alternativeUnderlyingPrices': [128.04], 'proposedEntryPrices': {ids[0]: 22.31}})
    risk = call('portfolio.risk_distribution', {'portfolioCardId': 'trader', 'proposalIds': ids})
    monkeypatch.setattr(trading_evidence, 'read_evidence', Mock(side_effect=trading_evidence.TradingBoundaryError('count_data_unreachable')))
    cutoff = dict(symbol='T', timeframe='1Day', horizon=20, cutoff='2026-11-20T21:00:00Z')
    count = call('trading.read_evidence', {'countContext': cutoff})
    for response, operation, reason, reference in (
        (compare, 'trading.compare_proposals', 'current_proposal_entry_price_required', {'contributionId': ids[1], 'workflowId': workflow}),
        (risk, 'portfolio.risk_distribution', 'portfolio_risk_proposal_reference_unresolved', {'proposalIds': ids}),
        (count, 'trading.read_evidence', 'count_data_unreachable', {'countContext': cutoff}),
    ):
        assert response['isError'] is True
        diagnostic = response['structuredContent']
        assert diagnostic['status'] == 'ERROR' and diagnostic['operation'] == operation and diagnostic['reason'] == reason
        assert diagnostic['correctiveAction'] and reference.items() <= diagnostic['reference'].items()
        assert 'horizons' not in diagnostic and 'scenarios' not in diagnostic
