# Entity: Automated Trading Bots
# Relationship: Checks saved Project StrategyRules definitions, the bot resolver, the project-scoped backtest bot list and the rule-extension live signal route.

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from app.application_tool_error import ApplicationToolError
from app.python_models.indicator_bot_rules import StrategyRules, parameter_contract
from app.python_models import trading_strategy_definitions as definitions


def _rules(entry_indicator='sma'):
    return {
        'entry': {'match': 'all', 'rules': [
            {'indicator': entry_indicator, 'comparison': 'crosses_above', 'length': 20, 'fastLength': 10}]},
        'exit': {'match': 'all', 'rules': [
            {'indicator': 'sma', 'comparison': 'crosses_below', 'length': 20, 'fastLength': 10}]},
    }


def _saved_row(bot_id='custom_calm_trend', name='Calm Trend'):
    return {
        'bot_id': bot_id, 'name': name, 'rules': _rules(), 'created_by': 'card_quant',
        'created_at': None, 'updated_at': None,
    }


class StrategyDefinitionTests(unittest.TestCase):
    def test_strategy_bot_id_is_stable_and_prefixed(self):
        self.assertEqual(definitions.strategy_bot_id('  Calm Trend  '), 'custom_calm_trend')
        self.assertEqual(definitions.strategy_bot_id('calm trend'), 'custom_calm_trend')
        with self.assertRaises(ApplicationToolError):
            definitions.strategy_bot_id('   ')
        with self.assertRaises(ApplicationToolError):
            definitions.strategy_bot_id('a')

    def test_strategy_rules_validate_and_reject_unsupported_shapes(self):
        payload = definitions.validate_strategy_rules(_rules())
        self.assertEqual(payload['entry']['rules'][0]['length'], 20)
        with self.assertRaises(ApplicationToolError) as empty_entry:
            definitions.validate_strategy_rules({'entry': {}, 'exit': _rules()['exit']})
        self.assertEqual(str(empty_entry.exception), 'strategy_rules_require_entry_rule')
        short = definitions.validate_strategy_rules({**_rules(), 'short': {'rules': [
            {'indicator': 'sma', 'comparison': 'crosses_below', 'length': 20}]}})
        self.assertEqual(short['short']['rules'][0]['comparison'], 'crosses_below')
        with self.assertRaises(ApplicationToolError) as unknown:
            definitions.validate_strategy_rules(_rules('not_a_real_indicator'))
        self.assertEqual(str(unknown.exception), 'strategy_rules_indicator_unknown')
        with self.assertRaises(ApplicationToolError) as malformed:
            definitions.validate_strategy_rules({'entry': {'rules': [{'indicator': 'sma'}]}})
        self.assertEqual(str(malformed.exception), 'strategy_rules_invalid')

    def test_resolve_bot_and_templates_merge_saved_definitions(self):
        saved = {'custom_calm_trend': _saved_row()}
        with patch.object(definitions, 'saved_strategy_definitions', return_value=saved):
            resolved = definitions.resolve_bot('custom_calm_trend', 'project', 'deck')
            self.assertTrue(resolved['saved'])
            self.assertEqual(resolved['name'], 'Calm Trend')
            self.assertEqual(resolved['template']['entry']['rules'][0]['length'], 20)
            self.assertIsNotNone(definitions.resolve_bot('ema_crossover', 'project', 'deck'))
            self.assertIsNone(definitions.resolve_bot('custom_missing', 'project', 'deck'))
            merged = definitions.resolve_templates('project', 'deck')
            self.assertIn('custom_calm_trend', merged)
            self.assertIn('ema_crossover', merged)

    def test_project_scoped_backtest_bots_and_registry_include_saved_bot(self):
        from app.python_models import trading_backtest as backtest
        saved = {'custom_calm_trend': _saved_row()}
        lookup = lambda project, deck=None: saved if project == 'project' else {}
        with patch.object(backtest, 'saved_strategy_definitions', side_effect=lookup):
            self.assertIn('custom_calm_trend', backtest.card_backtest_bots('project', 'deck'))
            self.assertNotIn('custom_calm_trend', backtest.card_backtest_bots('other', 'deck'))
            registry = backtest.strategy_registry('project', 'deck')
            entry = registry['custom_calm_trend']
            self.assertEqual(entry['family'], 'swing')
            self.assertTrue(entry['cardBacktest'])
            self.assertEqual(entry['status'], 'available')
            self.assertEqual(entry['implementation'], 'PineWASM daily indicator strategy')
            self.assertNotIn('custom_calm_trend', backtest.strategy_registry('other', 'deck'))

    def test_saved_rules_get_a_parameter_contract_from_their_template(self):
        contract = parameter_contract('custom_calm_trend', definitions.validate_strategy_rules(_rules()))
        self.assertTrue(contract['searchable'])
        keys = {field['key'] for field in contract['fields']}
        self.assertIn('length', keys)
        self.assertIn('fastLength', keys)
        self.assertEqual(parameter_contract('custom_calm_trend')['fields'], [])

    def test_define_bot_tool_is_registered_with_runtime_validated_backtest_bot(self):
        from app.python_models.trading_tool_operations import trading_tool_operation_definitions
        ops = {op.canonical_id: op for op in trading_tool_operation_definitions()}
        define = ops['trading.define_bot']
        self.assertEqual(define.access, 'write')
        self.assertEqual(set(define.grant_profiles), {'quant-analyst', 'trading'})
        self.assertEqual(define.parameters_schema['required'], ['name'])
        self.assertIn('rules', define.parameters_schema['properties'])
        backtest_bot = ops['trading.backtest'].parameters_schema['properties']['bot']
        self.assertNotIn('enum', backtest_bot)
        self.assertEqual(backtest_bot['type'], 'string')

    def test_rules_saved_bot_contract_exposes_its_lookback_length(self):
        contract = parameter_contract('custom_ao_cross', definitions.validate_strategy_rules({
            'entry': {'match': 'all', 'rules': [
                {'indicator': 'ao', 'comparison': 'above', 'length': 20, 'level': 0.0}]},
            'exit': {'match': 'all', 'rules': []}}))
        self.assertTrue(contract['searchable'])
        self.assertEqual([field['key'] for field in contract['fields']], ['length'])
        self.assertEqual(contract['fields'][0]['bounds'], [2, 120])

    def test_rule_extension_live_signal_matches_rule_evaluator(self):
        from app.python_models.trading_ticker_lifecycle import _phase_rules_triggered
        index = pd.bdate_range('2025-01-02', periods=30, tz='America/New_York')
        close = np.linspace(90, 120, len(index)) + np.sin(np.arange(len(index)) / 3)
        data = pd.DataFrame(dict(open=close, high=close + .5, low=close - .5, close=close,
                                 volume=np.full(len(index), 1000.0)), index=index)
        bars = data.assign(timestamp=index).to_dict('records')
        rules = StrategyRules.model_validate({**_rules(), 'atrStop': True})
        entry = _phase_rules_triggered(rules, 'entry', bars, 3.0)
        exit_triggered = _phase_rules_triggered(rules, 'exit', bars, 3.0)
        self.assertIsInstance(entry, bool)
        self.assertIsInstance(exit_triggered, bool)
        self.assertFalse(entry and exit_triggered)


if __name__ == '__main__':
    unittest.main()
