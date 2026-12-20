# WorldSignals

Packages observations with evidence, timestamps and location information, including SEC filing signals.

## Source

- [`apps/python-models/app/python_models/market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py)

  Exposes the explicit SEC filing signal operation that WorldSignals may use without adding scheduling, graph writes, or trading authority.

- [`apps/python-models/app/python_models/sec_filing_signals.py`](../../apps/python-models/app/python_models/sec_filing_signals.py)

  Performs bounded read-only SEC filing queries and maps only complete SEC.gov-sourced records into provenance-bearing WorldSignal envelopes.

- [`apps/python-models/app/python_models/signal_contracts.py`](../../apps/python-models/app/python_models/signal_contracts.py)

  Defines immutable Project-, Card-, Run-, source-, evidence-, time-, geometry-, and payload-scoped contracts for unassessed WorldSignals observations.

## Associated tests

- [`apps/python-models/app/python_models/test_alpaca_market_data.py`](../../apps/python-models/app/python_models/test_alpaca_market_data.py)
- [`apps/python-models/app/python_models/test_sec_filing_signals.py`](../../apps/python-models/app/python_models/test_sec_filing_signals.py)
- [`apps/python-models/app/python_models/test_signal_contracts.py`](../../apps/python-models/app/python_models/test_signal_contracts.py)

## Related Entities

- [Market Data](market-data.md) shares [`market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py).
- [Credentials](account-credentials.md) shares [`sec_filing_signals.py`](../../apps/python-models/app/python_models/sec_filing_signals.py).
- [Tool Catalog](tool-catalog.md) shares [`market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py).
