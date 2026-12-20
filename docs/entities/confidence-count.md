# Confidence Count

Weights qualified forecast votes and applies thresholds to simulated position sizing and adjustments.

## Source

- [`apps/python-models/app/python_models/count_harvest.py`](../../apps/python-models/app/python_models/count_harvest.py)

  Evaluates the profit-side Harvest OR and replays only the Count-owned reduction through LumiBot fill callbacks.

- [`apps/python-models/app/python_models/trade_count.py`](../../apps/python-models/app/python_models/trade_count.py)

  Weights eligible forecast votes by measured fit and uses count thresholds to calculate sizing and position management decisions.

- [`apps/python-models/app/python_models/trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py)

  Supplies the backtest strategy factory with the count lookup, thresholds and action switches for the requested simulation.

## Associated tests

- [`apps/python-models/app/python_models/test_quant_count_studies.py`](../../apps/python-models/app/python_models/test_quant_count_studies.py)
- [`apps/python-models/app/python_models/test_quant_pine.py`](../../apps/python-models/app/python_models/test_quant_pine.py)
- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)

## Additional implementation files

- [`apps/python-models/app/python_models/workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py)

## Related Entities

- [Trading](trading.md) shares [`count_harvest.py`](../../apps/python-models/app/python_models/count_harvest.py).
- [Automated Trading Bots](automated-trading-bots.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [FrogTrader](frogtrader.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [Turtle](turtle.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
