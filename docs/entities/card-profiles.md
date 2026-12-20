# Card Profiles

Binds Cards to Hermes profiles and manages saved model, reasoning, subagent, skill and tool selections.

## Provider selection

Open the Card’s Runtime settings. Choose OpenAI, then choose a model and a supported reasoning level. If the Card has a separate delegated model, select it from the same provider. The [editor](../../client/src/components/CardEditor.tsx) saves the choices through the [profile client](../../client/src/features/hermes/hermesProfileClient.ts) and the existing [saved Card revision](saved-cards.md).

My Account uses the local Hermes ChatGPT sign-in. API Key uses the application credential described under [Credentials](account-credentials.md). If authentication changes, confirm an available model on that Card. A disconnected account does not switch providers automatically. A running session can retain an earlier model until Hermes accepts a session switch or starts a fresh session.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Binds every source-default Card to its stable runtime mode, profile, provider, parent model, and subagent model selection.

- [`apps/backend/src/services/projectCardAuthority.ts`](../../apps/backend/src/services/projectCardAuthority.ts)

  Requires the verified Hermes installation for the requested deck before resolving enabled saved Card identities.

- [`apps/backend/src/services/projectStore.ts`](../../apps/backend/src/services/projectStore.ts)

  Checks the exact runtime Project and deck owner for a profile while allowing independent installations to reuse logical Card names.

## Associated tests

- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/llm/models.config.spec.ts`](../../apps/backend/src/llm/models.config.spec.ts)
- [`apps/backend/src/services/projectStore.spec.ts`](../../apps/backend/src/services/projectStore.spec.ts)

## Additional implementation files

- [`apps/backend/src/types/index.ts`](../../apps/backend/src/types/index.ts)
- [`apps/python-models/app/mcp_auth.py`](../../apps/python-models/app/mcp_auth.py)
- [`apps/python-models/app/mcp_transport.py`](../../apps/python-models/app/mcp_transport.py)
- [`apps/python-models/app/python_models/card_configuration_contracts.py`](../../apps/python-models/app/python_models/card_configuration_contracts.py)
- [`apps/python-models/app/python_models/saved_card_contract.py`](../../apps/python-models/app/python_models/saved_card_contract.py)
- [`apps/python-models/app/python_models/saved_cards.py`](../../apps/python-models/app/python_models/saved_cards.py)
- [`apps/python-models/app/saved_card_create.py`](../../apps/python-models/app/saved_card_create.py)
- [`apps/python-models/app/saved_card_operation_schema.py`](../../apps/python-models/app/saved_card_operation_schema.py)
- [`apps/python-models/app/saved_card_operation_validation.py`](../../apps/python-models/app/saved_card_operation_validation.py)
- [`apps/python-models/app/saved_card_update.py`](../../apps/python-models/app/saved_card_update.py)
- [`client/src/components/CardEditor.tsx`](../../client/src/components/CardEditor.tsx)
- [`client/src/components/HermesMediaModel.tsx`](../../client/src/components/HermesMediaModel.tsx)
- [`client/src/features/agentbuilder/deck/deckDocument.ts`](../../client/src/features/agentbuilder/deck/deckDocument.ts)
- [`client/src/features/hermes/hermesProfileClient.ts`](../../client/src/features/hermes/hermesProfileClient.ts)
- [`client/src/types/agentgraph.ts`](../../client/src/types/agentgraph.ts)

## Related Entities

- [Saved Cards](saved-cards.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Tool Catalog](tool-catalog.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Scripts](card-scripts.md) shares [`index.ts`](../../apps/backend/src/types/index.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
