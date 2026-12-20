# Magnetic Membership

Determines which Cards can receive assignments through enabled blue connections.

## Source

- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)

  Defines blue magentic_option membership as the exact Magnetic worker ceiling on an otherwise directly messageable wire.

- [`apps/python-models/app/builder_worker_policy.py`](../../apps/python-models/app/builder_worker_policy.py)

  Treats enabled blue membership as Builder's exact editable-worker boundary and protects the fixed Team wildcard plus every other core Card.

- [`apps/python-models/app/python_models/agentgraph_topology.py`](../../apps/python-models/app/python_models/agentgraph_topology.py)

  Derives Magnetic's saved worker membership only from enabled blue wires and preserves each worker's exact revision and Card profile.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/python-models/app/python_models/test_agentgraph_card_topology.py`](../../apps/python-models/app/python_models/test_agentgraph_card_topology.py)
- [`apps/python-models/app/python_models/test_saved_card_contract.py`](../../apps/python-models/app/python_models/test_saved_card_contract.py)

## Additional implementation files

- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`client/src/components/builder/nodes/MagenticBusNode.tsx`](../../client/src/components/builder/nodes/MagenticBusNode.tsx)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Card Topology](card-topology.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Agent Messaging](agent-messaging.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Saved Cards](saved-cards.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Card Profiles](card-profiles.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
