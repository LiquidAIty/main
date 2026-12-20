# Turtle

Implements the 20/10 channel breakout strategy with volatility-based sizing and position additions.

## Source

- [`apps/python-models/app/python_models/trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py)

  Registers the channel_20_10 strategy and passes the selected backtest inputs to the daily strategy factory.

- [`apps/python-models/app/python_models/workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py)

  Implements the channel breakout and exit signals, N-based sizing and pyramiding for channel_20_10.

## Associated tests

- [`apps/python-models/app/python_models/test_quant_count_studies.py`](../../apps/python-models/app/python_models/test_quant_count_studies.py)
- [`apps/python-models/app/python_models/test_quant_pine.py`](../../apps/python-models/app/python_models/test_quant_pine.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)

## Related Entities

- [Automated Trading Bots](automated-trading-bots.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Confidence Count](confidence-count.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [FrogTrader](frogtrader.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Trading](trading.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
