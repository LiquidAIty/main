# Market Data

Retrieves read-only prices, historical bars, provider readiness and SEC filing evidence.

## Source

- [`apps/python-models/app/python_models/alpaca_market_data.py`](../../apps/python-models/app/python_models/alpaca_market_data.py)

  Performs bounded read-only Alpaca requests and reports raw bar provenance, coverage limits, and chronological price-performance summaries without order authority.

- [`apps/python-models/app/python_models/edgar_filing_reads.py`](../../apps/python-models/app/python_models/edgar_filing_reads.py)

  Reads official public EDGAR filing history, exact filing text and bounded company facts through the existing filing-signal tool.

- [`apps/python-models/app/python_models/market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py)

  Publishes the bounded read-only Alpaca snapshot, historical-bar, paper-readiness, and SEC filing operations used for market evidence.

## Associated tests

- [`apps/python-models/app/python_models/test_provider_config.py`](../../apps/python-models/app/python_models/test_provider_config.py)
- [`apps/python-models/app/python_models/test_alpaca_market_data.py`](../../apps/python-models/app/python_models/test_alpaca_market_data.py)
- [`apps/python-models/app/python_models/test_forecast_comparisons.py`](../../apps/python-models/app/python_models/test_forecast_comparisons.py)

## Additional implementation files

- [`apps/python-models/app/python_models/provider_config.py`](../../apps/python-models/app/python_models/provider_config.py)
- [`apps/python-models/app/python_models/sec_filing_signals.py`](../../apps/python-models/app/python_models/sec_filing_signals.py)

## Related Entities

- [Credentials](account-credentials.md) shares [`alpaca_market_data.py`](../../apps/python-models/app/python_models/alpaca_market_data.py).
- [WorldSignals](worldsignals.md) shares [`market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py).
- [Tool Catalog](tool-catalog.md) shares [`market_sec_tool_operations.py`](../../apps/python-models/app/python_models/market_sec_tool_operations.py).
