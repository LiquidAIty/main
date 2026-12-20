# FrogTrader

Combines daily channel breakouts, volatility-based sizing, trend protection and Confidence Count adjustments.

## Source

- [`apps/python-models/app/python_models/trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py)

  Registers the Donchian and ATR strategy and passes its trend protection and count controls to the strategy factory.

- [`apps/python-models/app/python_models/workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py)

  Applies the daily Donchian strategy with ATR sizing and optional trend protection for FrogTrader.

## Associated tests

- [`apps/python-models/app/python_models/test_quant_count_studies.py`](../../apps/python-models/app/python_models/test_quant_count_studies.py)
- [`apps/python-models/app/python_models/test_quant_pine.py`](../../apps/python-models/app/python_models/test_quant_pine.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Confidence Count](confidence-count.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Trading](trading.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Turtle](turtle.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
