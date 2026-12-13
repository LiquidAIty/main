// Thin HTTP transport to the Python-owned stable Card/deck domain.
/**
 * Entity: Saved Cards
 * Relationship: This file transports exact deck reads and compare-and-set writes between TypeScript routes and the Python-owned saved Card domain.
 * Entity: Card Topology
 * Relationship: This file preserves the Python-owned Card placement and wire document unchanged while transporting a Project deck.
 * Entity: Projects
 * Relationship: Accepts exact Project and deck identities and passes only the server's boolean runtime binding alongside revision metadata.
 */

// TypeScript deliberately owns no SQL, deck aggregate, Card revision,
// relationship authority, or topology mutation in this module.
import { requestPythonRailsJson } from '../services/pythonRailsClient';
import type { DeckDocument } from '../types';

/** Stable saved identity of the Builder Card used by Main and terminal routes. */
export const BUILDER_CARD_ID = 'builder';

type DeckResponse = {
  ok?: boolean;
  projectId?: unknown;
  deck?: unknown;
  meta?: {
    hermesBound?: unknown;
    deckRevision?: unknown;
    deckSavedAt?: unknown;
  };
};

type DeckMeta = { deckRevision: string | null; deckSavedAt: string | null; hermesBound?: boolean };

function parseDeckResponse(value: unknown, projectId: string, deckId: string): { deck: DeckDocument; meta: DeckMeta } {
  const response = value && typeof value === 'object' ? value as DeckResponse : {};
  const deck = response.deck && typeof response.deck === 'object'
    ? response.deck as Record<string, unknown>
    : null;
  if (
    response.ok !== true
    || response.projectId !== projectId
    || !deck
    || deck.id !== deckId
    || typeof deck.name !== 'string'
    || !Array.isArray(deck.nodes)
    || !Array.isArray(deck.edges)
    || !Array.isArray(deck.promptTemplates)
  ) {
    throw new Error('python_deck_response_invalid');
  }
  return {
    deck: deck as unknown as DeckDocument,
    meta: {
      deckRevision:
        typeof response.meta?.deckRevision === 'string' ? response.meta.deckRevision : null,
      deckSavedAt:
        typeof response.meta?.deckSavedAt === 'string' ? response.meta.deckSavedAt : null,
      ...(typeof response.meta?.hermesBound === 'boolean' ? { hermesBound: response.meta.hermesBound } : {}),
    },
  };
}

export async function getDeckDocument(
  projectId: string,
  deckId: string,
): Promise<{
  deck: DeckDocument | null;
  meta: DeckMeta;
}> {
  try {
    const response = await requestPythonRailsJson(
      `/domain/decks/${encodeURIComponent(projectId)}/${encodeURIComponent(deckId)}`,
      { method: 'GET' },
    );
    return parseDeckResponse(response, projectId, deckId);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    if (message.includes('deck_not_found')) {
      return { deck: null, meta: { deckRevision: null, deckSavedAt: null } };
    }
    throw error;
  }
}

export async function saveDeckDocument(
  projectId: string,
  deckId: string,
  document: DeckDocument,
  options?: { expectedRevision?: string | null; removeCardId?: string },
): Promise<{
  deck: DeckDocument;
  meta: DeckMeta;
}> {
  const response = await requestPythonRailsJson(
    `/domain/decks/${encodeURIComponent(projectId)}/${encodeURIComponent(deckId)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        document,
        expectedRevision: options?.expectedRevision || null,
        ...(options?.removeCardId === undefined ? {} : { removeCardId: options.removeCardId }),
      }),
    },
  );
  return parseDeckResponse(response, projectId, deckId);
}
