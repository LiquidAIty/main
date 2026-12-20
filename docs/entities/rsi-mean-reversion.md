# RSI mean reversion

Evaluates a 14-period RSI strategy with entry below 30 and exit above 55.

## Source

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Defines the 14-period RSI preset with entry below 30 and exit above 55.

- [`apps/python-models/app/python_models/workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py)

  Validates the daily RSI configuration and evaluates its selected template against the market prefix.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_count_studies.py`](../../apps/python-models/app/python_models/test_quant_count_studies.py)
- [`apps/python-models/app/python_models/test_quant_pine.py`](../../apps/python-models/app/python_models/test_quant_pine.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Trading](trading.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Bollinger mean reversion](bollinger-mean-reversion.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
- [Confidence Count](confidence-count.md) shares [`workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py).
