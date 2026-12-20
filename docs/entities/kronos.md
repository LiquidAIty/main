# Kronos

Converts forecast paths into contributions to Confidence Count using measured accuracy by lead time.

## Source

- [`apps/python-models/app/python_models/trade_count.py`](../../apps/python-models/app/python_models/trade_count.py)

  Converts eligible forecast path steps into distance-weighted future votes using each lead's measured fit.

## Associated tests

- [`apps/python-models/app/python_models/test_quant_preparation.py`](../../apps/python-models/app/python_models/test_quant_preparation.py)
- [`apps/python-models/app/python_models/test_trading_chart_context.py`](../../apps/python-models/app/python_models/test_trading_chart_context.py)
- [`apps/python-models/app/python_models/test_trading_evidence_operations.py`](../../apps/python-models/app/python_models/test_trading_evidence_operations.py)

## Related Entities

- [Confidence Count](confidence-count.md) shares [`trade_count.py`](../../apps/python-models/app/python_models/trade_count.py).
- [Trading](trading.md) shares [`trade_count.py`](../../apps/python-models/app/python_models/trade_count.py).
