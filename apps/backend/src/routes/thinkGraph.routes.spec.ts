/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: ThinkGraph
 * Relationship: This file verifies Engraphis projections, exact neighborhood reads, bounded retirement, required identities, and honest Python failure projection.
 * Entity: Authentication
 * Relationship: This file verifies Project ownership is required before any ThinkGraph read or retirement reaches Python rails.
 * Entity: Project Knowledge Graph
 * Relationship: Verifies scoped graph reads, stream readiness after Python rails restarts and canonical Project forwarding for Code selections.
 * Entity: CodeGraph
 * Relationship: Checks that only the owning Project receives a checkout refresh with no filenames or source.
 */

import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import express from 'express';
import type { Response } from 'express';
import { afterEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  fetchThinkGraphProjection: vi.fn(),
  fetchThinkGraphNeighborhood: vi.fn(),
  requestPythonRailsJson: vi.fn(),
  requireOwnedProject: vi.fn(async (..._args: unknown[]): Promise<{
    ownerUserId: string;
    projectId: string;
  } | null> => ({ ownerUserId: 'owner-one', projectId: String(_args[2]) })),
}));

vi.mock('./projectAccess', () => ({
  requireOwnedProject: mocks.requireOwnedProject,
}));

vi.mock('../services/pythonRailsClient', () => ({
  fetchThinkGraphProjection: mocks.fetchThinkGraphProjection,
  fetchThinkGraphNeighborhood: mocks.fetchThinkGraphNeighborhood,
  requestPythonRailsJson: mocks.requestPythonRailsJson,
}));

import thinkGraphRoutes, { notifyGraphServiceReady, notifyThinkGraphChanged, requestWorldViewAction } from './thinkGraph.routes';

async function createApiServer(): Promise<{ server: Server; baseUrl: string }> {
  const app = express();
  app.use(express.json());
  app.use('/api/thinkgraph', thinkGraphRoutes);
  const server = await new Promise<Server>((resolve) => {
    const nextServer = app.listen(0, '127.0.0.1', () => resolve(nextServer));
  });
  const address = server.address() as AddressInfo;
  return { server, baseUrl: `http://127.0.0.1:${address.port}/api/thinkgraph` };
}

async function closeServer(server: Server): Promise<void> {
  await new Promise<void>((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()));
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  mocks.fetchThinkGraphProjection.mockReset();
  mocks.fetchThinkGraphNeighborhood.mockReset();
  mocks.requestPythonRailsJson.mockReset();
  mocks.requireOwnedProject.mockReset();
  mocks.requireOwnedProject.mockImplementation(async (...args) => ({ ownerUserId: 'owner-one', projectId: String(args[2]) }));
});

describe('ThinkGraph Engraphis read transport', () => {
  it('derives research preference ownership from the authenticated Project', async () => {
    const { server, baseUrl } = await createApiServer();
    try {
      mocks.requireOwnedProject.mockResolvedValueOnce({ projectId: 'canonical-project', ownerUserId: 'verified-owner' });
      mocks.requestPythonRailsJson.mockResolvedValueOnce({ projectId: 'canonical-project', workId: 'one', selected: true });
      const response = await fetch(baseUrl + '/research-selection', { method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'alias', ownerUserId: 'forged', workId: 'one', selected: true }) });
      expect(response.status).toBe(200);
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledWith('/agentgraph/research-selection',
        expect.objectContaining({ method: 'PUT', body: JSON.stringify({
          projectId: 'canonical-project', ownerUserId: 'verified-owner', workId: 'one', selected: true,
        }) }));
    } finally { server.close(); }
  });
  it('requires exact confirmation and canonical ownership before asking the provider to remove an Entity', async () => {
    const {server,baseUrl} = await createApiServer();
    const post = (body: object) => fetch(baseUrl + '/remove-entity', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    });
    try {
      expect((await post({projectId:'alias', entityId:'e'})).status).toBe(400);
      expect(mocks.requestPythonRailsJson).not.toHaveBeenCalled();
      mocks.requireOwnedProject.mockResolvedValueOnce({ownerUserId:'owner', projectId:'canonical'});
      mocks.requestPythonRailsJson.mockResolvedValueOnce({ok:true,removed:false,entityId:'e'});
      expect((await post({projectId:'alias',entityId:'e',confirmed:true})).status).toBe(200);
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledExactlyOnceWith('/thinkgraph/operation', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({projectId:'canonical',operation:'remove_entity',arguments:{entityId:'e',confirmed:true}})
      });
    } finally { await closeServer(server); }
  });
  it('reads Card work and mission identities only under the canonical owned Project', async () => {
    mocks.requireOwnedProject.mockImplementation(async (_req, response, project) => {
      if (project === 'trading') return { ownerUserId: 'owner-one', projectId: 'canonical-project' };
      (response as Response).status(404).end();
      return null;
    });
    mocks.requestPythonRailsJson.mockResolvedValue({ projectId: 'canonical-project', cardId: 'magnetic', rootIds: [] });
    const { server, baseUrl } = await createApiServer();
    try {
      for (const resource of ['card-missions', 'card-work']) {
        expect((await fetch(`${baseUrl}/${resource}?projectId=foreign&cardId=magnetic`)).status).toBe(404);
        expect((await fetch(`${baseUrl}/${resource}?projectId=trading&cardId=magnetic`)).status).toBe(200);
        expect(mocks.requestPythonRailsJson).toHaveBeenCalledWith(
          `/agentgraph/${resource}?projectId=canonical-project&cardId=magnetic`, { method: 'GET' });
      }
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledTimes(2);
    } finally { await closeServer(server); }
  });
  it('fails closed on a Project connection timeout and serves the next Card read', async () => {
    const { server, baseUrl } = await createApiServer();
    try {
      for (const path of ['card-work?view=counts', 'card-work?view=activity', 'card-work?view=backtests',
        'card-work?cardId=quant', 'card-missions?cardId=magnetic']) {
        mocks.requireOwnedProject.mockRejectedValueOnce(new Error('Connection terminated due to connection timeout'));
        const response = await fetch(`${baseUrl}/${path}&projectId=trading`);
        expect(response.status).toBe(503);
        expect(await response.json()).toEqual({ error: 'Project access could not be verified.' });
      }
      expect(mocks.requestPythonRailsJson).not.toHaveBeenCalled();
      mocks.requestPythonRailsJson.mockResolvedValueOnce({ workCounts: {} });
      expect((await fetch(`${baseUrl}/card-work?view=counts&projectId=trading`)).status).toBe(200);
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledTimes(1);
    } finally { await closeServer(server); }
  });

  it('reads aggregate Work counts only through the canonical owned Project', async () => {
    mocks.requireOwnedProject.mockImplementation(async (_req, response, project) => {
      if (project === 'trading') return { ownerUserId: 'owner-one', projectId: 'canonical-project' };
      (response as Response).status(404).end();
      return null;
    });
    mocks.requestPythonRailsJson.mockResolvedValue({ projectId: 'canonical-project', workCounts: { quant: 2 } });
    const { server, baseUrl } = await createApiServer();
    try {
      expect((await fetch(`${baseUrl}/card-work?projectId=foreign&view=counts`)).status).toBe(404);
      expect((await fetch(`${baseUrl}/card-work?projectId=trading&view=counts&cardId=quant`)).status).toBe(400);
      const response = await fetch(`${baseUrl}/card-work?projectId=trading&view=counts`);
      expect(await response.json()).toEqual({ projectId: 'canonical-project', workCounts: { quant: 2 } });
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledExactlyOnceWith(
        '/agentgraph/card-work?projectId=canonical-project&view=counts', { method: 'GET' });
    } finally { await closeServer(server); }
  });
  it('routes globe control to exactly one mounted view and rejects foreign or duplicate results', async () => {
    const { server, baseUrl } = await createApiServer();
    const controller = new AbortController();
    try {
      expect(await requestWorldViewAction('p', 'globe', 'zoom_to_globe', {}))
        .toMatchObject({ dispatched: false, error: 'worldview_view_unavailable' });
      const first = await fetch(`${baseUrl}/events?projectId=p&worldViewCardId=globe`, { signal: controller.signal });
      const reader = first.body!.getReader();
      const decoder = new TextDecoder();
      const read = async () => JSON.parse(decoder.decode((await reader.read()).value).split('data: ')[1]);
      const ready = await read();
      const pending = requestWorldViewAction('p', 'globe', 'zoom_to_globe', {});
      const command = await read();
      expect(command).toMatchObject({ projectId: 'p', cardId: 'globe', connectionId: ready.connectionId,
        action: 'zoom_to_globe', arguments: {} });
      const post = (body: object) => fetch(`${baseUrl}/worldview-action-result`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const ack = { projectId: 'p', cardId: 'globe', connectionId: ready.connectionId,
        requestId: command.requestId, result: { ok: true, height: 1000 } };
      expect((await post({ ...ack, projectId: 'foreign' })).status).toBe(409);
      expect((await post({ ...ack, connectionId: 'other-view' })).status).toBe(409);
      expect(await requestWorldViewAction('p', 'globe', 'zoom_to_globe', {}))
        .toMatchObject({ dispatched: false, error: 'worldview_view_busy' });
      expect((await post(ack)).status).toBe(200);
      expect(await pending).toMatchObject({ confirmed: true, result: { ok: true, height: 1000 } });
      expect((await post(ack)).status).toBe(409);
      const second = await fetch(`${baseUrl}/events?projectId=p&worldViewCardId=globe`, { signal: controller.signal });
      const secondReader = second.body!.getReader();
      await secondReader.read();
      expect(await requestWorldViewAction('p', 'globe', 'zoom_to_globe', {}))
        .toMatchObject({ dispatched: false, error: 'worldview_view_ambiguous' });
      await secondReader.cancel();
      await reader.cancel();
    } finally {
      controller.abort(); server.closeAllConnections(); await closeServer(server);
    }
  });
  it('publishes the displayed map and open node through the existing Project-owned endpoint', async () => {
    mocks.requestPythonRailsJson.mockResolvedValue({ ok: true });
    const { server, baseUrl } = await createApiServer();
    const selection = { id: 'entity', authority: 'thinkgraph', thinks: [{ id: 'think', text: 'Displayed detail' }] };
    try {
      const response = await fetch(`${baseUrl}/view-context`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'project-1', map: null, openNode: selection }),
      });
      expect(response.status).toBe(200);
      expect(mocks.requireOwnedProject).toHaveBeenCalled();
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledWith('/project/entity-map/view', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'project-1', map: null, openNode: selection }),
      });
    } finally { await closeServer(server); }
  });

  it('passes one exact Engraphis memory identity to the Engraphis neighborhood reader', async () => {
    mocks.fetchThinkGraphNeighborhood.mockResolvedValue({
      centerId: 'mem-1',
      nodes: [{ id: 'mem-1' }, { id: 'mem-2' }],
      edges: [{ id: 'edge-1', source: 'mem-1', target: 'mem-2' }],
    });
    const { server, baseUrl } = await createApiServer();
    try {
      const response = await fetch(`${baseUrl}/neighborhood?projectId=project-1&canonicalId=mem-1`);
      expect(response.status).toBe(200);
      expect(mocks.fetchThinkGraphNeighborhood).toHaveBeenCalledWith('project-1', 'mem-1');
      expect(await response.json()).toMatchObject({ centerId: 'mem-1' });
    } finally {
      await closeServer(server);
    }
  });

  it('rejects an expansion without both Engraphis identities', async () => {
    const { server, baseUrl } = await createApiServer();
    try {
      const response = await fetch(`${baseUrl}/neighborhood?projectId=project-1`);
      expect(response.status).toBe(400);
      expect(mocks.fetchThinkGraphNeighborhood).not.toHaveBeenCalled();
    } finally {
      await closeServer(server);
    }
  });

  it('forwards an owner-scoped full projection and reports Python failure', async () => {
    mocks.fetchThinkGraphProjection.mockResolvedValue({
      schemaVersion: 'thinkgraph.engraphis.v1',
      projectId: 'project-1',
      nodes: [],
      edges: [],
    });
    const { server, baseUrl } = await createApiServer();
    try {
      const success = await fetch(`${baseUrl}/projection?projectId=project-1`);
      expect(success.status).toBe(200);
      expect(mocks.requireOwnedProject).toHaveBeenCalledWith(
        expect.anything(), expect.anything(), 'project-1',
      );
      expect(mocks.fetchThinkGraphProjection).toHaveBeenCalledWith('project-1');

      mocks.fetchThinkGraphProjection.mockRejectedValueOnce(
        new Error('engraphis_unavailable'),
      );
      const failure = await fetch(`${baseUrl}/projection?projectId=project-1`);
      expect(failure.status).toBe(502);
      expect(await failure.json()).toEqual({ error: 'engraphis_unavailable' });
    } finally {
      await closeServer(server);
    }
  });

  it('streams only the authorized Project commits and supports a fresh read on reconnect', async () => {
    const { server, baseUrl } = await createApiServer();
    const controller = new AbortController();
    try {
      const response = await fetch(`${baseUrl}/events?projectId=project-1`, { signal: controller.signal });
      expect(response.status).toBe(200);
      expect(response.headers.get('content-type')).toContain('text/event-stream');
      const reader = response.body!.getReader();
      const decoder = new TextDecoder();
      expect(decoder.decode((await reader.read()).value)).toBe('event: ready\ndata: {"projectId":"project-1"}\n\n');
      notifyGraphServiceReady();
      expect(decoder.decode((await reader.read()).value)).toBe('event: ready\ndata: {"projectId":"project-1"}\n\n');
      mocks.requireOwnedProject.mockResolvedValueOnce({ ownerUserId: 'owner-one', projectId: 'project-1' });
      mocks.requestPythonRailsJson.mockResolvedValueOnce({ active: true, changed: false });
      const selection = await fetch(baseUrl + '/code-categories', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'alias', selectionId: 'prior', visible: true }),
      });
      expect(selection.status).toBe(200);
      expect(JSON.parse(mocks.requestPythonRailsJson.mock.lastCall![1].body)).toEqual({
        projectId: 'project-1', selectionId: 'prior', visible: true,
      });
      notifyThinkGraphChanged('project-other');
      notifyThinkGraphChanged('project-other', 'codegraph');
      notifyThinkGraphChanged('project-1', 'codegraph');
      expect(decoder.decode((await reader.read()).value)).toBe('event: codegraph-changed\ndata: {"projectId":"project-1"}\n\n');
      notifyThinkGraphChanged('project-1');
      expect(decoder.decode((await reader.read()).value)).toBe('event: changed\ndata: {"projectId":"project-1"}\n\n');
      notifyThinkGraphChanged('project-1', 'thinkgraph', 'How does grind size change the recovery ceiling?');
      expect(decoder.decode((await reader.read()).value)).toBe(
        'event: changed\ndata: {"projectId":"project-1","deepthought":"How does grind size change the recovery ceiling?"}\n\n',
      );
      await reader.cancel();
      notifyThinkGraphChanged('project-1');
      const reconnect = await fetch(`${baseUrl}/events?projectId=project-1`, { signal: controller.signal });
      const next = reconnect.body!.getReader();
      expect(decoder.decode((await next.read()).value)).toContain('event: ready');
      await next.cancel();
      expect(mocks.fetchThinkGraphProjection).not.toHaveBeenCalled();
    } finally {
      controller.abort();
      server.closeAllConnections();
      await closeServer(server);
    }
  });

  it('refuses graph subscriptions without a Project or its ownership', async () => {
    const { server, baseUrl } = await createApiServer();
    try {
      expect((await fetch(`${baseUrl}/events`)).status).toBe(400);
      expect(mocks.requireOwnedProject).not.toHaveBeenCalled();
      mocks.requireOwnedProject.mockImplementationOnce(async (...args: unknown[]) => {
        (args[1] as Response).status(404).json({ error: 'project_not_found' });
        return null;
      });
      const denied = await fetch(`${baseUrl}/events?projectId=project-other`);
      expect(denied.status).toBe(404);
      expect(denied.headers.get('content-type')).not.toContain('text/event-stream');
    } finally {
      await closeServer(server);
    }
  });

  it('retires one exact memory only after Project authorization', async () => {
    mocks.requestPythonRailsJson.mockResolvedValue({ ok: true, retired: 'memory-one' });
    const { server, baseUrl } = await createApiServer();
    try {
      const response = await fetch(`${baseUrl}/retire`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'project-1', memoryId: 'memory-one' }),
      });
      expect(response.status).toBe(200);
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledWith(
        '/thinkgraph/operation',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({
            projectId: 'project-1',
            operation: 'retire',
            arguments: { memoryId: 'memory-one' },
          }),
        }),
      );

      mocks.requireOwnedProject.mockImplementationOnce(async (...args: unknown[]) => {
        const res = args[1] as Response;
        res.status(404).json({ ok: false, error: 'project_not_found' });
        return null;
      });
      const denied = await fetch(`${baseUrl}/retire`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId: 'project-other', memoryId: 'memory-one' }),
      });
      expect(denied.status).toBe(404);
      expect(mocks.requestPythonRailsJson).toHaveBeenCalledTimes(1);
    } finally {
      await closeServer(server);
    }
  });

});
