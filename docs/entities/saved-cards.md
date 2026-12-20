# Saved Cards

Creates, edits and resolves project-owned agent identities, configuration and canvas placement.

## Changing a model

A model selection belongs to one Card revision. The [deck route](../../apps/backend/src/routes/decks.routes.ts) checks the local owner and the application’s chosen authentication method before accepting a new OpenAI selection. An unrelated save preserves existing selections. To restore a previous model, use the earlier revision’s provider, model, reasoning and delegated model in [Card Profiles](card-profiles.md).

## Source

- [`apps/backend/src/decks/deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts)

  Transports exact deck reads and compare-and-set writes between TypeScript routes and the Python-owned saved Card domain.

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Defines the six source-default saved Cards, loading each Card's prompt from its dedicated Markdown asset and retaining model, runtime options, and canvas position here.

- [`apps/backend/src/routes/decks.routes.ts`](../../apps/backend/src/routes/decks.routes.ts)

  Exposes owner-scoped deck load, save, reusable Card listing, and exact saved Card attachment with canonical revision readback.

## Associated tests

- [`apps/backend/src/decks/deckDomainClient.spec.ts`](../../apps/backend/src/decks/deckDomainClient.spec.ts)
- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/routes/decks.routes.spec.ts`](../../apps/backend/src/routes/decks.routes.spec.ts)

## Additional implementation files

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)
- [`apps/backend/src/routes/projects.routes.ts`](../../apps/backend/src/routes/projects.routes.ts)
- [`apps/backend/src/services/projectCardAuthority.ts`](../../apps/backend/src/services/projectCardAuthority.ts)
- [`apps/backend/src/services/projectStore.ts`](../../apps/backend/src/services/projectStore.ts)
- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)
- [`apps/python-models/app/agent_canvas_card_operations.py`](../../apps/python-models/app/agent_canvas_card_operations.py)
- [`apps/python-models/app/application_operation_handlers.py`](../../apps/python-models/app/application_operation_handlers.py)
- [`apps/python-models/app/card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py)
- [`apps/python-models/app/python_models/card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py)
- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/saved_canvas_tools.py`](../../apps/python-models/app/saved_canvas_tools.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`apps/python-models/app/saved_card_operation_schema.py`](../../apps/python-models/app/saved_card_operation_schema.py)
- [`apps/python-models/app/saved_card_operation_validation.py`](../../apps/python-models/app/saved_card_operation_validation.py)
- [`apps/python-models/app/saved_card_update.py`](../../apps/python-models/app/saved_card_update.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)
- [`client/src/components/ProfessionalIconSelector.tsx`](../../client/src/components/ProfessionalIconSelector.tsx)
- [`client/src/components/builder/BuilderCanvas.tsx`](../../client/src/components/builder/BuilderCanvas.tsx)
- [`client/src/components/builder/nodes/AgentCardNode.tsx`](../../client/src/components/builder/nodes/AgentCardNode.tsx)
- [`client/src/components/builder/requestGuards.ts`](../../client/src/components/builder/requestGuards.ts)
- [`client/src/features/agentbuilder/canvas/AgentCanvasPane.tsx`](../../client/src/features/agentbuilder/canvas/AgentCanvasPane.tsx)
- [`client/src/features/agentbuilder/deck/deckDocument.ts`](../../client/src/features/agentbuilder/deck/deckDocument.ts)
- [`client/src/features/agentbuilder/deck/deckPrimitives.ts`](../../client/src/features/agentbuilder/deck/deckPrimitives.ts)
- [`client/src/features/agentbuilder/deck/newProjectDeck.ts`](../../client/src/features/agentbuilder/deck/newProjectDeck.ts)
- [`client/src/features/agentbuilder/rail/railVisibility.ts`](../../client/src/features/agentbuilder/rail/railVisibility.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderAutosave.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderCardEditor.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderCardEditor.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderDeck.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderDeck.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderDeckLoad.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderDeckLoad.ts)
- [`client/src/features/hermes/hermesRuntimeClient.ts`](../../client/src/features/hermes/hermesRuntimeClient.ts)
- [`client/src/features/hermes/useHermesCardRuntime.ts`](../../client/src/features/hermes/useHermesCardRuntime.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Card Topology](card-topology.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Tool Catalog](tool-catalog.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Projects](projects.md) shares [`deckDomainClient.ts`](../../apps/backend/src/decks/deckDomainClient.ts).
