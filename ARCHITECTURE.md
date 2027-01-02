# LiquidAIty current architecture

[Plugin contract](plugin.md) · [CodeGraph contract](CODEGRAPH.md) · [Execution law](AGENTS.md) ·
[Rejected paths](DONT.md) · [Deferred work](FUTURE.md)

This document describes current source architecture. It does not claim that a running Hermes host has
reloaded the source or that a provider, database, remote connector, or visual workflow passed live
acceptance. plugin.md is the canonical Hermes integration contract.

## One-line law

```text
TypeScript = LiquidAIty pixels and typed transport projection
Python rails = deterministic application operations and graph/data adapters
models = semantic reasoning
saved Cards and Project wires = product identity and authority
Hermes = profiles, sessions, delivery, tools, tasks, PTY, telemetry, and runtime lifecycle
```

No layer may recreate an owner that already exists above.

## Product and status vocabulary

The Joomla package serves the LiquidAIty React workspace. The Hermes Webapp owns browser sign-in
and runtime connections. The native Hermes plugin registers LiquidAIty tools and hooks.

Current source roles:

- **Main:** human-facing fast boss; understands, delegates, reviews, answers; never builds.
- **Builder:** makes PromptSpecs, prompts, blue worker Cards, blue wires, applications, and code; never
  runs agents or edits protected core Cards.
- **ThinkGraph:** Engraphis-backed Project reasoning and operational memory.
- **KnowGraph:** Graphiti-backed sourced research and provenance.
- **CodeGraph:** CBM-backed repository structure.
- **Magnetic:** saved PromptSpec/taskgraph coordinator whose exact blue wires are its worker ceiling.
- **Team:** protected general wildcard whose same-profile AutoTeam handles a bounded job when no saved
  specialist matches.

Every assertion must be labeled as **CURRENT SOURCE**, **STATIC PROOF**, **LOADED PROOF**,
**LIVE EXECUTION**, **PERSISTENCE READBACK**, **VISUAL ACCEPTANCE**, or **DEFERRED**. A lower tier
never proves a higher one.

## Authority map

| Authority | Current owner | Integration boundary |
| --- | --- | --- |
| UI and product interaction | LiquidAIty React | Mounts the existing workspace in the Joomla document after the session check. |
| Browser authentication | Hermes Webapp | Checks the session and issues one-use socket tickets for signed-in browsers. |
| Chat/session runtime | Hermes Gateway | Generated JSON-RPC contract/client only; no LiquidAIty session backend. |
| Profiles and Bot roster | Hermes profile service | Project one saved Card and its enabled wires into one stable profile. |
| Direct delegation | Hermes `message_agent` | Exact profile roster; no application delivery or reply waiting. |
| Team/Magnetic execution | Hermes SQLite task/dependency runtime | One plugin admission tool; no copied scheduler or task store. |
| Application operations | LiquidAIty MCP host | One catalog and saved per-profile grants. |
| Per-profile memory | Selected Hermes memory owner | New Cards default to Holographic; explicit native learning choices survive Card edits. |
| ThinkGraph | Engraphis | Project reasoning reader/writer and completed-pair settlement. |
| KnowGraph | Graphiti/Neo4j | Sourced Know reader/writer and provenance. |
| CodeGraph | Codebase Memory | Repository structure provider. |
| AgentGraph | AGE/PostgreSQL | Saved topology and truthful execution observations; never runtime control. |

## Works through existing knowledge

A Work is an original result that someone can reopen. A versioned team deliverable lives in its producing Card's existing PostgreSQL worker table. A completed Hermes report opens at its original task or conversation. A domain result, such as an Analyst Candidate Book, opens with the reader for that record type. An ordinary knowledge read, a delivery acknowledgement and a completed turn with no result do not establish a contribution.

Main keeps the conversational subject in context and sends the receiving Card its name, provider and exact result reference through BotMode. User-facing chat uses the study, Entity or deliverable name. An assignment passes the precise machine reference between Cards. A recipient that cannot open a source reports that gap. The existing domain reader and saved grants determine its access.

The existing `worker.write` accepts an optional resolved ThinkGraph or KnowGraph Entity on the original write. A revision preserves its subject unless the author supplies another verified Entity. The original retains the producing Card revision, Hermes session, turn, tool call, payload and version. A downstream write can name the exact upstream version in the same workflow. AgentGraph indexes the author, subject, original version and explicitly declared use. Executing a read alone creates no use or authorship edge.

The existing Entity and agent Inspectors list these indexed versions and reopen their PostgreSQL originals on demand. Joined Entities resolve both provider identities through the canonical directory. Authorized same-roster workers can discover them through `worker.read` by subject or `project.retrieve` with `ENTITY_WORKS`, then reopen the exact owner, record and version with `worker.read`. The Inspector can also reopen a worker's original sourced finding from its verified KnowGraph receipt. Historic results without subject provenance retain their existing owner readers. The index does not infer links from matching names or tickers.

Automatic Think curation uses completed User/Main exchanges. The saved ThinkGraph Card receives the current Project name and distinguishes durable Project reasoning from operational debugging. It can write zero Thinks. Graphiti retains sourced Knows. Neither the worker index nor its readers grant knowledge writes or cross-Project access. Agent motion and contribution highlighting have a separate owner checkpoint.

## Source-owner map

| Boundary | Primary source |
| --- | --- |
| Local workspace gateway | `deploy/joomla/workspace.conf` |
| Native plugin hooks/tools | `apps/hermes-liquidaity-plugin/{plugin.yaml,__init__.py,card_script_runtime.py,graph_context.py,taskgraph_runtime.py}` |
| Joomla UI entry/build | `client/src/main.tsx`, `packages/nx-joomla/workspace/build.cjs` |
| Hermes browser host | `client/src/features/hermes/hermesHost.ts` |
| Main session projection | `client/src/features/hermes/useHermesMainChat.ts`, `client/src/components/main/MainProjectChat.tsx` |
| Profile publication | `client/src/features/hermes/hermesProfileClient.ts`, Card editor/save owners |
| Runtime telemetry | `client/src/features/hermes/hermesRuntimeClient.ts` |
| Entity map | `client/src/pages/agentbuilder.tsx` publishes the current view. The plugin reads it from Python rails on turn start. |
| Saved Card defaults | `apps/backend/src/decks/defaultProjectDeck.ts`, `apps/backend/src/decks/tradingTeam.ts` and prompt assets |
| Builder mutation enforcement | `apps/python-models/app/builder_worker_policy.py` plus saved Card/wire owners |
| MCP composition/catalog | `apps/python-models/app/{mcp_host.py,mcp_catalog_runtime.py,mcp_observability.py}` |
| ThinkGraph automatic intake | plugin hook, `conversations.py`, `thinkgraph_automatic.py`, extraction and settlement owners |
| Hermes taskgraph delta | controlled files listed in the divergence register below |

Current source wins over this map whenever it changes.

## Joomla workspace and generated client

The [Joomla entry](plugin.md#browser-entry) checks Webapp access first. On hosted HTTPS it
checks the production Project API separately and presents the appropriate existing sign-in
form before mounting the workspace. The browser preserves a Project destination through
sign-in and registration. Only the authorized account's current list determines selection.
The two cookies do not establish that the accounts belong to the same person.

After verifying the Webapp session and Project binding, the browser requests a profile-scoped
Gateway ticket for `/api/ws` and uses Hermes's generated
`JsonRpcGatewayClient` and generated method/event types. Hermes owns correlation, server requests,
heartbeat, reconnect/replay, session history, prompt admission, streaming, approvals, clarification,
Stop, images, and reply identity. LiquidAIty only maps typed state to pixels.

The lower terminal connects directly to the Webapp's `/api/pty`. Signed-in browsers mint a new
`/api/auth/ws-ticket` for each attachment. Private workstation launches retain their tab grant.
The per-tab attachment and scoped channel let Hermes manage PTY lifetime across a browser reload.
Collapsing Builder leaves the terminal mounted without taking keyboard focus from Main.

The deleted `/api/main/session`, `mainSessionClient`, `useAgentBuilderMainChat`, backend Bot
requester, custom SSE protocol, history poller, PTY manager, and Desktop profile bridge have no current
owner and no compatibility fallback.

Hermes's public canonical Bot Chat is profile-scoped. The generated Gateway contract currently exposes
no LiquidAIty Project key for Bot-session lookup. Current source therefore does not claim concurrent
multi-Project Main-history isolation for one stable profile; the retained Trading Project is the v0.1
acceptance scope. LiquidAIty does not compensate with cloned profiles, copied transcripts, a session map,
or UI filtering. The profile-bound navigation-map cache has the same explicit concurrency limit.

Each active agent workspace must match its signed installation. The [Hermes integration contract](plugin.md#exact-public-gap-project-scoped-main-history)
defines the owner, Project and deck check on canonical reads. This keeps an unbound deck from attaching
to the installed profile through the application. It does not turn one shared Hermes home into private
customer environments.

## Saved Cards, profiles, skills, and wires

A saved Card is permanent Product authority for identity, revision, prompt blocks, model/provider,
profile binding, enabled state, selected skills/toolsets/MCP operations, optional Python recipe, and
presentation. One saved Card maps to one stable Hermes profile.

Project creation accepts the default six-Card core or an explicit `template: "trading"`.
The latter adds seven specialists from reviewed source definitions. The server supplies
the complete seed, including new wire IDs, and checks its persisted revision against
that same seed even after a lost response. Reused logical Card and profile names do
not import another Project's revisions, credentials, conversations or trading history.
Creation persists a deck. It does not publish profiles or provision private Hermes
sessions. Both the Trading state and portfolio context readers check the installed
runtime, current owner, Project, deck, enabled Trader membership and saved
`trading.get_state` grant before consulting the process-level paper account observer.
See the [fresh Trading Team rehearsal](deploy/oci/README.md#fresh-trading-team).

Card Save first persists the Card. It then uses public `profiles.create`,
`profiles.describe`, and `profiles.configure` calls and verifies readback. The projection includes:

- compiled SOUL text;
- provider/model;
- exactly one selected custom or existing Hermes skill;
- Hermes toolsets and exact LiquidAIty MCP includes;
- Holographic configuration;
- exact Bot roster for enabled orchestrators;
- Team/Magnetic task mode;
- optional immutable Card Python recipe; and
- categorized profile description plus the exact `[ORCHESTRATOR SKILL]` introduction.

Orange `flow` and blue `magentic_option` wires both grant direct Bot reachability. Blue also enrolls
the target in Magnetic's exact worker ceiling. Wires neither deliver messages nor grant reverse or
orchestrator authority.

Main is source-default orchestrator. Main never edits Cards or wires. Builder is non-orchestrating and
never runs agents. Builder may create/edit only non-core blue workers and their blue Magnetic wires;
Python rejects protected-core, orange, and unrelated unwired mutations. Main tests saved Cards through
native `message_agent`.

`LiquidAIty.idd` is an authoring dictionary for Card fields and choices. It is not runtime input,
an IDF, a prompt envelope, an execution receipt, or a second catalog.

## Direct delegation, Team, and Magnetic

Main uses one direct specialist for bounded matching work. When none matches, Main may call Team
directly. For deliberate multi-agent execution, Builder prepares the exact PromptSpec from relevant
ThinkGraph/KnowGraph and, when needed, CodeGraph context; Main sends that PromptSpec to Magnetic.

The standard Team or Magnetic Bot turn calls `taskgraph_start` once:

- Team creates one auto-decompose root inside the Team profile. Workers are depth-one and the same root
  performs synthesis.
- Magnetic creates one root with `allowed_assignees` equal to the exact configured blue roster.
  Dependencies block that same root until required children finish, then it synthesizes.
- Magnetic may delegate a bounded child to protected Team. Team then owns a separate same-profile
  AutoTeam root.
- Magnetic descendants can narrow their own profile scope; they cannot widen the root ceiling.

Hermes owns task rows, dependencies, attempts, dispatch, worker processes, retries, failure state, and
completion. LiquidAIty does not copy rows or implement a scheduler, board, worker selector, or dispatcher.
The shared graph Inspector reads Hermes's bundled authenticated Kanban board/task endpoints and reconstructs only the
exact root creator lineage for the current profile session.

The plugin uses documented `ctx.dispatch_tool("kanban_create", ...)`. Hermes 0.23.0's upstream
`kanban_create` has no structural Team/Magnetic root or mission-scoped assignee ceiling. The controlled
fork below records that exact vendor delta. The external plugin imports no private Kanban modules.
Ordinary Bot Mode remains the delivery path into Team/Magnetic and is not modified.

## Card Python

The saved Card Python editor is retained. An explicit enable control determines whether an immutable
recipe is projected into profile plugin configuration. Blank or disabled source is inert.

The plugin's `card_python` tool executes the recipe in an isolated child of the Hermes plugin host's
Python executable. Source and compiled hashes, JSON input/output schemas, timeout, output bytes, maximum
tool calls, and saved tool scope are enforced. Nested operations use `ctx.call_mcp` against the
Card's existing LiquidAIty grants. Bad code returns a bounded failure; it never becomes a result or
another runtime.

## Graph authorities and visible navigation context

```text
ThinkGraph = Engraphis reasoning and operational knowledge
KnowGraph  = Graphiti/Neo4j sourced Knows and provenance
CodeGraph  = CBM repository Files, calls, imports, and structure
AgentGraph = AGE saved Card topology and truthful observations
```

One authority and one writer remain for each graph. The combined canvas projects real provider records
without merging stores. Think/Know Entities may be visually joined by exact Project identity; Code Files
remain separate. Thinks, Knows, citations, episodes, and supporting IDs are attached detail or provenance.
The 2D renderer receives that intellectual projection before adding collaboration bodies. The 3D scene
retains Magnetic and the saved worker topology. Both scenes use the same range control and Inspector.

The UI publishes visible Entity names, provider-native IDs and available painted-radius weights
through the existing Project-authorized view endpoint. These weights are display emphasis, not truth.
The model-facing relationships array is currently empty: technical Jev predicates and classification
probabilities are not supplied to ordinary agents by this context path. Visual edges and Jev math remain.
Main, Builder, ThinkGraph, and KnowGraph read that current map once at turn start through
the request-only context selection, then reuse it for the turn. Only Main receives already-displayed
detail for an open Inspector node. The selected value is discarded at turn end and never enters
chat text, durable history, or compaction.

Send performs no graph request and waits for no publication. There are no submission references,
capture records, or map payload logs. The map is navigation context, not another graph or writer.
Engraphis, Graphiti, and CBM remain the deeper readers.

The 2D working population is a presentation budget over current range eligibility.
Jev's transient visual Choice is an owner-scoped read over existing Think and Know Entities. Its
provider IDs affect 2D paint and working selection only and never enter the published navigation
context. Removed invocation preparation and automatic model-context ranking remain removed.

[CODEGRAPH.md](CODEGRAPH.md) defines the authored Entity/Relationship overlay, module-cohesion discipline,
agent-authored file rules, and the later bounded repository-to-agent-product workflow. Those authored pairs
explain Feature meaning; CBM remains the independent structural authority.

## ThinkGraph completed-turn intake

Hermes's `post_llm_call` hook supplies a completed User/Main pair. Main does not call,
supervise, steer, approve, or settle intake. Its completed turn is only the source event.

The plugin captures the exact Main profile/session and validated loopback Python-rails origin. The Hermes
plugin host schedules the background coroutine with `ctx.spawn_task` and runs blocking I/O through
`asyncio.to_thread`, so Hermes owns task lifecycle and unload cancellation while Main returns.

Main needs its profile-local application plugin with Hermes host isolation. The release
image provides an explicit [offline preparation and check](deploy/oci/README.md#main-capture-host).
Ordinary workspace startup never edits a profile. Both graph observation endpoints
verify the signed installation and current Project owner on every attempt. The AgentGraph
writer also holds the matching owner row until its AGE transaction completes. Main source
storage, model delivery and Think settlement have separate outcomes.

The hook sends the exact completed User/Main exchange and resolves authenticated Project context.
Python rails records the source pair and sends its text and reference to the existing saved ThinkGraph
profile. ThinkGraph calls `engraphis_add_thinks`; its final answer is not parsed into graph data.
The tool writes one owner per Think and separate textual mentions. Authored relationship prose goes
through the existing Jev classifier before the atomic Think/edge write. The automatic completion
reports persisted records for that pair, not IDs claimed in answer prose. No minimum Think count,
TypeScript conversation store, history poller, or replacement extraction model is introduced.

The raw pair remains source evidence. The request-only context engine sends ThinkGraph only the current
turn and its tool results, with no model compaction of earlier extraction turns. Main and KnowGraph
retain their existing context behavior. Older chunk/JSON preparation and settlement entrypoints remain
available at the owner's request, but are not an automatic fallback. Saved profile activation and live
write/readback are separate from this source contract.

## KnowGraph

KnowGraph uses Hermes Web pinned to Firecrawl and its saved Graphiti operations. Graphiti owns sourced
Know persistence and retrieval. A Know retains one source document, exact evidence passage,
self-contained observation, bounded interpretation, optional proposition direction, and exact Entity
identity. The Know write also accepts authored Entity relationship triplets, using that owner as the
default source and an exact Know-backed target. Jev classifies the stored prose; incidental names do
not trigger episode extraction. Exact owner UUID writes do not require the caller to repeat its name.
LiquidAIty does not add another web retriever, citation ledger, or graph writer.

Main and Builder may search Graphiti through their saved grants. Only KnowGraph's saved write grants
authorize persistence.

Document RAG uses that same Neo4j database, not another vector service. The existing PDF upload and
explicit `documents.ingest` text tool retain immutable document versions, extracted pages, passage
offsets, checksums, source metadata and vectors. These raw-source labels are not Entities or Knows and
do not populate the visible graph. `documents.search` performs bounded Project/model-space-filtered
vector retrieval; it is not full-text search or fact verification. `documents.get_passage` checks an
exact passage against the retained page and returns surrounding context. The service authenticates
ingestion, batches embeddings serially, bounds import time and publishes a version transactionally.
The Research Card is intended to investigate this corpus and hand selected findings to KnowGraph
through its saved authorized Hermes connection. KnowGraph still verifies and writes canonical Knows
and semantic Entity relationships. Passage storage does not itself prove that live Card handoff.

## MCP catalog and grants

`apps/python-models/app/mcp_host.py` is the single application MCP composition boundary. Hermes
profiles connect through Hermes's native MCP client. Saved includes are the capability ceiling.

Source-default grants are:

- Main: Engraphis recall, Graphiti node/fact search, retained WorldView capability.
- Builder: Engraphis/Graphiti search, bounded CBM reads, explicit Card create/update and canvas/blue-wire
  operations, plus saved construction toolsets.
- ThinkGraph: Engraphis hybrid vector/lexical and settlement operations.
- KnowGraph: Graphiti search/write and Hermes Web/Firecrawl.
- Team: saved research/execution surface plus LiquidAIty plugin tools.
- Magnetic: LiquidAIty plugin tools for taskgraph admission.

The only native plugin tools are `card_python` and `taskgraph_start`; ordinary application
operations remain MCP tools. Catalog metadata derives from current source manifests and a source hash.
Source, loaded local catalog, and remote connector metadata are separate proof tiers.

Codebase Memory remains repository-structure authority. Product Cards use only saved `cbm.*` grants.
Repository development uses the installed CLI according to AGENTS.md. Neither consumer opens CBM caches
or launches another indexer.

### Worker record storage

Python rails resolves eligible workers from the saved enabled Magnetic wires and delegates.
It computes the existing Project, deck and Card table identity and registers it in
`ag_catalog.worker_work_ownership` inside the saved deck transaction. Migration 079 creates
the worker table on the first ordinary worker registration. It leaves the existing specialized
Trading tables and historical worker tables in place. Reconnecting a worker reuses its
registered table. Python checks the resulting columns before commit and still checks
membership, saved grants and record scope for access.

The PostgreSQL [security-definer trigger](https://www.postgresql.org/docs/16/sql-createfunction.html#SQL-CREATEFUNCTION-SECURITY)
uses a fixed search path, validates the registration, active saved delegate and table name,
and quotes identifiers and values separately. It refuses to adopt an existing relation.
The service can select and insert on each new table. It receives no schema creation rights
or direct execution grant on the trigger function. Follow the [paired upgrade procedure](deploy/oci/README.md#r6-to-r7-worker-storage-upgrade)
for a retained installation.

## Memory

New Card creation initializes Holographic with built-in Markdown memory, user-profile Markdown,
background review and curator behavior disabled. Ordinary Card saves preserve the existing native
profile settings rather than reapplying those defaults. Trading Cards select Holographic and keep
both Markdown memory writers disabled. The profile owns its separate learning/review settings.
LiquidAIty does not render a Hermes Learning Graph. Its native Hermes Journey is a view of learned
memory/skills, not the Trading journal or a broker outcome detector. Automatic post-trade review is
not established by enabling background review.

Holographic stays per profile. Engraphis and Graphiti stay Project authorities. No memory system
absorbs another.

## Backend and plugin API boundaries

LiquidAIty backend routes own Product authentication, saved Project/Card transport, graph projections,
editor options, and deterministic Python-rails operations. They do not own Hermes chat, profiles, Gateway
tickets, PTY, or task execution.

The native plugin reads the displayed Project map through Python rails at `/project/entity-map/read`.
Team/Magnetic presentation uses Hermes's bundled Kanban API directly. The plugin API does not submit
prompts, deliver Bots, start a Gateway, proxy a terminal, or duplicate session/task state.

## Deployment and security

The local gateway serves the Joomla document and routes same-origin Webapp API requests and
socket upgrades to Hermes. A valid browser login and a verified installation binding are separate
checks. Hosting multiple customers still requires server-side routing to isolated installations.

The Project stack uses one signed owner/Project/deck MCP credential, shared through Hermes's managed
environment rather than copied into individual profile environments. Each profile keeps its existing
connection and tool selection; the MCP host resolves its request profile to an enabled saved Card in
the authenticated Project and rechecks that Card's exact grants. Credentials contain neither profile
identity nor tool grants. Legacy per-Card credentials are rejected. Catalog-reader and graph-read
credentials retain their infrastructure roles. The per-Card **Connect app tools** issuer and secret
writes are removed; opening, creating, moving or saving a Card must not issue credentials or run
credential-refresh/reload loops.

The public GPT plugin retains separate Auth0 authentication: pinned issuer, resource/audience, client,
scope, signature and expiry verification plus the existing external identity/Project grant lookup.
The shared stack credential is not exposed to browser code or the public GPT connector. Model-provider
logins, Hermes browser sign-in, Bot Mode, and internal backend route protection remain unchanged.

No source test proves a loaded secret, provider credential, remote connector, or deployed topology.

## Trading strategy and Confidence Count

Quant's daily candle-only optimizer reserves one opening evaluation per selected original bot, separately from the later breeding population. An unspecified seed roster uses all compatible daily bots for the chosen ticker. The saved plan pins the expanded roster, evidence version, evaluation budget and any holdout cutoff. New Count studies use the frozen Profit 16 directional roster and a separate GARCH/GJR-GARCH pair by default. The studied policy preserves original entries and exits. Quant can vary raw Count pyramid strength separately from the GARCH agreement multiplier. The 1× setting retains the studied target and its receipt identity. Off disables Count-managed additions while leaving the bot's own management available. Compatible forecasts are keyed to their actual market, timeframe, cutoff, horizon and recipe.

Quant can advance the profitable training parents of a completed candle swarm into a Profit 16 study. The derived study pins each parent's full rule and allocation configuration. The study runner reuses compatible forecast receipts and acquires missing forecasts for the selected dates against its pinned market snapshot. The chronological holdout follows the period used to select those parents. Market runs share a campaign ID and retain their own execution and receipt IDs.

The active daily roster excludes the three archived bot definitions while retaining their historical receipts. New Count work uses the shared 16 directional models and the separate GARCH and GJR-GARCH pair. Quant uses `trading.get_backtest` to locate a saved study by symbol and can select one exact configuration receipt within a study. Analyst selects opportunities from dated market and research evidence. Hedger owns the Jev fundamental discovery and Candidate Book workflow.

Quant submits historical portfolio evolution through the same study runner. The evaluator uses one LumiBot account and attributes orders, fills and FIFO inventory to each constituent, including different bots sharing a ticker. One cash owner reserves pending buys and checks fees and available capital at the priced fill boundary. This path requires retained forecast coverage and supports raw Count additions with original entries and exits. The existing paper contract stores the exact validated strategy or portfolio, with allocation and risk settings. Paper qualification requires independent validation evidence and Trader reads the pinned constituent identities to reconcile shares against the shared Alpaca Paper account.

Quant's candle tool offers Kronos Base for optional sampled underlying-price scenarios. The Quant Candles view can attach a saved daily Kronos forecast to its Options draft. Options uses the sampled candles at the exact expiry session and the draft's own premiums and fees to calculate payoff scenarios. The Profit 16 roster continues to use Kronos Mini.

**Basic Perfect** is trading discipline applied through a selected trading bot. It can use the bot's existing rules or improve its settings for risk/reward, initial sizing, protective stops, profit targets, exposure, diversification, or trade management. Each bot keeps its own executable strategy and safeguards and can operate independently of Count. Basic Perfect does not own a separate execution engine. Changes to Basic Perfect are a separate product task.

**Confidence Count** is the shared adaptive forecast and investment-management calculation. It includes model-specific forecast backtesting, rolling fitness, position-relative confidence, and adaptive exit and pyramid thresholds. Later Kronos candles contribute less to sizing. Quant owns initial fitness and action calibration. Trader consumes the pinned settings and applies forward evidence as it resolves. Historical fitness uses one normalized exponential decay across the resolved window for each model and lead. Adaptive exits compare liquidation with completed cash flows under the original bot rules. Adaptive optional adds track the affordable lot at the simulated fill price through the original bot exit and include both fees. Calibration credits the first qualifying opportunity per completed position and requires positive weighted economic evidence. Manual thresholds apply only when explicitly selected. A bot's own entry or add amount is multiplied by `max(0, 1 + sizing Count)`. An add from the bot's own rules has priority when eligible. An independent Count add uses a target of original base investment times positive sizing Count, less committed and pending investment. One add path applies per decision. The original unmultiplied base investment normalizes economic calibration outcomes. Volatility Count has its own calculation.

**FrogTrader** is a bot with Confidence Count management. The original Donchian-based FrogTrader remains a reusable implementation with configurable lengths and its saved management policies. The Profit 16 optimization baseline keeps each bot's original entries and exits and uses Count for additions from the executed opening principal by default. Dated Workbench windows may reuse matching retained Count evidence. Ordinary Donchian and Turtle remain separate benchmarks. Shared Count mathematics and Basic Perfect have independent ownership.

LumiBot's Opening Range Breakout example is a candidate for a future intraday study. Its opening-range signals require intraday observations, so the daily Confidence Count study keeps its existing bot roster.

## Proof tiers

Report separately:

1. source structure and forbidden-residue scan;
2. focused unit/contract tests;
3. complete relevant tests;
4. typecheck and Joomla package build;
5. loaded plugin discovery and health;
6. real Main/Card/Team/Magnetic execution;
7. persistence readback;
8. external connector acceptance;
9. Jeremiah's visual acceptance.

A lower tier never fills a higher tier.

## Controlled imported and vendored roots

**WorldView workstation imagery.** In [God’s Eye View](https://github.com/bilawalsidhu/gods-eye-view)
0.1.1 at `81eb44340d90feda5b5283438f6e5fdad5cabbdd`, `src/app/directApplication.js` selects
the native ion resource for Google asset 2275207 on the compiled loopback workstation.
The stock helper accepts a browser key or a global ion token. The local build must keep installation
credentials on the provider, so this one branch uses the public per-asset server option and the
same Cesium tileset, credits, selection, fallback and teardown. The proxy serves only that descriptor.
`deploy/oci/worldview-server.test.mjs` covers origin, asset scope, credit retention and key isolation.
The same scene exposes `displayObservations` to the mounted host because the upstream focus
command can move the camera but cannot draw a bounded observation set. The viewer owns these
temporary Cesium entities. Switching sources, clearing or unmounting removes them. The Data
drawer contract is covered by `WorldViewSurface.spec.tsx`. Remove the display hook when the
 upstream scene exposes the equivalent, and remove the workstation branch and its route together
 if the tileset helper gains a scoped server parameter.

**Local Trading chart renderer.** `integrations/tradingview-mcp/` vendors
[moeuu/tradingview-mcp](https://github.com/moeuu/tradingview-mcp) at
`a25367d37a930e680d752fb561e2d7ff0f0df950` (package 0.1.0, MIT; upstream notices and licence files retained).
It is not registered as an MCP server, and no TradingView Desktop, account, market-data API or other
external market feed is configured. The LiquidAIty-owned seam is
[`local-render.mjs`](integrations/tradingview-mcp/local-render.mjs): it starts the pinned runtime on a loopback
ephemeral port with a temporary data root and browser market features disabled, supplies only the requested
LiquidAIty completed bars and our existing indicator/signal values through the runtime store, blocks the
viewer's own analysis and cross-origin requests, and writes a PNG only on an explicit image request. The
existing Python indicator calculations and settings remain the sole indicator authority.
`trading.chart_inspect`, `trading.chart_candles` and `trading.chart_image` own isolated named contexts,
bounded numerical pages and on-demand images for the Quant, Trader, Analyst and Designer Cards. Upstream
renderer code is otherwise unmodified; re-sync from the same commit and rerun the real LiquidAIty-bar smoke
test when updating it. Removing this adapter and root is the rollback; no saved chart data or graph is
created by a render.

The controlled `HermesLatest` baseline is [Hermes Agent v1.0.8](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.8)
at `a6a705983d77be85fa50121eb5f7768f4f6c321d`. The preceding release was v1.0.4 at
`3158e0779add50282a6fa69e16e4eb2a26a9a623`. The older entries below and the
[previous divergence register](HermesLatest/LIQUIDAITY_PATCHES.md) describe earlier imports.

### Hermes update and preservation

The 1.0.8 port uses native `bots.live_delivery.bot_chat_target` to follow the current
conversation after a reset and the native progress-aware Webapp startup check. The Bot Mode
probe retains the saved wire allowlist and advances the local capability epoch to 5 for
the upstream chat-name change. A configured empty roster denies local targets. The retained
`gateway.session_context.bound_bot_delivery` identifies an internal delivery independently
of the new upstream `bound_turn_client`. Team and Magnetic use the existing marked-task
rules and assignment ceiling. The controlled fork retains concurrent profile discovery,
explicit MCP tool refresh, tool provenance, original argument retention and bounded evidence handling.
Unsettled delivery and parent queue status come from the [native session contracts](plugin.md#main-chat-and-runtime-transport).

For a release update, verify the official tag's peeled commit, back up the actual checkout,
managed runtime, homes, secrets, application data and site, and compare the old and new clean
archives against the live files. Keep private snapshots outside Git. Port only reviewed
behavior. Regenerate both Gateway contracts with `scripts/gen_gateway_contracts.py` in the
candidate and run its `--check` mode. Exercise roster denial, reset lineage, duplicate
admission, task scope, plugin registration and startup before touching the running owner.
Use Hermes PM for the pinned dependencies. Drain only an idle gateway through its update
control. Keep a reversible file manifest and move retired paths aside. Preserve all profile
homes. If a replacement fails, drain that exact owner and reverse only manifest entries
whose installed bytes still match. Restore the earlier dependency selection and matching site
package, then read back the saved identities, grants and work. Treat database restoration
as a separate, specifically authorized operation.

Verify the running control socket's commit and version, PM consistency, profile-specific
registration logs and actual queue receipts. The package metadata alone does not identify
this vendor release. A health check can succeed when an individual plugin failed to register.
Serve the workspace through Joomla's package and Web Asset Manager on 4173. The direct Hermes
Webapp port serves the gateway. Use the official Joomla build and installation script and
verify the asset registry, served files and Preview before accepting the release.

`HermesLatest/`, `EngraphisLatest/`, `agent-products/gods-eye-view/`,
`agent-products/shadowbroker/`, `agent-products/kronos/`, and other imported systems are controlled
upstream forks or first-party runtime source, not general cleanup targets. Prefer a public API,
protocol, configuration, hook, or existing adapter boundary. A justified vendor edit must record its
exact files/symbols, preserved upstream behavior, tests, fork cost, and rollback.

The source-wired WorldView launcher is `scripts/start-worldview.ps1` (package script `dev:worldview`).
WorldSignals is a source for WorldView. The installed Shadowbroker backend's Earth and radar
readers run on demand through `worldsignals_client.py`, pinned by image digest with no host
mounts or published ports. `worldview.read` and the authorized Project observations route
use the same bounded readers. The historical WorldSignals workspace, separate agent,
general command channel, frontend and peer services stay disabled.
These source paths do not establish loaded-service or product acceptance.

The Trading forecast tool also has two bounded, source-pinned Jev adapters. The complete
MIT source archives are retained in `agent-products/jev-screener/` and
`agent-products/jev-trade-cc/`. Verify each archive against the digest in
`jev_upstream.py` before extracting its single pinned root under `tmp/`. Initialize
the screener checkout with `npm ci --ignore-scripts --no-audit --no-fund` and install
`typesafe-sdk==0.7.5` into the Trade CC checkout's `sdk/` directory using the
Python rails interpreter. The rails process checks imported source against the archives.

Analyst's `jev.fundamental` path feeds a bounded issuer and peer basket to the original
Screener EDGAR, observation, metrics, peers, and judgment modules. It uses the existing
official EDGAR contact configuration and the existing Jev transport. Quant and Trader
use Trade CC's indicators, question definitions, request fingerprints, and fixed anchor
calculation through `jev.trade_setup` and `jev.position_review`. A paper review requires
the exact booked long-equity plan and a confirmed open fill. Forecast receipts retain the
native choices and source version. These classifications have no automatic Count vote,
and the upstream broker, scheduled sweeps, and backtest execution are outside this adapter.

The current Hermes divergence includes the existing profile-scoped ordered Bot roster,
the Team/Magnetic policy over Hermes's own SQLite task/dependency runtime, and the opt-in MCP
execution-reference projection described below. Direct Bot delivery,
recipient execution, queues, retries, receipts, PTY, MCP, and ordinary task behavior remain Hermes-owned.
The application projects enabled wires into the profile roster and never maintains target sessions,
delivery queues, task rows, workers, or a scheduler.

Hermes Agent v0.23.3 carries a bounded Bot delivery status correction in
`gateway/session_bot_state.py::bot_chat_state` and `tools/bot_mode_dm.py::_with_target_state`.
The existing `paused` wire value now includes an unresolved earlier turn. The sender keeps the
existing delivery receipt and reports that the recipient cannot start the queue yet. The public
Bot delivery and `prompt.resolve_unknown` contracts stay unchanged. A LiquidAIty-side check would
require a second session lookup and would miss other Hermes senders. The recovery test in
`tests/gateway/test_authority_unknown_resolution.py` checks that the state clears and the original
follower runs once. Fork cost and rollback are confined to the status mapping, sender text, and
test assertions. Queue ownership, retries, and persistence remain Hermes-owned.

The Hermes Agent v0.23.3 keyless Keenable adapter preserves the provider's explicit truncation flag.
`plugins/web/keyless_mcp.py::keenable_extract_keyless` passes the flag through existing response
metadata. `tools/web_tools_truncate.py::_truncate_results` and `_truncate_with_footer` label the
partial extract and its cache copy accurately. The existing extraction API, provider selection,
credential policy, and retained Project document path are unchanged. The public adapter exposes no
alternate way to recover text omitted by that response. The fork and rollback are confined to the
flag and its rendering. Verification uses the original EDGAR filing and the existing truncation tests.

Hermes Agent v0.23.3 has compact reads on the existing Kanban show tool
(`tools/kanban_tools.py::_handle_show`, `tools/kanban_tools_schemas.py::KANBAN_SHOW_SCHEMA`).
The original full response remains the default. Workers can read only the assignment, its summary
and dependency IDs, or one exact comment, and request a character range from any of those views.
Hermes worker guidance in `agent/prompt_builder.py::KANBAN_GUIDANCE` uses these scoped reads when
orienting. The full read combines ledger and assembled worker
context and can spill even when the needed assignment fits. The dashboard task API is an operator
surface and would require giving ordinary workers another access path. The focused
`test_kanban_tools.py` check covers the compact views. Fork cost and rollback are confined to
the optional read arguments, their projections, and the corresponding saved-prompt guidance.

The Webapp cold-start readiness allowance is a bounded local Hermes change in
`HermesLatest/hermes_cli/webapp_launcher.py::_ensure`. **VENDORED PROJECT:** the same
NousResearch/hermes-agent baseline below. **PURPOSE:** avoid a false startup failure when
the observed profile-roster boot exceeds the generic 60-second ensure deadline.
**EXTERNAL ALTERNATIVE CHECK:** Webapp exposes no timeout flag/configuration; a separate
Gateway starter would duplicate the existing launch boundary. **CONTRACTS / UPSTREAM
BEHAVIOR PRESERVED:** the same `ensure_gateway_runtime` and attachable readiness check,
with a finite 180-second wait; timeout and nonready outcomes still fail. No authentication,
profile, session or process authority changes. **TESTS:**
`tests/hermes_cli/test_webapp_startup_deadline.py` covers the forwarded budget and continued
refusal of an unready Gateway; loaded startup is a separate proof. **FORK COST:** one
keyword argument and focused tests. **ROLLBACK:** remove this argument/test when upstream
Webapp exposes a sufficient supported readiness budget. No state migration.

The release image uses the [upstream Hermes](https://github.com/NousResearch/hermes-agent) s6 entrypoint.
The imported dashboard service type and scripts and the main-hermes service type include CRLF.
The Linux supervisor rejects the type before the Gateway can run. No startup option changes the
service file format. In the `hermes-ui` stage of `deploy/oci/Dockerfile`, normalize only the installed
`dashboard/{type,run,finish}` and `main-hermes/type` files, set executable modes on the run and finish
scripts and two wrapper scripts, and compile the service definitions with the packaged s6 compiler.
An isolated compilation failed before normalization and passed afterward. This packaging step leaves
the vendor checkout, service definitions' behavior, profiles and public contracts intact. Review the
paths at upstream upgrades. Drop normalization and mode repair once the upstream checkout carries
Unix line endings and executable modes. Retain the compile check.

`TaskGraph` is the LiquidAIty product name for this bounded use of the upstream SQLite substrate
that Hermes source names Kanban. Application prompts and UI use TaskGraph. Exact vendor files and tests
may use the upstream term. No LiquidAIty layer may copy the ledger, dispatch, retries, workers, or
completion rules.

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback/removability |
| --- | --- | --- | --- |
| [NousResearch Hermes v1.0.4](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.4) at `3158e0779add50282a6fa69e16e4eb2a26a9a623` | The saved roster and Bot Chat tip lookup now live in `bots/roster_probe.py` and `bots/live_delivery.py`. The existing Magnetic and Team policies use the v1 Kanban modules. `bots/dm_delivery.py::_dispatch`, `agent/turn_author.py` and `gateway/session_context.py::bound_bot_delivery` carry local Main provenance. `tools/kanban_tools.py::_subscribe_magnetic_sender`, `hermes_cli/kanban_db.py` and `gateway/kanban_watchers_notifier.py` scope a completion subscription to the original root. | Native Bot Mode returns the tool admission. The default Kanban subscription belongs to the creator, Magnetic. The local extension uses the existing notifier for the originating Main conversation only after verifying the delivery receipt, owner, current chat identities, roster and Project. Children do not inherit that subscription. Hermes owns execution, retries and final synthesis. There is no second queue or chat parser. | The focused Magnetic, author, notification and managed worker tests exercise routing and isolation. A live round trip requires separate verification. Recheck these hooks and the earlier retained roster, MCP and task policy patches at each upstream sync. Remove the origin propagation, registration, inheritance exclusion and notifier branch together when native subscriptions support a verified originating conversation. No schema migration. |
| `NousResearch/hermes-agent` release `v0.23.0` ([official release](https://github.com/NousResearch/hermes-agent/releases/tag/v0.23.0)); plugin compatibility floor remains `0.22.7` | Roster: `tools/bot_mode_probe.py::configured_bot_roster,resolve_bot_roster`, `tools/bot_mode_dm.py`, profile configure/readback and generated contracts. Taskgraph: `hermes_cli/{kanban_team.py,kanban_magnetic.py,kanban_db.py,kanban_db_connect.py,kanban_db_dispatch.py,kanban_db_graph.py,kanban_decompose.py,config_defaults.py}`; `gateway/{session_kanban.py,kanban_watchers_dispatcher.py}`; `tools/{kanban_tools.py,delegate_tool.py}`; existing tests. Retained integration repairs: concurrent MCP discovery in `gateway/run.py` and original tool arguments in `hermes_cli/middleware.py`. | **PURPOSE:** retain wire-controlled profile rosters and Team/Magnetic policy over Hermes's task owner. **EXTERNAL ALTERNATIVE CHECK:** upstream public `kanban_create` still lacks the marked Team/Magnetic root and mission-scoped assignee ceiling; an app implementation would duplicate authority. **CONTRACTS:** public profile configuration/readback and plugin tool dispatch. **UPSTREAM BEHAVIOR PRESERVED:** 0.23.0 Bot delivery and single final reply, task storage/dependencies/attempts/retries, workers, PTY, MCP and session ownership. The local protocol epoch advances once so existing Bot Chats adopt the new upstream instructions. Null task ceilings remain unrestricted. | The Team overlay preserves triage on unblock and handles single-unit assignments with one same-profile child before synthesis. Ordinary single-task promotion stays unchanged. The pre-refresh 76 task tests and 10 plugin tests are historical, not refreshed runtime acceptance. Source and loaded proof are separate. **FORK COST:** bounded roster and task-policy overlays plus the listed existing integration repairs. **ROLLBACK:** remove each policy family together with its app publication/admission only when its behavior is deliberately retired or an equivalent upstream API replaces it; retain saved data. Never substitute another delivery runtime or scheduler. Exact hunks are catalogued in `HermesLatest/LIQUIDAITY_PATCHES.md`. |
| Same `v0.23.0` baseline | `pm/workspace.py::_copy_core_inputs` | **PURPOSE:** complete the real Windows dependency update when managed snapshot paths exceed MAX_PATH. **EXTERNAL ALTERNATIVE CHECK:** reuse Hermes's existing `pm.filesystem.long_root` in the one failing `copytree` call, without registry changes, file omissions, profile relocation or plugin eviction. **CONTRACTS / PRESERVED:** source-copy inputs and ignore rules, ordinary workspace identities, the existing package manager and transactional publication; non-Windows paths unchanged. | **TEST:** real managed update completed; its interpreter reports 0.23.0 and a current dependency environment. Contract regeneration and application/spec typechecks pass. Live agent behavior is a separate proof tier. **FORK COST:** one import and one call. **ROLLBACK:** remove when upstream handles the same copy path. No data migration. |
| Same `v0.23.0` baseline | `tools/bot_live_delivery.py::_bot_chat_tip`; `tests/gateway/test_session_bot_target_lifecycle.py` | **PURPOSE:** discover the active Bot Chat transcript after a native reset, rather than pinning its titled but retired creation row. **EXTERNAL ALTERNATIVE CHECK:** profile configuration cannot repair the internal lookup; reuse Hermes's existing `handoff_head` receipt/compression reader instead of adding an application session map. **CONTRACTS / PRESERVED:** exact physical-target admission, immutable delivery intent, duplicate-delivery identity, authorization, ordinary compression, and missing-chat creation remain unchanged. | **TESTS:** native resets in isolated temporary authorities reproduce the old failure; one and two resets now discover the current child, admit once, and still reject stale targets and changed payloads. Existing delivery/refusal coverage remains separate from live proof. **FORK COST:** one reader substitution and focused tests. **ROLLBACK:** remove this hunk and its tests when upstream provides equivalent reset-aware discovery; no saved-data migration is required. |
| Same `v0.23.0` baseline | `tools/approval_context.py::get_current_observability_context`; `tools/mcp_tool_handlers.py::_make_tool_handler,_call_tool_racing_stdio_death` | **PURPOSE:** carry actual Hermes profile/session/turn/tool-call references to an explicitly opted-in MCP connection as `hermes.execution` request metadata, so Trading need not fabricate an application Run. **EXTERNAL ALTERNATIVE CHECK:** the public plugin `call_mcp` accepts arguments and timeout, not execution metadata; caller arguments must not author server-owned provenance. Reuse existing context variables and the SDK's `meta` parameter. **CONTRACTS / PRESERVED:** `include_execution_context: true` is per-connection opt-in, defaults off, and is captured before the MCP thread hop; missing IDs are not synthesized. Ordinary connections, tool arguments, approvals, retries, progress, and result handling remain unchanged. | **TESTS:** context/transport contracts and real saved-Card persistence proof are required; implementation alone is not a pass. **FORK COST:** one read-only context getter and bounded MCP metadata projection, no new tool or runtime. **ROLLBACK:** remove these hunks and their opt-in publication together when upstream supplies equivalent metadata; retain all stored provenance. |
| Same `v0.23.0` baseline | `gateway/session_ancillary.py::reload_mcp`; `tools/mcp_tool_discovery.py::restart_mcp_servers_with_new_inputs`; `tools/mcp_tool_health.py::_refresh_tools` | **PURPOSE:** explicit confirmed reload must refresh an already-connected profile-owned server's catalog/filter/config, not only notice newly added server names. **EXTERNAL ALTERNATIVE CHECK:** the public reload returned unchanged while a fresh authenticated probe listed the missing saved tools; the existing name-only reconciliation and transport-input comparison cannot refresh that registration. Reuse the existing notification refresh and its RPC lock to update an unchanged connection in place. **PRESERVED:** no new runtime, application reload loop or housekeeping change; no forced teardown of in-flight calls or borrowed connections; session-policy/busy fences remain. | **TESTS:** real stdio discovery, widening/narrowing filters, current opt-in configuration, retained connection identity, no-op ordinary reconciliation, and gateway reload contracts; saved-Card execution remains a separate gate. **FORK COST:** optional refresh/config arguments and one explicit caller, no new service/tool. **ROLLBACK:** remove these bounded additions together when upstream explicit reload provides equivalent behavior; histories and saved configuration remain intact. |

The retained Hermes Kanban policy reads a different saved assignee's merged configuration in
`hermes_cli/kanban_team.py::_profile_config` through one internal option in
`hermes_cli/config.py::_load_config_impl`. The ordinary reader and the active managed worker's own
profile still use the frozen snapshot. Task creation already goes through Hermes `kanban_create`,
whose public arguments cannot correct its internal assignee-policy lookup. The saved assignment
ceiling, nested-root rejection, and Team markers remain in the existing Kanban owner. The focused
Magnetic test covers a normal specialist assignment and a Team sibling under a frozen Magnetic
snapshot. The fork adds one internal loader option scoped to the Kanban lookup. Remove the option
and that caller together if upstream provides an equivalent exact-profile read. Existing task and
profile data require no migration. The baseline and upstream reference are in the Hermes row above.

Hermes owns Bot Mode admission, delivery replies, and Kanban completion. AgentGraph receives turn
and artifact observations through supported plugin hooks. Historical delivery and task projections
remain readable. Exact current delivery and task results come from the existing Hermes interfaces.

The owner-approved KnowGraph reply correction changes only
`HermesLatest/gateway/run_notifications.py::GatewayNotificationsMixin._build_process_completion_event`.
**VENDORED PROJECT:** NousResearch/hermes-agent 0.23.0. **PURPOSE:** retain a Bot process's existing
completion-output allowance and prevent a trailing newline from erasing a nonempty tail. The existing
unconditional Gateway redaction also runs before slicing so a cut cannot hide a secret's recognizable prefix.
**EXTERNAL ALTERNATIVE CHECK:** the application already displays `process_complete`; a 1,343-character
reply survived, while replaying the retained 4,954-character reply through this formatter produced an
empty tail despite its 18,000-character allowance. A renderer cannot recover content already discarded
here without a second retrieval/delivery path. **CONTRACTS / UPSTREAM BEHAVIOR PRESERVED:** ordinary
processes retain the 2,000-character default; existing redaction, routing, parent identity, event type,
delivery scheduling, and sender metadata are unchanged. **TESTS:** replay of that retained reply now
preserves all 4,995 serialized characters; five direct, non-mocked checks cover Bot
allowance, the ordinary default, trailing terminators, multiline snapping, routing fields and redaction.
Thirty retained-reply samples measured 11.6 ms median and 17.5 ms maximum. **FORK COST:** one formatter hunk
and its focused test file. **ROLLBACK:** remove this hunk when upstream fixes the same owner; do not replace
it with a client reply fetcher. A later real Bot completion delivered 4,959 characters intact to Main and
Preview; the Card changed the requested verbatim resend, so that does not establish exact live replay of
the original 4,954-character answer. The final pre-slice redaction addition is separately tested offline.

The existing Hermes app-server adapter also preserves provider vision input:
`HermesLatest/tui_gateway/prompt_turn.py::_route_turn_images` respects the saved
image/text policy, and
`HermesLatest/agent/transports/codex_app_server_session.py::_coerce_turn_input_items,run_turn`
projects attached pixels into the documented typed App Server input union. Text
projection remains only for input-echo attribution. The pinned upstream base is
the Hermes version above; the existing public `turn/start` protocol is the
extension boundary. Focused Gateway-routing and app-server-session tests cover
image-byte preservation and unchanged explicit text routing. Fork cost is one
bounded protocol projection and removal of one forced-text branch; rollback
restores those two hunks together without changing saved Cards or histories.
The older overlay contract is recorded in `HermesLatest/LIQUIDAITY_PATCHES.md`. The release
and preservation notes above supersede its version and reset-resolution details.

The Agent Manager recovery extension adds two thin wrappers in
`HermesLatest/plugins/kanban/dashboard/plugin_api.py::promote_task_endpoint,repair_board_endpoint`
to the existing `kanban_db.promote_task` and `kanban_db_connect.repair_db` handlers. **PURPOSE:**
expose the native operator promotion and integrity repair that already exist through the CLI,
so the human Inspector and Main's MCP operation use the same Hermes owner. **EXTERNAL
ALTERNATIVE CHECK:** the native dashboard had no Promote or repair route; calling CLI or SQLite
from the browser or Python rails would create a second control path. **UPSTREAM BEHAVIOR
PRESERVED:** all existing Kanban handlers, transitions, board scope, dashboard authentication,
worker ownership and schema remain unchanged. **CONTRACTS:** additive
`POST /api/plugins/kanban/tasks/:id/promote` and `POST /api/plugins/kanban/repair`.
**TESTS:** `HermesLatest/tests/plugins/test_kanban_dashboard_plugin.py` covers both wrappers and the
Hermes-runtime recovery bridge in a temporary home. **FORK COST:** two validation-neutral wrappers
and their docs/tests. **ROLLBACK:** remove the routes and tests; the Inspector and MCP operation
must then lose their Promote/repair affordances together, with no fallback.

The protected Codex Card uses one further opt-in adapter seam:
`HermesLatest/agent/codex_runtime.py::_codex_uses_native_instructions,_ensure_codex_session,_start_codex_thread`
and `HermesLatest/agent/transports/codex_app_server_session.py::CodexAppServerSession.ensure_started`.
**PURPOSE:** retain Codex's native instruction/personality stack and canonical thread for this exact profile.
**EXTERNAL ALTERNATIVE CHECK:** the upstream adapter otherwise always supplies the composed Hermes prompt and
`personality: none`; an empty Card prompt is not equivalent. **PRESERVED:** ordinary profiles, app-server tools,
sandbox, approvals, model/effort selection, MCP/plugins, persistence, and event projection are unchanged.
**ROLLBACK:** remove the opt-in, tests, and saved profile setting together when upstream exposes an equivalent
native-instruction profile contract; no transcript or thread migration is permitted.

The LumiBot compatibility package is pinned to upstream `Lumiwealth/lumibot` 4.6.48,
tag commit `d4a3ebb2494fee16013b1b928a426a55d01b51db`, and the official wheel SHA-256
recorded in `agent-products/lumibot/mcp2.patch.json`. **PURPOSE:** keep the existing Hermes
Cards and trading operations on the same MCP SDK 2 environment as Graphiti/Engraphis.
**EXTERNAL ALTERNATIVE CHECK:** upstream declares MCP 1 and consumes its HTTP tuple/client
API; changing only the requirement or installing another SDK environment does not satisfy
the shared-runtime contract. **FILES AND SYMBOLS:** the reproducible patch changes only
`lumibot/components/agents/runtime.py` MCP imports, session construction, and alias-preserving
tool serialization, plus wheel dependency/version metadata. `build.py` verifies upstream bytes,
applies exact unique contexts and rebuilds wheel RECORD. **UPSTREAM BEHAVIOR PRESERVED:**
strategy/broker/backtest implementations, source and error handling, allowed tool selection,
stdio stderr isolation and existing raw-HTTP transport remain upstream-owned. The broad ADK
`extensions` extra is not installed; core ADK/LiteLLM support remains, without bringing in
CrewAI/LangGraph as additional application agent systems. **CONTRACTS:** one local build
`4.6.48+mcp2.1`, `mcp>=2,<3`, SDK-owned auto negotiation, HTTPX2 transport, and original
wire field aliases. **TESTS:** dependency resolution, real stdio/HTTP interoperability,
error propagation, strategy backtests and saved-Card integration are separate required gates;
the candidate build alone is not acceptance. **FORK COST:** this isolated client/metadata patch;
no Hermes runtime changes or separate environment. **ROLLBACK:** on explicit owner instruction,
restore the previous single dependency pin/build; no Card, graph, session or data migration.

The production God’s Eye provider reuses the same 19 handlers in `vite.config.js` through
`createWorldViewHttpProviders()` and each provider's `install(middlewares, httpServer)`.
**PURPOSE / EXTERNAL ALTERNATIVE CHECK:** production needs real HTTP/provider middleware,
not static assets or Vite preview. The existing handler bodies, cache paths, preview hooks,
layer behavior and upstream requests are preserved. **FILES / CONTRACTS:** the vendor change
only exposes registration and disposes its existing AIS/cache timers; first-party
`deploy/oci/worldview-server.mjs` supplies real Express and node:http, loopback binding and
public assets. No fake Vite server, second cache, new globe or Hermes edit is involved.
**TESTS:** real local HTTP registration and existing provider regressions; container,
live-upstream and Oracle proof remain separately reported. **FORK COST / ROLLBACK:** reverse
the registration/lifecycle hunks and production entrypoint together only if requested;
no data migration or cache wipe is required.

The controlled ShadowBroker import has this bounded local divergence:

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback |
| --- | --- | --- | --- |
| [Engraphis browser renderer](https://github.com/Coding-Dev-Tools/engraphis), existing 1.7.1 fork | `client/src/vendor/engraphis/engraphis-graph.js::paintVisualAttention` | The 2D Jev focus draws a small magenta disk inside matched Entities. Relationship paint and purple agent contributions stay independent. | Knowledge Range checks preserve edge opacity. On sync, review or revert only this paint function. |
| `bigbodycobain/Shadowbroker` local package `0.9.83`; exact imported upstream commit not recorded | `agent-products/shadowbroker/backend/{routers/mesh_oracle.py,services/mesh/mesh_oracle.py,services/data_fetcher.py,services/oracle_service.py,services/fetchers/news.py,main.py}`; Oracle/privacy tests and duplicate baseline; `frontend/{package.json,package-lock.json,Dockerfile,src/app/page.tsx,src/components/MaplibreViewer.tsx,src/components/PredictionsPanel.tsx,src/components/InfonetTerminal/{MarketView,InfonetShell,AIQueryView,LiveActivityLog,TerminalDashboard}.tsx}`; release metadata, CI, README/attribution, and OpenClaw skill files | Make the existing Oracle testnet publishable through its existing router, opt-in, signed-write, ledger, and Compose boundaries: one canonical route owner; bounded local-operator provider search; exact market/outcome identity; no probability-as-settlement mutation; synchronized atomic persistence at the existing JSON path; honest unavailable threat state; one reachable human prediction surface; truthful agent/privacy/release claims. Move the self-hosted frontend to fixed Next.js/MapLibre releases, use MapLibre's supported v6 missing-image resolver, and declare the embed-build plugin so a clean container does not depend on the parent workspace. **EXTERNAL ALTERNATIVE CHECK:** configuration or an upstream adapter cannot repair duplicate in-process FastAPI routes, unsafe settlement inference, an unmounted local surface, or undeclared build inputs; official fixed dependency releases are used rather than a local security fork. The change reuses existing extension points and adds no runtime, scheduler, database, authority, or fallback. Existing endpoint paths, signed-write/admin gates, public redaction, provider opt-in, `/app/data` persistence, saved ledger schema, map/news surfaces, and Web/Docker deployment remain preserved. | The backend affected release gate passed 151 tests; the post-migration Oracle/CSP frontend gate passed 55 tests; production dependency audit is zero; strict production-source type checking, Next standalone, Vite embed, Compose parsing, and clean backend/frontend image builds passed. Loaded local containers are healthy at version 0.9.83 with MKT disabled and the expected provider-search refusal. Provider-opted-in Oracle reads, signed prediction/settlement, restart persistence, final-lock image rebuild, and owner visual acceptance remain separate. Fork cost is the listed Oracle/release hardening, dependency migration, and truthful metadata. Roll back these files together to the imported baseline; no automatic data migration/reset is introduced, but rollback would restore known vulnerable dependency versions, the unsafe probability resolver, and duplicate Oracle routes and is therefore not a supported operational downgrade. |

The controlled upstream globe import has this bounded local divergence:

The local Hermes Webapp mount uses the existing provider at `127.0.0.1:4174` for API and asset URLs,
because Hermes serving `client/dist` does not run Vite's proxy routes. The provider's existing Vite owner
allows only the named local Hermes/Vite browser origins before its terminating API handlers; this is
CORS readability, not authentication or a Card grant. `directApplication.js` retains Cesium's upstream
HTTPS Ion endpoint instead of the removed document-origin proxy. `client/vite.config.ts` transforms
only the installed Cesium Knockout 3.5.1 global-object lookup from eval to `globalThis`, with an exact
source guard. Installed dependencies, widget APIs, viewer/controls and Hermes CSP remain unchanged.
**Alternative check:** a new Hermes proxy/plugin or widget-less viewer would change unrelated owners;
the existing runtime-base and provider middleware seams suffice locally. **Files/tests:**
`loadWorldViewNative.ts`, `worldViewNativeVite.spec.ts`, vendor `vite.config.js`,
`src/app/directApplication.js`, and `src/runtimeUrl.test.mjs`; the actual dependency is exercised with
string code generation disabled, plus exact-origin/preflight tests. **Fork cost/rollback:** one
provider CORS handler and removal of the obsolete Ion override, plus the first-party build transform;
remove these exact hunks when the upstream/host supplies equivalent behavior. No graph/session data
changes. The loaded local Webapp painted the globe, 826 CelesTrak satellites and 50 USGS events;
the two feeds remained available after leaving and reopening WorldView. Remote HTTPS/Oracle
transport, exact event Inspector navigation, and real saved-Card action execution remain separate proof.

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback |
| --- | --- | --- | --- |
| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/app/{application,viewer,viewport,directApplication,mount,directBridge}.js`; `src/runtimeUrl.js`; `src/voice/{gevRealtime,realtimeProtocol,realtimeViewport}.js`; `src/data/contextStore.js`; `client/src/components/worldsignal/GodsEyeSurface.tsx`; `client/src/features/worldview/WorldViewSurface.tsx`; `client/vite.config.ts` | **UPSTREAM CURRENT:** retain the modular application lifecycle, Cesium viewer, complete visual/control surface, live data managers, scene context, selected-entity context, Realtime action runner, and image grounding. **LOCAL KEPT:** retain the supervised camera-stability rules, WorldView presentation wording, Project source readback, selection projection, and credits. **MERGED:** both standalone and LiquidAIty use the same lifecycle and full controller graph. **LIQUIDAITY-SPECIFIC:** React supplies one caller-owned pane, scoped CSS/container sizing, same-origin provider transport, direct callbacks, and serialized teardown/remount. The removed iframe/postMessage bridge is not a fallback. Realtime image grounding accepts only the Cesium canvas contained by the currently mounted WorldView root, records root/canvas/image bounds, and invalidates retained images on stop or unmount. Under the shared hybrid Main layout, capture intersects that stable canvas with the actual exposed companion viewport and crops the source pixels to those visible bounds; it never captures the covered portion or the LiquidAIty page. | Focused vendor tests cover URL scoping, annotations, context reset, Realtime protocol, pane-bounded and exposed-pane-cropped capture, retained-image deletion, and teardown invalidation; focused React tests cover one mount, direct commands, callbacks, and cleanup; vendor/client production builds cover both bundles. A visible Trading Project Preview proved one iframe-free 795×720 mount/canvas inside a 1280×720 page, current satellite/mission feeds, a completed camera reset, a real Launch Library selection with source metadata, and complete removal followed by one clean remount with idle voice and no selected mission. Live AI question/answer acceptance remains blocked honestly because the supervised provider has no configured `OPENAI_API_KEY`; the port is not declared parity-complete until those turns and the resulting viewport-capture diagnostics run. Fork cost is the bounded lifecycle/root/capture seam plus focused tests. Roll back this row's files together; no graph, Project, Card, user, or source data is migrated. |
| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/app/directBridge.js::setLayerVisibility,executeAction`; `src/data/manager.js::isExplicitLayerIntentOrigin`; `src/voice/gevActions.js::set_layer_visibility` | Carry an internal `restore` origin through the existing God’s Eye layer manager and a distinct `worldview_card` origin through its existing action runner. This preserves the one God’s Eye Data Layers control, source lifecycle, provider readback, and standalone voice behavior; it does not create a second layer switch or runtime. | Focused `directBridge.test.mjs` and `gevActions.test.mjs` pass. Fork cost is three origin handoffs at existing interfaces. Roll back these hunks with the Project-origin integration if that seam is retired; no saved source or scene data is rewritten. |
| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/app/mount.js::attachInspectorControls,selectInspectorTab`; `src/ui.js::StyleManager` panel-layout guards; `client/src/features/worldview/{WorldViewSurface.tsx,worldviewInspector.css}` | In the supervised presentation only, move the original God’s Eye control elements (not copies or replacement switches) into tabs inside LiquidAIty's existing right-edge Inspector. The vendor's standalone layout, control handlers, layer manager, presets, cameras, scenes, context, cockpit behavior, and globe remain owned by their existing code. The mounted control bridge is needed because the existing action API cannot relocate already-bound DOM controls without cloning them. Teardown restores each element to its original anchor before the viewer is destroyed. | Focused React bridge/Inspector tests and vendor panel/Cockpit/Context tests pass; client typecheck and production build pass. Loaded visual/control acceptance remains for owner inspection in Preview. Fork cost is one reversible mount-time DOM placement seam and two panel-layout guards. Roll back those hunks with the Inspector adapter; no Project, Card, graph, source, or scene data is migrated. |

| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/data/satellites.js::setParams,setLabelFocus,getLabelFocus,_syncFocusOverlay,getDetectableObjects`; `src/data/detection.js::_drawOverlay`; `src/data/layerState.js` satellite option; `src/ui.js` Labels control; `src/voice/gevActions.js::focus_satellites`; `src/app/directBridge.js` satellite params/action projection | Focus-only satellite names by default, with explicit All restored through the existing layer-state coordinator. A transient exact-NORAD set of at most 50 renderable objects uses the existing overlay host and action runner; replacement/clear removes only its names, and tracked/selected readouts retain ownership. The public layer-param and action interfaces are the integration seams; ambient label gating and ISS suppression require this small God’s Eye fork change. Satellite points/brackets, catalogs, TLE/SGP4 positions, orbit paths, God’s Eye selection/tracking, Space Missions, providers, Earth and camera behavior are preserved. Backend/Python transport retains saved Card/Run authentication and the Project source OFF guard; there is no new renderer, agent or research store. | Focused God’s Eye label lifecycle, saved-mode roundtrip, DENSE/detection, action/bridge and backend/Python contract tests cover immediate suppression, replacement/clear, disabled-source refusal and atomic invalid-focus preservation. Client/vendor builds and loaded control/action proof are separate from owner visual acceptance. Fork cost is one additive enum, one bounded transient label source and gates at existing label/action seams. Roll back only these label-policy hunks and their transport/schema counterparts together; no saved data migration or reset is required. |

| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/data/satellites.js::_handleSatelliteClick,_installClickHandler`; `src/data/satellitesClickSelection.test.mjs` | When the current tracked marker is the top Cesium pick, use Cesium `drillPick` to inspect the first distinct hit instead of ignoring a different satellite underneath it. Ordinary frontmost picking, sibling-layer ownership, current-only no-op, empty-click clear, tracking, labels, catalogs, orbital propagation and rendering stay on their existing paths. No public adapter can resolve this God’s Eye click-handler early return. | The production callback regression covers ordinary and occluded A-to-B switching plus current-only, sibling and empty-click behavior. A mounted WorldView second click changed tracking from NORAD 45358 to 28474 and showed the new God’s Eye readout. Fork cost is one conditional deeper pick and a test seam; remove these hunks when upstream supplies equivalent click resolution. No saved data or runtime configuration is migrated. |
| `bilawalsidhu/gods-eye-view` package `0.1.1` at `81eb44340d90feda5b5283438f6e5fdad5cabbdd` | `agent-products/gods-eye-view/src/data/traffic.js::disable,destroy`; `src/data/trafficTiming.test.mjs` | Make traffic teardown idempotent when serialized React/God’s Eye remount cleanup reaches an already-removed point collection. The existing application lifecycle and DataLayerManager remain the owners; the guard creates no second teardown path, viewer, layer state, or fallback. | A loaded WorldView remount reproduced the null point-collection write through the real DataLayerManager teardown. The focused God’s Eye test destroys traffic twice after initialization and requires no error while retaining the traffic timing invariants. Fork cost is one null guard plus the regression assertion. Roll back both together when upstream teardown becomes idempotent; no saved Project, camera, layer, graph, or source state is migrated. |

The controlled Kronos import has one package-compatibility divergence:

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback |
| --- | --- | --- | --- |
| `shiyu-coder/Kronos` at `67b630e67f6a18c9e9be918d9b4337c960db1e9a` | `agent-products/kronos/model/kronos.py` imports; first-party `trading_forecast.py::_kronos_module`; `deploy/oci/patch_kronos_import.py` | Change the absolute `model.module` import to `.module` and remove the relative `sys.path` append, so the existing private-package loader can load the real vendor. The upstream checkout has no installation metadata; putting its root on the shared process import path introduces a generic `model` package and violates the existing isolation contract. The root-owned deployment helper reproduces this exact existing edit inside the image so saving root source does not lose a dirty submodule change; it leaves the host checkout alone. Predictor classes, sampling/averaging, normalization and weights remain upstream-owned. | The loader test imports the actual vendor package and checks import-path/global-package preservation. Packaging tests cover pinned upstream/already-patched headers and reject unexpected input. Pretrained inference is exercised separately. Fork cost: import-only compatibility patch. Remove it when upstream supports package-relative imports; reverting it alone makes the current namespaced loader unavailable. |

The existing Trading tool `forecast_market_bars` evaluates FrogTrader for the authenticated saved
Card. The UI and Quant use the same evaluation path. Each timeframe resolves the fixed
comparison-lock Kronos-small profile (1H 80/12, 2H 60/12, 4H 90/18, 1D 40/12, 1W 48/5)
and the existing Gaussian GARCH fit (600 returns, 200 weekly). The Mini and parameter-variation
receipts remain research. Model limits and revisions remain pinned by the forecast owner.

The evaluation matches completed historical windows by exact model, recipe, symbol, timeframe,
horizon and input identity. Direction compares terminal valid-path mean direction and side recall
against preceding H-bar momentum. GARCH compares per-step QLIKE with constant variance and
contributes only size. Each implemented qualifier requires eight usable independent windows.
One missing exact Kronos execution may be filled per request from a frozen snapshot and retained
as a separate immutable receipt in `trading_forecasts`. Direction, size and contributor coverage
are integer sums. Unavailable and failed uses appear in the evidence. Historic tuning, recent-fit
and replay experiments have no live caller. The blind forecasting contract currently reports the
absence of a qualified forecasting authority. Trader reasoning cannot affect the count.

The chart shows observed candles, two reference zones, one volume profile and green/red Supertrend
with Buy/Sell badges. Qualified Kronos displays forecast candles, native paths and ensemble mean.
Conditional Supertrend shares the source forecast. The violet per-step GARCH band is rendered
when the qualified volatility and its chart center are available. The Count panel shows coverage,
contributors and evidence. Historical study views remain available for research.

`trading.read_evidence` shares saved evaluations in the same Project and deck by forecastId.
Its counts view provides a compact contribution and qualifier summary. The full view carries
native forecasts and case receipts. Hermes owns Card execution. Trader applies bot mechanics and
portfolio context to position decisions. PostgreSQL retains historical jobs, historical backtests
and position-management decisions. Migration 067 admits OPEN, ADD and CLOSE alongside HOLD and
REDUCE while keeping historical action values readable. Decision writes do not change job state.
Broker observations supply actual orders, positions and fills.
Completed LumiBot backtests retain parameters, costs, exact input bars/hash, data cutoff, source
coverage, metrics, and the producing Card/revision. Trader may cite a same-Project/deck receipt
without taking credit for Quant's execution. The existing Journal renders research and exact cited
receipts; these are simulations and recorded decisions, never broker orders. Migration 063 fails
atomically on preexisting obsolete journal rows rather than inventing execution provenance.

Migration 064 preserves the historical proposal, assessment and journal storage contract.
The current Trading tool catalog is defined by `trading_tool_operations.py`. The journal and review
writers left this catalog in `1a638c95d`. The proposal inversion operation left it in `2fb3fa51f`.
Retained storage, internal calculation code and historical grants do not publish those operations.

`trading.read_evidence` retrieves bounded proposal, decision, forecast and Workbench evidence in the
authorized Project and deck. `trading.compare_proposals` computes conditional outcomes for retained
proposals. `trading.read_closed_trade` retrieves one exact paper closure for review. The deployment
check verifies the published readers' schemas and injected scope without invoking a trade or model.
Historical producers and stored records retain their original attribution.

The vendored Graphiti fork has this bounded additive divergence:

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback |
| --- | --- | --- | --- |
| `getzep/graphiti` core `0.30.2` / MCP `1.1.0` at `eaa4128681bc53487138a4bbc22d58336ebe70d2` | `GraphitiLatest/graphiti_core/{knows.py,graphiti.py,graph_queries.py}`; `mcp_server/src/{graphiti_mcp_server.py,models/response_types.py,services/queue_service.py}`; retained episode-search compatibility and MCP-v2 port | **PURPOSE:** store one cited `:Know` with exactly one Project-scoped owner, committing a new owner and its first Know together. **CONTRACTS:** exact UUID or exact-name ownership; stable content identity; typed citation, observation, interpretation and write time; explicit mentions and supported `EntityEdge` triplets. `KnowRelationship.source_entity_uuid` defaults to the owning Entity, so the model need not predict a newly created UUID. Owner-approved named-target parity (2026-11-10): `KnowRelationship` requires `target_entity_name`; the replaced target-UUID input is rejected rather than retained as a compatibility branch. Explicit names reuse/create same-Project target Entities inside the supporting Know transaction, without requiring another Know. Incidental prose names do not create Entities. Ambiguous names, foreign/missing UUIDs and self-links are rejected. The edge retains its supporting Know and the existing Jev owner classifies its prose. Exact, owner and BM25/cross-encoder reads retain legacy Knows. **EXTERNAL ALTERNATIVE CHECK:** generic `add_episode` expands incidental prose; unmodified `add_triplet` can create endpoints and perform additional model resolution. The Know extension reuses Graphiti Entity/edge storage directly instead. **UPSTREAM BEHAVIOR PRESERVED:** generic episode/triplet operations, existing episode/Saga data and non-Know records are unchanged. New Knows are not episodes and do not acquire Saga membership. | **TESTS:** compile/import checks, existing focused suites, and separately reported loaded saved-Card writes/readback. Legacy tests expecting episode extraction or Saga forwarding do not establish the current contract; no new fixtures or weakened assertions are introduced in the triplet repair. **FORK COST:** the bounded Know owner/edge transaction, optional owner-name, named-target and triplet-source arguments, and matching MCP schema. The named-target extension reuses the exact Entity resolver and canonical name key; existing stored records remain readable; the tool-facing relationship input is updated, not dual-routed. **ROLLBACK:** reverse only the owner-name/triplet-source argument changes if explicitly requested; existing Knows, edges, episodes and Sagas require no deletion or migration. |

Graphiti community-result aggregation repair (2026-10-31): **VENDORED PROJECT:** the same `getzep/graphiti` fork/version above. **PURPOSE:** unblock the existing custom Know writer when episode extraction returns other than two Entities. **EXTERNAL ALTERNATIVE CHECK:** disabling communities or adding an application-side writer/retry would change behavior; the existing owner must collect its own results correctly. **FILES AND SYMBOLS:** `GraphitiLatest/graphiti_core/graphiti.py::Graphiti.add_episode` and the existing caller-supplied-UUID test in `GraphitiLatest/tests/test_knows.py`. **UPSTREAM BEHAVIOR PRESERVED:** the same native `update_community` calls, concurrency limit, persistence, exception propagation, and enabled/disabled choice; no Jev or graph-rule change. **CONTRACTS:** flatten the returned per-Entity Community and CommunityEdge lists into the existing `AddEpisodeResults` fields. **TESTS:** zero, one, two, and three Entities with community updates both enabled and disabled, including an Entity with no community; loaded Know persistence remains a separate acceptance tier. **FORK COST:** one result-aggregation correction and bounded regression coverage. **ROLLBACK:** remove only this correction/test expansion on explicit owner instruction; no data migration or deletion.

Graphiti exact-record maintenance extends that same fork: **PURPOSE / FILES:** `KnowNode.update_know` and `remove_know` in `knows.py`, exposed by `Graphiti` and its MCP tools, support requested correction/removal of one authorized Know. **EXTERNAL ALTERNATIVE CHECK:** `add_know` rejects changed content under an occupied UUID; generic episode ingestion and delete-and-add cannot preserve that identity. **CONTRACTS:** edit preserves UUID, owner, creation time, labels and existing links while updating citation, observation, interpretation, searchable content and duplicate identity in one transaction. Removal uses the former KnowGraph service deletion logic, now shared by Inspector and Card calls. **UPSTREAM BEHAVIOR PRESERVED:** ordinary episode/Saga/triplet operations and unrelated records are unchanged. **TESTS:** focused publication, Inspector and scoped route checks; saved-Card and persistence acceptance are reported separately. **FORK COST:** two bounded Know transaction operations and MCP declarations; both application environments bind the same repository package. **ROLLBACK:** remove only these maintenance operations and their callers on explicit instruction; no data migration or deletion is required.

Graphiti reranking compatibility (2026-11-13): **VENDORED PROJECT:** the same `getzep/graphiti`
fork above. **PURPOSE / FILES:** `OpenAIRerankerClient.rank` and `DEFAULT_MODEL` in
`graphiti_core/cross_encoder/openai_reranker_client.py` retain semantic reranking with the
log-probability-capable `gpt-4o-mini` default. **EXTERNAL ALTERNATIVE CHECK:** the configured
GPT-4.1-nano endpoint returned no log-probabilities; a bounded call through the existing Graphiti
ranker verified genuine scores from the replacement default. No new ranker or provider is added.
**CONTRACTS / UPSTREAM BEHAVIOR PRESERVED:** explicit model overrides, binary scoring, concurrency,
Know identity, citation content and Project scope remain unchanged. A missing or invalid score fails
the call without assigning another passage's score or inventing a value. **TESTS:** focused default,
override, ordering, empty-input, missing-middle-score and invalid-score cases; live MCP retrieval is
verified separately. **FORK COST / ROLLBACK:** one bounded reranker correction and its tests; revert
only that correction on owner instruction, without any data migration or graph changes.

Think research provenance extends the same Graphiti fork: **PURPOSE / FILES:** optional
`research_origin_think_id` and `research_request_version` on `KnowNode` in `knows.py`, forwarded by
`Graphiti.add_know` and the existing MCP/queue owner. **EXTERNAL ALTERNATIVE CHECK:** extra provenance
nodes or a second ledger would duplicate authority; the existing Know properties suffice.
**CONTRACTS:** both fields occur together, survive exact/search/Entity reads and edits, and do not
change duplicate identity. An unchanged existing Know may acquire its first origin through the same
claim-validated writer, but an established origin is never overwritten. An exact Project/origin/version read recovers committed results after a
failed Think acknowledgement. **UPSTREAM BEHAVIOR PRESERVED:** citations, owner transactions, Know
IDs and semantic edges are unchanged; a provenance reference is not an edge. **TESTS:** property
roundtrip and application claim/recovery tests; live Card proof is separate. **FORK COST / ROLLBACK:**
additive optional fields and one scoped read; exposure can be removed on request without deleting data.

The installed Engraphis runtime and the separately retained browser-renderer fork have these bounded local divergences:

The additive Think-tool delta against Engraphis 1.7.9 (`619f49860f293ab1826aaf4e11a158bc22f03fcf`)
is `MemoryService.add_thinks`/`prepare_thinks` in `engraphis/service.py` and
`engraphis_add_thinks` in `engraphis/mcp_server.py`. Existing `remember_entities`, Fact storage and
text mentions already supply the needed primitives; no other service or extraction model is needed.
The host supplies only source-reference resolution and the existing Jev edge finalizer. Generic memory
operations, workspace authorization, one-owner storage and rollback remain unchanged. The contract is
one owner per Think, reference-only mentions and classified prose edges. Existing incidence/rollback
checks pass; live Card/tool proof is recorded separately. Fork cost is this additive service/tool API;
rollback removes its registration, saved grant and caller without changing stored graph schema.

The same Think writer persists a specific optional research question/version in existing Think
metadata. **PURPOSE / FILES:** `MemoryService.add_thinks`, `read_think_research`,
`claim_think_research`, `validate_think_research_claim`, `finish_think_research`, and the explicit
maintenance-only `request_think_research_again` in `engraphis/service.py`; the existing MCP Think
schema documents the inputs. **EXTERNAL ALTERNATIVE CHECK:** generic metadata editing cannot
atomically claim one exact version; the existing store transaction supplies that boundary without a
queue, timer, new database or research dispatcher. **CONTRACTS:** Research becomes Working once;
only saved, source-backed Graphiti result references permit Researched. Blocked/Inconclusive do not
auto-repeat. Corrections retain the original request anchor; wording edits do not reopen research.
**UPSTREAM BEHAVIOR PRESERVED:** Think content, source, ownership and native correction lineage.
**TESTS:** real-store claim race, version/Project rejection, correction preservation, and application
completion recovery; loaded/live proof is separate. **FORK COST / ROLLBACK:** bounded metadata methods;
remove their exposure only on request, with existing metadata retained and no schema migration.

Engraphis scene admission also retains a live public Think owner after its final semantic edge is
retired. **PURPOSE / FILES:** `MemoryService._graph_scene_rows` in `engraphis/service.py` admits an
Entity with a current, prompt-eligible, non-session Think incidence independently of live edges.
**EXTERNAL ALTERNATIVE CHECK:** synthesizing nodes in the UI or keeping an incorrect edge would
misrepresent the owner. **CONTRACTS / PRESERVED:** Project/repository and both temporal axes remain
scoped; private-only evidence and retired Thinks do not qualify; edge validity and physics do not change.
**TESTS:** real Think write followed by exact edge retirement, plus existing scene/privacy/history
regressions. **FORK COST / ROLLBACK:** one additive scene-eligibility clause; remove it only on explicit
instruction, with no stored data migration or deletion.

| Upstream/version | Local file and symbols | Purpose and preserved behavior | Proof, fork cost, rollback |
| --- | --- | --- | --- |
| `Coding-Dev-Tools/engraphis` `1.7.9` from upstream `main` at `619f49860f293ab1826aaf4e11a158bc22f03fcf` | `EngraphisLatest/pyproject.toml`, `requirements.txt`; `engraphis/mcp_server.py::{classic_mcp,smart_mcp,_safe_run_stdio_async}`; `engraphis/{mcp_http_cli,dashboard_app}.py`; `integrations/prime_agent/src/engraphis_prime_agent/mcp_client.py`; corresponding MCP/HTTP/package/Prime tests | Port Engraphis's MCP binding and bundled client from SDK v1 `FastMCP`/`ClientSession` to official SDK v2 `MCPServer`/`Client(mode="auto")`. Preserve all 40 Classic handlers, the Smart 10 handlers, memory/Think semantics, schemas, storage, consent, authentication, stdio wire isolation, and HTTP DNS-rebinding protection. LiquidAIty publishes the Smart surface; advanced Classic actions remain reachable through Engraphis's own discover/execute gateway. | Upstream MCP, HTTP, consent, dispatch, packaging, contract, annotation, and Prime client tests pass; direct disposable modern (`2026-07-28`) and legacy (`2025-11-25`) clients list the same Smart 10 and complete remember/recall/get/update/discovery/read/conflict/session flows. Fork cost is one mechanical SDK-major port. Remove this row and return `apps/python-models/requirements.txt` to upstream Engraphis when upstream ships the equivalent v2 port; no memory database or saved Card migration is required. |
| Same Engraphis baseline | `EngraphisLatest/engraphis/mcp_server.py::resolve_capability`; `apps/python-models/app/python_models/engraphis_operations.py::_invoke_tool` | Promote the existing capability-ID/schema-digest resolver to a public function so the authenticated Project adapter can inspect the exact discovered Smart action schema and inject `workspace` only when that action declares it. The resolver body, TTL/HMAC validation, availability gate, LRU refresh, action selection and execution remain unchanged. | Required proof is the focused Engraphis Smart discovery/execute suite plus the application operation/catalog contract. Fork cost is one identifier/API promotion suitable for an upstream PR. Remove the application dependency when upstream exposes an equivalent public capability-inspection API; never copy or reimplement its capability index. |
| Same Engraphis baseline | `EngraphisLatest/engraphis/mcp_server.py::smart_tool_catalog`; `EngraphisLatest/engraphis/backends/extractor.py::StructuredLLMExtractor.extraction_contract`; `apps/python-models/app/python_models/engraphis_operations.py`; `apps/python-models/app/python_models/thinkgraph_completed_pair_extraction.py` | Expose two read-only integration contracts that Engraphis already owns: the exact registered Smart MCP Tool models for synchronous host composition, and the exact structured-extraction prompt/schema for a saved Card that performs the model call. The application no longer reads MCPServer's private `_tool_manager` or extractor-private prompt/schema helpers, and it does not copy either contract. | Focused Smart MCP and extractor tests require each public result to equal the actually served/generated contract; application ThinkGraph and operation tests cover the consumers. Fork cost is two additive public methods suitable for upstream submission. Retire either method when upstream exposes an equivalent supported API. |
| Same Engraphis baseline | `EngraphisLatest/engraphis/core/engine.py::remember_entities`; `engraphis/service.py::remember_entities`; `engraphis/mcp_server.py::engraphis_remember_entities`; generated MCP contracts, bundled integrations, docs, and tests | Add one exact Entity-memory batch operation. Each Fact has exactly one caller-declared Entity incidence; an existing explicit ID/name mismatch fails, new exact Entities and their memories/incidences settle atomically, and automatic text-derived incidence is disabled for this path. Existing generic remember, extraction, graph, and Smart discovery behavior is unchanged. | Engine rollback and incidence tests, Smart/classic inventory and dispatch tests, generated-contract checks, bundled integration tests, and application settlement tests cover the path. Fork cost is one additive service/Smart/Classic operation suitable for an upstream PR. Rollback removes that operation and returns ThinkGraph to no exact Entity attachment; existing Engraphis data needs no migration. |
| Browser renderer fork originally copied from Engraphis 1.7.1 `dashboard_assets/engraphis-graph.js` | `client/src/vendor/engraphis/engraphis-graph.js::{graphNodeRadius,semanticRelationshipWidth,semanticRelationshipDistance,relationshipRiverGuides,applyForces,setData,captureDepthScene,fitEntityLabels,paintNodeLabel,setHighlight}` | The Project view supplies equal-weighted, log-normalized counts of distinct relationships and supporting records. The renderer maps that importance into radius bounds and passes the rendered radius to collision. Stored word counts remain available and older inputs retain their existing rendering. Newly scored links use the harmonic mean of authored closeness and the Jev descriptor probability in the existing transfer profiles. Width and distance controls set output bounds for those links. Existing JEV-only edges retain their prior mapping. Paint-only updates reuse the current graph objects and camera. The 3D capture takes the supplied projection and independent 3D settings. It forwards semantic widths, springs and distances through the existing transfer helpers. The 3D WebGL view uses the captured semantic width in screen pixels and the saved 2D arrow length and position. Compatible edges with the same actual source can share a stroke, with width derived from distinct relationship records. Workers and their contribution wires are outside the knowledge physics. The existing Engraphis river guides remain available to the planar renderer. A selected node keeps its direct neighbors in focus across pointer movement. The shared label fitter tries both sides and nearby rows for these names because the upstream overview fitter can discard them on collision. Existing unselected placement stays intact. | The existing projection and renderer accessors carry the changes. A parallel renderer or inference path would duplicate the same graph authority. Ordinary D3 charge, collision, selection, materials and CodeGraph sizing are retained. Focused tests cover zero and missing scores, output bounds, deduplicated counts, and exact real-link river routing. Rollback removes the restored public exports together with their 3D consumer. The focused label changes can be dropped on upstream sync once the public fitter accepts selection priority and alternate positions. Regression tests cover collisions and the original unselected placement. Provider data and force behavior remain intact. |
| [Engraphis browser renderer](https://github.com/Coding-Dev-Tools/engraphis), existing 1.7.1 fork | `client/src/vendor/engraphis/engraphis-graph.js::materialRecipe` | The annotated Code material uses green stops so agents can use the full Cyberpunk spectrum. The existing identity color alone affects only the edge of the film. Both renderers retain the original painter, geometry and Think, Know and paired recipes. | `EngraphisRenderer.spec.ts` compares the four materials. Recheck the single Code branch on sync and remove it when upstream supports per-role film colors. |

The existing Engraphis `engraphis_add_thinks` authoring contract and Graphiti `KnowRelationship` accept optional evidence-grounded `closeness`. The native writes retain direction and supporting records. LiquidAIty settles the harmonic weight alongside the existing Jev result. There is no load-time scoring or data migration. The two additive fields extend the owning tool and edge provenance without a second writer. Focused settlement and projection tests cover the contract. Removing the optional authoring field stops new scores without altering saved edges.

The same Engraphis browser fork accepts the Project graph's Code color through its existing theme-color input. The application can pass a selected edge ID to `setHighlight` for a paint-only stroke cue, and Code labels share the existing Entity collision pass. The renderer's default styling remains available to callers that omit those inputs. There is no application-side extension for these internal Canvas paint callbacks. The graph-surface and renderer suites cover the seams; the small fork delta can be removed together with the adapter inputs without changing native graph data or camera and force contracts.

The same browser renderer fork bounds zoom-out to one third of the visible graph's fit scale and moderates Ctrl-wheel trackpad input. Manual Fit and automatic Fit use the same narrow-pane padding calculation. The adapter uses the bundled ForceGraph zoom limit and continues to use its cursor anchoring and ordinary wheel handling. The smooth-pinch and fit tests cover the local changes. Reverting the renderer's camera changes requires no saved-data migration.

The optional 3D Project graph uses `captureDepthScene` to seed XYZ positions and consume the same effective edge distances, strengths, widths and node radii as 2D. It lazily loads Three.js and a bounded `d3-force-3d` simulation. The latest genuine supporting-record signal supplies bounded log-age depth independently of Magnetic; a soft radial band and height-rotated community guide shape a filled spiral funnel while the existing link, repulsion and collision forces retain organic local structure. Unstamped knowledge remains visible at the bounded historical floor. Exact captured river routes guide shared cubic trunks while every provider edge keeps its own identity, endpoints, direction, picking and Inspector access; distinct underlying record IDs increase width within a cap. Camera Fit uses projected sphere bounds, and tube strokes are calibrated to the effective 2D CSS widths at their projected midpoints. Each view keeps its camera and pauses rendering while hidden. The shared Knowledge Range reads message IDs, timestamps and provenance without receiving message bodies. Both provider projections retain separate acquisition timestamps for their existing support IDs. The range applies presentation opacity and Inspector availability without re-running the 2D relationship layout. The graph surface owns selection and evidence. The presentation changes require no saved-data migration.

Knowledge-graph placement and edge parity use the same browser-renderer fork above. **PURPOSE:**
prevent newly arriving knowledge nodes from mixing provider-scene coordinates with established
renderer positions. **FILES AND SYMBOLS:** `engraphis-graph.js::preserveRefreshPosition` initializes
new Think/Know/joined nodes through the existing D3 layout while retaining every established node's
coordinates; `KnowledgeAuthorityGraphSurface.tsx` gives Think and Know the same Jev edge presentation,
including arrow length 3 and relative position 0.9. **EXTERNAL ALTERNATIVE CHECK:** changing camera fit,
increasing the settling budget, or retuning Jev distances would not repair the input-coordinate mismatch.
**UPSTREAM BEHAVIOR PRESERVED / CONTRACTS:** CodeGraph and generic renderer inputs, graph data, word/Jev
size bounds, edge-width/spring/distance curves, saved controls, and ordinary-refresh camera preservation
are unchanged. **TESTS:** existing renderer, Jev physics and graph-surface suites; loaded Trading layer
switching and real Know relationships remain separate proof. **FORK COST / ROLLBACK:** one new-node
placement branch and one provider-parity condition; an explicit rollback removes only those changes,
without graph-data or saved-preference migration.

The same browser fork now fits Knowledge labels in the existing post-frame canvas pass. **PURPOSE:**
keep labels readable in compact scenes. **EXTERNAL ALTERNATIVE CHECK:** the dashboard API exposes
a tooltip accessor and a density setting; neither can measure or cull canvas glyphs. **FILES AND
SYMBOLS:** `engraphis-graph.js::fitEntityLabels` and its post-frame consumer use existing screen
coordinates and measured text. **PRESERVED CONTRACTS:** word-count sizing, canonical Entity IDs
and names, full tooltips, saved camera and controls, and CodeGraph captions. **TESTS:** existing
renderer and Jev suites with a focused label fit and priority regression. **FORK COST / ROLLBACK:**
one paint seam and the restored distance binding; either can be reverted independently without
a graph or preference migration.

The same Engraphis 1.7.1 browser fork accepts optional `layout_anchor` coordinates and radius for
the existing Magnetic overlay. **PURPOSE:** keep the black hole and saved worker homes at their
actual positions in the 2D force layout. **EXTERNAL ALTERNATIVE CHECK:** the prior screen offsets
could not participate in collision, Fit, or camera projection. The bundled renderer exposes no
equivalent layout callback. **FILES AND SYMBOLS:** `engraphis-graph.js::pinLayoutAnchors`, `render`,
`applyForces`, `autoFit`, and `captureView` accept fixed overlay footprints and skip duplicate node
paint and hit testing. The existing link-curvature accessor bends paths that cross the black hole and
guides nearby, roughly parallel links with shared endpoint or community paths. The captured planar
coordinates, bend values and selected route identities also guide the 3D relationship rivers. Chronological
knowledge forces remain independent of the fixed Magnetic and worker anchors. Both perspectives share the renderer's label fitter and reserve space
for Magnetic and worker labels. Full names remain in tooltips and the Inspector.
**PRESERVED CONTRACTS:** ordinary relationship-based forces, overlay selection,
saved camera behaviors, and provider graph data. **TESTS:** shared graph anchor placement and
activity regressions plus the existing renderer suite. **FORK COST / ROLLBACK:** one optional layout
field and its narrow adapter seam can be removed together without data or preference migration.

The Engraphis 1.7.1 fork's `updateLabelRanks` and `paintVisualAttention` consume 2D-only visibility
and per-Entity/per-edge emphasis in its existing presentation and pre-frame hooks. The original
renderer API lacks a paint-only style channel at the application boundary. This small extension
uses the same ForceGraph path control points and preserves material, selection, physics and 3D
capture. Remove the optional attention paint and maps together to roll it back without data changes.

The same Engraphis 1.7.1 fork exposes `engraphis-graph.js::paintKnowledgeMaterial` so WebGL can use
the established full-detail iridescent painter used by the Solarpunk graph as a texture on its spheres.
WebGL projects the texture across the visible sphere and uses the painter's existing lighting. The
WebGL entry point shades the Sea face with a warm Sun reflection, a narrow rim and stronger face arcs, while the 2D entry point retains its
existing composition. The vendored change
adds one paint entry point because the existing public API paints to the graph canvas. Graph identity,
depth and selection remain in the application renderer. The focused renderer tests exercise both
paint entry points. The entry point and WebGL texture binding can be removed together without a data
or preference migration.

## Current proof limits

### NRGSIM modeling boundary

The rejected persistent-session/Pascal/Docker prototype is not current architecture. The restored
Three.js workspace mounts through the existing Agent Builder page and shared inspector. Its floating
tree contains only actual Building/Story/Space/Surface/opening relationships. Main chat and saved Card
authority remain separate. Only the owner-authorized Modeler contract/grants have been migrated.

`agent-products/nrgsim/services/routes.py::execute` serializes the authenticated Project's operations
on Python rails. `apps/backend/src/routes/nrgsim.routes.ts` checks ownership and forwards to that owner;
the browser submits typed case/revision/control values, not file paths, commands or Card credentials.
`workspace_operations.py` stages and reopens candidates using the installed native Windows SDK/MCP
environment. Sessions are transaction-scoped; saved OSM bytes in the existing ignored
`.local/projects/<project-id>/inputs/` directory own engineering state. Local config selects the
installation and enabled Project. There is no new Docker dependency, persistent provider session or
second engineering store. Derived state caching cannot override a saved OSM revision.

`input_controls.py` publishes explicit SDK getters/setters with units, bounds, choices and object
scope. `floor_geometry.py` operates on native Stories, Spaces, zones and matched surfaces; the initial
core/perimeter layout does not become a fixed zone schema. Existing-vertex transforms retain identities,
and copied upper faces have explicit lineage. The viewport projects saved SDK geometry directly into
Three.js; it is not an independently edited model. Unsupported controls are not manufactured from
generic introspection.

Each native simulation receives a frozen OSM and retains actual weather/version/diagnostic/output
evidence. SQL is read-only. Historical-run inspection checks frozen-model bytes against the recorded
revision; comparisons keep output keys, units, frequency, environment, interval time and missing data.
Building-energy sums retain their source keys. Floor-area normalization is separate from total energy;
an area-driven change is not labeled an efficiency saving.

The bounded packaged DX test calls the installed System 3 recipe and verifies the resulting equipment.
Its observed mixer/coil/fan order requires an explicit public-SDK correction in `packaged_rooftop.py`;
upstream source is unchanged. Recurring native coil-frost diagnostics remain a model-quality gap, not
successful performance acceptance. The owner has authorized a later genuine multizone increment.
The current EPW sizing option stores native OSM weather-period fields; an owned EnergyPlus measure
bridges SDK 3.11's observed forward-translation omission through the existing public MCP OSW runner.
It retains design days and verifies the exact native periods in the executed IDF. It is not another
solver, upstream patch or invented weather generator.

The saved Modeler now selects two domain-owned code operations in the existing MCP catalog.
`modeling_tools.py` forwards grant-checked, Project-injected reads and edits to the same Python rails
HTTP entry; it does not import its process-local lock or hold another OSM. Native SDK bindings are
the common human/agent control definitions. Existing Main completion callbacks request a model
refresh without overwriting a pending human draft. Direct SDK/MCP tests, saved grant readback and
human edits still do not prove loaded Modeler tool discovery/execution.
Construction choices use actual surface categories and a deliberately selected installed OpenStudio
library. A native IDF-object reference closure avoids loading all unrelated library sets. Imported
assemblies retain source provenance; R values exclude films/bridges, and PCM assemblies reject the
generic R adjustment. This is not a whole-building standards transformation.
The GRAPHS and runtime sections above describe the durable boundaries. The active task conversation records current proof.

- Source, focused tests, typechecks, a loaded service, a real saved-Card turn, an external MCP call,
  and owner visual acceptance remain separate proof tiers.
- The 2026-10-14 loaded pass completed ordinary Main, consultation, five direct Card targets, refresh
  retention, and the Builder terminal. The 2026-10-15 cleanup then passed 420 first-party Python tests,
  389 TypeScript tests with one intentional skip, all TypeScript checks, both production builds, a zero-
  vulnerability production npm audit, loaded health/source-current readback, and the Entity/Know inspector
  visual regression. It did not repeat a model turn. External OAuth, enabled Script, Team, Magnetic,
  graph-write, external-client, and final owner visual acceptance remain separate.
- Team and Magnetic preparation must resolve through HermesLatest. Team execution and an actual Mag One
  mission remain separate user-authorized acceptance; this repair does not launch a Magnetic mission.
- Actual child provider/model, Bot delivery, graph attention, external-provider calls, terminal attachment,
  and exact Run/Stop correlation require their own observed receipts. Saved or projected configuration is
  not execution proof.
- Bot Mode voice uses the existing Hermes audio endpoints; synthesis has current live proof while local
  recognition has the Windows policy blocker detailed above. WorldView voice, trading, and broader graph
  semantics retain their independent acceptance boundaries.
