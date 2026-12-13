// @vitest-environment jsdom

/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: KnowGraph
 * Relationship: This file verifies accepted Know deletion refreshes the provider projection exactly once while refusal preserves the current graph and avoids false refresh.
 * Entity: Project Knowledge Graph
 * Relationship: Checks provider independence, opt-in loading and restoration of a mounted view after service recovery.
 * Entity: ThinkGraph
 * Relationship: This file verifies the Engraphis projection loads alongside KnowGraph without being replaced by another authority.
 * Entity: CodeGraph
 * Relationship: Verifies scoped checkout invalidation, stale read rejection, selection recovery and on-demand CodeGraph reads.
 */

import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { GraphProjectionV1 } from '../../../components/knowledge/knowledgeGraphProjection';
import type { CodeGraphFileSource } from '../../../components/knowledge/codeGraphProjection';
import { createCanonicalEntityMatcher } from '../../../components/builder/canonicalEntityLinks';
import useAgentBuilderKnowledgeGraphs from './useAgentBuilderKnowledgeGraphs';

function projection(): GraphProjectionV1 {
  return {
    schemaVersion: 'thinkgraph.engraphis.v1',
    authority: 'engraphis',
    projectId: 'project-one',
    nodes: [
      { id: 'entity-one', canonicalId: 'canonical-one', label: 'One' },
      { id: 'entity-two', canonicalId: 'canonical-two', label: 'Two' },
    ],
    edges: [],
  };
}

class GraphStream extends EventTarget {
  static connections: GraphStream[] = [];
  close = vi.fn();
  constructor(public url: string, public options: EventSourceInit) {
    super();
    GraphStream.connections.push(this);
  }
}

beforeEach(() => {
  GraphStream.connections = [];
  vi.stubGlobal('EventSource', GraphStream);
});

describe('KnowGraph route contracts', () => {
  it.each(['reset', 'cleared', 'newer event', 'unmount'] as const)(
    'reconciles a loaded Code selection on readiness without a second CBM read (%s)', async scenario => {
      const projectId = 'project-one';
      const calls: Record<string, unknown>[] = [];
      const previous = { active: true, projectId, revision: 8, selectionId: 'earlier', visible: true, selectedIds: ['f'] };
      const cleared = { ...previous, revision: 2, selectionId: 'cleared', visible: false, selectedIds: [] };
      const fresh = { ...previous, revision: 0, selectionId: 'fresh', categories: [], selectedIds: [] };
      const newer = { ...cleared, revision: 9, selectionId: 'newer' };
      let finish!: (response: Response) => void;
      const pending = new Promise<Response>(resolve => { finish = resolve; });
      let projections = 0;
      vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.startsWith('/api/thinkgraph/projection?')) return Response.json(projection());
        if (url.startsWith('/api/knowgraph/graph?')) return Response.json({ nodes: [], relationships: [] });
        const body = JSON.parse(String(init?.body));
        if (url === '/api/thinkgraph/code-categories') {
          calls.push(body);
          if (calls.length === 1) return Response.json(previous);
          if (calls.length === 2) return pending;
          return Response.json({ ...previous, selectionId: 'restored', revision: 1 });
        }
        projections++;
        return Response.json({
          schemaVersion: 'codegraph.read.v1', status: 'ready', mode: 'projection',
          scope: { projectId, deckId: 'deck_builder', cardId: 'builder', cbmProject: 'C-Projects-LiquidAIty-main' },
          projection: { schemaVersion: 'codegraph.projection.v1', authority: 'codegraph', projectId,
            nodes: [{ id: 'f', label: 'Feature', authority: 'codegraph',
              properties: { recordKind: 'feature', featureName: 'Feature', memberFilePaths: ['one.py'] } }], edges: [] },
          fileSource: null, freshness: { status: 'stale', coverage: null }, truncated: false, errors: [],
        });
      }));
      const { result, unmount } = renderHook(() => useAgentBuilderKnowledgeGraphs({
        projectId, deckId: 'deck_builder', conversationId: projectId,
      }));
      await act(async () => { await result.current.loadCodeGraph(); });
      expect(result.current.codeGraph.selectionId).toBe('earlier');
      const stream = GraphStream.connections[0];
      await act(async () => { stream.dispatchEvent(new Event('ready')); });
      expect(result.current.viewRevision).toBe(1);
      expect(calls[1]).toEqual({ projectId });
      expect(result.current.codeGraph.selectionId).toBe('earlier');
      if (scenario === 'newer event') await act(async () => {
        stream.dispatchEvent(new MessageEvent('code-categories', { data: JSON.stringify(newer) }));
      });
      if (scenario === 'unmount') unmount();
      await act(async () => { finish(Response.json(scenario === 'cleared' ? cleared : fresh)); });
      expect(projections).toBe(1);
      expect(GraphStream.connections).toHaveLength(1);
      if (scenario === 'reset') {
        expect(calls).toHaveLength(3);
        expect(calls[2]).toEqual({ projectId, selectionId: 'fresh', visible: true,
          enable: ['f'], categories: [{ id: 'f', label: 'Feature', memberFilePaths: ['one.py'] }] });
        expect(result.current.codeGraph).toMatchObject({ selectionId: 'restored', selectedCategoryIds: ['f'] });
      } else {
        expect(calls).toHaveLength(2);
        if (scenario !== 'unmount') expect(result.current.codeGraph).toMatchObject({
          visible: false, selectedCategoryIds: [], selectionId: scenario === 'cleared' ? 'cleared' : 'newer',
        });
      }
    });

  it('recovers the ThinkGraph projection after a transient Python rails restart', async () => {
    let reads = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      if (!String(input).startsWith('/api/thinkgraph/projection?')) return Response.json({ nodes: [], relationships: [] });
      if (++reads === 1) return Response.json({ error: 'PYTHON_RAILS_UNAVAILABLE' }, { status: 502 });
      return Response.json(projection());
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one', deckId: 'deck-one', conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.thinkgraph).toBe('ready'));
    expect(reads).toBe(2);
    expect(result.current.errors.thinkgraph).toBeUndefined();
    expect(result.current.projections.thinkgraph.nodes).toHaveLength(2);
  });

  it('refreshes new Know Entities and their shared directory on the same committed update', async () => {
    const calls: string[] = [];
    let created = false;
    const entities = () => [
      { authority: 'knowgraph' as const, canonicalName: 'Kronos', graphitiEntityId: 'kronos' },
      ...(created ? [{ authority: 'knowgraph' as const, canonicalName: 'Regime Detection', graphitiEntityId: 'regime' }] : []),
    ];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      return new Response(JSON.stringify(url.startsWith('/api/thinkgraph/projection?')
        ? { ...projection(), canonicalEntityDirectory: {
          schemaVersion: 'graph-entity-directory', projectId: 'project-one', complete: true,
          entities: entities(), counts: { engraphis: 0, graphiti: entities().length, total: entities().length },
          revisions: { engraphis: 'think', graphiti: created ? 'new' : 'old' },
          sha256: (created ? 'b' : 'a').repeat(64), bytes: 512, estimatedTokens: 128, readDurationMs: 1,
        } } : { nodes: entities().map(entity => ({ id: entity.graphitiEntityId,
          label: entity.canonicalName, type: 'Entity', properties: {} })), relationships: [] }), { status: 200 });
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one', deckId: 'deck-one', conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));
    const before = createCanonicalEntityMatcher(result.current.projections)!;
    expect(before.segmentMessage('assistant', 'Kronos')[0].target?.canonicalName).toBe('Kronos');
    expect(before.segmentMessage('assistant', 'Regime Detection')[0].target).toBeUndefined();
    const thinkReads = calls.filter(url => url.startsWith('/api/thinkgraph/projection?')).length;
    created = true;
    await act(async () => { GraphStream.connections[0].dispatchEvent(new Event('knowgraph-changed')); });
    await waitFor(() => expect(calls.filter(url => url.startsWith('/api/knowgraph/graph?'))).toHaveLength(2));
    expect(calls.filter(url => url.startsWith('/api/thinkgraph/projection?'))).toHaveLength(thinkReads + 1);
    const after = createCanonicalEntityMatcher(result.current.projections)!;
    expect(after.segmentMessage('assistant', 'Kronos and Regime Detection')
      .filter(segment => segment.target).map(segment => segment.target?.canonicalName))
      .toEqual(['Kronos', 'Regime Detection']);
  });

  it('refreshes committed ThinkGraph data without Main, a Run ID, or a KnowGraph reload', async () => {
    const calls: string[] = [];
    let currentProjection = projection();
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.startsWith('/api/thinkgraph/projection?')) {
        return new Response(JSON.stringify(currentProjection), { status: 200 });
      }
      return new Response(JSON.stringify({ nodes: [], relationships: [] }), { status: 200 });
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one',
      deckId: 'deck-one',
      conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.thinkgraph).toBe('ready'));

    const stream = GraphStream.connections[0];
    expect(stream.url).toBe('/api/thinkgraph/events?projectId=project-one');
    expect(stream.options).toEqual({ withCredentials: true });
    currentProjection = { ...projection(), nodes: [...projection().nodes, { id: 'created-entity', label: 'Created' }] };
    await act(async () => { stream.dispatchEvent(new Event('changed')); });
    await waitFor(() => expect(result.current.projections.thinkgraph.nodes).toHaveLength(3));

    const refresh = calls.filter(url => url.startsWith('/api/thinkgraph/projection?')).at(-1);
    const query = new URLSearchParams(refresh?.split('?')[1] || '');
    expect(query.get('projectId')).toBe('project-one');
    expect(query.has('afterRunId')).toBe(false);
    const knowCalls = calls.filter(url => url.startsWith('/api/knowgraph/graph?'));
    expect(knowCalls).toHaveLength(1);
    expect(calls.some(url => url.includes('/main/'))).toBe(false);
  });

  it('preserves the previous graph and reports a provider read failure after a change', async () => {
    let thinkReads = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith('/api/thinkgraph/projection?')) {
        thinkReads += 1;
        if (thinkReads > 1) {
          return new Response(JSON.stringify({
            error: 'engraphis_unavailable',
          }), { status: 502 });
        }
        return new Response(JSON.stringify(projection()), { status: 200 });
      }
      return new Response(JSON.stringify({ nodes: [], relationships: [] }), { status: 200 });
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one',
      deckId: 'deck-one',
      conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.thinkgraph).toBe('ready'));

    const before = result.current.projections.thinkgraph;
    await act(async () => { GraphStream.connections[0].dispatchEvent(new Event('changed')); });

    expect(result.current.statuses.thinkgraph).toBe('error');
    expect(result.current.errors.thinkgraph).toBe('engraphis_unavailable');
    expect(result.current.projections.thinkgraph).toBe(before);
  });

  it('recovers missed updates on stream readiness and closes on unmount', async () => {
    const calls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url.startsWith('/api/thinkgraph/projection?')) {
        return new Response(JSON.stringify(projection()), { status: 200 });
      }
      return new Response(JSON.stringify({ nodes: [], relationships: [] }), { status: 200 });
    }));
    const { result, unmount } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one', deckId: 'deck-one', conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));

    const stream = GraphStream.connections[0];
    await act(async () => { stream.dispatchEvent(new Event('error')); });
    expect(result.current.errors.stream).toContain('disconnected');
    expect(result.current.errors.thinkgraph).toBeUndefined();
    await act(async () => { stream.dispatchEvent(new Event('ready')); });
    await waitFor(() => expect(result.current.errors.stream).toBeUndefined());
    await waitFor(() => expect(result.current.errors.thinkgraph).toBeUndefined());

    const refresh = calls.filter(url => url.startsWith('/api/thinkgraph/projection?')).at(-1)!;
    const query = new URLSearchParams(refresh.split('?')[1] || '');
    expect(query.get('projectId')).toBe('project-one');
    expect(query.has('afterRunId')).toBe(false);
    expect(calls.filter(url => url.startsWith('/api/knowgraph/graph?'))).toHaveLength(2);
    expect(calls.filter(url => url.startsWith('/api/thinkgraph/projection?'))).toHaveLength(2);
    unmount();
    expect(stream.close).toHaveBeenCalledOnce();
    const reads = calls.length;
    stream.dispatchEvent(new Event('changed'));
    expect(calls).toHaveLength(reads);
  });

  it('sends one exact delete request and refreshes after the server confirms it', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, init });
      if (url.startsWith('/api/thinkgraph/projection?')) {
        return new Response(JSON.stringify(projection()), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ nodes: [], relationships: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one',
      deckId: 'deck-one',
      conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));

    await act(async () => {
      await result.current.removeKnowGraphEvidence('episode-one');
    });

    const deletion = calls.find(call => call.url === '/api/knowgraph/delete-episode');
    expect(deletion?.init?.method).toBe('POST');
    expect(deletion?.init?.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(JSON.parse(String(deletion?.init?.body))).toEqual({
      project_id: 'project-one',
      graphiti_episode_uuid: 'episode-one',
    });
    expect(calls.filter(call => call.url.startsWith('/api/knowgraph/graph?'))).toHaveLength(2);
  });

  it('preserves the current projection and does not refresh after delete refusal', async () => {
    const calls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      calls.push(url);
      if (url === '/api/knowgraph/delete-episode') {
        return new Response(JSON.stringify({ ok: false }), { status: 503 });
      }
      if (url.startsWith('/api/thinkgraph/projection?')) {
        return new Response(JSON.stringify(projection()), { status: 200 });
      }
      return new Response(JSON.stringify({ nodes: [], relationships: [] }), { status: 200 });
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one',
      deckId: 'deck-one',
      conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));
    const before = result.current.projections.knowgraph;

    await expect(result.current.removeKnowGraphEvidence('episode-one')).rejects.toThrow(
      'Could not delete this Know.',
    );

    expect(result.current.projections.knowgraph).toBe(before);
    expect(calls.filter(url => url.startsWith('/api/knowgraph/graph?'))).toHaveLength(1);
  });

  it('refreshes only an opted-in Project, removes retired paths and ignores late structural replies', async () => {
    const projectId = 'project-one';
    const scope = { projectId };
    let revision = 0;
    let finish!: (value: Response) => void;
    const delayed = new Promise<Response>(resolve => { finish = resolve; });
    const feature = (path: string) => ({ id: 'f', label: 'Instrument', authority: 'codegraph',
      properties: { recordKind: 'feature', featureName: 'Instrument', memberFilePaths: [path] } });
    const envelope = (mode: string, nodes: any[]) => Response.json({
      schemaVersion: 'codegraph.read.v1', mode, status: 'ready', scope, truncated: false, errors: [],
      freshness: { status: 'current', coverage: { generationMatches: true, generation: String(revision), paths: [] } },
      projection: { schemaVersion: 'codegraph.projection.v1', authority: 'codegraph', projectId, nodes, edges: [] },
    });
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/thinkgraph/projection?')) return Response.json(projection());
      if (url.startsWith('/api/knowgraph/graph?')) return Response.json({ nodes: [], relationships: [] });
      const body = JSON.parse(String(init?.body));
      if (url === '/api/thinkgraph/code-categories') return Response.json({
        active: true, projectId, visible: true, selectedIds: ['f'], selectionId: 'same', revision,
      });
      if (body.mode === 'file') return delayed;
      revision += 1;
      return envelope('projection', [feature(revision === 1 ? 'client/old.ts' : 'client/new.ts')]);
    }));
    const { result, unmount } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId, deckId: 'deck-one', conversationId: 'one',
    }));
    const notify = (id: string) => GraphStream.connections[0].dispatchEvent(new MessageEvent('codegraph-changed',
      { data: JSON.stringify({ projectId: id }) }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));
    act(() => { notify(projectId); });
    expect(revision).toBe(0);
    await act(async () => { await result.current.loadCodeGraph(); });
    act(() => { notify('elsewhere'); });
    expect(revision).toBe(1);
    const pending = result.current.readCodeGraphFiles(['client/old.ts']);
    act(() => { notify(projectId); });
    await waitFor(() => expect(result.current.codeGraph.checkoutRevision).toBe(2));
    await act(async () => {
      finish(envelope('file', [{ id: 'old', label: 'old.ts', authority: 'codegraph',
        properties: { recordKind: 'file', filePath: 'client/old.ts', qualifiedName: 'old' } }]));
      expect(await pending).toBeNull();
    });
    expect(result.current.codeGraph.projection.nodes).toEqual([feature('client/new.ts')]);
    expect(result.current.codeGraph.selectedCategoryIds).toEqual(['f']);
    act(() => { notify(projectId); });
    await waitFor(() => expect(result.current.codeGraph.checkoutRevision).toBe(3));
    expect(result.current.codeGraph.projection.nodes).toHaveLength(1);
    unmount();
    notify(projectId);
    expect(revision).toBe(3);
  });

  it('loads CodeGraph on demand, accumulates file connections, and reads source explicitly', async () => {
    const codeBodies: Record<string, unknown>[] = [];
    const categoryBodies: Record<string, unknown>[] = [];
    let confirmCategories!: (response: Response) => void;
    const categoryResponse = new Promise<Response>(resolve => { confirmCategories = resolve; });
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith('/api/thinkgraph/projection?')) {
        return new Response(JSON.stringify(projection()), { status: 200 });
      }
      if (url.startsWith('/api/knowgraph/graph?')) {
        return new Response(JSON.stringify({ nodes: [], relationships: [] }), { status: 200 });
      }
      if (url === '/api/thinkgraph/code-categories') {
        categoryBodies.push(JSON.parse(String(init?.body || '{}')) as Record<string, unknown>);
        return categoryResponse;
      }
      if (url === '/api/codegraph/read') {
        const body = JSON.parse(String(init?.body || '{}')) as Record<string, unknown>;
        codeBodies.push(body);
        const mode = String(body.mode);
        const scope = {
          projectId: 'project-one', deckId: 'deck_builder', cardId: 'builder',
          cbmProject: 'C-Projects-LiquidAIty-main',
        };
        if (mode === 'projection') {
          return new Response(JSON.stringify({
            schemaVersion: 'codegraph.read.v1', status: 'ready', mode, scope,
            projection: {
              schemaVersion: 'codegraph.projection.v1', authority: 'codegraph',
              projectId: 'project-one', nodes: [{
                id: 'file:one', label: 'one.ts', authority: 'codegraph',
                type: 'File', etype: 'File', properties: {
                  recordKind: 'file', filePath: 'client/one.ts', qualifiedName: 'file:one',
                },
              }], edges: [],
            },
            fileSource: null, freshness: { status: 'unverified', coverage: null },
            truncated: false, errors: [],
          }), { status: 200 });
        }
        if (mode === 'file') {
          expect(Array.isArray(body.filePaths)).toBe(true);
          const filePath = String((body.filePaths as string[])[0]);
          const second = filePath === 'client/two.ts';
          if (filePath === 'client/missing.ts') return new Response(JSON.stringify({
            schemaVersion: 'codegraph.read.v1', status: 'partial', mode, scope,
            projection: { schemaVersion: 'codegraph.projection.v1', authority: 'codegraph',
              projectId: 'project-one', nodes: [], edges: [] },
            fileSource: null, freshness: { status: 'unverified', coverage: null }, truncated: false,
            errors: [{ purpose: 'connections', operation: 'cbm.query_graph', code: 'codegraph_file_not_indexed', filePath }],
          }));
          return new Response(JSON.stringify({
            schemaVersion: 'codegraph.read.v1', status: 'ready', mode, scope,
            projection: {
              schemaVersion: 'codegraph.projection.v1', authority: 'codegraph',
              projectId: 'project-one', nodes: [
                { id: second ? 'file:two' : 'file:one', label: second ? 'two.ts' : 'one.ts', authority: 'codegraph', type: 'File', etype: 'File', properties: { recordKind: 'file', filePath, qualifiedName: second ? 'file:two' : 'file:one' } },
                { id: second ? 'file:stop' : 'file:run', label: second ? 'stop.ts' : 'run.ts', authority: 'codegraph', type: 'File', etype: 'File', properties: { recordKind: 'file', filePath: second ? 'client/stop.ts' : 'client/run.ts', qualifiedName: second ? 'file:stop' : 'file:run' } },
              ],
              edges: [{ id: second ? 'calls-stop' : 'calls-run', source: second ? 'file:two' : 'file:one', target: second ? 'file:stop' : 'file:run', predicate: 'CALLS', properties: { structuralAuthority: 'cbm' } }],
            },
            fileSource: null, freshness: { status: 'current', coverage: {} },
            truncated: false, errors: [],
          }), { status: 200 });
        }
        return new Response(JSON.stringify({
          schemaVersion: 'codegraph.read.v1', status: 'ready', mode, scope,
          projection: null,
          fileSource: {
            graphSystem: 'repository', sourceReference: 'source-file:client/one.ts', recordKind: 'file',
            type: 'File', title: 'one.ts', content: 'export function run() {}',
            properties: { project: 'C-Projects-LiquidAIty-main', file: 'client/one.ts', startLine: 1, endLine: 1 },
            provenance: {}, asOf: '2026-10-17T00:00:00Z',
            readOperation: 'repository-file', truncated: false,
          },
          freshness: { status: 'unverified', coverage: null },
          truncated: false, errors: [],
        }), { status: 200 });
      }
      throw new Error(`Unexpected request: ${url}`);
    }));
    const { result } = renderHook(() => useAgentBuilderKnowledgeGraphs({
      projectId: 'project-one', deckId: 'deck-one', conversationId: 'conversation-one',
    }));
    await waitFor(() => expect(result.current.statuses.knowgraph).toBe('ready'));
    expect(codeBodies).toEqual([]);
    expect(categoryBodies).toEqual([]);

    let loading!: ReturnType<typeof result.current.loadCodeGraph>;
    act(() => { loading = result.current.loadCodeGraph(); });
    await waitFor(() => expect(categoryBodies).toHaveLength(1));
    expect(result.current.codeGraph.status).toBe('loading');
    expect(result.current.codeGraph.projection.nodes).toHaveLength(0);
    await act(async () => {
      confirmCategories(new Response(JSON.stringify({ ok: true, active: true, visible: true,
        selectionId: 'selection-one', revision: 1, selectedIds: [], categories: [], selectedFiles: [] }), { status: 200 }));
      await loading;
    });
    expect(result.current.codeGraph.status).toBe('ready');
    expect(result.current.codeGraph.visible).toBe(true);
    expect(codeBodies).toEqual([{ projectId: 'project-one', mode: 'projection' }]);
    expect(categoryBodies).toHaveLength(1);
    expect(categoryBodies[0]).toMatchObject({ projectId: 'project-one', categories: [] });

    await act(async () => { await result.current.readCodeGraphFiles(['client/one.ts']); });
    expect(result.current.codeGraph.projection.nodes.map(node => node.id))
      .toEqual(['file:one', 'file:run']);
    expect(result.current.codeGraph.projection.edges[0].predicate).toBe('CALLS');
    await act(async () => { await result.current.readCodeGraphFiles(['client/missing.ts']); });
    expect(result.current.codeGraph.warning).toContain('missing.ts. Callers and dependencies are unknown');

    await act(async () => { await result.current.readCodeGraphFiles(['client/two.ts']); });
    expect(result.current.codeGraph.warning).toBeNull();
    expect(result.current.codeGraph.projection.nodes.map(node => node.id))
      .toEqual(['file:one', 'file:run', 'file:two', 'file:stop']);
    expect(result.current.codeGraph.projection.edges.map(edge => edge.id))
      .toEqual(['calls-run', 'calls-stop']);

    let source: CodeGraphFileSource | null = null;
    await act(async () => {
      source = await result.current.readCodeGraphSource('client/one.ts');
    });
    expect(source).toMatchObject({
      sourceReference: 'source-file:client/one.ts', content: 'export function run() {}',
    });
    expect(result.current.codeGraph.freshness).toBe('unverified');
    expect(codeBodies.at(-1)).toEqual({
      projectId: 'project-one', mode: 'source', filePath: 'client/one.ts',
    });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
