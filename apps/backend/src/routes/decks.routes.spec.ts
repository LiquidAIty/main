// Entity: Credentials
// Relationship: Verifies the save route rejects a new API model without an explicit key and restricts account use to the local owner.
/**
 * Entity: Saved Cards
 * Relationship: This file verifies authorized saved Card deck loads and compare-and-set saves preserve exact Python-owned readback.
 * Entity: Projects
 * Relationship: This file verifies deck routes use and return the canonical owned Project identity instead of a supplied alias.
 * Entity: Authentication
 * Relationship: This file verifies each deck request is scoped through the owner-authorized Project boundary.
 */

import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import express from 'express';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  attachSavedCardToProject: vi.fn(),
  discardFreshMembership: vi.fn(),
  getDeckDocument: vi.fn(),
  listSavedCardsForProject: vi.fn(),
  requireOwnedProject: vi.fn(),
  saveDeckDocument: vi.fn(),
}));

vi.mock('../decks/deckDomainClient', () => ({
  getDeckDocument: mocks.getDeckDocument,
  saveDeckDocument: mocks.saveDeckDocument,
}));
vi.mock('../services/projectStore', () => ({
  attachSavedCardToProject: mocks.attachSavedCardToProject,
  discardFreshMembership: mocks.discardFreshMembership,
  listSavedCardsForProject: mocks.listSavedCardsForProject,
}));
vi.mock('./projectAccess', () => ({
  requireOwnedProject: mocks.requireOwnedProject,
}));

vi.mock('../config/env',()=>({cardOpenAIMode:()=> 'unavailable'}));
import router from './decks.routes';

async function request(path: string, init?: RequestInit): Promise<Response> {
  const app = express();
  app.use(express.json());
  app.use('/api/projects', router);
  const server = await new Promise<Server>((resolve) => {
    const listening = app.listen(0, '127.0.0.1', () => resolve(listening));
  });
  try {
    const address = server.address() as AddressInfo;
    return await fetch(`http://127.0.0.1:${address.port}${path}`, init);
  } finally {
    await new Promise<void>((resolve, reject) => server.close(
      error => error ? reject(error) : resolve(),
    ));
  }
}

describe('deck route identity contract', () => {
  beforeEach(() => {
    mocks.requireOwnedProject.mockResolvedValue({
      ownerUserId: 'owner-one',
      projectId: 'project-canonical',
    });
    mocks.getDeckDocument.mockResolvedValue({
      deck: {
        id: 'deck_builder',
        name: 'Builder',
        nodes: [],
        edges: [],
        promptTemplates: [],
      },
      meta: { deckRevision: 'revision-one', deckSavedAt: '2026-10-16T00:00:00Z' },
    });
  });

  afterEach(() => {
    vi.resetAllMocks();
    vi.unstubAllEnvs();
  });

  it('does not expose a per-Card MCP credential issuing endpoint', async () => {
    const response = await request('/api/projects/project-alias/decks/deck_builder/cards/research-card/app-tools', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expectedCardRevisionId: 'saved-revision' }),
    });
    expect(response.status).toBe(404);
    expect(await response.text()).not.toContain('bearerToken');
    expect(mocks.getDeckDocument).not.toHaveBeenCalled();
    expect(mocks.saveDeckDocument).not.toHaveBeenCalled();
  });

  it('requires authentication and Project ownership before loading a Card', async () => {
    mocks.requireOwnedProject.mockImplementation(async (_req, res) => {
      res.status(401).json({ ok: false, error: 'project_owner_session_required' });
      return null;
    });
    expect((await request('/api/projects/project-alias/decks/deck_builder')).status).toBe(401);
    expect(mocks.getDeckDocument).not.toHaveBeenCalled();
  });

  it('returns the canonical authorized Project identity with a deck load', async () => {
    const response = await request('/api/projects/project-alias/decks/deck_builder');

    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({
      ok: true,
      projectId: 'project-canonical',
      deck: { id: 'deck_builder' },
      meta: { deckRevision: 'revision-one' },
    });
    expect(mocks.getDeckDocument).toHaveBeenCalledWith(
      'project-canonical',
      'deck_builder',
    );
  });

  it.each([
    { accessMode: 'chatgpt-account' },
    { subagentModel: { accessMode: 'chatgpt-account' } },
  ])('rejects a private account selection without the local owner session', async runtimeOptions => {
    const document = { id: 'deck_builder', nodes: [{ id: 'agent', runtimeOptions }], edges: [] };
    const response = await request('/api/projects/project-alias/decks/deck_builder', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ document, expectedRevision: 'before', allowCodexAccount: true }),
    });
    expect(response.status).toBe(403);
    expect(mocks.saveDeckDocument).not.toHaveBeenCalled();
  });

  it('rejects a new API selection if an application credential is missing', async () => {
    const response = await request('/api/projects/alias/decks/deck_builder', {method:'PUT',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({document:{nodes:[{id:'one',runtimeOptions:{provider:'openai',accessMode:'openai-api',modelKey:'m'}}]}})});
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ok:false,error:'openai_credentials_changed'});
  });

  it('forwards an explicit deletion only under the authorized Project identity', async () => {
    const document = { id: 'deck_builder', name: 'Builder', nodes: [], edges: [], promptTemplates: [] };
    mocks.saveDeckDocument.mockResolvedValue({ deck: document, meta: { deckRevision: 'next' } });
    const response = await request('/api/projects/project-alias/decks/deck_builder', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ document, expectedRevision: 'before', removeCardId: 'card_worldsignals_agent' }),
    });
    expect(response.status).toBe(200);
    expect(mocks.saveDeckDocument).toHaveBeenCalledWith('project-canonical', 'deck_builder', document,
      { expectedRevision: 'before', removeCardId: 'card_worldsignals_agent' });
  });

  it('returns the same canonical identity with a successful compare-and-swap save', async () => {
    mocks.saveDeckDocument.mockResolvedValue({
      deck: {
        id: 'deck_builder',
        name: 'Builder',
        nodes: [],
        edges: [],
        promptTemplates: [],
      },
      meta: { deckRevision: 'revision-two', deckSavedAt: '2026-10-16T00:00:01Z' },
    });

    const document = {
      id: 'deck_builder',
      name: 'Builder',
      nodes: [],
      edges: [],
      promptTemplates: [],
    };
    const response = await request(
      '/api/projects/project-alias/decks/deck_builder',
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ document, expectedRevision: 'revision-one' }),
      },
    );

    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({
      ok: true,
      projectId: 'project-canonical',
      deck: { id: 'deck_builder' },
      meta: { deckRevision: 'revision-two' },
    });
    expect(mocks.saveDeckDocument).toHaveBeenCalledWith(
      'project-canonical',
      'deck_builder',
      document,
      { expectedRevision: 'revision-one' },
    );
  });

});
