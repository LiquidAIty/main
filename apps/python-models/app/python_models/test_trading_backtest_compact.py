# Entity: Automated Trading Bots
# Relationship: Verifies the compact backtest summary keeps identity, metrics, trades and P&L while omitting the equity series and order records.

import unittest

from app.python_models.trading_backtest import compact_backtest


def _full_backtest(points=240):
    equity = [{'session': f'2026-01-{i:02d}', 'portfolio_value': 100000 + i, 'cash': 90000,
               'return': i / 1000} for i in range(1, 9)]
    equity = (equity * (points // len(equity) + 1))[:points]
    return {
        'bot': 'channel_20_10', 'symbols': ['SPY'], 'start': '2025-12-15', 'endExclusive': '2026-12-12',
        'initialCapital': 100000.0, 'endingPortfolioValue': 107500.0,
        'equity': equity,
        'orders': [{'id': 1, 'symbol': 'SPY', 'side': 'buy'}], 'fills': [{'id': 1, 'symbol': 'SPY'}, {'id': 2}],
        'decisions': [{'bar': i} for i in range(250)], 'botSettings': {'strategy': {}}, 'parameters': {},
        'metrics': {'cagr': 0.07, 'romad': 0.9, 'sharpe': 1.1, 'volatility': 0.08,
                    'max_drawdown': {'date': '2026-03-01', 'drawdown': 0.05}, 'total_return': 0.075},
        'limitations': ['Historical simulation, not a live or paper broker fill.'],
        'costs': {'feeBpsPerSide': 5, 'slippagePerSharePerSide': 0},
        'engine': 'LumiBot', 'mode': 'historical_simulation_only', 'brokerOrdersSubmitted': False,
        'backtestId': '00000000-0000-0000-0000-000000000001', 'savedAt': '2027-01-01T00:00:00+00:00',
        'producerCardId': 'card_quant', 'cardRevisionId': 'rev-1', 'sourceExecution': {'sessionId': 's'},
        'computeSeconds': 4.2, 'inputSnapshotSha256': 'a' * 64, 'sources': [{'feed': 'iex'}],
    }


class CompactBacktestTests(unittest.TestCase):
    def test_compact_summary_keeps_reporting_numbers_and_drops_large_series(self):
        payload = _full_backtest()
        summary = compact_backtest(payload)
        for key in ('backtestId', 'bot', 'symbols', 'start', 'endExclusive', 'totalReturn', 'pnl',
                    'maxDrawdown', 'trades', 'metrics', 'initialCapital', 'endingPortfolioValue', 'savedAt'):
            self.assertIn(key, summary)
        self.assertEqual(summary['backtestId'], payload['backtestId'])
        self.assertEqual(summary['totalReturn'], 0.075)
        self.assertEqual(summary['pnl'], 7500.0)
        self.assertEqual(summary['maxDrawdown'], {'date': '2026-03-01', 'drawdown': 0.05})
        self.assertEqual(summary['trades'], 2)
        self.assertEqual(summary['equityPoints'], 240)
        self.assertEqual(summary['equityFirst'], payload['equity'][0])
        self.assertEqual(summary['equityLast'], payload['equity'][-1])
        self.assertEqual(summary['orderCount'], 1)
        for key in ('equity', 'orders', 'fills', 'decisions', 'botSettings', 'sourceExecution'):
            self.assertNotIn(key, summary)
        self.assertIn('equity', summary['detailOmitted'])
        self.assertIn('fills', summary['detailOmitted'])

    def test_compact_summary_is_far_smaller_than_the_full_result(self):
        import json
        payload = _full_backtest(points=1000)
        full = len(json.dumps(payload))
        compact = len(json.dumps(compact_backtest(payload)))
        self.assertLess(compact * 20, full)

    def test_missing_metrics_or_equity_does_not_raise(self):
        summary = compact_backtest({'backtestId': 'b', 'bot': 'ema_crossover', 'symbols': ['SPY']})
        self.assertIsNone(summary['pnl'])
        self.assertIsNone(summary['maxDrawdown'])
        self.assertEqual(summary['equityPoints'], 0)
        self.assertEqual(summary['trades'], 0)

    def test_get_backtest_tool_exposes_compact_default_true(self):
        from app.python_models.trading_tool_operations import trading_tool_operation_definitions
        ops = {op.canonical_id: op for op in trading_tool_operation_definitions()}
        schema = ops['trading.get_backtest'].parameters_schema['properties']['compact']
        self.assertEqual(schema['type'], 'boolean')
        self.assertTrue(schema['default'])


if __name__ == '__main__':
    unittest.main()
