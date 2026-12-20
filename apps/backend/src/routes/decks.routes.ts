/**
 * Entity: Saved Cards
 * Relationship: This file exposes owner-scoped deck load, save, reusable Card listing, and exact saved Card attachment with canonical revision readback.
 * Entity: Card Topology
 * Relationship: This file accepts one exact Card placement membership and preserves the Python-owned deck topology through compare-and-set persistence.
 * Entity: Projects
 * Relationship: This file resolves every deck operation against the canonical owner-scoped Project identity rather than a caller-supplied alias.
 * Entity: Authentication
 * Relationship: Requires Project ownership and checks new OpenAI model choices against the authorized credential method.
 */
import { cardOpenAIMode } from '../config/env';
import { Router } from 'express';
import {
  getDeckDocument,
  saveDeckDocument,
} from '../decks/deckDomainClient';
import type { DeckDocument } from '../types';
import {
  attachSavedCardToProject,
  discardFreshMembership,
  listSavedCardsForProject,
} from '../services/projectStore';
import { requireOwnedProject } from './projectAccess';

const router = Router();

router.get('/:projectId/decks/:deckId', async (req, res) => {
  try {
    const access = await requireOwnedProject(req, res, req.params.projectId);
    if (!access) return;
    const result = await getDeckDocument(access.projectId, req.params.deckId);
    return res.json({ ok: true, projectId: access.projectId, ...result });
  } catch (err: any) {
    const status = err?.message === 'project_not_found' ? 404 : 500;
    return res.status(status).json({ ok: false, error: err?.message || 'deck_load_failed' });
  }
});

router.put('/:projectId/decks/:deckId', async (req, res) => {
  const { document, expectedRevision, removeCardId } = req.body || {};
  if (!document || typeof document !== 'object') {
    return res.status(400).json({ ok: false, error: 'document_required' });
  }
  if (removeCardId !== undefined && (typeof removeCardId !== 'string' || !removeCardId.trim())) {
    return res.status(400).json({ ok: false, error: 'remove_card_id_invalid' });
  }

  try {
    const access = await requireOwnedProject(req, res, req.params.projectId);
    if (!access) return;
    if (res.locals.allowCodexAccount !== true && Array.isArray(document.nodes)
      && document.nodes.some((node: DeckDocument['nodes'][number]) =>
        [node?.runtimeOptions, node?.runtimeOptions?.subagentModel].some(
          model => String(model?.accessMode || '').trim().toLowerCase() === 'chatgpt-account'))) {
      return res.status(403).json({ ok: false, error: 'local_owner_account_required' });
    }
    // A credential change is never permission to rewrite other Cards on an unrelated save.
    if (Array.isArray(document.nodes) && document.nodes.some((n: DeckDocument['nodes'][number]) =>
      [n.runtimeOptions, n.runtimeOptions?.subagentModel].some(m => m?.provider === 'openai'))) {
      const expected = cardOpenAIMode(res.locals.allowCodexAccount === true);
      const prior = (await getDeckDocument(access.projectId,req.params.deckId)).deck;
      for (const node of document.nodes as DeckDocument['nodes']) {
        const previous = prior?.nodes.find(n => n.id === node.id)?.runtimeOptions;
        const pairs = [[node.runtimeOptions,previous],[node.runtimeOptions?.subagentModel,previous?.subagentModel]] as const;
        for (const [next, old] of pairs) {
          if (next?.provider !== 'openai') continue;
          const unchanged = old?.provider === next.provider && old.accessMode === next.accessMode
            && old.modelKey === next.modelKey && old.providerModelId === next.providerModelId;
          if (!unchanged && next.accessMode !== expected) {
            return res.status(409).json({ok:false,error:'openai_credentials_changed'});
          }
        }
      }
    }
    const result = await saveDeckDocument(
      access.projectId,
      req.params.deckId,
      document as DeckDocument,
      {
        expectedRevision: typeof expectedRevision === 'string' ? expectedRevision : null,
        ...(removeCardId === undefined ? {} : { removeCardId }),
      },
    );
    return res.json({
      ok: true,
      projectId: access.projectId,
      deck: result.deck,
      meta: result.meta,
    });
  } catch (err: any) {
    const message = String(err?.message || 'deck_save_failed');
    const status =
      message === 'project_not_found'
        ? 404
        : message === 'deck_conflict'
          || message === 'card_revision_stale'
          || message === 'card_runtime_profile_immutable'
          ? 409
          : message.startsWith('deck_integrity_') || message.startsWith('card_removal_')
            || message === 'card_deletion_requires_explicit_operation'
            || message === 'system_card_removal_forbidden'
            ? 409
          : 500;
    return res.status(status).json({ ok: false, error: message });
  }
});

router.get('/:projectId/decks/:deckId/saved-cards', async (req, res) => {
  try {
    const access = await requireOwnedProject(req, res, req.params.projectId);
    if (!access) return;
    const cards = await listSavedCardsForProject(
      access.projectId,
      req.params.deckId,
      access.ownerUserId,
    );
    return res.json({ ok: true, cards });
  } catch (err: any) {
    return res.status(500).json({ ok: false, error: err?.message || 'saved_card_list_failed' });
  }
});

router.post('/:projectId/decks/:deckId/memberships', async (req, res) => {
  const cardId = typeof req.body?.cardId === 'string' ? req.body.cardId.trim() : '';
  const cardRevisionId = typeof req.body?.cardRevisionId === 'string'
    ? req.body.cardRevisionId.trim()
    : '';
  const expectedDeckRevision = typeof req.body?.expectedDeckRevision === 'string'
    ? req.body.expectedDeckRevision.trim()
    : '';
  const rawPosition = req.body?.position;
  const x = Number(rawPosition?.x);
  const y = Number(rawPosition?.y);
  if (!cardId || !cardRevisionId || !expectedDeckRevision || !Number.isFinite(x) || !Number.isFinite(y)) {
    return res.status(400).json({ ok: false, error: 'saved_card_membership_invalid' });
  }

  let access: { ownerUserId: string; projectId: string } | null = null;
  let attachment: Awaited<ReturnType<typeof attachSavedCardToProject>> | null = null;
  try {
    access = await requireOwnedProject(req, res, req.params.projectId);
    if (!access) return;
    attachment = await attachSavedCardToProject(
      access.projectId,
      req.params.deckId,
      access.ownerUserId,
      {
        cardId,
        cardRevisionId,
        expectedDeckRevision,
        position: { x, y },
      },
    );
    const loaded = await getDeckDocument(access.projectId, req.params.deckId);
    if (!loaded.deck || !loaded.meta.deckRevision) throw new Error('deck_not_found');
    const result = await saveDeckDocument(
      access.projectId,
      req.params.deckId,
      loaded.deck,
      { expectedRevision: loaded.meta.deckRevision },
    );
    return res.json({
      ok: true,
      projectId: access.projectId,
      deck: result.deck,
      meta: result.meta,
    });
  } catch (err: any) {
    if (attachment && access) {
      // A transport failure can happen after Python committed. Read back the
      // canonical deck before compensating; a changed revision containing the
      // exact Card proves that the attachment is already durable.
      const recovered = await getDeckDocument(
        access.projectId,
        req.params.deckId,
      ).catch(() => null);
      const recoveredCard = recovered?.deck?.nodes.find((card) => (
        card.id === cardId && String(card._cardRevisionId || '') === cardRevisionId
      ));
      if (recovered?.deck && recovered.meta.deckRevision
        && recovered.meta.deckRevision !== expectedDeckRevision
        && recoveredCard) {
        return res.json({
          ok: true,
          projectId: access.projectId,
          deck: recovered.deck,
          meta: recovered.meta,
        });
      }
      try {
        await discardFreshMembership(
          access.projectId,
          req.params.deckId,
          cardId,
          cardRevisionId,
          access.ownerUserId,
          attachment.cardPresenceCreated,
          expectedDeckRevision,
        );
      } catch {
        return res.status(409).json({
          ok: false,
          error: 'saved_card_attach_state_changed',
          cause: String(err?.message || 'saved_card_attach_failed'),
        });
      }
    }
    const message = String(err?.message || 'saved_card_attach_failed');
    const status = message === 'project_not_found' || message === 'deck_not_found'
      ? 404
      : message === 'deck_conflict' || message === 'saved_card_not_available'
        ? 409
        : 500;
    return res.status(status).json({ ok: false, error: message });
  }
});

export default router;
