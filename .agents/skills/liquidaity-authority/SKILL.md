---
name: liquidaity-authority
description: Recover LiquidAIty's verified subsystem ownership before designing, diagnosing, or changing behavior. Use when deciding which layer owns sessions, Cards, graphs, knowledge, Works, Jev, UI, content, or development authority; prevents duplicate runtimes and storage writers.
---

# LiquidAIty Authority

Use this map before assigning an operation to a layer. Verify against current source and the owning
contract (`ARCHITECTURE.md`, `plugin.md`, `RUNTIME.md`, `CODEGRAPH.md`, `AGENTS.md`) when a claim
matters. This skill is a compact orientation, not a second specification.

| Concern | Authority | DSH development boundary |
| --- | --- | --- |
| Agent execution, profiles, sessions, chat delivery, streaming, approvals, Stop, MCP client and tool dispatch | Hermes | Do not recreate a session client, agent loop, message router, scheduler or PTY manager in DSH. |
| Bot roster, direct messaging and taskgraph execution | Saved Cards/wires configure it; Hermes Bot Mode, `message_agent` and its SQLite task/dependency runtime execute it | DSH asks for allowed research through the public MCP protocol; it does not address Cards by profile headers or impersonate Main/Builder. |
| Product workbench and interaction | LiquidAIty React/TypeScript | DSH is a maintenance harness, not a second LiquidAIty UI. Do not replace the workbench or put semantic routing in UI code. |
| Saved Card identity, revisions, Project/deck topology and wire meaning | LiquidAIty PostgreSQL/AGE through the application and Python rails | Read the saved roster through the authorized owner API. Do not edit saved Cards/wiki/graph data as a diagnostic shortcut. |
| Application operations, catalog, authorization and deterministic computation | LiquidAIty MCP host and Python rails | DSH uses advertised operations under its own identity; no private endpoint or inherited Card grant. |
| ThinkGraph — Project reasoning and operational memory | Engraphis | DSH may read bounded context through a granted tool; never inject platform development chatter into Trading's ThinkGraph or write development notes as Thinks. |
| KnowGraph — sourced observations and citations | Graphiti / Neo4j | Read exact evidence/provenance; a Know is not a generic note store. Never use it for DSH task tracking. |
| Document RAG | Existing Graphiti service, same Neo4j database | Not a separate vector store; read source-proven passage references rather than inventing citations. |
| CodeGraph — repository structure | Codebase Memory (CBM); authored `Entity:` / `Relationship:` explains feature meaning | DSH repository development uses the installed `codebase-memory-mcp cli` before grep. Product Cards use only their saved grants. |
| AgentGraph — saved Card topology and execution observations | Apache AGE/PostgreSQL; observations come from real Hermes events | It records relationships and observations; it is not a runtime controller or a second task store. |
| Works — versioned team deliverables | Producing Card's existing PostgreSQL worker table; AgentGraph may index author/subject/version/use | Do not create a separate Works database. Reading a Work is not proof it ran. |
| Jev — semantic classification and visual attention | Existing classifier over Think/Know relationship prose and transient visual Choice | Jev does not own an execution queue, a graph store, or an automatic pre-inference context filter. Do not reintroduce the removed router/model/tool selection stack. |
| Holographic and other profile learning/memory | Hermes-selected per-profile memory owner | Do not copy Hermes profile skills or learning into KnowGraph or have DSH manage another Card's memory. |
| Joomla site and editorial content | Joomla (`com_content` articles/categories/ACLs/versions; `com_workpage` frames and publication where implemented) | DSH may operate Joomla through its own authorized CMS/MCP interface. Do not read/write its database directly; the Joomla ownership and ACL checks still decide. |
| LiquidAIty workspace presentation served inside Joomla | LiquidAIty React and its Joomla package; Hermes Webapp signs the browser in | The Joomla page is a host and content surface, not another LiquidAIty runtime. |
| LiquidAIty HTML description and source history | Git is the source history/recovery record; `AGENTS.md` et al. are repository law | DSH preserves the dirty tree and never commits/restarts/installs on its own initiative. |
| LiquidAIty development and administration | DeepSeek Harness as an independent external harness | It may repair LiquidAIty when the app is unavailable. It has no authority to rewrite Hermes internals or widen product grants. |

## Practical consequences

- One writer per store/graph; prefer the existing public operation or local source owner over a new wrapper.
- A saved Card is permanent authority for its identity, prompt, model, tools and topology. The harness is not a Card.
- Current source and fresh runtime evidence outrank this table or older reports. If a new subsystem appears, verify its owner before adding it here.
- Separate admin local access, owner UI session and public MCP identity. The public tunnel must never expose local admin APIs.
