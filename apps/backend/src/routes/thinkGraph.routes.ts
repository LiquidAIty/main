/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: ThinkGraph
 * Relationship: Exposes owner-scoped graph/source reads, exact content correction, retirement and committed-graph notifications while Engraphis owns persistence and semantics.
 * Entity: Authentication
 * Relationship: This file requires ownership of the exact Project before forwarding any ThinkGraph read or retirement operation.
 * Entity: Project Knowledge Graph
 * Relationship: Supplies scoped projections, visual Jev attention, active Code selection and readiness for each authenticated Project stream.
 * Entity: WorldView
 * Relationship: Correlates one bounded globe command and its exact mounted-view result over the existing authenticated Project stream, without retaining or replaying commands.
 * Entity: AgentGraph
 * Relationship: Authorizes the Project owner's Work and mission reads and relays an exact backtest research preference.
 * Entity: CodeGraph
 * Relationship: Delivers a scoped checkout change signal over the authenticated Project stream without exposing file names.
 */

import { Router, type Response } from 'express';
import { randomUUID } from 'node:crypto';

import {
  fetchThinkGraphNeighborhood,
  fetchThinkGraphProjection,
  PythonRailsHttpError,
  requestPythonRailsJson,
} from '../services/pythonRailsClient';
import { requireOwnedProject } from './projectAccess';

const thinkGraphRoutes = Router();
type ProjectStream = {
  projectId: string; connectionId: string; worldViewCardId: string;
  pending?: { requestId: string; finish: (result: Record<string, unknown>) => void };
};
const graphStreams = new Map<Response, ProjectStream>();

export async function requestWorldViewAction(projectId: string, cardId: string,
  action: string, args: Record<string, unknown>): Promise<Record<string, unknown>> {
  const matches = [...graphStreams].filter(([response, scope]) => scope.projectId === projectId
    && scope.worldViewCardId === cardId && !response.destroyed && !response.writableEnded);
  if (matches.length !== 1) return { ok: false, dispatched: false,
    error: matches.length ? 'worldview_view_ambiguous' : 'worldview_view_unavailable' };
  const [response, scope] = matches[0];
  if (scope.pending) return { ok: false, dispatched: false, error: 'worldview_view_busy' };
  return new Promise((resolve) => {
    const requestId = randomUUID();
    const timer = setTimeout(() => {
      response.write(`event: worldview-cancel\ndata: ${JSON.stringify({ requestId })}\n\n`);
      finish({ ok: false, dispatched: true, confirmed: false, error: 'worldview_result_unconfirmed' });
    }, 20_000);
    const finish = (result: Record<string, unknown>) => {
      if (scope.pending?.requestId !== requestId) return;
      clearTimeout(timer);
      scope.pending = undefined;
      resolve({ projectId, cardId, requestId, ...result });
    };
    scope.pending = { requestId, finish };
    response.write(`event: worldview-action\ndata: ${JSON.stringify({ projectId, cardId,
      connectionId: scope.connectionId, requestId, action, arguments: args })}\n\n`);
  });
}
type CodeCategorySelection = { id: string; label: string; memberFilePaths?: string[] };
export async function configureCodeCategories(projectId: string, input: {
  enable?: string[]; disable?: string[]; visible?: boolean; selectionId?: string; categories?: CodeCategorySelection[];
} = {}) {
  const streams = [...graphStreams].filter(([response, scope]) => scope.projectId === projectId
    && !response.destroyed && !response.writableEnded);
  if (!streams.length) return { ok: true, active: false, changed: false, reason: 'no_active_view', categories: [], selectedIds: [] };
  const result = await requestPythonRailsJson('/project/entity-map/code-selection', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...input, projectId }),
  }) as Record<string, unknown>;
  if (result.changed) for (const [response] of streams)
    response.write(`event: code-categories\ndata: ${JSON.stringify({ projectId, ...result })}\n\n`);
  return result;
}

thinkGraphRoutes.post('/code-categories', async (req, res) => {
  const scope = await requireOwnedProject(req, res, String(req.body?.projectId || ''));
  if (!scope) return undefined;
  try { return res.json(await configureCodeCategories(scope.projectId, req.body)); }
  catch (error) { return res.status(400).json({ ok: false, error: error instanceof Error ? error.message : 'code_selection_failed' }); }
});

thinkGraphRoutes.post('/view-context', async (req, res) => {
  const projectId = String(req.body?.projectId || '').trim();
  const scope = await requireOwnedProject(req, res, projectId);
  if (!scope) return undefined;
  try {
    return res.json(await requestPythonRailsJson('/project/entity-map/view', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, map: req.body?.map, openNode: req.body?.openNode, selectionId: req.body?.selectionId }),
    }));
  } catch (error) {
    return res.status(502).json({ error: error instanceof Error ? error.message : 'graph_view_context_unavailable' });
  }
});


thinkGraphRoutes.route('/capture').get(async (req, res) => {
  const { projectId, sessionId } = req.query;
  if (typeof projectId !== 'string' || typeof sessionId !== 'string' || !sessionId || sessionId.length > 256)
    return res.status(400).json({ error: 'Project and session required.' });
  if (!await requireOwnedProject(req, res, projectId)) return;
  try { return res.json(await requestPythonRailsJson(`/thinkgraph/capture?${new URLSearchParams({ projectId, sessionId })}`, { method: 'GET' })); }
  catch { return res.status(503).json({ error: 'Capture setting unavailable.' }); }
}).put(async (req, res) => {
  const { projectId, sessionId, enabled } = req.body ?? {};
  if (typeof projectId !== 'string' || typeof sessionId !== 'string' || !sessionId || sessionId.length > 256 || typeof enabled !== 'boolean')
    return res.status(400).json({ error: 'Project, session and boolean capture setting required.' });
  if (!await requireOwnedProject(req, res, projectId)) return;
  try { return res.json(await requestPythonRailsJson('/thinkgraph/capture', { method: 'PUT',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId, sessionId, enabled }) })); }
  catch { return res.status(503).json({ error: 'Capture setting could not be saved.' }); }
});

thinkGraphRoutes.post('/visual-attention', async (req, res) => {
  const scope = await requireOwnedProject(req, res, String(req.body?.projectId || '').trim());
  if (!scope) return undefined;
  const query = req.body?.query;
  if (typeof query !== 'string' || !query.trim() || query.length > 800) {
    return res.status(400).json({ error: 'visual_attention_query_invalid' });
  }
  try {
    return res.json(await requestPythonRailsJson('/project/visual-attention', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, query }),
    }, { timeoutMs: 35_000 }));
  } catch {
    return res.status(502).json({ error: 'visual_attention_unavailable' });
  }
});

thinkGraphRoutes.get('/sources', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  const memoryId = String(req.query.memoryId || '').trim();
  if (!projectId || !memoryId) return res.status(400).json({ error: 'projectId and memoryId required' });
  if (req.query.includeExchange !== undefined && req.query.includeExchange !== 'true') {
    return res.status(400).json({ error: 'includeExchange must be true when supplied' });
  }
  try {
    const scope = await requireOwnedProject(req, res, projectId);
    if (!scope) return undefined;
    return res.json(await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, operation: 'source_exchanges',
        arguments: { memoryId, includeExchange: req.query.includeExchange === 'true' } }),
    }));
  } catch {
    return res.status(404).json({ error: 'source_exchange_unavailable' });
  }
});

thinkGraphRoutes.get('/record', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  const memoryId = String(req.query.memoryId || '').trim();
  if (!projectId || !memoryId) return res.status(400).json({ error: 'projectId and memoryId required' });
  if (!await requireOwnedProject(req, res, projectId)) return undefined;
  try {
    return res.json(await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId, operation: 'inspect', arguments: { memoryId } }),
    }));
  } catch { return res.status(404).json({ error: 'Think not found in this Project.' }); }
});

thinkGraphRoutes.put('/research-selection', async (req, res) => {
  const { projectId, workId, selected } = req.body ?? {};
  if (typeof projectId !== 'string' || typeof workId !== 'string' || !workId || typeof selected !== 'boolean')
    return res.status(400).json({ error: 'Exact Work and research selection required.' });
  const scope = await requireOwnedProject(req, res, projectId);
  if (!scope) return undefined;
  try {
    const result = await requestPythonRailsJson('/agentgraph/research-selection', {
      method: 'PUT', headers: { 'Content-Type': 'application/json',
        'X-LiquidAIty-Internal-MCP-Secret': String(process.env.LIQUIDAITY_INTERNAL_MCP_SECRET || '').trim() },
      body: JSON.stringify({ projectId: scope.projectId, ownerUserId: scope.ownerUserId, workId, selected }),
    });
    notifyThinkGraphChanged(scope.projectId, 'agentgraph');
    return res.json(result);
  } catch { return res.status(502).json({ error: 'Research selection could not be confirmed.' }); }
});

for (const resource of ['card-work', 'card-missions'] as const) {
  thinkGraphRoutes.get(`/${resource}`, async (req, res) => {
    const projectId = String(req.query.projectId || '').trim();
    const readScope = () => requireOwnedProject(req, res, projectId).catch(() => {
      res.status(503).json({ error: 'Project access could not be verified.' });
      return null;
    });
    if (resource === 'card-work' && typeof req.query.view === 'string'
      && ['originals', 'record', 'finding', 'domain', 'subject-publications', 'backtests'].includes(req.query.view)) {
      const scope = await readScope();
      if (!scope) return undefined;
      const query = new URLSearchParams({ projectId: scope.projectId, view: req.query.view });
      for (const key of ['cardId', 'authority', 'entityId', 'recordId', 'version', 'offset', 'runId',
        ...(req.query.view === 'backtests' ? ['cohort', 'study', 'family', 'metric', 'top', 'through'] : [])]) {
        const value = req.query[key];
        if (value === undefined) continue;
        if (typeof value !== 'string' || !value || value.length > 1024)
          return res.status(400).json({ error: 'Invalid Work reference.' });
        query.set(key, value);
      }
      try {
        return res.json(await requestPythonRailsJson(`/agentgraph/card-work?${query}`, { method: 'GET' }));
      } catch (error) {
        const status = error instanceof PythonRailsHttpError && [400, 404, 422].includes(error.status) ? error.status : 502;
        return res.status(status).json({ error: 'Original Work unavailable.' });
      }
    }
    const cardId = String(req.query.cardId || '').trim();
    const runId = resource === 'card-work' ? String(req.query.runId || '').trim() : '';
    const counts = resource === 'card-work' && (req.query.view === 'counts' || req.query.view === 'activity');
    const page = req.query.page;
    if (page !== undefined && (resource !== 'card-work' || !cardId || counts || typeof page !== 'string' || !/^\d{1,8}$/.test(page)))
      return res.status(400).json({ error: 'Invalid Work page.' });
    if (!projectId || (counts ? Boolean(cardId || runId) : Boolean(cardId) === Boolean(runId))
      || cardId.length > 160 || runId.length > 160 || (req.query.view !== undefined && !counts))
      return res.status(400).json({ error: 'Project and exact Card or Work run required.' });
    const scope = await readScope();
    if (!scope) return undefined;
    try {
      const query = new URLSearchParams({ projectId: scope.projectId, ...(counts ? { view: String(req.query.view) } : runId ? { runId } : { cardId }) });
      if (typeof page === 'string') query.set('page', page);
      return res.json(await requestPythonRailsJson(`/agentgraph/${resource}?${query}`, { method: 'GET' }));
    } catch {
      return res.status(502).json({ error: 'Card records are unavailable.' });
    }
  });
}

thinkGraphRoutes.get('/source-search', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  const query = String(req.query.query || '').trim();
  if (!projectId || !query) return res.status(400).json({ error: 'projectId and query required' });
  try {
    const scope = await requireOwnedProject(req, res, projectId);
    if (!scope) return undefined;
    return res.json(await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, operation: 'search_sources', arguments: { query } }),
    }));
  } catch {
    return res.status(502).json({ error: 'source_search_unavailable' });
  }
});

export function notifyThinkGraphChanged(projectId: string, authority: 'thinkgraph' | 'knowgraph' | 'agentgraph' | 'codegraph' = 'thinkgraph', deepthought?: string): void {
  const event = { thinkgraph: 'changed', knowgraph: 'knowgraph-changed', agentgraph: 'agent-activity', codegraph: 'codegraph-changed' }[authority];
  for (const [response, scope] of graphStreams) {
    if (scope.projectId !== projectId || response.destroyed || response.writableEnded) continue;
    const payload = { projectId, ...(typeof deepthought === 'string' ? { deepthought } : {}) };
    if (!response.write(`event: ${event}\ndata: ${JSON.stringify(payload)}\n\n`)) response.end();
  }
}

function writeGraphReady(response: Response, scope: ProjectStream) {
  const { projectId, connectionId, worldViewCardId } = scope;
  response.write(`event: ready\ndata: ${JSON.stringify({ projectId,
    ...(worldViewCardId ? { connectionId, worldViewCardId } : {}) })}\n\n`);
}

export function notifyGraphServiceReady(): void {
  for (const [response, scope] of graphStreams) {
    if (!response.destroyed && !response.writableEnded) writeGraphReady(response, scope);
  }
}

thinkGraphRoutes.get('/events', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  if (!projectId) return res.status(400).json({ error: 'projectId required' });
  try {
    const scope = await requireOwnedProject(req, res, projectId);
    if (!scope) return undefined;
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('X-Accel-Buffering', 'no');
    res.flushHeaders();
    const worldViewCardId = typeof req.query.worldViewCardId === 'string' ? req.query.worldViewCardId : '';
    const connection = { projectId: scope.projectId, connectionId: randomUUID(), worldViewCardId };
    graphStreams.set(res, connection);
    const heartbeat = setInterval(() => {
      if (!res.write(': keepalive\n\n')) res.end();
    }, 25_000);
    res.on('close', () => {
      clearInterval(heartbeat);
      graphStreams.get(res)?.pending?.finish({ ok: false, dispatched: true, confirmed: false,
        error: 'worldview_view_disconnected' });
      graphStreams.delete(res);
    });
    // Re-read on every connection, including reconnects, so missed changes need no replay queue.
    writeGraphReady(res, connection);
  } catch (error: any) {
    if (!res.headersSent) res.status(502).json({ error: String(error?.message || 'thinkgraph_stream_unavailable') });
    else res.end();
  }
  return undefined;
});

thinkGraphRoutes.post('/worldview-action-result', async (req, res) => {
  const { projectId, cardId, connectionId, requestId, result } = req.body || {};
  if (![projectId, cardId, connectionId, requestId].every(value => typeof value === 'string' && value)
    || !result || typeof result !== 'object' || Array.isArray(result)
    || JSON.stringify(result).length > 65_536) return res.status(400).json({ error: 'worldview_result_invalid' });
  const access = await requireOwnedProject(req, res, projectId);
  if (!access) return undefined;
  const scope = [...graphStreams.values()].find(value => value.projectId === access.projectId
    && value.worldViewCardId === cardId && value.connectionId === connectionId
    && value.pending?.requestId === requestId);
  if (!scope?.pending) return res.status(409).json({ error: 'worldview_result_not_pending' });
  scope.pending.finish({ ok: result.ok !== false, dispatched: true, confirmed: true, result });
  return res.json({ ok: true });
});

thinkGraphRoutes.post('/remove-entity', async (req, res) => {
  const { projectId, entityId, confirmed } = req.body || {};
  if (typeof projectId !== 'string' || !projectId.trim() || typeof entityId !== 'string'
    || !entityId.trim() || entityId.length > 200 || confirmed !== true) {
    return res.status(400).json({ error: 'exact_entity_and_confirmation_required' });
  }
  const scope = await requireOwnedProject(req, res, projectId);
  if (!scope) return undefined;
  try {
    const result = await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, operation: 'remove_entity', arguments: { entityId, confirmed: true } }),
    });
    notifyThinkGraphChanged(scope.projectId);
    return res.json(result);
  } catch (error) {
    return res.status(409).json({ error: error instanceof Error ? error.message : 'entity_removal_failed' });
  }
});

thinkGraphRoutes.post('/retire', async (req, res) => {
  const { projectId, memoryId } = req.body || {};
  if (typeof projectId !== 'string' || !projectId || typeof memoryId !== 'string' || !memoryId) {
    return res.status(400).json({ error: 'projectId and memoryId required' });
  }
  try {
    const scope = await requireOwnedProject(req, res, projectId);
    if (!scope) return undefined;
    const result = await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId, operation: 'retire', arguments: { memoryId } }),
    });
    notifyThinkGraphChanged(scope.projectId);
    return res.json(result);
  } catch (error: any) {
    return res.status(409).json({ error: String(error?.message || 'thinkgraph_remove_failed') });
  }
});

thinkGraphRoutes.post('/correct', async (req, res) => {
  const { projectId, memoryId, content } = req.body || {};
  if (typeof projectId !== 'string' || typeof memoryId !== 'string' || !memoryId
    || typeof content !== 'string' || !content.trim()) {
    return res.status(400).json({ error: 'Project, exact Think ID and content required.' });
  }
  const scope = await requireOwnedProject(req, res, projectId);
  if (!scope) return undefined;
  try {
    return res.json(await requestPythonRailsJson('/thinkgraph/operation', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: scope.projectId, operation: 'engraphis_correct',
        arguments: { memory_id: memoryId, new_content: content, reason: 'Edited in ThinkGraph Inspector' } }),
    }));
  } catch (error) {
    return res.status(409).json({ error: error instanceof Error ? error.message : 'Think correction failed.' });
  }
});

// Transport only: Python/Engraphis owns the projection and its graph data.
thinkGraphRoutes.get('/projection', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  if (!projectId) return res.status(400).json({ error: 'projectId required' });
  try {
    if (!await requireOwnedProject(req, res, projectId)) return undefined;
    return res.json(await fetchThinkGraphProjection(projectId));
  } catch (error: any) {
    return res.status(502).json({ error: String(error?.message || 'thinkgraph_projection_unavailable') });
  }
});

thinkGraphRoutes.get('/neighborhood', async (req, res) => {
  const projectId = String(req.query.projectId || '').trim();
  const canonicalId = String(req.query.canonicalId || '').trim();
  if (!projectId || !canonicalId) {
    return res.status(400).json({ error: 'projectId and canonicalId required' });
  }
  try {
    if (!await requireOwnedProject(req, res, projectId)) return undefined;
    return res.json(await fetchThinkGraphNeighborhood(projectId, canonicalId));
  } catch (error: any) {
    return res.status(502).json({
      error: String(error?.message || 'thinkgraph_neighborhood_unavailable'),
    });
  }
});

export default thinkGraphRoutes;
