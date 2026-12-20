# Bollinger mean reversion

Enters below the lower 20-period Bollinger band and exits above the 20-period moving average.

## Source

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Pairs the 20-period two-deviation band entry with a 20-period moving average exit.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)
- [`apps/python-models/app/python_models/test_workbench_bots.py`](../../apps/python-models/app/python_models/test_workbench_bots.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Donchian breakout](donchian-breakout.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [EMA crossover](ema-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [MACD crossover](macd-crossover.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
