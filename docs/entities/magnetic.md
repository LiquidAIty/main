# Magnetic

Defines the default orchestration Card, its prompt and saved runtime settings.

## Source

- [`apps/backend/src/decks/defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts)

  Seeds Magnetic with its saved prompt and model and leaves its specialist roster to the Project.

## Associated tests

- [`apps/backend/src/decks/deckDomainClient.spec.ts`](../../apps/backend/src/decks/deckDomainClient.spec.ts)
- [`apps/backend/src/decks/defaultProjectDeck.spec.ts`](../../apps/backend/src/decks/defaultProjectDeck.spec.ts)
- [`apps/backend/src/decks/tradingTeam.spec.ts`](../../apps/backend/src/decks/tradingTeam.spec.ts)

## Related Entities

- [Agent Messaging](agent-messaging.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Builder Card](builder-card.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Profiles](card-profiles.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
- [Card Topology](card-topology.md) shares [`defaultProjectDeck.ts`](../../apps/backend/src/decks/defaultProjectDeck.ts).
