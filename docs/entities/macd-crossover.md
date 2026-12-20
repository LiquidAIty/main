# MACD crossover

Uses crossings of the MACD line and its signal line with 12, 26 and 9-period settings.

## Source

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Defines the MACD crosses-above entry and crosses-below exit rules.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)
- [`apps/python-models/app/python_models/test_workbench_bots.py`](../../apps/python-models/app/python_models/test_workbench_bots.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Bollinger mean reversion](bollinger-mean-reversion.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Donchian breakout](donchian-breakout.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [EMA crossover](ema-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
