# Main Chat

Presents native conversation history, live replies, agent addressing and navigable references.

## Native history and completion

[Main chat](../../client/src/features/hermes/useHermesMainChat.ts) requests Hermes display rows on opening and reconnecting. Addressed Cards attach without loading their transcripts. A late acknowledgement for an already completed admission cannot restart the running indicator. The [chat tests](../../client/src/features/hermes/useHermesMainChat.spec.tsx) cover these sequences, including a tool-only content block.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Binds Main's source-default prompt asset to its runtime mode, model, tools, and front-door operating policy.

- [`apps/backend/src/services/projectCardAuthority.ts`](../../apps/backend/src/services/projectCardAuthority.ts)

  Requires exactly one enabled Main Card and exposes that saved identity as the Project's chat authority.

- [`apps/python-models/app/python_models/conversations.py`](../../apps/python-models/app/python_models/conversations.py)

  Preserves exact completed Hermes conversation and task pairs with their original producer and source attribution.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/python-models/app/python_models/test_conversations.py`](../../apps/python-models/app/python_models/test_conversations.py)
- [`apps/python-models/app/python_models/test_main_entry_operation.py`](../../apps/python-models/app/python_models/test_main_entry_operation.py)

## Additional implementation files

- [`client/src/components/builder/ProjectReferences.tsx`](../../client/src/components/builder/ProjectReferences.tsx)
- [`client/src/components/builder/canonicalEntityLinks.ts`](../../client/src/components/builder/canonicalEntityLinks.ts)
- [`client/src/components/builder/pretextBubbleLayout.ts`](../../client/src/components/builder/pretextBubbleLayout.ts)
- [`client/src/components/graph/graphVisualTokens.ts`](../../client/src/components/graph/graphVisualTokens.ts)
- [`client/src/components/main/MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx)
- [`client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx`](../../client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)
- [`client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts`](../../client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts)
- [`client/src/features/hermes/useHermesMainChat.ts`](../../client/src/features/hermes/useHermesMainChat.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [Project Knowledge Graph](project-knowledge-graph.md) shares [`canonicalEntityLinks.ts`](../../client/src/components/builder/canonicalEntityLinks.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Agent Builder](agent-builder.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
- [Builder Card](builder-card.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
