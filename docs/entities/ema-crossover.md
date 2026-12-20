# EMA crossover

Uses crossings of 12-period and 26-period exponential moving averages to define entries and exits.

## Source

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Defines the 12/26 exponential moving average crossover entry and reverse crossover exit preset.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)
- [`apps/python-models/app/python_models/test_workbench_bots.py`](../../apps/python-models/app/python_models/test_workbench_bots.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Bollinger mean reversion](bollinger-mean-reversion.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Donchian breakout](donchian-breakout.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [MACD crossover](macd-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
