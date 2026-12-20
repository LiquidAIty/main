# IDD

Defines the Input Data Dictionary for Card templates, editor fields, model choices and runtime options.

## OpenAI choices

The [options route](../../apps/backend/src/routes/cardOptions.routes.ts) returns the permitted authentication method. [Card Profiles](card-profiles.md) obtains model and reasoning capabilities from Hermes. With an explicit key, the editor intersects the API catalog with the authenticated Hermes options. A rejected key leaves the model list unavailable. Switching to another provider restores its own catalog.

## Source

- [`apps/backend/src/llm/modelCatalog.ts`](../../apps/backend/src/llm/modelCatalog.ts)

  Reads the public provider model catalogs for the Card editor without exposing provider credentials.

- [`apps/backend/src/llm/models.config.ts`](../../apps/backend/src/llm/models.config.ts)

  Defines the provider and model option transport used by the IDD-backed Card editor.

- [`apps/backend/src/routes/builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts)

  Loads the IDD editor, tool selections and script runtime only for the authorized canonical Project when a Project is selected.

## Associated tests

- [`apps/backend/src/llm/modelCatalog.spec.ts`](../../apps/backend/src/llm/modelCatalog.spec.ts)
- [`apps/backend/src/routes/cardOptions.routes.spec.ts`](../../apps/backend/src/routes/cardOptions.routes.spec.ts)
- [`apps/python-models/app/python_models/test_idd.py`](../../apps/python-models/app/python_models/test_idd.py)

## Additional implementation files

- [`apps/backend/src/routes/cardOptions.routes.ts`](../../apps/backend/src/routes/cardOptions.routes.ts)
- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)
- [`apps/python-models/app/card_domain_routes.py`](../../apps/python-models/app/card_domain_routes.py)
- [`apps/python-models/app/python_models/idd.py`](../../apps/python-models/app/python_models/idd.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)

## Related Entities

- [Tool Catalog](tool-catalog.md) shares [`builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts).
- [Saved Cards](saved-cards.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [Card Scripts](card-scripts.md) shares [`builderIdd.routes.ts`](../../apps/backend/src/routes/builderIdd.routes.ts).
- [Authentication](authentication.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
