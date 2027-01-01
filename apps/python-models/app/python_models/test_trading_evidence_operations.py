"""MCP SDK dispatch and real observation calculations; market I/O remains a fixture."""
# Entity: Trading
# Relationship: Proves saved grant and Hermes provenance injection for the proposal workflow, plus honest incomplete/observed outcomes from bounded completed-bar reads.

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator
from mcp.types import CallToolRequestParams

from app import mcp_auth, mcp_catalog_runtime, mcp_host
from app.python_models import alpaca_market_data as market, trading_evidence as records
from app.python_models.trading_tool_operations import trading_backtest_model_tool, trading_tool_operation_definitions
from app.python_models.test_trading_proposals import proposal, option
from app.python_models.trading_proposals import parse_proposal, invert_terms


@pytest.fixture
def dispatch(monkeypatch):
    context = dict(projectId="project-a", deckId="deck-a", callerCardId="designer-card", conversationId="conversation-a",
                   grantedTools=["trading.read_evidence"])
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: context)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {"kind": "card-runtime", "profile": "designer"})
    monkeypatch.setattr(mcp_catalog_runtime, "published_mcp_tool_names", lambda: frozenset(context["grantedTools"]))
    return context


def call(name, arguments, meta=None):
    return asyncio.run(mcp_host._server_call_tool(None, CallToolRequestParams(name=name, arguments=arguments, meta=meta))).model_dump(by_alias=True)


def test_quant_preview_sizes_from_verified_position_count(monkeypatch):
    from app.python_models import trading_workbench_runs

    from app.python_models.trade_count import COUNT_PROJECTION

    evidence=dict(investmentCount=3.,directionalCount=3.,countProjection='retired-count',sizingPopulation=4)
    refresh=Mock(return_value=dict(forecastEvidence=[evidence],tradeSide='buy'))
    monkeypatch.setattr(trading_workbench_runs,'refresh_execution_forecast',refresh)
    options=dict(projectId='p',deckId='d',_callerCardId='quant',workbenchRunId='fit-run',
                 forwardConfigurationId='pinned',baseQuantity=4,maximumOpeningQuantity=12)
    result=asyncio.run(trading_backtest_model_tool(**options))
    assert result['openingSize']['quantity']==4
    assert result['openingSize']['status']=='original_size'
    evidence.update(countProjection=COUNT_PROJECTION)
    result=asyncio.run(trading_backtest_model_tool(**options))
    assert result['openingSize']['quantity']==12
    evidence.update(investmentCount=.75,referencePrice=100)
    opening=asyncio.run(trading_backtest_model_tool(**options))['openingSize']
    assert opening['quantity']==7 and opening['baseInvestmentUsd']==400
    assert opening['requestedInvestmentUsd']==700
    refresh.assert_called_with(project='p',deck='d',card='quant',execution_id=None,configuration_id='pinned',
                               qualification_run_id='fit-run',quant_preview=True)








def test_public_assessment_omits_legacy_signing_without_losing_count_evidence():
    row = {"signed_count": -1, "count_cutoff": "historical time",
           "count_snapshot": {"count": -1},
           "content": {"signedHandoff": "old credential", "requestHash": "old digest", "choice": "primary"}}
    assert records.public_record(row) == {"count_snapshot": {"count": -1}, "content": {"choice": "primary"}}
    assert row["signed_count"] == -1


def test_sdk_exact_forecast_read_needs_no_assessment_or_execution_reference(dispatch, monkeypatch):
    reader = Mock(return_value={'receipts': []})
    monkeypatch.setattr(records, 'read_evidence', reader)
    forecast_id = '00000000-0000-0000-0000-000000000001'
    result = call('trading.read_evidence', {'forecastId': forecast_id, 'forecastView': 'counts'})
    assert result['isError'] is False
    assert reader.call_args.kwargs['forecast_id'] == forecast_id
    assert reader.call_args.kwargs['assessment_id'] is None
    assert reader.call_args.kwargs['card_id'] == 'designer-card'
    assert reader.call_args.kwargs['forecast_view'] == 'counts'


def test_sdk_forecast_read_defaults_to_compact_counts_without_changing_other_evidence(dispatch, monkeypatch):
    reader = Mock(return_value={'receipts': []})
    monkeypatch.setattr(records, 'read_evidence', reader)
    forecast_id = '00000000-0000-0000-0000-000000000001'
    assert call('trading.read_evidence', {'forecastId': forecast_id})['isError'] is False
    assert reader.call_args.kwargs['forecast_view'] == 'counts'
    proposal_id = '00000000-0000-0000-0000-000000000002'
    assert call('trading.read_evidence', {'proposalId': proposal_id})['isError'] is False
    assert reader.call_args.kwargs['forecast_view'] == 'full'


def test_closed_paper_review_requires_one_explicit_receipt(dispatch, monkeypatch):
    dispatch['grantedTools'].append('trading.read_closed_trade')
    reader = Mock(return_value={'mode': 'broker_paper', 'closedTrades': []})
    monkeypatch.setattr(records, 'read_paper_closures', reader)
    missing = call('trading.read_closed_trade', {})
    assert missing['isError'] and missing['structuredContent']['error'] == 'paper_closed_trade_id_required'
    reader.assert_not_called()
    receipt_id = '00000000-0000-0000-0000-000000000002'
    assert not call('trading.read_closed_trade', {'closedTradeId': receipt_id})['isError']
    reader.assert_called_once_with(project_id='project-a', deck_id='deck-a',
                                 card_id='designer-card', closed_trade_id=receipt_id)


def test_shortlist_view_preserves_rank_and_source_and_omits_raw_company_history():
    screen = {'shortlist': ['RKLB'], 'candidates': [
        {'symbol': 'PL', 'status': 'complete', 'native': {'verdict': {'choice': 'watch'}}},
        {'symbol': 'RKLB', 'status': 'complete', 'model': 'jev-resolved',
         'evidenceRefs': ['sec-filing'], 'history': ['raw'], 'recentObservations': ['raw'],
         'native': {'verdict': {'choice': 'include'}, 'sufficiency': {'choice': 'thin'}}},
    ]}
    alternative, pick = records._screen_candidates(screen)
    assert alternative['rank'] is None and alternative['judgment']['verdict']['choice'] == 'watch'
    assert pick['rank'] == 1 and pick['evidenceRefs'] == ['sec-filing']
    assert pick['model'] == 'jev-resolved' and pick['judgment']['sufficiency']['choice'] == 'thin'
    assert not {'history', 'recentObservations'} & pick.keys()


def test_compact_proposal_keeps_typed_terms_without_mutating_saved_prose():
    original = proposal(thesis="x" * 3000, source_references=["cite" * 150] * 12)
    saved = {"proposal_id": "proposal", "card_id": "designer", "proposal": original}
    view = records._compact_proposal(saved)
    assert view["proposal_id"] == "proposal"
    assert view["proposal"]["quote"] == original["quote"]
    assert view["proposal"]["quantity"] == original["quantity"]
    assert view["truncatedFields"] == ["thesis", "source_references"]
    assert len(view["proposal"]["thesis"]) == 600
    assert len(view["proposal"]["source_references"]) == 6
    assert len(original["thesis"]) == 3000 and len(original["source_references"]) == 12


def test_trader_state_pages_working_orders_without_loading_ui_history(monkeypatch):
    from app.python_models import trading_jobs
    from app.python_models.trading_tool_operations import trading_get_state_tool

    state = {"cardId": "trader", "paperOnly": True, "connection": {"status": "available"},
             "portfolio": {"cashUsd": 100, "equityCurve": ["large history"]}, "positions": [{"symbol": "PL"}],
             "workingOrders": [{"symbol": "RDW"}, {"symbol": "RKLB"}], "commands": {},
             "portfolioPlans": ["large drafts"], "researchDecisions": ["large archive"],
             "managedExecutions": [{"executionId": "submitted-order"}],
             "allocation": {"policyHash": "policy", "policySaved": True, "allocationComplete": True,
                            "reservedCapitalUsd": 20, "minimumLiquidReserveUsd": 0, "availableUnreservedCashUsd": 80}}
    broker = Mock(return_value=state)
    monkeypatch.setattr(trading_jobs, 'read_portfolio_context', broker)
    scope = dict(projectId="project", deckId="deck", _callerCardId="trader")
    first = asyncio.run(trading_get_state_tool(**scope, limit=1))
    assert broker.call_args.kwargs["include_broker_state"] is True
    assert first["portfolio"] == {"cashUsd": 100}
    assert first["workingOrders"] == [{"symbol": "RDW"}]
    assert first["managedExecutions"] == [{"executionId": "submitted-order"}]
    assert first["page"]["nextOffset"] == 1
    assert not {"portfolioPlans", "researchDecisions"} & first.keys()
    second = asyncio.run(trading_get_state_tool(**scope, limit=1, offset=1))
    assert second["workingOrders"] == [{"symbol": "RKLB"}] and second["page"]["nextOffset"] is None


def test_independent_comparison_requires_distinct_authors_and_common_horizon():
    terms = {'analystForecastId': 'screen', 'horizon_end': '2026-11-19T01:00:00Z', 'underlying': 'RKLB'}
    a = {'proposal_id': 'original', 'original_proposal_id': None, 'card_id': 'designer', 'proposal': terms}
    b = {'proposal_id': 'alternative', 'original_proposal_id': None, 'card_id': 'hedger',
         'proposal': terms | {'underlying': 'RDW'}}
    assert records._comparison_pair([a, b]) == 'independent'
    assert records._comparison_pair([a, b | {'card_id': 'designer'}]) is None
    assert records._comparison_pair([a, b | {'proposal': terms | {'analystForecastId': 'other'}}]) == 'independent'
    assert records._comparison_pair([a, b | {'proposal': terms | {'horizon_end': '2026-11-20T01:00:00Z'}}]) is None
    assert records._comparison_pair([a, b | {'original_proposal_id': 'original'}]) == 'counterparty'


def test_independent_cross_symbol_payoff_uses_each_instrument_price(monkeypatch):
    from contextlib import nullcontext
    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    monkeypatch.setattr(records, 'connect_postgres', lambda **kwargs: nullcontext(connection))
    monkeypatch.setattr(records, 'require_evidence_card', Mock())
    screen_id = '00000000-0000-0000-0000-000000000001'
    rows = [{'proposal_id': name, 'original_proposal_id': None, 'card_id': name, 'proposal':
             proposal(analystForecastId=screen_id, underlying=symbol, instrument_identifier=symbol)}
            for name, symbol in [('designer', 'RKLB'), ('hedger', 'RDW')]]
    monkeypatch.setattr(records, 'validate_proposal_ids', lambda *args, **kwargs: rows)
    scope = dict(project_id='p', deck_id='d', card_id='quant', original_id='designer', opposing_id='hedger')
    with pytest.raises(records.TradingBoundaryError, match='requires_prices_for_each_underlying'):
        records.compare_scenarios(**scope, underlying_prices=[8])
    result = records.compare_scenarios(**scope, underlying_prices=[8], alternative_prices=[12])
    assert result['comparisonBasis'] == 'independent'
    assert result['scenarios'][0]['original']['net_pnl'] < 0
    assert result['scenarios'][0]['opposing']['net_pnl'] > 0
    for label in ('original', 'opposing'):
        assert result['scenarios'][0][label]['entry_price_basis'] == 'dated_ask'
        assert result['scenarios'][0][label]['entry_quote_observed_at']






@pytest.mark.parametrize('model_id',['jev.relative','analogue.direction'])
def test_operating_forecast_rereads_exact_quant_model_on_new_bar(monkeypatch,model_id):
    from contextlib import nullcontext
    from app.python_models import forecast_workbench, trading_forecast, trading_forecast_store, trading_paper_orders, trading_workbench_runs
    from app.python_models.forecast_components import COMPONENTS, RELATIVE_BASKET, forecast_recipe

    spec=RELATIVE_BASKET if model_id==RELATIVE_BASKET.id else COMPONENTS[model_id]
    recipe = forecast_recipe(spec, '1Hour', benchmark='QQQ')
    market = {'symbol': 'RKLB', 'timeframe': '1Hour', 'feed': 'iex', 'adjustment': 'raw'}
    config_id = 'fec85d02-1139-4d9a-ab41-d6690ff985a8'
    choice = dict(configurationId=config_id, backtestReceiptIds=['quant-history'], component=model_id, symbol='RKLB', timeframe='1Hour',
                  horizon=5, marketData=market, modelRecipe=recipe, resolvedModel='provider-version')
    read_order = Mock(return_value={'lifecycleStatus': 'PENDING', 'executedPlan': {'forecastConfigurations': [choice]}})
    monkeypatch.setattr(trading_paper_orders, 'read_portfolio_order', read_order)
    origin = [trading_forecast._timestamp('2026-11-20T16:00:00Z')]
    monkeypatch.setattr(trading_forecast, '_bar_windows', lambda *args: [(origin[0], origin[0])])

    def run(symbol, frame, horizon, component, phase, cutoff, **settings):
        assert (symbol, frame, horizon, component, phase) == ('RKLB', '1Hour', 5, model_id, 'current')
        expected={'benchmark':'QQQ','levels':None,'relative_basket':True} if model_id==RELATIVE_BASKET.id else {'benchmark':'SPY','levels':None}
        assert settings==expected
        return {'status': 'complete', 'cutoff': cutoff, 'marketData': market, 'modelRecipe': recipe,
                'native': {'detail': {'resolvedModel': 'provider-version'}}}

    compute = Mock(side_effect=run)
    monkeypatch.setattr(forecast_workbench, 'run_component', compute)
    cursor, connection = Mock(), Mock()
    connection.cursor.return_value, connection.transaction.return_value = nullcontext(cursor), nullcontext()
    monkeypatch.setattr(trading_workbench_runs, 'connect_postgres', lambda: nullcontext(connection))
    def trader_grant(*_, grant):
        assert grant == 'trading.refresh_forecast'
        return {'runtime_profile': 'trading', 'current_revision_id': 'trader-revision'}
    monkeypatch.setattr(trading_workbench_runs, '_require_forecast_card', trader_grant)
    monkeypatch.setattr(trading_forecast_store, 'require_forecast_card', trader_grant)
    saved = {}
    cursor.execute.side_effect = lambda query, params: setattr(cursor.fetchone, 'return_value',
        {'payload': saved[params[0]]} if params[0] in saved else None)
    monkeypatch.setattr(trading_workbench_runs, '_insert_forecast',
        lambda *args, **kwargs: saved.update({args[4]['forecastId']: args[4]}))
    scope = ('space', 'deck', 'trader', '915038d4-933c-4a85-b969-5aaedfe82f7c')

    first = trading_workbench_runs.refresh_execution_forecast(*scope, config_id)
    again = trading_workbench_runs.refresh_execution_forecast(*scope, config_id.upper())
    assert first['forecastId'] == again['forecastId'] and compute.call_count == 1
    assert again['persistence']['status'] == 'already_saved'
    origin[0] += timedelta(hours=1)
    next_bar = trading_workbench_runs.refresh_execution_forecast(*scope, config_id)
    assert next_bar['forecastId'] != first['forecastId'] and compute.call_count == 2
    assert next_bar['configurationId'] == config_id and 'backtestReceiptIds' not in next_bar
    with pytest.raises(records.TradingBoundaryError, match='paper_forecast_quant_configuration_not_found'):
        trading_workbench_runs.refresh_execution_forecast(*scope, '00d821ed-473b-4cc8-a282-70272df2153b')


def test_latest_candidate_book_returns_the_saved_identity_and_status(monkeypatch):
    from contextlib import nullcontext

    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    book = '4f1f1122-81d4-43ae-a751-92f340f7169a'
    created = datetime(2026, 11, 26, 15, tzinfo=timezone.utc)
    cursor.fetchone.return_value = {
        'forecast_id': book, 'card_id': 'analyst', 'card_revision_id': 'revision', 'created_at': created,
        'payload': {'forecastId': book, 'status': 'unavailable', 'shortlist': [], 'candidates': [],
                    'cutoff': '2026-11-26T01:00:00+00:00'},
    }
    monkeypatch.setattr(records, 'connect_postgres', lambda: nullcontext(connection))
    authority = Mock()
    monkeypatch.setattr(records, 'require_evidence_card', authority)
    scope = dict(project_id='project', deck_id='deck', card_id='hedger')
    result = records.read_evidence(**scope, latest_candidate_book=True)['candidateBook']
    assert (result['candidateBookId'], result['status']) == (book, 'unavailable')
    assert result['savedAt'] == created.isoformat()
    assert result['cutoff'] == '2026-11-26T01:00:00+00:00'
    assert result['requestedCutoff'] is None and result['cutoffMode'] == 'unrecorded'
    assert result['screenCoverage'] == {'complete': 0, 'total': 0}
    assert cursor.execute.call_args.args[1] == ('project', 'deck', None, None)
    authority.assert_called_once_with(cursor, 'project', 'deck', 'hedger', 'trading.read_evidence')
    with pytest.raises(records.TradingBoundaryError, match='choose_one_source'):
        records.read_evidence(**scope, latest_candidate_book=True, candidate_book_id=book)


def test_completed_backtest_is_not_discarded_when_optional_retention_fails(monkeypatch):
    from contextlib import nullcontext
    import psycopg
    from app.python_models import trading_backtest as backtest
    cursor = Mock()
    cursor.fetchone.side_effect = [{'current_revision_id': 'revision', 'runtime_profile': 'quant-analyst'}, None]
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    monkeypatch.setattr(backtest, 'connect_postgres', lambda **kwargs: nullcontext(connection))
    result = {'kind': 'historical_simulation_only', 'sources': [], 'inputSnapshotSha256': 'fixture',
              'dataCutoffExclusive': '2026-11-01', 'brokerOrdersSubmitted': False, '_inputSnapshot': []}
    monkeypatch.setattr(backtest, '_run', lambda **kwargs: dict(result))
    retain = Mock(side_effect=psycopg.OperationalError('isolated retention failure'))
    monkeypatch.setattr(backtest, '_retain_backtest', retain)
    execution = {'runtime': 'hermes', 'profile': 'quant-analyst', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}
    returned = backtest._run_and_retain('project', 'deck', 'quant', execution, 'buy_and_hold',
        ['RDW'], '2026-10-01', '2026-11-01', 10000, 0, 0)
    assert returned['kind'] == 'historical_simulation_only'
    assert returned['brokerOrdersSubmitted'] is False
    assert returned['persistence']['status'] == 'unconfirmed'
    assert 'backtestId' not in returned
    assert returned['persistence']['reference'] == retain.call_args.args[-1]
    assert returned['sourceExecution'] == execution




@pytest.mark.parametrize("price,expected", [(8, "opposing"), (12, "original"), (10, "neither")])
def test_later_real_bar_shape_scores_both_sides_independently_without_fills(monkeypatch, price, expected):
    original = parse_proposal(proposal(borrow=dict(status="available", annual_rate=0,
        observed_at="2026-10-01T19:59:00Z", source_reference="fixture borrow")))
    opposite = parse_proposal(invert_terms(original)["exact_counterparty"]["proposal"])
    query = Mock(return_value=SimpleNamespace(status="available", truncated=False, provider="fixture-alpaca", feed="iex",
        fetchedAt="2026-11-02T00:00:00Z", bars=[market.MarketBar(timestamp="2026-10-30T04:00:00Z",
            open=10, high=max(10, price), low=min(10, price), close=price, volume=100)]))
    monkeypatch.setattr(market, "get_historical_bars", query)
    result = records._observe_equity_pair(original, opposite)
    assert result["kind"] == "SHADOW" and result["status"] == "observed"
    assert result["bar"]["close"] == price
    assert result["original"]["net_pnl"] > 0 if expected == "original" else result["original"]["net_pnl"] < 0
    assert result["opposing"]["net_pnl"] > 0 if expected == "opposing" else result["opposing"]["net_pnl"] < 0
    assert query.call_args.kwargs["limit"] == 10
    assert query.call_args.kwargs["start"].startswith("2026-10-30")


def test_pending_missing_and_option_outcomes_are_not_fabricated(monkeypatch):
    query = Mock(return_value=SimpleNamespace(status="available", truncated=False, bars=[]))
    monkeypatch.setattr(market, "get_historical_bars", query)
    original = parse_proposal(proposal())
    opposite = parse_proposal(invert_terms(original)["exact_counterparty"]["proposal"])
    assert records._observe_equity_pair(original, opposite)["status"] == "incomplete"
    future = original.model_copy(update={"horizon_end": datetime.now(timezone.utc) + timedelta(days=1)})
    assert records._observe_equity_pair(future, opposite)["status"] == "pending"
    query.reset_mock()
    assert records._observe_equity_pair(parse_proposal(option()), parse_proposal(option(right="put")))["status"] == "unavailable"
    query.assert_not_called()
