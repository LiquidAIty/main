# LiquidAIty Hermes web-plugin contract

This is the canonical positive design for LiquidAIty's Hermes integration. Read it before
AGENTS.md or ARCHITECTURE.md when the question is who owns chat, profiles, tools,
taskgraphs, memory, or the browser host. DONT.md records rejected paths; this file defines the
allowed path.

## Product identity

Joomla serves the LiquidAIty React workspace. The Hermes Webapp authenticates the browser and
owns profiles, sessions, Bot Mode, tools, task execution and telemetry. The native directory
plugin supplies LiquidAIty hooks and tools inside Hermes.

LiquidAIty is not a Desktop/Electron plugin, iframe, second Gateway, second agent runtime, second
session service, copied transcript store, parallel scheduler, or replacement memory provider. The
distinctive LiquidAIty Cards, wires, Main composer, voice controls, images, graph canvases,
inspectors, Builder surface, Trading deck, and other product pixels remain.

## Browser entry

`client/src/main.tsx` checks the Webapp session before mounting the Joomla workspace. At a hosted
HTTPS origin, `client/src/lib/workspaceSession.ts` also requires a successful authenticated
Project list. The Webapp username and Product email forms submit only to their respective
session owners. The local workstation retains its existing Project bootstrap. The Project drawer
attempts both sign-outs in Joomla. Neither check links identities or creates profiles.
`hermesHost.ts` uses same-origin requests, authenticated socket tickets and the verified deck
binding. This entry has no dashboard SDK global dependency.

The phrase “Hermes generated UI client” means generated TypeScript protocol middleware used by a
UI. It does not mean Hermes-generated pixels:

- `gateway-contract.generated.ts` defines typed JSON-RPC methods and events.
- `json-rpc-channel.ts` owns request correlation and server requests.
- `json-rpc-gateway.ts` owns the typed connection and event fan-out.
- `gateway-events.ts` owns the event vocabulary.
- `websocket-url.ts` owns public WebSocket URL mechanics.

LiquidAIty maps those public types and events into its components. It does not recreate the decoder,
heartbeat, correlation, replay cursor, reconnect state machine, or server-request handling.

## Public entry points

```text
apps/hermes-liquidaity-plugin/
├── plugin.yaml
├── __init__.py
├── card_script_runtime.py
├── graph_context.py
├── taskgraph_runtime.py
└── tests/
```

Hermes discovers `plugin.yaml` and calls `__init__.py::register(ctx)`. The Joomla workspace
has its own package under `packages/nx-joomla/workspace`. Installing that package updates browser
assets independently of native plugin registration.

## One owner per concern

| Concern | Authoritative owner | LiquidAIty responsibility |
| --- | --- | --- |
| Product pixels | LiquidAIty React | Render Cards, chat, graphs, inspectors, images, voice, and workbenches. |
| Browser sign-in and socket admission | Hermes Webapp | Serve the workspace through Joomla and check access before connecting saved profiles. |
| Sessions, history, streaming, Stop, approvals, reconnect, reply identity | Hermes Gateway | Call the generated client and render reported state. |
| Profiles, models, tools, MCP, skills, memory provider, Bot roster | Hermes profiles | Project one saved Card into one stable profile and verify readback. |
| Card revisions, Project topology, wire meaning | LiquidAIty database and AGE | Persist product configuration and publish matching profile fields. |
| Direct agent messaging | Hermes Bot Mode and `message_agent` | Supply the exact saved wired roster and useful profile descriptions. |
| Team and Magnetic execution | Hermes SQLite task/dependency runtime | Admit one root; never copy tasks or schedule workers. |
| Application operations | LiquidAIty MCP host | Publish one catalog and enforce saved per-profile grants. |
| Per-profile memory | Holographic | Select/configure the provider; do not copy it. |
| Project reasoning | Engraphis / ThinkGraph | Keep its existing MCP authority and writer. |
| Sourced knowledge | Graphiti / KnowGraph | Keep its existing MCP authority and provenance. |
| Repository structure | Codebase Memory / CodeGraph | Expose bounded saved grants, especially to Builder. |
| Topology and execution observations | AGE / AgentGraph | Store saved topology and turn and artifact observations from Hermes plugin hooks for explicit provenance lookups. |

## Main chat and runtime transport

```text
LiquidAIty Main pixels
  -> hermesWebappHost().buildWsUrl('/api/ws', { profile: 'main' })
  -> Hermes JsonRpcGatewayClient
  -> canonical Main Bot Chat
  -> Hermes session and prompt methods
  -> Hermes events
  -> LiquidAIty message/tool/approval/voice/image/activity pixels
```

Hermes owns session creation/resume/history, prompt submission, streaming, Stop, approvals,
clarification, images, late events, and author identity. The browser sends literal user input. No
LiquidAIty route opens a session, calls a Bot, waits for a reply, polls history, decodes a second wire
format, or persists a copied transcript.

Main may finish before another Bot. A later reply stays a Hermes event/history item with the sender
Hermes reports. The UI never infers the sender from a mention, wire, title, or prose.

Gateway connections use profile-specific tickets from `/api/webapp/socket-ticket`. For the lower
CLI, a signed-in browser requests a fresh one-use ticket at `POST /api/auth/ws-ticket` before each
`/api/pty` connection. A private local launch uses its tab grant. A failed ticket request ends that
attempt. The channel identifies the Project, deck, Card, profile and tab using a stable digest in
Hermes's allowed character set. It carries no authority. Hermes owns attachment and resume.
LiquidAIty does not spawn `hermes --tui`, proxy PTY bytes, manage a process, or own terminal lifetime.

Card glow and active model counts use Hermes `session.active_list` and `subagent.roster`.
The workspace refreshes them on connection and activity events without requesting session statistics.
Planned workers and prompt mentions never count as running.

An admission can be queued while the session is idle. A native active-list state of
`starting` or `resuming` does not count as a running model. The selected Card's Queue
Inspector reads the attached Bot Chat snapshot and subsequent `session.info` frames.
If recovery is needed, the composer opens the review without submitting the draft.
Review checks the exact `prompt.receipt` before `prompt.resolve_unknown`. Hermes verifies
the execution generation and owns the release of the waiting messages. A held queue uses
`prompt.resume_queue`. Detaching a viewer alone leaves the authorized work with Hermes.
Never infer a lost turn or replay a prompt from a disconnected socket or a timeout.

`bot_delivery.list` is scoped to its sender profile. It reports outstanding local
teammate work and recent failures. A row dropping off that list cannot certify that a
final answer reached the sender. Preserve the distinction between a human admission, a
teammate request, a delegated child and a taskgraph attempt. Background auto-resume is a
separate per-profile opt-in. It does not decide how to handle an uncertain human turn.

### Exact public gap: Project-scoped Main history

Hermes's public Bot Mode contract resolves the canonical `Bot Chat` by stable profile. The generated
Gateway client does not expose a LiquidAIty Project key or Project-scoped Bot-session metadata. Reusing
one stable Main profile across concurrently active Projects therefore does not prove isolated chat history.

On a canonical deck read, Python rails verifies the existing managed runtime credential and compares its
owner, Project and deck with the saved record. The product API relays only the boolean `meta.hermesBound`
for this decision. A missing or different binding leaves saved content available without connecting Main,
Card terminals, activity or profile settings. Leaving the Project retires its browser clients and pending
tickets. A matching profile name never grants another Project access to a conversation.

Server-side Card context and Builder publication also require the verified installation. Resolve the
profile's owner within that exact Project and deck. Other installations may reuse the same logical name.
This check does not provision a new installation or change the Webapp's own authentication. Hosted
customer isolation still requires separate execution and data boundaries.

The v0.1 source and acceptance claim only the retained Trading development Project. LiquidAIty does not
fill this gap with profile clones, a session map, transcript filtering, copied history, or another route.
Multi-Project Main-history isolation requires a documented Hermes capability or separate upstream proof.
The navigation cache is likewise profile-bound and must not be represented as concurrent multi-Project
isolation.

## Saved Cards and profiles

One saved Card maps to one stable Hermes profile. Saving first persists the Product revision. The UI
then uses public `profiles.create`, `profiles.describe`, and `profiles.configure` calls and
verifies the resulting profile.

For an explicit Card save, creation requires the native `profiles.describe` missing-profile
response (RPC code 4064). A ticket error, inactive Project or failed settings read is
insufficient. A new Main uses the installation's `default` profile for discovery and
creation because an absent Main cannot open its own Gateway socket. Ordinary worker
creation stays on Main. Both cases require the verified Project binding. New Main and
hosted HTTPS creation turn off credential mirroring, account sharing and channel cloning
in the create request. Hermes can still resolve a shared root's accounts. Never reuse
another customer's or an operator's private home for a customer installation.

During that explicit creation, the client reads the new profile's plugin policy,
respects a disabled selection and leaves an existing enabled selection intact.
Otherwise it requests the native `plugins.manage` toggle for that profile. A config
write alone can leave the Gateway's plugin manager inactive. The client checks
`plugins.list` with no parameters on the profile-bound socket and verifies the
registered tools, hooks and `card-tools`. A deferred activation is reported to the
operator. The client never restarts the Gateway to pass this check. Registration
does not establish that an observation was captured or that Holographic loaded.

Workspace open/reopen only loads saved state. It must not republish profiles or rosters, issue/refresh
credentials, enable plugins, or force MCP reloads. A successful saved wire edit publishes only rosters
whose membership changed, including an empty roster. Card movement and unrelated deck revisions do not
reconfigure agents. The rejected implementation and deletion are recorded in
[DONT.md](DONT.md#incident-record--2026-11-07-rejected-workspace-open-synchronization-and-provisioning).

Published profile configuration includes the saved provider/model; SOUL compiled from prompt blocks;
selected Card/Hermes skills; selected Hermes toolsets and LiquidAIty MCP includes; Holographic policy; exact
Bot roster; Team/Magnetic task mode; optional immutable Card Python; and a deterministic description
containing the category plus exact `[ORCHESTRATOR SKILL]` introduction.

The description lets Main understand a Bot target without copying its full prompt. A Card may select
its one editable custom skill, Hermes library skills, or both. When selected, the custom skill loads
first. Hermes Skills must be enabled for its skill tools and selected auto-load behavior; the selector
does not create a second skill library. SOUL still comes from the Card's PromptBlocks.

## Wires and roles

All valid enabled wires provide native Bot reachability. A wire configures; it never delivers.

- Orange `flow` is an ordinary direct Bot relationship.
- Blue `magentic_option` supplies the same reachability and additionally enrolls that identity in
  Magnetic's exact worker ceiling.
- A wire neither makes the target an orchestrator nor grants reverse authority.
- An orchestrator receives only its own enabled wired roster.
- Main is the source-default orchestrator over the Project's enabled wired topology.

Main is the fast boss: understand, delegate, review, answer. Main never creates or edits Cards,
skills, prompts, profiles, or wires.

Builder builds and never runs. It may create non-core blue worker candidates and edit existing
non-core blue workers plus their blue Magnetic wires. Python rejects Builder mutations to Main,
Builder, ThinkGraph, KnowGraph, Team, Magnetic, orange system wiring, or unrelated unwired Cards.
Main tests saved workers through native `message_agent`.

## Direct specialist, Team, and Magnetic

Main chooses the smallest native path:

1. Direct specialist: one bounded task to one matching Card through `message_agent`.
2. Team: a bounded job with no good saved specialist goes directly to protected Team.
3. Magnetic: Builder prepares the exact PromptSpec from relevant ThinkGraph, KnowGraph, and sometimes
   CodeGraph context. Main sends the exact text when the user has authorized the mission. Magnetic selects
   the specialists and execution plan within its saved roster.

Team is a protected core blue worker and wildcard. Main may call it without Magnetic. Magnetic may
assign one bounded blue child to Team, which then owns its same-profile AutoTeam boundary.

Magnetic's blue roster is the worker ceiling. Workers may create narrowed sequential descendants
inside their own allowed profile. AutoTeam workers remain depth-one. Cross-profile nested
orchestrators are outside launch MVP.

## The narrow native tools

`taskgraph_start` admits the exact current Team or Magnetic Bot assignment into Hermes's existing
SQLite task/dependency runtime. Team creates one auto-decompose root. Magnetic creates one root whose
`allowed_assignees` are its exact blue roster. Hermes owns decomposition, task rows, dependencies,
attempts, dispatch, workers, retries, and final synthesis. The plugin calls the documented
`ctx.dispatch_tool("kanban_create", ...)` doorway. The shared graph Inspector reads Hermes's bundled
authenticated Kanban board/task APIs for roots observed in that Project and reconstructs their exact creator lineage.

Hermes 0.23.0's public `kanban_create` contract has no structural Team/Magnetic root or mission-scoped
assignee ceiling. That exact gap is why the retained Hermes fork contains a small taskgraph policy
delta behind the existing public tool doorway and the plugin has one admission tool. The external
plugin imports no private Kanban modules. This does not authorize a second task store, board,
dispatcher, registry, or Gateway route. Focused tests cover ordinary Hermes behavior and the local delta.

`card_python` runs only an enabled, validated, profile-projected Card recipe through the plugin
host's Python executable. Disabled or blank recipes are inert. Source/compiled hashes, input/output
schemas, timeout, output bytes, call count, and saved tool scope bound execution. Nested operations use
`ctx.call_mcp('liquidaity', ...)`; a script cannot invent a grant. This explicitly retained Python
child is not an agent runtime, TUI, Gateway, or semantic router.

## Shared navigation context

The graph navigation map is one small in-process JSON snapshot of visible Entity identities: enabled
Think/Know/Code layers, provider pointers, display weights, and at most one open node with bounded
attached detail. Its stable `relationships` field is empty. Visual graph edges, Jev labels and
probabilities remain on the graph surface; existing provider readers supply deeper relationships.

React publishes it through the existing Project-authorized view endpoint. `graph_context.py` reads
the already-displayed map once at turn start for Main, Builder, ThinkGraph, and KnowGraph. Only Main
receives the displayed open-node detail. Request-only selection reuses that value through the turn
and discards it at completion; it does not add it to chat text, history, or compaction.

Send makes no graph request and waits for no publication. No submission-reference capture or
bookkeeping remains. Engraphis, Graphiti, and CBM remain the deeper pointer-following tools.

## Completed Main turn to ThinkGraph

The plugin correlates the current user submission marker, exact User/Main pair, and successful
terminal outcome through Hermes's native pre-response, post-response, and session-end hooks.
Hermes's plugin host schedules the qualified pair through `ctx.spawn_task` and the existing
loopback Python-rails endpoint. The saved ThinkGraph Card uses the existing Engraphis write tool.
Main must load the application directory as a profile plugin in the Hermes host.
With bundled-only loading, Hermes runs the bounded synchronous completion hook on a
worker without the running loop that in-process `ctx.spawn_task` requires. A registered
hook count alone cannot establish dispatch. The [offline Main preparation](deploy/oci/README.md#main-capture-host)
is an explicit installation step, never an effect of viewing a Project or sending a turn.

Observations use the verified runtime binding. A configured plugin Project ID is a
consistency check, while the request-only map still requires its own Project setting.
Both observation routes check the active installation, signed deck and current owner.
A retry of an existing pair keeps the original headers, turn identity and content.
Coordination-only exchanges can produce zero Thinks. The write path excludes exact saved Card
identities from Think owners and relationship targets.
Main cannot start, stop, steer, approve, choose candidates for, or settle this work. Its completed turn
is only the observed source event.

There is no TypeScript conversation store, minimum Think count, Python semantic validator, history
poller, Main session route, or copied transcript. Python owns deterministic selection/transport, the
model extracts, and Engraphis owns settlement.

## Tool and MCP grants

### Official Hermes Bot Mode and MCP ownership

This account is pinned to the installed Hermes **0.23.0** contract, not an invented LiquidAIty runtime.
Consult the shipped source when official prose and observed tool names differ.

**Bot Mode:** a Bot is a Hermes profile with its own configuration, credentials, model, skills and
canonical Bot Chat. `message_agent` validates the destination, adds the actual sender's attribution,
and delivers to that Bot's chat. Its acknowledgement is not the answer. The recipient's final reply is
captured by Hermes and returned through the completion path; the recipient need not bounce it back with
another `message_agent`. The sender can finish its foreground turn and receive the later outcome. Keep
failures visible, avoid resending unknown deliveries, and retain `process_complete`. LiquidAIty supplies
the saved wire-derived roster; it does not replace delivery, sessions, reply identity or completion.
See the [official versioned Bot Mode guide](https://github.com/NousResearch/hermes-agent/blob/v0.23.3/website/docs/user-guide/bot-mode.md)
and local `HermesLatest/tools/bot_mode_dm.py` / `tools/bot_mode_probe.py`.

**MCP configuration and authority:** the receiving Bot's profile selects its configured `mcp_servers`,
enabled toolsets and per-server tool filters. Hermes reads the selected server's stdio or HTTP settings
and configured authentication. The server's own authorization remains authoritative; being in a Bot
roster does not grant another Card's tools. LiquidAIty's MCP host still checks the saved owner, Project,
profile and exact grants. An empty saved grant does not authorize broader access. Do not add a second
toolset alias or a client-generated credential scheme to make an unavailable tool appear available.
See the [official MCP configuration reference](https://github.com/NousResearch/hermes-agent/blob/v0.23.3/website/docs/reference/mcp-config-reference.md).

**Discovery and execution:** Hermes connects, obtains the server's tool schemas, applies exposure
filters, registers the tools and dispatches actual calls. Use the names returned by the installed
runtime rather than guessing a prefix. Server tool-list-change notifications and Hermes's own
configuration/reconnect mechanisms handle supported changes. Explicit `/reload-mcp` is a real reload,
not a cheap availability query or a workspace-open requirement. It may invalidate prompt caches.
Never call it once per Card just to load the canvas.
See the [official MCP guide](https://github.com/NousResearch/hermes-agent/blob/v0.23.3/website/docs/user-guide/features/mcp.md)
and local `HermesLatest/tools/mcp_tool_discovery.py`, `mcp_tool_agent.py`,
`mcp_tool_lifecycle.py`, and `tui_gateway/methods_tools.py`.

**Deferred tools:** when Hermes Tool Search is active, a tool may be callable without its full schema
being eagerly placed in the initial model tool array. Hermes supplies `tool_search`, `tool_describe`,
and `tool_call`; execution still reaches the real registered tool with its normal checks. A missing
eager schema is not proof of a broken MCP connection. Inspect the saved grants, actual deferred catalog,
description and call result before changing anything.
See the [official Tool Search guide](https://github.com/NousResearch/hermes-agent/blob/v0.23.3/website/docs/user-guide/features/tool-search.md).

**Internal connection and profile permissions are separate:** the Project stack shares one signed
owner/Project/deck credential through Hermes's supported managed environment. No credential contains
a profile identity or tool grants. Each existing profile connection names its profile; the server
resolves that saved Card inside the authenticated Project and rechecks its exact tool grants.
There is no per-Card issuer, provisioning, refresh loop or secret-writing Card control. Internal
catalog and graph-read credentials retain their existing contract. The public GPT plugin separately
uses the established Auth0 issuer/resource/client/scope verification and OAuth discovery; its access
token never becomes the internal stack secret. Model-provider logins and Hermes browser sign-in are unchanged.

The approved shape is ordinary Hermes Bot Mode plus saved wire control, using real profile-scoped MCP
tools. Application-owned startup synchronization/provisioning and forced-refresh helpers are rejected.
These paragraphs do not authorize runtime changes, installs, reloads or new transports.

### LiquidAIty tool grants

LiquidAIty publishes one MCP catalog. Hermes's native MCP client connects each profile to its exact
saved include list.

- ThinkGraph: Engraphis hybrid vector/lexical operations.
- KnowGraph: Hermes Web pinned to Firecrawl plus Graphiti search/write.
- Main: Engraphis and Graphiti search.
- Builder: Engraphis and Graphiti search, bounded CBM reads, and restricted Card/canvas construction.
- Trading and other Cards: only their saved operations.

The only native plugin tools are the Hermes-local Card Python boundary and taskgraph admission boundary.
Catalog metadata derives from current manifests and a source hash. Removed tools, IDF/Data Anchor
operations, and obsolete versions must not survive. Source, loaded local plugin, and remote ChatGPT
connector metadata are separate proof tiers.

## Memory

New Card profiles default to Holographic with built-in Markdown memory and automatic review disabled.
Each saved profile owns its memory and learning settings. Trading Cards use Holographic with built-in
Markdown and user-profile Markdown disabled. Hermes serves the learning graph for the
selected profile. Its on-demand review operates within that profile's session and tool grants.
Holographic's per-profile SQLite memory remains independent of Project graphs.

```text
Holographic = per-profile agent memory
Engraphis   = Project reasoning / ThinkGraph
Graphiti    = sourced knowledge / KnowGraph
CBM         = repository structure / CodeGraph
AGE         = topology and truthful execution observations
```

LiquidAIty has no Hermes Learning Graph editor. Custom Card skills are editable configuration, not
automatic learning records.

## IDD and removed layers

`LiquidAIty.idd` is the authoring dictionary for Card fields, choices, relationships, and editor
metadata. It is not runtime input, an IDF materializer, a prompt envelope, an execution receipt, or a
second catalog.

The IDF/Data Anchor/invocation-preparation/automatic-model/automatic-tool/Jev-ranking stack is removed.
Selected graph context travels through the navigation map or provider tools. Hermes profile
configuration plus literal current input are sufficient.

## Forbidden executable residue

```text
useAgentBuilderMainChat
mainSessionClient
/api/main/session
mainSession.routes
requestForBot
LiquidAIty-owned Gateway/session maps
LiquidAIty chat SSE text/done/error protocol
history watermark polling
LiquidAIty PTY/TUI spawning or proxying
private Hermes Desktop bridges
direct product reads or writes of Hermes chat state.db
IDF or Data Anchor runtime materialization
automatic model/tool/Jev invocation preparation
another task store, dispatcher, board, or worker registry
```

The generated Hermes client, Webapp session and ticket endpoints, native plugin hooks, official MCP client, and explicitly
recorded Hermes taskgraph fork are the allowed surfaces.

## Proof boundary

Source proof can establish structure, tests, type safety, bundle production, and residue absence. It
cannot prove that a running host reloaded the plugin, a remote ChatGPT connector refreshed its catalog,
a provider completed a prompt, Holographic persisted a fact, or Jeremiah accepted the rendered product.
Loaded, live, persistence, and visual proof remain separate and require an authorized run.

No runtime restart, live prompt, database migration, or Git mutation is implied by source work.
