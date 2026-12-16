/**
 * Entity: Projects
 * Relationship: This file verifies owner-scoped Project identity creation and compensation never derive fresh state from another Project's Card revisions.
 *
 * Entity: Saved Cards
 * Relationship: This file verifies exact owner-scoped Card listing and attachment preserve profile uniqueness and Project-local membership authority.

 * Entity: Card Topology
 * Relationship: This file verifies attaching a saved Card creates only the requested Project-local membership and position without inventing a revision or wire.

 * Entity: Card Profiles
 * Relationship: Checks exact owner and deck scope for runtime profile access and serialization before Card attachment.

 * Entity: Authentication
 * Relationship: This file verifies Project creation, compensation, and reusable Card selection remain scoped to the exact owner identity.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Request, Response } from 'express';
import { authorizeCardProject, requireOwnedProject } from '../routes/projectAccess';

const db = vi.hoisted(() => ({
  query: vi.fn(),
  connect: vi.fn(),
}));

vi.mock('../db/pool', () => ({ pool: db }));

import {
  assertCardProfileOwner,
  attachSavedCardToProject,
  createProject,
  discardFreshProject,
  listSavedCardsForProject,
} from './projectStore';
import { DEFAULT_PROJECT_DECK } from '../decks/defaultProjectDeck';

describe('projectStore saved Card membership', () => {
  beforeEach(() => {
    db.query.mockReset();
    db.connect.mockReset();
  });

  it('binds a shared Project code to the authenticated owner and passes only the canonical ID downstream', async () => {
    const alice = { userId: 'alice', body: { userId: 'bob' } } as unknown as Request;
    const bob = { userId: 'bob' } as unknown as Request;
    const res = { status: vi.fn().mockReturnThis(), json: vi.fn() } as unknown as Response;
    const row = { id: 'alice-one', owner_user_id: 'alice', code: 'desk', name: 'A' };
    db.query.mockResolvedValueOnce({ rows: [row] }).mockResolvedValueOnce({ rows: [row] })
      .mockResolvedValueOnce({ rows: [{ ...row, id: 'bob-one', owner_user_id: 'bob' }] });
    await expect(authorizeCardProject(alice, 'desk')).resolves.toBe('alice-one');
    await expect(requireOwnedProject(alice, res, 'desk')).resolves.toEqual({ownerUserId: 'alice', projectId: 'alice-one'});
    await expect(authorizeCardProject(bob, 'desk')).resolves.toBe('bob-one');
    expect(db.query.mock.calls.map(call => call[1])).toEqual([['desk','alice'], ['desk','alice'], ['desk','bob']]);
    for (const [sql] of db.query.mock.calls) expect(sql).toContain('owner_user_id = $2');
    db.query.mockResolvedValue({ rows: [row] });
    await expect(authorizeCardProject(bob, 'desk')).resolves.toBeNull();
    await expect(requireOwnedProject(bob, res, 'desk')).resolves.toBeNull();
    expect(res.status).toHaveBeenCalledWith(404);
    await expect(authorizeCardProject({} as Request, 'desk')).resolves.toBeNull();
    expect(db.query).toHaveBeenCalledTimes(5);
  });

  it('creates only the owner-scoped Project identity without scanning or copying another Project', async () => {
    const statements: Array<{ sql: string; params: unknown[] | undefined }> = [];
    const client = {
      query: vi.fn(async (sql: string, params?: unknown[]) => {
        statements.push({ sql, params });
        if (sql.includes('INSERT INTO ag_catalog.projects')) {
          return {
            rows: [{
              id: 'project-new',
              name: 'New Project',
              code: 'new-project',
              status: 'active',
              project_type: 'agent',
            }],
          };
        }
        return { rows: [], rowCount: 1 };
      }),
      release: vi.fn(),
    };
    db.connect.mockResolvedValue(client);

    await createProject('New Project', 'new-project', 'owner-one');

    expect(statements).toHaveLength(3);
    expect(statements.map(({ sql }) => sql)).toEqual([
      'BEGIN',
      expect.stringContaining('INSERT INTO ag_catalog.projects'),
      'COMMIT',
    ]);
    expect(statements.some(({ sql }) => sql.includes('agent_cards'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('agent_card_revisions'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('agent_decks'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('deck_card_memberships'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('pg_advisory_xact_lock'))).toBe(false);
    expect(client.query).toHaveBeenCalledWith('COMMIT');
  });

  it('keeps Main and Builder separate and connects Team only through Builder', () => {
    expect(DEFAULT_PROJECT_DECK.nodes.find((card) => card.id === 'card_main_chat')?.runtime.profile)
      .toBe('main');
    expect(DEFAULT_PROJECT_DECK.nodes.find((card) => card.id === 'builder')?.runtime.profile)
      .toBe('builder');
    expect(DEFAULT_PROJECT_DECK.edges.filter((edge) => edge.edgeType === 'flow')).toEqual([
      { id: 'edge_main_chat_agent_builder', source: 'card_main_chat', target: 'builder', edgeType: 'flow' },
      { id: 'edge_builder_team', source: 'builder', sourceHandle: 'card-control', target: 'card_team', edgeType: 'flow' },
    ]);
    expect(DEFAULT_PROJECT_DECK.edges.filter(edge =>
      edge.source === 'card_team' || edge.target === 'card_team')).toHaveLength(1);
  });

  it('attaches one saved Card by exact revision without creating a Card revision', async () => {
    const statements: Array<{ sql: string; params: unknown[] | undefined }> = [];
    const client = {
      query: vi.fn(async (sql: string, params?: unknown[]) => {
        statements.push({ sql, params });
        if (sql.includes('FROM ag_catalog.agent_card_revisions')
          && sql.includes('revision_id=$1')) {
          return { rows: [{ runtime_profile: 'research' }] };
        }
        if (sql.includes('FOR SHARE OF source_card')) {
          return {
            rows: [{
              card_id: 'card-research',
              current_revision_id: 'revision-existing',
              runtime_profile: 'research',
            }],
          };
        }
        if (sql.includes('SELECT deck.revision')) return { rows: [{ revision: 'deck-before' }] };
        if (sql.includes('FROM ag_catalog.deck_card_memberships AS membership')) {
          return { rows: [] };
        }
        if (sql.includes('SELECT current_revision_id')
          && sql.includes('FROM ag_catalog.agent_cards')) {
          return { rows: [] };
        }
        if (sql.includes('COALESCE(MAX(ordinal)')) return { rows: [{ ordinal: 6 }] };
        return { rows: [], rowCount: 1 };
      }),
      release: vi.fn(),
    };
    db.connect.mockResolvedValue(client);

    await attachSavedCardToProject('project-one', 'deck_builder', 'owner-one', {
      cardId: 'card-research',
      cardRevisionId: 'revision-existing',
      expectedDeckRevision: 'deck-before',
      position: { x: 700, y: 40 },
    });

    const cardWrite = statements.find(({ sql }) => sql.includes('INSERT INTO ag_catalog.agent_cards'));
    expect(cardWrite?.params).toEqual([
      'project-one',
      'deck_builder',
      'card-research',
      'revision-existing',
    ]);
    expect(cardWrite?.sql).toContain('ON CONFLICT (project_id, deck_id, card_id) DO UPDATE');
    expect(statements.some(({ sql }) => sql.includes('INSERT INTO ag_catalog.agent_card_revisions'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('INSERT INTO ag_catalog.deck_card_memberships'))).toBe(true);
    expect(statements.some(({ sql }) => sql.includes('UPDATE ag_catalog.agent_decks'))).toBe(false);
    const lockIndex = statements.findIndex(({ sql }) => sql.includes('pg_advisory_xact_lock'));
    const sourceReadIndex = statements.findIndex(({ sql }) => sql.includes('FOR SHARE OF source_card'));
    expect(lockIndex).toBeGreaterThan(-1);
    expect(lockIndex).toBeLessThan(sourceReadIndex);
    expect(statements[lockIndex]?.params).toEqual(['card-profile:research']);
    const requestedRevisionRead = statements.find(({ sql }) => (
      sql.includes('revision.revision_id=$1') && sql.includes('source_project.owner_user_id=$3')
    ));
    expect(requestedRevisionRead?.params).toEqual([
      'revision-existing',
      'card-research',
      'owner-one',
      'hermes',
    ]);
    const canonicalRead = statements.find(({ sql }) => sql.includes('FOR SHARE OF source_card'));
    expect(canonicalRead?.sql).not.toContain('ANY(');
    expect(canonicalRead?.params).toEqual(['owner-one', 'research']);
    expect(client.query).toHaveBeenCalledWith('COMMIT');
  });

  it('lists only saved Cards currently owned by the authenticated user', async () => {
    db.query.mockResolvedValue({ rows: [] });

    await listSavedCardsForProject('project-one', 'deck_builder', 'owner-one');

    expect(db.query).toHaveBeenCalledTimes(1);
    const [sql, params] = db.query.mock.calls[0] as [string, unknown[]];
    expect(sql).toContain('source_project.owner_user_id=$3');
    expect(sql).not.toContain('ANY(');
    expect(params).toEqual(['project-one', 'deck_builder', 'owner-one']);
  });

  it('accepts a stable Card profile only when exactly one saved owner matches', async () => {
    db.query.mockResolvedValue({ rows: [{ owner_user_id: 'owner-one' }] });

    await expect(assertCardProfileOwner('Builder', 'owner-one', 'project-one', 'deck_builder')).resolves.toBeUndefined();

    const [sql, params] = db.query.mock.calls[0] as [string, unknown[]];
    expect(sql).toContain('SELECT DISTINCT project.owner_user_id');
    expect(sql).toContain('revision.runtime_kind=$2');
    expect(sql).toContain('card.project_id=$3');
    expect(sql).toContain('card.deck_id=$4');
    expect(params).toEqual(['builder', 'hermes', 'project-one', 'deck_builder']);
  });

  it('fails closed when one stable Card profile is referenced by multiple owners', async () => {
    db.query.mockResolvedValue({
      rows: [{ owner_user_id: 'owner-one' }, { owner_user_id: 'owner-two' }],
    });

    await expect(assertCardProfileOwner('builder', 'owner-one', 'project-one', 'deck_builder'))
      .rejects.toThrow('card_profile_owner_conflict');
  });

  it('rejects missing owner scope before lookup and never accepts another owner', async () => {
    await expect(assertCardProfileOwner('main', 'alice', '', 'deck_builder')).rejects.toThrow('card_profile_owner_required');
    await expect(assertCardProfileOwner('main', 'alice', 'alpha', '')).rejects.toThrow('card_profile_owner_required');
    expect(db.query).not.toHaveBeenCalled();
    db.query.mockResolvedValue({ rows: [{ owner_user_id: 'bob' }] });
    await expect(assertCardProfileOwner('main', 'alice', 'alpha', 'deck_builder')).rejects.toThrow('card_profile_owner_conflict');
  });

  it('verifies Project ownership before compensating child rows', async () => {
    const statements: Array<{ sql: string; params: unknown[] | undefined }> = [];
    const client = {
      query: vi.fn(async (sql: string, params?: unknown[]) => {
        statements.push({ sql, params });
        if (sql.includes('FROM ag_catalog.projects') && sql.includes('FOR UPDATE')) {
          return { rows: [] };
        }
        return { rows: [], rowCount: 1 };
      }),
      release: vi.fn(),
    };
    db.connect.mockResolvedValue(client);

    await expect(discardFreshProject('project-other', 'owner-one'))
      .rejects.toThrow('project_not_found');

    expect(statements.some(({ sql }) => sql.includes('deck_card_memberships'))).toBe(false);
    expect(statements.some(({ sql }) => sql.includes('DELETE FROM ag_catalog.agent_cards'))).toBe(false);
    expect(statements.some(({ sql }) => sql === 'ROLLBACK')).toBe(true);
    expect(client.release).toHaveBeenCalledTimes(1);
  });

});
