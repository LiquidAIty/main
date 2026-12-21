# LiquidAIty

**Work that keeps its context.**

LiquidAIty is a Project-oriented workbench for durable agent collaboration.
Projects bring saved agents, explicit connections, and provider-owned knowledge
into one workspace while preserving each system's authority.

![LiquidAIty and CodeForest social preview](../assets/github-social-card.svg)

## Why LiquidAIty

Most chat starts over when the conversation ends. LiquidAIty organizes ongoing
work in Projects so the people, agent configuration, connections, and sourced
context can remain inspectable and useful over time.

- **Saved Cards** keep stable identity and saved configuration.
- **Main** is the human-facing Project conversation.
- **Builder** can turn established context into prompts, agents, applications,
  interfaces, code, and other artifacts within its saved authority.
- **Explicit connections** determine which Cards can collaborate.
- **Provider-owned knowledge** keeps reasoning, sourced evidence, repository
  structure, and agent relationships distinct.

## LiquidAIty + CodeForest

The optional connector combines Project knowledge access with scoped software
review. It can inspect an explicitly granted repository and review available
change and verification evidence. A coding request is directed only to a
locally approved repository and coding thread; the connector does not silently
take over local execution or deployment.

![Scoped CodeForest connector flow](../assets/codeforest-connection.svg)

## How it fits together

![LiquidAIty system overview](../assets/liquidaity-system-overview.svg)

Hermes owns saved profiles, sessions, message delivery, and execution.
LiquidAIty provides the Project workbench and saved Card state. Each knowledge
graph keeps its own writer and provenance:

| Surface | Owner |
| --- | --- |
| ThinkGraph | Engraphis |
| KnowGraph | Graphiti / Neo4j |
| CodeGraph | Codebase Memory |
| AgentGraph | Apache AGE / PostgreSQL |

## Project status

This repository currently contains a local development preview and a private
engineering package. The package in this repository has **not** been represented
as a generally available public release. See
[`../product-report.md`](../product-report.md) for the evidence and limits
observed while preparing these materials.

## License and availability

The repository root declares the MIT license. Confirm the license and
redistribution terms of every bundled dependency and package before
redistributing a built product. No hosted service, account, provider grant, or
support commitment is included by this README.
