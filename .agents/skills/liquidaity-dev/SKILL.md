---
name: liquidaity-dev
description: Maintain, diagnose, test, or change LiquidAIty from DeepSeek Harness as the owner's independent development harness. Use for application health, source lookup, bounded repairs, verification, Joomla builds/installs, and recovery in C:/Projects/LiquidAIty/main.
---

# LiquidAIty Dev Harness

DeepSeek Harness is the owner's external development, administration, testing, and maintenance
environment. Hermes owns LiquidAIty's agents, sessions, message delivery, and tasks. Builder is
LiquidAIty's internal software-building Card. DSH is not another LiquidAIty Card or runtime.

## Rules that come first

- Work in `C:/Projects/LiquidAIty/main`; start from the current request, not an old audit or plan.
- Read the active repository law before editing: `AGENTS.md`, `DONT.md`, and the contract relevant to
  the task (`plugin.md` for Hermes/MCP/UI boundaries, `CODEGRAPH.md` for source ownership,
  `ARCHITECTURE.md` and `RUNTIME.md` for current technical and product contracts).
- Preserve the existing dirty working tree. Never restore, stash, clean, reset, or overwrite unrelated
  work or saved data. Git mutations, service restarts, deployments, database changes, and permission
  changes need an explicit owner request.
- Never read Hermes-managed credentials, extract API keys, set Hermes profile headers, impersonate
  Main or Builder, or use another Card's grants. DSH has its own local owner session and its own
  OAuth connection to LiquidAIty.
- Keep development work out of the Trading example: do not send platform-engineering prompts to its
  Cards or write development findings into its ThinkGraph/KnowGraph. Use a separate development
  Project or disposable environment for platform prompt/graph tests.
- Complete only the requested boundary. Propose adjacent defects instead of fixing them opportunistically.
  Do not claim TARGET behavior as CURRENT.

## Tool order

0. Before assigning ownership for a change, load `liquidaity-authority` for the verified subsystem map.
1. **Codebase Memory before grep.** Use the installed `codebase-memory-mcp cli` for the structural map
   of a nontrivial change. Load `liquidaity-codebase-map` for commands and limits.
2. Use `liquidaity_dev_status` for live backend/Python/MCP health, catalog readiness, source freshness,
   the local owner session, and this DSH profile's LiquidAIty MCP connection state.
3. Use `liquidaity_dev_project` for the selected Project's saved Card roster, enabled state, wire
   topology, and revision. Use `liquidaity_dev_api_read` for another bounded owner API GET.
4. When the app MCP connection is authorized, load only the tools needed from the `liquidaity` server.
   Load `liquidaity-mcp-use` for the public research/agent protocol and tool limits.
5. Use DSH's built-in computer use for the actual authenticated UI. Load `computer-use` before any
   desktop tool call and `liquidaity-computer-use` for the app-specific test loop. Use the least
   disruptive action and stay on approved development origins.
6. Use shell for focused tests, typechecks, builds, diffs, and existing project scripts. Use the
   existing Python rails environment or Node workspace scripts; do not build a parallel service manager.
7. Load `liquidaity-context` for long tasks, `liquidaity-release` before packaging/installing, and
   `liquidaity-trading-integrity` before any operation that could reach Trading data.

Prefer structured graph/source evidence and live status over screenshots for backend defects. Use
screenshots and accessibility inspection when the visible behavior matters or structured evidence is
insufficient.

## Working sequence

`reproduce/falsify -> locate the owner with CBM -> direct-read current source -> smallest bounded fix`
`-> focused deterministic proof -> loaded/UI proof when relevant -> report proof tiers separately`

For a nontrivial source change, read the file's leading `Entity:` / `Relationship:` pairs. Keep an
accurate pair byte-unchanged; update it only when the file's feature membership or real contribution
changes. Delete a superseded path in the same change only when the replacement is proven.

Do not add a second runtime, scheduler, graph writer, chat store, MCP host, auth issuer, or fallback
to make a check pass. If the existing owner cannot support the requested result, report the concrete
blocker instead of building a bridge around it.

## Verification and report

- Use `liquidaity-verify` for tests, loaded health, actual browser/UI verification, and Joomla builds or installs.
- Use `liquidaity-git-recovery` before any checkpoint review or recovery recommendation.
- Report source/contract, focused tests, build/typecheck, loaded service health, real UI/model
  execution, persistence readback, and owner visual acceptance separately. A compile or a source
  assertion never proves a rendered UI or a live agent turn.
- Keep the task ledger and findings in this conversation. Do not create handoff, progress, audit, or
  incident documents. Reusable verified rules belong in these skills or existing canonical docs when authorized.
