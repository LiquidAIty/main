# Card Scripts

Edits, validates and versions a Card’s Python tool recipe within its grants.

## Source

- [`apps/backend/src/routes/builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts)

  Resolves the selected executable Script tools and returns their palette fingerprint and generated authoring header.

- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)

  Transports the versioned saved Card Script source and Python-owned execution state without making backend transport fields an editor surface.

- [`apps/python-models/app/card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py)

  Exposes unsaved Script validation and generated read-only authoring headers without executing or persisting the draft.

## Associated tests

- [`apps/python-models/app/python_models/test_card_script_runtime.py`](../../apps/python-models/app/python_models/test_card_script_runtime.py)
- [`apps/python-models/app/python_models/test_idd.py`](../../apps/python-models/app/python_models/test_idd.py)
- [`apps/python-models/app/python_models/test_saved_card_contract.py`](../../apps/python-models/app/python_models/test_saved_card_contract.py)

## Additional implementation files

- [`apps/python-models/app/python_models/card_script.py`](../../apps/python-models/app/python_models/card_script.py)
- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/saved_card_operation_schema.py`](../../apps/python-models/app/saved_card_operation_schema.py)
- [`apps/python-models/app/saved_card_update.py`](../../apps/python-models/app/saved_card_update.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)
- [`client/src/features/agentbuilder/CardScriptEditor.tsx`](../../client/src/features/agentbuilder/CardScriptEditor.tsx)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Card Profiles](card-profiles.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Tool Catalog](tool-catalog.md) shares [`builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts).
- [Agent Messaging](agent-messaging.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
