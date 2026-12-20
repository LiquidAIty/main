# Automated Trading Bots

Defines trading strategies for daily evaluation, simulation and backtesting.

## Source

- [`apps/python-models/app/python_models/daily_strategy_rules.py`](../../apps/python-models/app/python_models/daily_strategy_rules.py)

  Defines source-attributed executable daily signal rules consumed by the shared indicator bot evaluator.

- [`apps/python-models/app/python_models/indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py)

  Defines the executable indicator-bot rule presets (EMA, SMA, RSI, MACD, Bollinger, Donchian and volume trend) used by the registered strategy dispatch.

- [`apps/python-models/app/python_models/quant_pine.py`](../../apps/python-models/app/python_models/quant_pine.py)

  Executes Automated Trading Bots daily and Workbench signals through PineWASM and reconciles fills, marks and result contracts.

## Associated tests

- [`apps/python-models/app/python_models/test_daily_strategy_rules.py`](../../apps/python-models/app/python_models/test_daily_strategy_rules.py)
- [`apps/python-models/app/python_models/test_quant_count_studies.py`](../../apps/python-models/app/python_models/test_quant_count_studies.py)
- [`apps/python-models/app/python_models/test_quant_pine.py`](../../apps/python-models/app/python_models/test_quant_pine.py)

## Additional implementation files

- [`apps/python-models/app/python_models/trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py)
- [`apps/python-models/app/python_models/workbench_bots.py`](../../apps/python-models/app/python_models/workbench_bots.py)

## Related Entities

- [Trading](trading.md) shares [`daily_strategy_rules.py`](../../apps/python-models/app/python_models/daily_strategy_rules.py).
- [Confidence Count](confidence-count.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [FrogTrader](frogtrader.md) shares [`trading_backtest.py`](../../apps/python-models/app/python_models/trading_backtest.py).
- [RSI mean reversion](rsi-mean-reversion.md) shares [`indicator_bot_rules.py`](../../apps/python-models/app/python_models/indicator_bot_rules.py).
