---
name: codeforest-product
description: Design, explain, prioritize or review CodeForest as a graph-backed coding instrument for human-AI work. Use for its user engagement, onboarding, public launch, visual design, graph interaction and product scope. Design and evidence come before implementation.
---

# CodeForest Product

## The product in one sentence

CodeForest is a local, graph-backed coding workspace where a person can see the
structure of their code, watch what the coding agent actually did, and move from an
observation to the exact source, evidence and next action.

It is a visual instrument inside DeepSeek Harness, built on Codebase Memory (CBM).
It does not replace the agent or the IDE.

## Why this can be distinctive

Coding agents usually return a final answer and a long list of tool calls. CodeForest
turns the code graph into the shared surface between the person and the agent:

- CBM supplies structural truth: files, symbols and relationships.
- The graph gives the human a spatial way to ask “what is connected to this?”
- The activity view shows the real session trajectory—visible reasoning, calls and results.
- Source, Goal and review connect the graph back to the concrete change.
- A visible file or symbol is a route to actual evidence, not a decorative status light.

Treat “GraphCode” as a human-facing symbolic language: code nodes and real
relationships are the vocabulary. It is not permission to invent relationships.
Only tool results and graph records may claim that something was read, searched,
changed, tested or depended on.

## Design first

Design the human decision before designing a panel:

1. What question is the person asking about the code?
2. Does a node, edge, list, chart or plain source line answer it best?
3. What evidence backs the displayed fact, and what is only a semantic hint?
4. What should remain quiet until the person needs it?
5. Can they return from evidence to the same graph orientation?

Use Calm Technology: one center, quiet peripheral state, local failure, real data.
Minimal chrome means more room for code and relationships—not fewer facts.
For UI work also load `coding-with-jeremiah` and `ui-anti-spam`.

## Where user engagement comes from

- **Aha on first open:** the repository becomes a navigable map quickly.
- **Trust through evidence:** selecting a node or activity reveals source and result.
- **Aliveness:** the graph reflects actual agent reads, searches, edits and tests.
- **Continuity:** views, Goals and review state survive navigation and sessions.
- **Understanding:** source, structure and execution are linked instead of scattered.
- **Craft:** the tool feels like a designed instrument, not an AI dashboard.
- **Shareability:** a finding can be shown as a graph path plus its source/diff evidence.

Measure whether people find the relevant file, understand the relationship and act on
the evidence—not clicks on colorful nodes.

## V1 boundary

V1 is the working CodeForest preview: project graph, Goal view, real read-only DSH
activity, compact tool rows, Source editor, CBM node-budget control and review scope.

Embeddings/semantic search is the next bounded feature. The later direction is a
hybrid: embed descriptions of file relationships and wiki/skill prose to recall
candidates, resolve them to CBM IDs, then let CodeForest/CBM show the structural path
to code. Embedding is a suggestion layer; it never asserts an edge or a change.

Explicitly deferred: the evidence-driven LFM reviewer, the noise-classification
engine, an interactive terminal, and multi-session terminal UI.

## Mainstream readiness

A public v1 needs a clean install path on a fresh machine, a sample repository and
project, a short real demo, stable build commands, a concise README, clear privacy
and local-data boundaries, and one job described without architecture jargon.

The current public preview is already pushed to `LiquidAIty/codeforest`. Before calling
it mainstream-ready, remove machine-specific development links, verify install from a
fresh clone, and demonstrate the core workflow in the real DSH pane.

## Review standard

The implementation agent also performs the review. That is allowed and useful when it
names evidence, tests and uncertainty. Do not call it independent validation. Never
show a suspicion with the same authority as a confirmed defect.

## Do not

- Invent graph activity from prose or a regex word match.
- Put controls in shapes that look like data visualizations.
- Add a chart without a data question and real records.
- Let the graph replace source as the source of truth.
- Rebuild CBM, DSH sessions, goals or terminal infrastructure.
- Start the reviewer/search feature before v1 is installable and demonstrated.
