/**
 * Entity: Projects
 * Relationship: This file exposes Project list, create, and delete routes while preserving exact owner scope and explicit partial-state failures.
 *
 * Entity: Saved Cards
 * Relationship: Persists the selected server-owned starter or Trading Team and checks its exact revision readback, including recovery after a lost response.
 * Entity: Card Topology
 * Relationship: This file persists the source-default Card positions and wires as part of the newly created Project deck.
 * Entity: Authentication
 * Relationship: This file requires an authenticated owner for Project listing, creation, and deletion and scopes each operation to that owner.
 */

import { Router } from 'express';
import { pool } from '../db/pool';
import { getDeckDocument, saveDeckDocument } from '../decks/deckDomainClient';
import { createTradingTeamDeck } from '../decks/tradingTeam';
import {
  createDefaultProjectDeck,
  DEFAULT_PROJECT_DECK_ID,
  isDefaultProjectDeckReadback,
} from '../decks/defaultProjectDeck';
import {
  createProject,
  discardFreshProject,
  listOwnedProjects,
} from '../services/projectStore';
import { authenticatedUserId, requireOwnedProject } from './projectAccess';

const router = Router();
router.get('/', async (req, res) => {
  try {
    const ownerUserId = authenticatedUserId(req);
    if (!ownerUserId) {
      return res.status(401).json({ ok: false, error: 'project owner session required' });
    }
    const projects = await listOwnedProjects(ownerUserId);
    return res.json({ ok: true, projects });
  } catch (err: any) {
    return res.status(500).json({ ok: false, error: err?.message || 'failed to list projects' });
  }
});

router.post('/', async (req, res) => {
  const { name, code, template = 'core' } = req.body || {};
  if (!name || typeof name !== 'string') {
    return res.status(400).json({ ok: false, error: 'name is required' });
  }
  if ((template !== 'core' && template !== 'trading')
    || (template === 'trading' && Object.keys(req.body).some(key => !['name', 'code', 'template'].includes(key)))) {
    return res.status(400).json({ ok: false, error: 'Invalid Project template or unexpected template data.' });
  }
  try {
    const ownerUserId = authenticatedUserId(req);
    if (!ownerUserId) {
      return res.status(401).json({ ok: false, error: 'project owner session required' });
    }
    // Keep one independent seed for this attempt, including its exact wire IDs.
    const expected = template === 'trading' ? createTradingTeamDeck() : createDefaultProjectDeck();
    const project = await createProject(
      name,
      typeof code === 'string' ? code : null,
      ownerUserId,
    );
    let initialized: Awaited<ReturnType<typeof saveDeckDocument>>;
    try {
      initialized = await saveDeckDocument(
        project.id,
        DEFAULT_PROJECT_DECK_ID,
        expected,
        { expectedRevision: null },
      );
      if (!initialized.meta.deckRevision
        || !isDefaultProjectDeckReadback(initialized.deck, expected)) {
        throw new Error('default_project_deck_readback_invalid');
      }
    } catch (error) {
      let recovered: Awaited<ReturnType<typeof getDeckDocument>>;
      try {
        recovered = await getDeckDocument(project.id, DEFAULT_PROJECT_DECK_ID);
      } catch (readbackError) {
        throw new Error('project_initialization_outcome_unknown', {
          cause: readbackError,
        });
      }
      if (recovered.deck) {
        if (!recovered.meta.deckRevision
          || !isDefaultProjectDeckReadback(recovered.deck, expected)) {
          throw new Error('default_project_deck_readback_invalid', {
            cause: error,
          });
        }
        initialized = {
          deck: recovered.deck,
          meta: recovered.meta,
        };
      } else {
        try {
          await discardFreshProject(project.id, ownerUserId);
        } catch (compensationError) {
          console.error('[PROJECT_CREATE] compensation failed', {
            projectId: project.id,
            errorClass: compensationError instanceof Error
              ? compensationError.constructor.name
              : 'UnknownError',
          });
          throw new Error('project_initialization_compensation_failed', {
            cause: error,
          });
        }
        throw error;
      }
    }
    return res.json({
      ok: true,
      project,
      projectId: project.id,
      ...(template === 'trading' ? { template } : {}),
      deck: initialized.deck,
      meta: initialized.meta,
    });
  } catch (err: any) {
    return res.status(500).json({ ok: false, error: err?.message || 'failed to create project' });
  }
});

router.delete('/:projectId', async (req, res) => {
  const projectId = req.params.projectId;
  let client: Awaited<ReturnType<typeof pool.connect>> | null = null;
  try {
    const access = await requireOwnedProject(req, res, projectId);
    if (!access) return;
    client = await pool.connect();
    await client.query('BEGIN');
    const owned = await client.query(
      'SELECT id FROM ag_catalog.projects WHERE id=$1 AND owner_user_id=$2 FOR UPDATE',
      [access.projectId, access.ownerUserId],
    );
    if (!owned.rowCount) {
      await client.query('ROLLBACK');
      return res.status(404).json({ ok: false, error: 'project_not_found' });
    }
    // Delete this Project's dependent rows in one transaction. Other Projects'
    // Card presences, revisions and Hermes profiles are not deletion targets.
    // A cross-Project revision reference still refuses the whole transaction.
    await client.query(
      'DELETE FROM ag_catalog.run_artifacts WHERE producing_run_id IN '
      + '(SELECT run_id FROM ag_catalog.agent_runs WHERE project_id=$1)', [access.projectId],
    );
    await client.query('DELETE FROM ag_catalog.agent_runs WHERE project_id=$1', [access.projectId]);
    await client.query('DELETE FROM ag_catalog.deck_card_memberships WHERE project_id=$1', [access.projectId]);
    await client.query('UPDATE ag_catalog.agent_cards SET current_revision_id=NULL WHERE project_id=$1', [access.projectId]);
    await client.query('DELETE FROM ag_catalog.agent_card_revisions WHERE project_id=$1', [access.projectId]);
    await client.query('DELETE FROM ag_catalog.agent_cards WHERE project_id=$1', [access.projectId]);
    await client.query('DELETE FROM ag_catalog.deck_legacy_snapshots WHERE project_id=$1', [access.projectId]);
    await client.query('DELETE FROM ag_catalog.agent_decks WHERE project_id=$1', [access.projectId]);
    const result = await client.query(
      'DELETE FROM ag_catalog.projects WHERE id = $1 AND owner_user_id = $2 RETURNING id',
      [access.projectId, access.ownerUserId],
    );

    if (result.rowCount === 0) {
      await client.query('ROLLBACK');
      return res.status(404).json({ ok: false, error: 'project_not_found' });
    }

    await client.query('COMMIT');
    return res.json({ ok: true, deleted: access.projectId });
  } catch (err: any) {
    await client?.query('ROLLBACK').catch(() => undefined);
    if (String(err?.code || '') === '23503') {
      return res.status(409).json({ ok: false, error: 'project_contains_retained_data' });
    }
    return res.status(500).json({ ok: false, error: err?.message || 'failed to delete project' });
  } finally {
    client?.release();
  }
});

export default router;
