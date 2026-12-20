# Card Topology

Saves and validates Card positions, connections, messaging reachability and Magnetic membership.

## Source

- [`apps/backend/src/decks/deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts)

  Preserves the Python-owned Card placement and wire document unchanged while transporting a Project deck.

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Seeds the Main-to-Builder and Builder-to-Team Bot Mode connections for a new Project.

- [`apps/backend/src/decks/tradingTeam.ts`](../../apps/backend/src/decks/tradingTeam.ts)

  Preserves the starter flows and adds Main's direct connections and seven Magnetic specialists with fresh wire IDs.

## Associated tests

- [`apps/backend/src/decks/deckDomainClient.spec.ts`](../../apps/backend/src/decks/deckDomainClient.spec.ts)
- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/decks/tradingTeam.spec.ts`](../../apps/backend/src/decks/tradingTeam.spec.ts)

## Additional implementation files

- [`apps/backend/src/routes/decks.routes.ts`](../../apps/backend/src/routes/decks.routes.ts)
- [`apps/backend/src/routes/projects.routes.ts`](../../apps/backend/src/routes/projects.routes.ts)
- [`apps/backend/src/services/projectStore.ts`](../../apps/backend/src/services/projectStore.ts)
- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)
- [`apps/python-models/app/agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py)
- [`apps/python-models/app/application_operation_handlers.py`](../../apps/python-models/app/application_operation_handlers.py)
- [`apps/python-models/app/python_models/agentgraph_inspection.py`](../../apps/python-models/app/python_models/agentgraph_inspection.py)
- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/saved_canvas_tools.py`](../../apps/python-models/app/saved_canvas_tools.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`client/src/components/builder/BuilderCanvas.tsx`](../../client/src/components/builder/BuilderCanvas.tsx)
- [`client/src/components/builder/edges/TurboFlowEdge.tsx`](../../client/src/components/builder/edges/TurboFlowEdge.tsx)
- [`client/src/components/builder/nodes/AgentCardNode.tsx`](../../client/src/components/builder/nodes/AgentCardNode.tsx)
- [`client/src/components/builder/nodes/MagenticBusNode.tsx`](../../client/src/components/builder/nodes/MagenticBusNode.tsx)
- [`client/src/components/graph/GraphCanvasChrome.tsx`](../../client/src/components/graph/GraphCanvasChrome.tsx)
- [`client/src/components/graph/graphVisualTokens.ts`](../../client/src/components/graph/graphVisualTokens.ts)
- [`client/src/components/graph/graphWorkspaceContract.ts`](../../client/src/components/graph/graphWorkspaceContract.ts)
- [`client/src/features/agentbuilder/canvas/AgentCanvasPane.tsx`](../../client/src/features/agentbuilder/canvas/AgentCanvasPane.tsx)
- [`client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx)
- [`client/src/features/agentbuilder/core/agentBuilderViewportMath.ts`](../../client/src/features/agentbuilder/core/agentBuilderViewportMath.ts)
- [`client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts`](../../client/src/features/agentbuilder/core/useAgentBuilderWorkspaceLayout.ts)
- [`client/src/features/agentbuilder/deck/deckDocument.ts`](../../client/src/features/agentbuilder/deck/deckDocument.ts)
- [`client/src/features/agentbuilder/deck/deckPrimitives.ts`](../../client/src/features/agentbuilder/deck/deckPrimitives.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderSelection.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderSelection.ts)
- [`client/src/features/hermes/hermesTopologyProfileSync.ts`](../../client/src/features/hermes/hermesTopologyProfileSync.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
- [Projects](projects.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Agent Builder](agent-builder.md) shares [`AgentBuilderWorkspace.tsx`](../../client/src/features/agentbuilder/core/AgentBuilderWorkspace.tsx).
