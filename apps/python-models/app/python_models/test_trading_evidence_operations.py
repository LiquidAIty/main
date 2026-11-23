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
from app.python_models import alpaca_market_data as market, trading_evidence as records, trading_run
from app.python_models.trading_tool_operations import trading_tool_operation_definitions
from app.python_models.test_trading_proposals import proposal, option
from app.python_models.trading_proposals import parse_proposal, invert_terms


@pytest.fixture
def dispatch(monkeypatch):
    context = dict(projectId="project-a", deckId="deck-a", callerCardId="designer-card", conversationId="conversation-a",
                   grantedTools=["trading.prepare_proposal", "trading.read_evidence"])
    monkeypatch.setattr(mcp_auth, "authenticated_project_context", lambda: context)
    monkeypatch.setattr(mcp_auth, "internal_mcp_principal", lambda: {"kind": "card-runtime", "profile": "designer"})
    monkeypatch.setattr(mcp_catalog_runtime, "published_mcp_tool_names", lambda: frozenset(context["grantedTools"]))
    save = Mock(return_value={"proposal_id": "saved-by-existing-owner"})
    monkeypatch.setattr(trading_run, "prepare_proposal", save)
    return context, save


def call(name, arguments, meta=None):
    return asyncio.run(mcp_host._server_call_tool(None, CallToolRequestParams(name=name, arguments=arguments, meta=meta))).model_dump(by_alias=True)


def test_proposal_sdk_handler_uses_injected_card_and_native_execution(dispatch):
    execution = dict(profile="designer", sessionId="session", turnId="turn", toolCallId="call")
    result = call("trading.prepare_proposal", {"proposal": proposal()}, {"hermes.execution": execution})
    assert result["isError"] is False
    values = dispatch[1].call_args.kwargs
    assert values["card"] == "designer-card" and values["project"] == "project-a"
    assert values["execution"] == {"runtime": "hermes", **execution}


@pytest.mark.parametrize("forged", [{"projectId": "foreign"}, {"_callerCardId": "trader"}, {"_sourceExecution": {}}])
def test_forged_scope_never_reaches_proposal_writer(dispatch, forged):
    assert call("trading.prepare_proposal", {"proposal": proposal(), **forged})["isError"]
    dispatch[1].assert_not_called()


def test_ungranted_or_no_execution_write_never_reaches_proposal_writer(dispatch):
    assert call("trading.prepare_proposal", {"proposal": proposal()})["isError"]
    dispatch[0]["grantedTools"] = []
    assert call("trading.prepare_proposal", {"proposal": proposal()})["isError"]
    dispatch[1].assert_not_called()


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


def test_closed_paper_review_requires_one_explicit_receipt(dispatch, monkeypatch):
    dispatch[0]['grantedTools'].append('trading.read_closed_trade')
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


def test_current_run_keeps_both_authors_count_and_tested_bot_without_writing(monkeypatch):
    from contextlib import nullcontext
    from app.python_models import trading_workbench_runs, workbench_bots

    connection = Mock()
    cursor = Mock()
    connection.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(trading_run, 'connect_postgres', lambda: nullcontext(connection))
    monkeypatch.setattr(records, 'connect_postgres', lambda: nullcontext(connection))
    monkeypatch.setattr(mcp_auth, 'INTERNAL_MCP_SECRET', 'scope-signing-test-secret-' * 2)
    monkeypatch.setattr(records, 'require_evidence_card', lambda _, p, d, card, op: {
        'runtime_profile': card, 'current_revision_id': '5df8bb3b-487e-4986-8256-d188fac67153'})
    monkeypatch.setattr(records, '_analyst_screen', lambda *_: ({}, {'candidates': [{'symbol': 'RKLB'}, {'symbol': 'RDW'}]}))
    book = '4f1f1122-81d4-43ae-a751-92f340f7169a'
    now = datetime.now(timezone.utc)
    def terms(symbol):
        return proposal(analystForecastId=book, underlying=symbol, instrument_identifier=symbol, quote=None,
                        information_cutoff=(now - timedelta(days=1)).isoformat(),
                        horizon_end=(now + timedelta(days=2)).isoformat())
    def execution(profile, call):
        return dict(runtime='hermes', profile=profile, sessionId='session', turnId='turn', toolCallId=call)
    scope = {'project': 'space', 'deck': 'deck'}
    first = trading_run.prepare_proposal(**scope, card='agent-gjt2ed', execution=execution('agent-gjt2ed', 'one'),
        proposal=terms('RKLB'))
    with pytest.raises(records.TradingBoundaryError, match='distinct_candidate'):
        trading_run.prepare_proposal(**scope, card='bear', execution=execution('bear', 'bad'),
            primary=first['proposalToken'], proposal=terms('RKLB'))
    second = trading_run.prepare_proposal(**scope, card='bear', execution=execution('bear', 'two'),
        primary=first['proposalToken'], proposal=terms('RDW'))
    assert records.read_evidence(project_id='space', deck_id='deck', card_id='bear',
                                 proposal_token=first['proposalToken'])['currentProposal']['terms']['underlying'] == 'RKLB'
    pair = trading_run.current_pair('space', 'deck', first['proposalToken'], second['proposalToken'])
    comparison = records.compare_scenarios(project_id='space', deck_id='deck', card_id='quant-analyst',
        original_id=None, opposing_id=None, underlying_prices=[8], alternative_prices=[12], prepared_pair=pair,
        proposed_entry_prices={first['contributionId']: 10, second['contributionId']: 12})
    assert comparison['workflowId'] == first['runId']
    assert comparison['original_proposal_id'] == first['contributionId']
    assert comparison['opposing_proposal_id'] == second['contributionId']
    assert comparison['proposalEvidence']['alternative']['terms']['underlying'] == 'RDW'
    assert comparison['proposalEvidence']['alternative']['terms']['quote'] is None
    assert comparison['scenarios'][0]['opposing']['gross_pnl'] == 0
    assert comparison['scenarios'][0]['opposing']['entry_price_basis'] == 'proposed_limit'
    monkeypatch.setattr(workbench_bots, 'paper_rsi_setup', Mock())
    config = dict(bot='rsi_mean_reversion', setupFingerprint='same', botInputs={}, symbol='RDW',
                  timeframe='1Day', dataCutoff=now.isoformat())
    monkeypatch.setattr(trading_workbench_runs, 'read_run', lambda *a, **k: {
        'status': 'completed', 'configuration': config, 'directionalCounts': {'0': {'signedCount': 2}}})
    selected = trading_run.prepare_selection(**scope, card='quant-analyst', execution=execution('quant-analyst', 'three'),
        primary=first['proposalToken'], alternative=second['proposalToken'],
        selection={'choice': 'alternative', 'quantity': 5, 'allocationUsd': 100, 'riskBudgetUsd': 20,
                   'score': .8, 'referencePrice': 10, 'workbenchRunId': 'qualified-rsi'})
    snapshot = trading_run.open_selection('space', 'deck', selected['selectionToken'])
    assert records.read_evidence(project_id='space', deck_id='deck', card_id='trading',
                                 selection_token=selected['selectionToken']) == {'currentSelection': snapshot}
    with pytest.raises(records.TradingBoundaryError, match='saved_trader_required'):
        records.read_evidence(project_id='space', deck_id='deck', card_id='bear',
                              selection_token=selected['selectionToken'])
    assert snapshot['candidateBookId'] == book and snapshot['proposals']['primary']['author']['profile'] == 'agent-gjt2ed'
    assert snapshot['proposals']['alternative']['author']['profile'] == 'bear'
    assert snapshot['count']['signedCount'] == 2 and snapshot['testedBot'] == config and snapshot['quantity'] == 5
    cursor.execute.assert_not_called()
    with pytest.raises(records.TradingBoundaryError, match='handoff_invalid'):
        trading_run.open_selection('another-project', 'deck', selected['selectionToken'])


def test_latest_candidate_book_returns_the_saved_identity_and_status(monkeypatch):
    from contextlib import nullcontext

    cursor = Mock()
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    book = '4f1f1122-81d4-43ae-a751-92f340f7169a'
    cursor.fetchone.return_value = {
        'forecast_id': book, 'card_id': 'analyst', 'card_revision_id': 'revision',
        'payload': {'forecastId': book, 'status': 'unavailable', 'shortlist': [], 'candidates': []},
    }
    monkeypatch.setattr(records, 'connect_postgres', lambda: nullcontext(connection))
    authority = Mock()
    monkeypatch.setattr(records, 'require_evidence_card', authority)
    scope = dict(project_id='project', deck_id='deck', card_id='hedger')
    result = records.read_evidence(**scope, latest_candidate_book=True)['candidateBook']
    assert (result['candidateBookId'], result['status']) == (book, 'unavailable')
    assert cursor.execute.call_args.args[1] == ('project', 'deck', None, None)
    authority.assert_called_once_with(cursor, 'project', 'deck', 'hedger', 'trading.read_evidence')
    with pytest.raises(records.TradingBoundaryError, match='choose_one_source'):
        records.read_evidence(**scope, latest_candidate_book=True, candidate_book_id=book)


def test_completed_backtest_is_not_discarded_when_optional_retention_fails(monkeypatch):
    from contextlib import nullcontext
    import psycopg
    from app.python_models import trading_backtest as backtest
    cursor = Mock()
    cursor.fetchone.side_effect = [{'current_revision_id': 'revision', 'runtime_profile': 'quant'}, None]
    connection = SimpleNamespace(cursor=lambda **kwargs: nullcontext(cursor))
    monkeypatch.setattr(backtest, 'connect_postgres', lambda **kwargs: nullcontext(connection))
    result = {'kind': 'historical_simulation_only', 'sources': [], 'inputSnapshotSha256': 'fixture',
              'dataCutoffExclusive': '2026-11-01', 'brokerOrdersSubmitted': False, '_inputSnapshot': []}
    monkeypatch.setattr(backtest, '_run', lambda **kwargs: dict(result))
    retain = Mock(side_effect=psycopg.OperationalError('isolated retention failure'))
    monkeypatch.setattr(backtest, '_retain_backtest', retain)
    execution = {'runtime': 'hermes', 'profile': 'quant', 'sessionId': 's', 'turnId': 't', 'toolCallId': 'c'}
    returned = backtest._run_and_retain('project', 'deck', 'quant', execution, 'buy_and_hold',
        ['RDW'], '2026-10-01', '2026-11-01', 10000, 0, 0)
    assert returned['kind'] == 'historical_simulation_only'
    assert returned['brokerOrdersSubmitted'] is False
    assert returned['persistence']['status'] == 'unconfirmed'
    assert 'backtestId' not in returned
    assert returned['persistence']['reference'] == retain.call_args.args[-1]
    assert returned['sourceExecution'] == execution


def test_catalog_schemas_resolve_nested_proposal_terms_and_never_offer_order_tools():
    definitions = trading_tool_operation_definitions()
    for definition in definitions:
        Draft202012Validator.check_schema(definition.parameters_schema)
    write = next(item for item in definitions if item.canonical_id == "trading.prepare_proposal")
    Draft202012Validator(write.parameters_schema).validate({
        "proposal": proposal(analystForecastId="4f1f1122-81d4-43ae-a751-92f340f7169a")})
    assert "_sourceExecution" not in write.parameters_schema["properties"]
    reader = next(item for item in definitions if item.canonical_id == 'trading.read_evidence')
    for argument, example in {'proposalToken': 'tp1.example', 'selectionToken': 'ts1.example',
                              'latestCandidateBook': True}.items():
        Draft202012Validator(reader.parameters_schema).validate({argument: example})
        assert argument in reader.description
    assert not any("order" in item.canonical_id for item in definitions)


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
