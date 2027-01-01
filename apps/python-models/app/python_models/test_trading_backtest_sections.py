# Entity: Trading
# Relationship: Verifies bounded backtest evidence retrieval and the compact write response without running a simulation.

import asyncio
from unittest.mock import patch

import pytest

from app.application_tool_error import ApplicationToolError
from app.python_models.trading_backtest import _saved_strategy_inputs, backtest_section, compact_backtest
from app.python_models.trading_tool_operations import (
    quant_backtest_operation,
    quant_result,
    trading_get_state_tool,
    trading_tool_operation_definitions,
    workbench_catalog,
)


def _payload():
    return {
        'backtestId': '00000000-0000-0000-0000-000000000001', 'bot': 'channel_20_10',
        'symbols': ['SPY'], 'start': '2026-01-01', 'endExclusive': '2026-02-01',
        'initialCapital': 100000, 'endingPortfolioValue': 101000,
        'metrics': {'total_return': 0.01}, 'fills': [{'id': i} for i in range(5)],
        'orders': [{'id': 1}], 'equity': [{'value': 100000}, {'value': 101000}],
        'decisions': [{'bar': i} for i in range(3)],
    }


def test_section_pages_use_the_compact_identity_and_next_offset():
    page = backtest_section(_payload(), 'fills', 1, 2)
    assert page['backtestId'] == _payload()['backtestId']
    assert page['items'] == [{'id': 1}, {'id': 2}]
    assert (page['section'], page['total'], page['offset'], page['limit']) == ('fills', 5, 1, 2)
    assert page['nextOffset'] == 3
    assert 'equity' not in page
    assert page['detailSections'] == {'equity': 2, 'orders': 1, 'fills': 5, 'decisions': 3}


@pytest.mark.parametrize('section,offset,limit', [
    ('unknown', 0, 5), ('fills', -1, 5), ('fills', 0, 0), ('fills', 0, 41), ('fills', True, 5),
])
def test_section_pages_reject_invalid_selection(section, offset, limit):
    with pytest.raises(ApplicationToolError, match='backtest_section_invalid|backtest_page_invalid'):
        backtest_section(_payload(), section, offset, limit)


def test_compact_summary_exposes_detail_counts_without_the_arrays():
    summary = compact_backtest(_payload())
    assert summary['backtestId'] == _payload()['backtestId']
    assert summary['detailSections'] == {'equity': 2, 'orders': 1, 'fills': 5, 'decisions': 3}
    assert 'fills' not in summary


def test_quant_result_forwards_section_and_offset_for_one_saved_backtest():
    calls = []

    async def fake_get_backtest(**kwargs):
        calls.append(kwargs)
        return {'backtestId': kwargs['backtestId']}

    scope = dict(projectId='p', deckId='d', _callerCardId='q', backtestId='b', section='fills',
                 offset=2, limit=3)
    with patch('app.python_models.trading_tool_operations.trading_get_backtest', fake_get_backtest):
        assert asyncio.run(quant_result(**scope)) == {'backtestId': 'b'}
    assert calls == [dict(projectId='p', deckId='d', _callerCardId='q', mode='', limit=3,
                          compact=True, offset=2, section='fills', backtestId='b')]
    with patch('app.python_models.trading_tool_operations.trading_get_backtest', fake_get_backtest):
        with pytest.raises(ApplicationToolError, match='Use section with one saved backtestId read'):
            asyncio.run(quant_result(**{**scope, 'backtestId': None, 'symbol': 'SPY'}))


def test_ordinary_backtest_tool_returns_compact_summary_after_save():
    async def fake_backtest(**kwargs):
        return _payload()

    with patch('app.python_models.trading_tool_operations.trading_backtest', fake_backtest):
        result = asyncio.run(quant_backtest_operation(
            projectId='p', deckId='d', _callerCardId='q', _sourceExecution={'sessionId': 's'},
            bot='channel_20_10', symbols=['SPY'], start='2026-01-01', end='2026-02-01', capital=100000,
        ))
    assert result['backtestId'] == _payload()['backtestId']
    assert result['metrics'] == {'total_return': 0.01}
    assert 'fills' not in result and 'equity' not in result


def test_saved_settings_copy_resolves_to_its_base_engine_without_a_template_key():
    saved = {
        'botId': 'custom_trend', 'baseBot': 'supertrend_long',
        'settings': {'trendLength': 15, 'trendMultiplier': 4.0},
    }
    assert 'template' not in saved
    engine, settings, rules = _saved_strategy_inputs(saved)
    assert engine == 'supertrend_long'
    assert settings.trendLength == 15 and settings.trendMultiplier == 4.0
    assert rules is None


def test_saved_rule_strategy_still_resolves_to_custom_indicator():
    rules = {'entry': {'rules': [{'indicator': 'rsi', 'comparison': 'below', 'length': 14, 'level': 30}]}}
    engine, settings, resolved = _saved_strategy_inputs({'template': rules})
    assert engine == 'custom_indicator'
    assert settings.strategy is not None and resolved is settings.strategy


def test_trading_state_preserves_observation_accounts_and_scheduler_status():
    state = {
        'cardId': 'trader', 'connection': {'status': 'available'}, 'observedAt': '2026-12-31T20:00:00Z',
        'paperAccounts': {'paperAccountId': 'p'}, 'positions': [], 'workingOrders': [],
        'managedExecutions': [], 'portfolio': {'cash': '100'},
        'allocation': {key: None for key in ('policyHash', 'policySaved', 'allocationComplete',
                                              'reservedCapitalUsd', 'minimumLiquidReserveUsd',
                                              'availableUnreservedCashUsd')},
    }
    with patch('app.python_models.trading_jobs.read_portfolio_context', return_value=state), \
         patch('app.python_models.trading_broker_observation.lumibot_readiness',
               return_value={'lifecycle': {'status': 'paused'}}):
        result = asyncio.run(trading_get_state_tool(projectId='p', deckId='d', _callerCardId='q'))
    assert result['observedAt'] == state['observedAt']
    assert result['paperAccounts'] == state['paperAccounts']
    assert result['engine'] == {'lifecycle': {'status': 'paused'}}


def test_list_bots_uses_the_same_saved_strategy_deck_scope_as_backtests():
    operation, = [op for op in trading_tool_operation_definitions() if op.canonical_id == 'trading.list_bots']
    assert {'projectId', 'deckId'} <= set(operation.dispatcher_context_arguments)
    calls = []

    async def fake_list_bots(**kwargs):
        return {'total': 0}

    def fake_optimizer(project, family, deck=None):
        calls.append((project, family, deck))
        return {'status': 'available'}

    with patch('app.python_models.trading_tool_operations.trading_list_bots', fake_list_bots), \
         patch('app.python_models.quant_count_studies.optimizer_roster', fake_optimizer):
        result = asyncio.run(workbench_catalog(projectId='p', deckId='d', family='swing', compact=True))
    assert calls == [('p', 'swing', 'd')]
    assert result['optimization'] == {'status': 'available'}
