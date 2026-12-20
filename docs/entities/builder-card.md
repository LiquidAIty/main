# Builder Card

Configures Builder’s terminal, repository access and authority to create and wire workers.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Binds the saved Builder Card's construction prompt asset to its profile, tools, skills, and model.

- [`apps/backend/src/routes/codeGraphRead.routes.ts`](../../apps/backend/src/routes/codeGraphRead.routes.ts)

  Fixes browser CodeGraph authority to the persisted Builder Card and deck rather than accepting a caller-selected Card.

- [`apps/python-models/app/builder_worker_policy.py`](../../apps/python-models/app/builder_worker_policy.py)

  Restricts authenticated Builder writes to new ordinary workers and existing non-core blue workers while preserving every system Card.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/routes/codeGraphRead.routes.spec.ts`](../../apps/backend/src/routes/codeGraphRead.routes.spec.ts)
- [`apps/python-models/app/python_models/test_builder_worker_policy.py`](../../apps/python-models/app/python_models/test_builder_worker_policy.py)

## Additional implementation files

- [`apps/python-models/app/python_models/codegraph_reference_reads.py`](../../apps/python-models/app/python_models/codegraph_reference_reads.py)
- [`apps/python-models/app/python_models/codegraph_repository.py`](../../apps/python-models/app/python_models/codegraph_repository.py)
- [`apps/python-models/app/saved_canvas_tools.py`](../../apps/python-models/app/saved_canvas_tools.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`apps/python-models/app/saved_card_update.py`](../../apps/python-models/app/saved_card_update.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)
- [`client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx`](../../client/src/features/agentbuilder/console/MainBuilderSplitPanel.tsx)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Tool Catalog](tool-catalog.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
