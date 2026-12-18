---
name: liquidaity-trading-integrity
description: Protect LiquidAIty trading research, forecasts, backtests, candidate books, paper accounting, and saved strategy receipts while doing platform development, QA, or MCP testing. Use for any task that might touch Trading data or trigger a simulation/agent; read-only diagnostics stay safe.
---

# LiquidAIty Trading Integrity

Trading is the retained product example, but it is not a development fixture. Platform-engineering
prompts, test messages, setup experiments, synthetic records and debugging notes do not belong in
its Card chats, ThinkGraph, KnowGraph, Works, or live database rows.

## Safe default

- Use a separate development Project or disposable environment for platform tests that need agent
  turns, saved records or test data. Do not create, reset or alter the owner's real Trading state to
  test a harness feature.
- Reading `liquidaity_dev_project` or status is allowed for orientation. A read does not authorize a
  write, simulation, forecast, backtest, taskgraph run or order.
- Only exercise a trading workflow when the current request explicitly calls for that exact
  workflow. No order placement, broker action, banking access, production data mutation or costly
  research. Stop and report instead of improvising.
- Public MCP `main.message` is for an owner-requested research question only. Never use it as a
  coding-assistant prompt channel or to probe the Trading roster during setup.

## Preserve the accounting and receipt model

- Backtests, forecasts, candidate/approval books, saved studies, runs and receipts are evidence, not
  scratch data. Never edit or delete them to make a test pass. Unknown data remains unknown; do not
  coerce missing values to zero or invent a completion status.
- Preserve exact model/version, symbol, window, cutoff, horizon, cost/fee and strategy configuration
  in any authorized check. Read the existing run/study before comparing results; a similar name or
  ticker is not exact identity.
- Paper and live authority are distinct. A simulation or research read does not create live
  authority. Check broker/paper accounts only inside an explicitly authorized trading task.
- Do not change strategy logic, Basic Perfect, Confidence Count, roster membership, risk limits or
  saved broker settings as part of platform maintenance. Report those as out of scope.

## Verification

For platform-level changes, prefer read-only health/metadata checks and tests against disposable
fixtures. If a Trading response/receipt is inspected, record only the bounded evidence needed for
the owner: actual IDs, status, source path and timestamp, not full private payloads or tokens.
Use `liquidaity-verify` for the evidence ladder; a healthy Trading page is not proof that a
forecast, simulation, allocation or order executed correctly.
