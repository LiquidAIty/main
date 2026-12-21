# LiquidAIty and CodeForest — product presentation brief

**Prepared:** 20 December 2026  
**Audience:** product collaborators, technical reviewers, and GitHub readers  
**Status:** owner-review draft; not a release announcement

## Executive summary

LiquidAIty is a Project-oriented agent workbench for work that needs to keep its
context. A Project holds durable saved Cards, explicit connections, and selected
knowledge surfaces. Hermes remains responsible for agent profiles, sessions,
message delivery, and execution; LiquidAIty presents the Project and its
authoritative product state.

The companion LiquidAIty + CodeForest connector brings Project knowledge and
approved software-development context into one integration. It can inspect a
granted repository and review evidence, while any coding request remains bound
to a locally approved repository and coding thread. This is a scoped connector,
not an autonomous deployment or a replacement for the local coding agent.

## The product

- **Projects preserve working context.** Saved Cards retain their identities,
  prompts, models, grants, and relationships instead of being temporary roles
  created for one chat.
- **Main is the human entry point.** People work through the Project's
  conversation front door and use the explicitly connected Cards.
- **Builder turns established context into artifacts.** It is a saved Card
  with its own profile and authority, not a second application runtime.
- **Knowledge stays attributable.** Reasoning, sourced knowledge, repository
  structure, and saved agent relationships have distinct owners.
- **The connector keeps repository access scoped.** CodeForest access depends on
  the authenticated account, the exact approved repository, and its local
  permissions.

## Product boundaries

| Area | Responsibility |
| --- | --- |
| LiquidAIty UI | Project canvas, Main and Builder surfaces, and graph presentation |
| Hermes | Saved agent profiles, sessions, chat delivery, tools, and execution |
| ThinkGraph | Project reasoning and operational knowledge, owned by Engraphis |
| KnowGraph | Sourced observations and provenance, owned by Graphiti / Neo4j |
| CodeGraph | Repository structure, owned by Codebase Memory |
| AgentGraph | Saved Card relationships and execution observations, on AGE / PostgreSQL |
| CodeForest connector | Optional, account- and repository-scoped software review and local coder communication |

These are separate authorities. The presentation does not imply that one graph
stores or executes another graph's work.

## Current package and release evidence

Evidence gathered from the local checkout on 20 December 2026:

- The Joomla workspace package
  `dist/packages/nx-joomla/workspace/pkg_projectsite.zip` exists locally. The
  package's internal `pkg_projectsite.xml` and workspace template identify
  version **1.1.42**. Its timestamp is 20:47 local time. No additional build
  was started for this presentation.
- The separate `dist/release/workspace-1.1.32-r17` archive is explicitly
  labeled **private engineering candidate** and says it is for isolated
  operator testing only. It is not a public release package.
- `dist/public-plugin/liquidaity-1.0.0.zip` contains the
  **LiquidAIty + CodeForest** connector metadata and skill assets. This archive
  is not the same artifact as the Hermes plugin source under
  `apps/hermes-liquidaity-plugin/`.
- The Hermes plugin source declares version **1.0.0** in
  `apps/hermes-liquidaity-plugin/plugin.yaml`; no separate tested distribution
  archive for that source was established in this task.
- The existing public-plugin archive contains a configured remote endpoint.
  That endpoint was deliberately omitted from these materials and should be
  reviewed before publishing or redistributing the archive.

Presence of a ZIP or a generated package is not proof of installation,
compatibility, live service health, or user acceptance. The package timestamp
does not independently prove which exact working-tree source produced it.

## Local UI observation

The existing browser was observed on the local Joomla workspace at a 1920 x 1080
viewport. The Agent Builder canvas rendered saved Main, Builder, Team,
ThinkGraph, and KnowGraph surfaces. The Main panel showed **“This Project has no
connected agent workspace.”** and the composer was disabled.

This establishes that the local preview rendered a real workspace surface; it
does not establish a connected Hermes session, a successful agent turn, a
CodeForest interaction, or release readiness. The browser URL included a local
Project identifier, so the raw capture is intentionally not bundled as a
public screenshot.

## Release readiness

### Confirmed in this task

- Current product descriptions were checked against the repository README and
  Hermes plugin contract.
- The existing local workspace package and plugin archive were inspected as
  separate artifacts.
- The actual local browser surface was observed through native Computer Use.
- Presentation artwork and text avoid copying local Project identifiers,
  credentials, or remote endpoint values.

### Not verified in this task

- Build command completion, tests, typechecks, or a full package manifest audit.
- That the served browser assets match the current package byte-for-byte.
- A connected Main chat turn or persisted response.
- A live CodeForest account, repository grant, local coding thread, or coding
  request.
- Installation of either plugin package, an external plugin review, or public
  publication.
- Owner visual acceptance of the final presentation.

## Recommended public positioning

> **LiquidAIty keeps durable Project context around the work.** Saved agents,
> explicit connections, and attributable knowledge help people continue work
> without rebuilding the same context in every conversation. An optional
> LiquidAIty + CodeForest connector can bring approved repository review into
> that workflow while keeping local coding authority visible.

Avoid calling the application generally available, multi-tenant ready, or
production-proven on the evidence above. Avoid implying that the connector
executes tests or deploys software autonomously.
