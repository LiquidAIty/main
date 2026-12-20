# Agent Messaging

Determines which wired agents an orchestrator may contact and associates each request with its project and conversation.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Defines Main's saved-Card agent messaging policy and seeds its wire to Builder.

- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)

  Defines the saved orchestrator setting and wire classifications used for Card-hosted agent reachability.

- [`apps/python-models/app/hermes_team_client.py`](../../apps/python-models/app/hermes_team_client.py)

  Rebinds the restricted research tools to the caller's exact Hermes session before submission and reads the original admission receipt.

## Associated tests

- [`apps/python-models/app/python_models/test_agentgraph_card_topology.py`](../../apps/python-models/app/python_models/test_agentgraph_card_topology.py)
- [`apps/python-models/app/python_models/test_main_entry_operation.py`](../../apps/python-models/app/python_models/test_main_entry_operation.py)
- [`apps/python-models/app/python_models/test_saved_card_contract.py`](../../apps/python-models/app/python_models/test_saved_card_contract.py)

## Additional implementation files

- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)
- [`apps/python-models/app/python_models/card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py)
- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`apps/python-models/app/team_operations.py`](../../apps/python-models/app/team_operations.py)
- [`client/src/components/main/MainProjectChat.tsx`](../../client/src/components/main/MainProjectChat.tsx)
- [`client/src/features/hermes/hermesTopologyProfileSync.ts`](../../client/src/features/hermes/hermesTopologyProfileSync.ts)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Saved Cards](saved-cards.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Magnetic Membership](magnetic-membership.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
