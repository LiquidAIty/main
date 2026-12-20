# Donchian breakout

Enters above the prior 20-period high and exits below the prior 10-period low.

## Source

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Defines the 20-period upper channel and 10-period lower channel comparisons for the indicator preset.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)
- [`apps/python-models/app/python_models/test_workbench_bots.py`](../../apps/python-models/app/python_models/test_workbench_bots.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Bollinger mean reversion](bollinger-mean-reversion.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [EMA crossover](ema-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [MACD crossover](macd-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
