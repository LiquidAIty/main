/**
 * Entity: Saved Cards
 * Relationship: This file verifies the TypeScript deck transport preserves stable saved Card identity, exact Python readback, not-found semantics, and compare-and-set revision writes.
 * Entity: Card Topology
 * Relationship: This file verifies the complete Python-owned deck document, including its nodes and edges, crosses the transport without TypeScript reconstruction.
 * Entity: Projects
 * Relationship: Verifies that a response for a different owner-scoped Project or deck cannot become an accepted load or save.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

const requestPythonRailsJson = vi.hoisted(() => vi.fn());

vi.mock('../services/pythonRailsClient', () => ({ requestPythonRailsJson }));

import { DEFAULT_PROJECT_DECK_ID } from './defaultProjectDeck';
import { getDeckDocument, saveDeckDocument } from './deckDomainClient';
import { projectCardAuthority } from '../services/projectCardAuthority';

const deck = {
  id: DEFAULT_PROJECT_DECK_ID,
  name: 'Agent Builder',
  nodes: [],
  edges: [],
  promptTemplates: [],
  version: 1,
};

describe('thin Deck transport boundary', () => {
  it('carries one explicit removal target alongside the revision without rewriting the document', async () => {
    requestPythonRailsJson.mockResolvedValue({ ok: true, projectId: 'project-one', deck, meta: { deckRevision: 'next' } });
    await saveDeckDocument('project-one', deck.id, deck,
      { expectedRevision: 'before', removeCardId: 'card_worldsignals_agent' });
    expect(JSON.parse(requestPythonRailsJson.mock.calls[0][1].body)).toEqual({
      document: deck, expectedRevision: 'before', removeCardId: 'card_worldsignals_agent',
    });
  });
  beforeEach(() => {
    requestPythonRailsJson.mockReset();
  });

  it('keeps the existing Agent Builder Deck identity', () => {
    expect(DEFAULT_PROJECT_DECK_ID).toBe('deck_builder');
  });

  it('reads the exact encoded Deck from Python rails', async () => {
    const encodedDeck = { ...deck, id: 'deck builder' };
    requestPythonRailsJson.mockResolvedValue({
      ok: true,
      projectId: 'project / one',
      deck: encodedDeck,
      meta: { deckRevision: 'revision-one', deckSavedAt: '2026-10-09T00:00:00Z' },
    });

    await expect(getDeckDocument('project / one', 'deck builder')).resolves.toEqual({
      deck: encodedDeck,
      meta: { deckRevision: 'revision-one', deckSavedAt: '2026-10-09T00:00:00Z' },
    });
    expect(requestPythonRailsJson).toHaveBeenCalledWith(
      '/domain/decks/project%20%2F%20one/deck%20builder',
      { method: 'GET' },
    );
  });

  it.each([
    [true, true], [false, false], ['true', undefined], [1, undefined], [null, undefined],
  ])('accepts only explicit boolean runtime binding from Python rails (%s)', async (hermesBound, expected) => {
    requestPythonRailsJson.mockResolvedValue({
      ok: true, projectId: 'project-one', deck: { ...deck, hermesBound: true },
      meta: { deckRevision: 'revision-one', hermesBound, ownerUserId: 'never-forward' },
    });
    const result = await getDeckDocument('project-one', deck.id);
    expect(result.meta.hermesBound).toBe(expected);
    expect(result.meta).not.toHaveProperty('ownerUserId');
  });

  it.each([
    { projectId: 'project-two', deck },
    { projectId: undefined, deck },
    { projectId: 'project-one', deck: { ...deck, id: 'wrong-deck' } },
  ])('does not relabel an unmatched response with the requesting Project', async reply => {
    requestPythonRailsJson.mockResolvedValue({ ok: true, ...reply, meta: { deckRevision: 'otherwise-valid' } });
    await expect(getDeckDocument('project-one', deck.id)).rejects.toThrow('python_deck_response_invalid');
    await expect(saveDeckDocument('project-one', deck.id, deck, { expectedRevision: 'before' }))
      .rejects.toThrow('python_deck_response_invalid');
  });

  it('does not reuse Main authority after the installed Project changes', async () => {
    const main = {id: 'main-card', _cardRevisionId: 'revision', title: 'Main', enabled: true,
      runtime: {kind: 'hermes', mode: 'main', profile: 'main'}};
    const saved = {...deck, nodes: [main], hermesBound: true};
    requestPythonRailsJson.mockImplementation(async (path: string) => {
      const projectId = path.split('/')[3];
      return {ok: true, projectId, deck: saved, meta: {deckRevision:'saved', hermesBound: projectId === 'alpha'}};
    });
    const bound = await projectCardAuthority('alpha', deck.id);
    expect(bound.main.profile).toBe('main');
    await expect(projectCardAuthority('beta', deck.id)).rejects.toThrow('active_project_binding_required');
    requestPythonRailsJson.mockResolvedValue({ok: true, projectId: 'alpha', deck: saved, meta: {deckRevision:'saved'}});
    await expect(projectCardAuthority('alpha', deck.id)).rejects.toThrow('active_project_binding_required');
  });

  it('returns an absent Deck only for the exact Python not-found result', async () => {
    requestPythonRailsJson.mockRejectedValue(new Error('deck_not_found'));

    await expect(getDeckDocument('project-one', DEFAULT_PROJECT_DECK_ID)).resolves.toEqual({
      deck: null,
      meta: { deckRevision: null, deckSavedAt: null },
    });
  });

  it('writes one exact Deck document and expected revision to Python rails', async () => {
    requestPythonRailsJson.mockResolvedValue({
      ok: true,
      projectId: 'project-one',
      deck,
      meta: { deckRevision: 'revision-two', deckSavedAt: '2026-10-09T00:01:00Z' },
    });

    await expect(saveDeckDocument(
      'project-one',
      DEFAULT_PROJECT_DECK_ID,
      deck,
      { expectedRevision: 'revision-one' },
    )).resolves.toEqual({
      deck,
      meta: { deckRevision: 'revision-two', deckSavedAt: '2026-10-09T00:01:00Z' },
    });
    expect(requestPythonRailsJson).toHaveBeenCalledWith(
      `/domain/decks/project-one/${DEFAULT_PROJECT_DECK_ID}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ document: deck, expectedRevision: 'revision-one' }),
      },
    );
  });
});
