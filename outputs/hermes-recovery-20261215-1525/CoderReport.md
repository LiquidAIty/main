# Hermes recovery and Agent Nebula

December 15, 2026 · Trading project · All times Eastern

## Scope and baseline

Restore Main's ordinary Bot Chat and Hermes delivery, then verify a read-only question to each requested agent and a real Magnetic assignment. Keep the existing Cards, wires, chats, graph stores, preferences, trading data and runtime configuration. No order, new backtest or external plugin work is part of the test.

Git history places `ca13548c0` immediately before `9f3b89584` added process-output parsing to Main. `238f4e55d` added historical grouping, `3101fb5aa` removed the standalone inbox and `a0642371f` added turn-bound reply cards. The last pre-change hook matches `31194620f`, the December 4 delivery checkpoint. No complete historical live acceptance record for those exact builds was found. The working tree started at `c06246629` with pre-existing work. No whole-project reset was performed.

## Controlled vendor boundary

**Vendored project** — [Hermes Agent](https://github.com/NousResearch/hermes-agent) v0.23.3 in `HermesLatest`, upstream baseline `caafe5389ae585ef77387a962aee05b1bcf17029` per the repository register.

**Purpose** — Restore the local Bot Mode waiter's ability to follow an existing authorized admission without a second opening handshake. Three original fan-out receipts and one later Magnetic receipt had settled replies despite delivery failures in Main. Gateway logs recorded loop stalls over ten seconds. This identifies a failure after admission, independently of first-dial availability.

**External alternative check** — Only the stock Hermes notification runner owns the pinned intent and matching local receipt. No application reader or plugin owns this step. Git `d6cf6df8e` reused an existing receipt. Commit `b4a3b6d3b` changed the guard to redial every canonical target. Wholesale rollback would discard newer identity and refusal handling.

**Files and symbols** — `HermesLatest/tools/bot_mode_dm.py` at `_admit_live_dm` and its existing caller `_run_delivery`, covered by `HermesLatest/tests/tools/test_bot_mode_dm.py`. The controlled tree is excluded from Codebase Memory. Its code and parent diffs were read directly.

**Upstream behavior preserved** — The gateway is the only admission authority. Keep Bot Chat limits, the roster, origin checks, queue, statuses, wait budget, failure handling, original background notification, cancellations and relay unchanged. Never replay a previous command in recovery.

**Contract** — The notification runner may wait on the original local receipt only when its identity and existing admission are verified. Initial admissions and any nonmatching evidence remain governed by the original authority. No extra execution mechanism, transcript access or application storage.

**Tests** — Exercise admission, exact wait, timeout, conflict, failure, cancellation and non-duplicate behavior. Treat the actual Preview tests separately.

**Fork cost and rollback** — One localized guard at the original receipt check and its regression coverage. Remove only those changes when upstream waits directly on a confirmed local admission. The reference code at `c06246629` redials the gateway.
