# Hermes

Projects Hermes's native Kanban task and worker controller into the Agent Manager's Magnetic surface, and gives Main one scoped recovery operation over the same native handlers. It owns no second scheduler, task store, worker registry, transcript, or fallback executor.

## When to use this skill

Use this page before changing anything in the Agent Manager's Magnetic section that touches Hermes: task or attempt projection, worker/run inspection, task recovery, dispatcher nudging, integrity checks, or the Main `agentgraph.recover` operation. General profile, model, memory, and MCP-server configuration does not belong in Agent Manager; only Kanban and bot-controller surfaces do.

## Ownership map

| Boundary | Owner | Rule |
|---|---|---|
| Saved authority | Current saved Card revision and grants in the Project deck; `apps/backend/migrations/081_grant_main_magnetic_recovery.sql`; `apps/backend/src/decks/defaultProjectDeck.ts` | Only Main receives `agentgraph.recover`. The existing migration adds one otherwise-identical current revision and preserves every earlier grant. New Projects get the same single Main grant. |
| Native task lifecycle | `HermesLatest/hermes_cli/kanban_db.py`, `kanban_db_dispatch.py`, `kanban_db_connect.py` | Hermes owns statuses, claims, dependencies, retries, attempts, workers, events, and integrity repair. LiquidAIty never writes task rows, kills a worker directly, or sets a task to `running`. |
| Native HTTP surface | `HermesLatest/plugins/kanban/dashboard/plugin_api.py` | Read/write through the plugin's existing handlers. This work adds only `promote_task_endpoint` and `repair_board_endpoint`, which delegate to native `promote_task` and `repair_db`. Existing handlers cover task detail, `workers/active`, `runs/{id}`, `runs/{id}/inspect`, reclaim, reassign, terminate, PATCH-unblock, and one dispatcher pass. |
| Main MCP operation | `apps/python-models/app/python_models/magnetic_recovery.py`; `apps/python-models/app/hermes_kanban_recovery.py`; `apps/python-models/app/agent_canvas_card_operations.py` | The single grantable operation is `agentgraph.recover`. Validate Project mission scope and current native state, require `confirm: true` for a mutation, then call native Hermes handlers. There is no Force Running action. |
| Inspector projection | `client/src/features/agentbuilder/tasks/MagneticTasksTab.tsx`; `client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx` | `TaskgraphInspector` renders task diagnostics/history plus an applicable task/worker recovery area inside the Magnetic Tasks surface. Use `hermesWebappHost().fetchJSON`; never raw localhost fetch. Keep `refreshVersion` tied to `useTaskgraphStatus().refresh`. |

## Recovery contract

- **Reclaim** is offered only for `running`: `POST /tasks/:id/reclaim` with a reason and confirmation. It releases the claim to the queue; it does not mark work done.
- **Unblock** is offered only for `blocked` or `scheduled`: `PATCH /tasks/:id` with `{status: 'ready'}`. The native update handler calls `unblock_task`, which restores the saved resumable phase (`review`, `ready`, or parent-gated `todo`); do not replace this with an arbitrary status write.
- **Promote** is offered only for `todo` or `blocked`: `POST /tasks/:id/promote`. Hermes refuses unfinished parents and records its existing `promoted_manual` event.
- **Reassign** is only for nonterminal, non-root tasks and alternatives inside the mission root's `allowed_assignees`. A running task requests `reclaim_first: true` after confirmation. Never widen the roster or reassign the root.
- **Nudge dispatcher** is `POST /dispatch?max=8` with confirmation. It is one dispatcher pass and may start eligible work. Report its returned counts (started, reclaimed, promoted, skips); an acknowledgement is not proof that work finished.
- **Inspect** a worker with `GET /runs/:id/inspect`; render only compact liveness, PID, thread/memory/CPU/status information. Do not expose command lines or filesystem paths.
- **Terminate run** is `POST /runs/:id/terminate` with a reason and confirmation. Only a running worker's run is eligible; never kill by PID from LiquidAIty.
- **Repair board** is `POST /repair`. Show the native status/messages and backup/reindex facts, never the database path. A false `ok` means corruption remains; do not retry destructively or delete data.
- **Workers** come from `GET /workers/active` and are filtered to the current mission's task IDs. Diagnostics and run history come from the task detail read. No extra polling loop is added; refresh follows the existing task/status reads and user actions.

## Scope and authorization checks

`read_task_status` in `native_task_result.py` establishes the Project-admitted mission root. `magnetic_recovery.py` checks the requested task or run against that root before calling Hermes. Worker filtering uses the mission snapshot; reassign uses the root's saved `allowed_assignees`. The helper runs in Hermes's own `.venv`, resolves the same plugin handlers, and returns a compact receipt. A client-side disable is a convenience; the Main handler and native Hermes handler remain authoritative.

The only new grant is Main's. Do not broad-grant the operation, alter another Card, or reset profile, chat, task history, or board defaults to recover a task.

## Publication pitfall (saved grant vs live Hermes session)

A saved Card grant is authority, but it is not by itself the live Hermes MCP include list. The existing profile activation owner is `client/src/features/hermes/hermesProfileClient.ts::configureHermesProfile`: it reads the profile, calls `profiles.configure`, and writes the `mcp_servers.liquidaity.tools.include` allowlist through the authenticated Hermes Webapp. A migration/DB-only grant leaves that allowlist stale. After an operator-only reconciliation of the existing Main profile (using Hermes's official config path, never hand-edited YAML), reload the idle Main Bot Chat MCP schema through the gateway `reload.mcp` RPC. Verify the configured include list with `hermes --profile main tools list`, and verify the actual live tool as `mcp__liquidaity__agentgraph_recover` through that session's `tools.show`.

`include` wins over `exclude`; changing tool selection is not live in an existing turn because Hermes caches the tool schema. Restarting the gateway interrupts in-flight workers, so confirm no running tasks/open runs before doing it. `scripts/start-hermes-webapp.ps1 -SkipBuild` deliberately skips its automatic idle-session MCP refresh.

## Source-reading notes

Kanban remains a self-contained Hermes profile/board system: the Inspector consumes its native endpoints and settings rather than reproducing its queue or CLI. For ownership questions use CBM first; note that the canonical LiquidAIty CBM project excludes `HermesLatest` via `.cbmignore`, and a full Hermes index is large. If the owner authorizes a temporary unignore, restore `.cbmignore` exactly afterward. Direct-read docs for Markdown; current source and runtime win conflicts (for example, MCP tool names use double underscores `mcp__server__tool` in the current runtime, despite an older single-underscore example in the docs).

## Verification owned by this Entity

- Client: `MagneticTasksTab.spec.tsx` verifies scoped roster/alternatives, eligible controls, confirmations, native endpoints, worker filtering, run inspection, terminate, dispatcher counts, and repair receipt; run the client typecheck too.
- Main operation: `apps/python-models/app/python_models/test_magnetic_recovery.py` verifies one-operation schema, confirmation, scope, roster, and native-state guards.
- Hermes native/bridge: `HermesLatest/tests/plugins/test_kanban_dashboard_plugin.py` runs through Hermes's `scripts/run_tests.sh` on temporary homes and covers Promote, Repair, reads, reclaim, and integrity.
- Deployment: after final source changes, rebuild the backend/Joomla package and confirm the installed receipt hash matches the package. Check `liquidaity_dev_status` (`sourceCurrent`, readiness, catalog count), migration/grant readback, the live Hermes `tools.show` entry, and the served frontend asset containing the recovery strings. Source tests do not prove visual acceptance.

## Related Entities

- [Magnetic Tasks](magnetic-tasks.md) owns task hierarchy and report presentation.
- [TaskGraphs](taskgraphs.md) owns scoped mission, dependency, and retained-result readers.
- [Run Ledger](run-ledger.md) connects attempts and results.
- [MCP Host](mcp-host.md) and [Tool Catalog](tool-catalog.md) own operation exposure and authorization.
- [Hermes Webapp Integration](hermes-webapp-integration.md) owns the native host and compiled renderer lifecycle.
