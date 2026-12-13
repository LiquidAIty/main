/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: This file owns the Project graph workspace's independent provider load, error, refresh, removal, and opt-in Code state.
 * Entity: ThinkGraph
 * Relationship: Reads Engraphis projections, retries transient Python rails startup failures, and subscribes to graph commits independently of Main chat.
 * Entity: KnowGraph
 * Relationship: Validates Entity-only Graphiti projections, bounds read retries, and refreshes on KnowGraph change notifications or confirmed Know removal.
 * Entity: CodeGraph
 * Relationship: This file loads CodeGraph on demand, validates and accumulates File connections, and opens repository File text only by explicit action.
 * Entity: Jev Decisions
 * Relationship: This file applies validated Jev relationship physics locally to the KnowGraph presentation without modifying provider data.
 * Entity: WorldView
 * Relationship: Delivers scoped globe commands from the existing Project stream to its mounted view and returns the actual result without replaying commands.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import type { GraphProjectionV1 } from '../../../components/knowledge/knowledgeGraphProjection';
import {
  emptyCodeGraphProjection,
  mergeCodeGraphProjections,
  validateCodeGraphReadEnvelope,
  type CodeGraphFileSource,
} from '../../../components/knowledge/codeGraphProjection';
import { applyJevGraphPhysics } from '../../../components/knowledge/jevGraphPhysics';
import { applicationApiUrl, applicationFetch } from '../../../lib/applicationApi';
import type { KnowledgeGraphKind } from '../../../types/agentgraph';
import type { GodsEyeBridge } from '../../../components/worldsignal/GodsEyeSurface';

type KnowledgeGraphState = {
  activityRevision: number;
  projections: Record<KnowledgeGraphKind, GraphProjectionV1>;
  errors: Partial<Record<KnowledgeGraphKind, string>>;
  statuses: Record<KnowledgeGraphKind, 'idle' | 'loading' | 'ready' | 'error'>;
  removeThinkGraphEvidence: (memoryId: string) => Promise<void>;
  removeKnowGraphEvidence: (episodeId: string) => Promise<void>;
  removeEmptyEntity: (authority: KnowledgeGraphKind, entityId: string) => Promise<void>;
  refreshThinkGraph: () => Promise<void>;
  codeGraph: {
    projection: GraphProjectionV1;
    status: 'idle' | 'loading' | 'ready' | 'error';
    error: string | null;
    warning: string | null;
    freshness: string;
    selectedCategoryIds?: string[];
    visible?: boolean;
    selectionId?: string;
  };
  loadCodeGraph: () => Promise<GraphProjectionV1 | null>;
  readCodeGraphFiles: (filePaths: string[]) => Promise<GraphProjectionV1 | null>;
  readCodeGraphSource: (filePath: string) => Promise<CodeGraphFileSource | null>;
  configureCodeCategories: (change: { enable?: string[]; disable?: string[]; visible?: boolean }) => Promise<void>;
};

const GRAPH_STARTUP_RETRY_DELAYS_MS = [250, 750, 1_500] as const;

function waitForRetry(delayMs: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const finish = () => {
      window.clearTimeout(timer);
      signal.removeEventListener('abort', finish);
      resolve();
    };
    const timer = window.setTimeout(finish, delayMs);
    signal.addEventListener('abort', finish, { once: true });
  });
}

function isRecord(value: unknown): value is Record<string, any> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function codeGraphMessage(value: {
  status: string;
  errors: Array<{ code: string }>;
}, fallback: string): string {
  const counts = new Map<string, number>();
  for (const { code } of value.errors) if (code) counts.set(code, (counts.get(code) || 0) + 1);
  return [...counts].map(([code, count]) => count > 1 ? `${code} (${count} reads)` : code).join(' · ')
    || (value.status === 'not_found' ? 'codegraph_record_not_found' : fallback);
}

function emptyProjection(
  graph: KnowledgeGraphKind,
  projectId: string,
): GraphProjectionV1 {
  return {
    schemaVersion: `${graph}.projection.v1`,
    authority: graph,
    projectId,
    counts: { nodes: 0, edges: 0 },
    nodes: [],
    edges: [],
  };
}

function emptyGraphs(projectId: string): Record<KnowledgeGraphKind, GraphProjectionV1> {
  return {
    thinkgraph: emptyProjection('thinkgraph', projectId),
    knowgraph: emptyProjection('knowgraph', projectId),
  };
}

function knowGraphProjection(
  payload: Record<string, any>,
  projectId: string,
): GraphProjectionV1 {
  if (!Array.isArray(payload.nodes) || !Array.isArray(payload.relationships)
    || payload.nodes.some((node: any) => !isRecord(node)
      || typeof node.id !== 'string' || !node.id || typeof node.label !== 'string')
    || payload.relationships.some((edge: any) => !isRecord(edge)
      || typeof edge.id !== 'string' || !edge.id
      || typeof edge.from !== 'string' || !edge.from
      || typeof edge.to !== 'string' || !edge.to
      || typeof edge.type !== 'string' || !edge.type)) {
    throw new Error('invalid_knowgraph_projection');
  }
  if (payload.nodes.some((node: any) => node.type !== 'Entity')) {
    throw new Error('invalid_knowgraph_projection');
  }
  const entityIds = new Set(payload.nodes.map((node: any) => node.id));
  if (payload.relationships.some((edge: any) => (
    !entityIds.has(edge.from) || !entityIds.has(edge.to)
  ))) throw new Error('invalid_knowgraph_projection');
  const nodes = payload.nodes.map((node: any) => ({
    ...node,
    canonicalName: node.label,
    entityKind: node.type,
    projectId,
  }));
  return applyJevGraphPhysics({
    ...emptyProjection('knowgraph', projectId),
    nodes,
    edges: payload.relationships
      .map((edge: any) => ({
        ...edge,
        source: edge.from,
        target: edge.to,
        predicate: edge.type,
      })),
    counts: {
      nodes: nodes.length,
      edges: payload.relationships.length,
    },
  }, 'balanced');
}

export default function useAgentBuilderKnowledgeGraphs({
  projectId,
  deckId,
  conversationId,
  worldView,
}: {
  projectId: string;
  deckId: string;
  conversationId: string;
  worldView?: { cardId: string; bridge: Pick<GodsEyeBridge, 'executeAction'> } | null;
}): KnowledgeGraphState {
  const worldViewRef = useRef(worldView);
  worldViewRef.current = worldView;
  const [projections, setProjections] = useState(() => emptyGraphs(projectId));
  const [activityRevision, setActivityRevision] = useState(0);
  const [errors, setErrors] = useState<Partial<Record<KnowledgeGraphKind, string>>>({});
  const [statuses, setStatuses] = useState<KnowledgeGraphState['statuses']>({
    thinkgraph: 'loading',
    knowgraph: 'loading',
  });
  const thinkRequestRef = useRef(0);
  const knowRequestRef = useRef(0);
  const thinkAbortRef = useRef<AbortController | null>(null);
  const knowAbortRef = useRef<AbortController | null>(null);
  const [codeGraph, setCodeGraph] = useState<KnowledgeGraphState['codeGraph']>(() => ({
    projection: emptyCodeGraphProjection(projectId),
    status: 'idle',
    error: null,
    warning: null,
    freshness: 'unverified',
  }));
  const codeProjectionRequestRef = useRef(0);
  const selectionRef = useRef({ projectId, revision: -1, selectionId: '' });
  const applyCodeSelection = useCallback((value: any) => {
    if (selectionRef.current.projectId !== projectId)
      selectionRef.current = { projectId, revision: -1, selectionId: '' };
    if (!value.active || !Array.isArray(value.selectedIds) || typeof value.revision !== 'number'
      || value.revision < selectionRef.current.revision) return;
    selectionRef.current = { projectId, revision: value.revision, selectionId: value.selectionId };
    setCodeGraph(current => ({ ...current, selectedCategoryIds: value.selectedIds,
      visible: value.visible, selectionId: value.selectionId, warning: value.reason || null }));
  }, [projectId]);
  const codeSourceRequestRef = useRef(0);
  const codeProjectionAbortRef = useRef<AbortController | null>(null);
  const codeFileReads = useRef(new Set<AbortController>());
  const codeSourceAbortRef = useRef<AbortController | null>(null);

  const refreshThinkGraph = useCallback(async () => {
    const requestId = ++thinkRequestRef.current;
    thinkAbortRef.current?.abort();
    const controller = new AbortController();
    thinkAbortRef.current = controller;
    if (!projectId.trim()) {
      setStatuses((current) => ({ ...current, thinkgraph: 'ready' }));
      return;
    }
    setStatuses((current) => ({ ...current, thinkgraph: 'loading' }));
    try {
      const query = new URLSearchParams({ projectId });
      const read = async () => {
        const response = await applicationFetch(`/api/thinkgraph/projection?${query}`, { signal: controller.signal });
        return { response, payload: await response.json().catch(() => null) };
      };
      let { response, payload } = await read();
      for (const delay of GRAPH_STARTUP_RETRY_DELAYS_MS) {
        if (response.ok || !isRecord(payload) || !String(payload.error || '').includes('PYTHON_RAILS_UNAVAILABLE')) break;
        await waitForRetry(delay, controller.signal);
        if (controller.signal.aborted || requestId !== thinkRequestRef.current) return;
        ({ response, payload } = await read());
      }
      if (!response.ok) {
        throw new Error(String(
          isRecord(payload) && payload.error
            ? payload.error
            : `thinkgraph_http_${response.status}`,
        ));
      }
      if (!isRecord(payload) || payload.schemaVersion !== 'thinkgraph.engraphis.v1'
        || payload.authority !== 'engraphis'
        || payload.projectId !== projectId
        || !Array.isArray(payload.nodes)
        || !Array.isArray(payload.edges)) {
        throw new Error('invalid_thinkgraph_projection');
      }
      if (requestId !== thinkRequestRef.current) return;
      setProjections((current) => ({
        ...current,
        thinkgraph: payload as GraphProjectionV1,
      }));
      setErrors((current) => ({ ...current, thinkgraph: undefined }));
      setStatuses((current) => ({ ...current, thinkgraph: 'ready' }));
    } catch (error) {
      if (controller.signal.aborted || requestId !== thinkRequestRef.current) return;
      setErrors((current) => ({
        ...current,
        thinkgraph: error instanceof Error ? error.message : String(error),
      }));
      setStatuses((current) => ({ ...current, thinkgraph: 'error' }));
    }
  }, [projectId]);

  const refreshKnowGraph = useCallback(async (): Promise<boolean> => {
    const requestId = ++knowRequestRef.current;
    knowAbortRef.current?.abort();
    const controller = new AbortController();
    knowAbortRef.current = controller;
    if (!projectId.trim()) {
      setStatuses((current) => ({ ...current, knowgraph: 'ready' }));
      return true;
    }
    setStatuses((current) => ({ ...current, knowgraph: 'loading' }));
    let lastFailure: unknown = null;
    for (let attempt = 0; attempt <= GRAPH_STARTUP_RETRY_DELAYS_MS.length; attempt += 1) {
      if (requestId !== knowRequestRef.current) return false;
      try {
        const query = new URLSearchParams({ projectId, complete: 'true' });
        const response = await applicationFetch(`/api/knowgraph/graph?${query}`, {
          signal: controller.signal,
        });
        const payload = await response.json().catch(() => null);
        if (!response.ok || !isRecord(payload)) throw new Error('Knowledge could not be loaded.');
        if (requestId !== knowRequestRef.current) return false;
        setProjections((current) => ({
          ...current,
          knowgraph: knowGraphProjection(payload, projectId),
        }));
        setErrors((current) => ({ ...current, knowgraph: undefined }));
        setStatuses((current) => ({ ...current, knowgraph: 'ready' }));
        return true;
      } catch (error) {
        lastFailure = error;
        if (controller.signal.aborted || requestId !== knowRequestRef.current) return false;
        if (attempt >= GRAPH_STARTUP_RETRY_DELAYS_MS.length) break;
        await waitForRetry(GRAPH_STARTUP_RETRY_DELAYS_MS[attempt], controller.signal);
      }
    }
    setErrors((current) => ({
      ...current,
      knowgraph: lastFailure instanceof Error ? lastFailure.message : String(lastFailure),
    }));
    setStatuses((current) => ({ ...current, knowgraph: 'error' }));
    return false;
  }, [projectId]);

  useEffect(() => {
    setErrors({});
    setProjections(emptyGraphs(projectId));
    setStatuses({ thinkgraph: 'loading', knowgraph: 'loading' });
    setCodeGraph({
      projection: emptyCodeGraphProjection(projectId),
      status: 'idle',
      error: null,
      warning: null,
      freshness: 'unverified',
    });
    codeProjectionRequestRef.current += 1;
    codeSourceRequestRef.current += 1;
    codeProjectionAbortRef.current?.abort();
    for (const read of codeFileReads.current) read.abort();
    codeSourceAbortRef.current?.abort();
    void refreshThinkGraph();
    void refreshKnowGraph();
    return () => {
      thinkRequestRef.current += 1;
      knowRequestRef.current += 1;
      thinkAbortRef.current?.abort();
      knowAbortRef.current?.abort();
      codeProjectionRequestRef.current += 1;
      codeSourceRequestRef.current += 1;
      codeProjectionAbortRef.current?.abort();
      for (const read of codeFileReads.current) read.abort();
      codeSourceAbortRef.current?.abort();
    };
  }, [conversationId, deckId, projectId, refreshKnowGraph, refreshThinkGraph]);

  useEffect(() => {
    if (!projectId.trim()) return undefined;
    const query = new URLSearchParams({ projectId });
    const mountedWorldView = worldView;
    if (mountedWorldView) query.set('worldViewCardId', mountedWorldView.cardId);
    const stream = new EventSource(applicationApiUrl(`/api/thinkgraph/events?${query}`), { withCredentials: true });
    let connectionId = '';
    let disposed = false;
    const actions = new Map<string, AbortController>();
    const refresh = () => { void refreshThinkGraph(); };
    const refreshActivity = () => setActivityRevision(revision => revision + 1);
    const refreshKnow = () => {
      void refreshKnowGraph();
      // The shared Entity directory is returned with the Think projection.
      // A newly stored Know Entity must become linkable in the same update.
      void refreshThinkGraph();
    };
    const disconnected = () => {
      setErrors(current => ({ ...current, thinkgraph: 'ThinkGraph live updates disconnected. Reconnecting.' }));
    };
    const categoriesChanged = (event: MessageEvent) => {
      const value = JSON.parse(event.data);
      if (value.projectId === projectId) applyCodeSelection(value);
    };
    const ready = (event: MessageEvent) => {
      if (mountedWorldView) connectionId = JSON.parse(event.data).connectionId || '';
      refreshKnow();
    };
    const cancelAction = (event: MessageEvent) => {
      actions.get(JSON.parse(event.data).requestId)?.abort();
    };
    const runWorldViewAction = async (event: Event) => {
      const command = JSON.parse((event as MessageEvent).data);
      if (!mountedWorldView || disposed || command.projectId !== projectId
        || command.cardId !== mountedWorldView.cardId || command.connectionId !== connectionId
        || worldViewRef.current?.bridge !== mountedWorldView.bridge || actions.has(command.requestId)) return;
      const controller = new AbortController();
      actions.set(command.requestId, controller);
      let result: unknown;
      try {
        result = await mountedWorldView.bridge.executeAction(command.action, command.arguments,
          { signal: controller.signal });
      } catch (error) {
        result = { ok: false, error: error instanceof Error ? error.message : 'worldview_action_failed' };
      } finally { actions.delete(command.requestId); }
      if (disposed || controller.signal.aborted) return;
      // A failed acknowledgement is not retried: the camera may already have moved.
      try {
        await applicationFetch('/api/thinkgraph/worldview-action-result', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, cardId: command.cardId, connectionId,
            requestId: command.requestId, result: isRecord(result) ? result : { value: result } }),
        });
      } catch { /* The original tool reports an unconfirmed result on timeout. */ }
    };
    stream.addEventListener('ready', ready as EventListener);
    stream.addEventListener('changed', refresh);
    stream.addEventListener('knowgraph-changed', refreshKnow);
    stream.addEventListener('agent-activity', refreshActivity);
    stream.addEventListener('ready', refreshActivity);
    stream.addEventListener('code-categories', categoriesChanged as EventListener);
    stream.addEventListener('error', disconnected);
    stream.addEventListener('worldview-action', runWorldViewAction as EventListener);
    stream.addEventListener('worldview-cancel', cancelAction as EventListener);
    return () => {
      disposed = true;
      for (const controller of actions.values()) controller.abort();
      stream.removeEventListener('ready', ready as EventListener);
      stream.removeEventListener('changed', refresh);
      stream.removeEventListener('knowgraph-changed', refreshKnow);
      stream.removeEventListener('agent-activity', refreshActivity);
      stream.removeEventListener('ready', refreshActivity);
      stream.removeEventListener('code-categories', categoriesChanged as EventListener);
      stream.removeEventListener('error', disconnected);
      stream.removeEventListener('worldview-action', runWorldViewAction as EventListener);
      stream.removeEventListener('worldview-cancel', cancelAction as EventListener);
      stream.close();
    };
  }, [projectId, refreshKnowGraph, refreshThinkGraph, applyCodeSelection, worldView?.cardId, worldView?.bridge]);

  const loadCodeGraph = useCallback(async (): Promise<GraphProjectionV1 | null> => {
    const requestId = ++codeProjectionRequestRef.current;
    codeProjectionAbortRef.current?.abort();
    const controller = new AbortController();
    codeProjectionAbortRef.current = controller;
    if (!projectId.trim()) {
      setCodeGraph(current => ({ ...current, status: 'ready' }));
      return emptyCodeGraphProjection(projectId);
    }
    setCodeGraph(current => ({
      ...current, status: 'loading', error: null, warning: null,
    }));
    try {
      const response = await applicationFetch('/api/codegraph/read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, mode: 'projection' }),
        signal: controller.signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(String(payload?.error || `codegraph_http_${response.status}`));
      }
      const envelope = validateCodeGraphReadEnvelope(payload, {
        projectId, mode: 'projection',
      });
      if (requestId !== codeProjectionRequestRef.current) return null;
      if (!envelope.projection || ['unavailable', 'not_found'].includes(envelope.status)) {
        throw new Error(codeGraphMessage(envelope, 'codegraph_projection_unavailable'));
      }
      let warning = envelope.status === 'partial'
        ? codeGraphMessage(envelope, 'codegraph_projection_partial')
        : null;
      let selection: Record<string, unknown> | null = null;
      try {
        const configured = await applicationFetch('/api/thinkgraph/code-categories', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ projectId, categories: envelope.projection.nodes
            .filter(node => node.properties?.recordKind === 'feature')
            .map(node => ({ id: node.id, label: node.label, memberFilePaths: node.properties?.memberFilePaths || [] })) }),
          signal: controller.signal,
        });
        const value = await configured.json();
        if (configured.ok && value?.active) selection = value;
        else warning ||= value?.error || 'codegraph_view_not_active';
      } catch (error) {
        warning ||= error instanceof Error ? error.message : String(error);
      }
      if (controller.signal.aborted || requestId !== codeProjectionRequestRef.current) return null;
      setCodeGraph(current => ({
        ...current,
        projection: mergeCodeGraphProjections({ ...current.projection,
          nodes: current.projection.nodes.filter(node => node.properties?.recordKind === 'file'),
          edges: current.projection.edges.filter(edge => edge.properties?.structuralAuthority === 'cbm'),
        }, envelope.projection!),
        status: 'ready',
        error: null,
        warning,
        freshness: envelope.freshness.status,
      }));
      if (selection) applyCodeSelection(selection);
      return envelope.projection;
    } catch (error) {
      if (controller.signal.aborted || requestId !== codeProjectionRequestRef.current) return null;
      const message = error instanceof Error ? error.message : String(error);
      setCodeGraph(current => ({
        ...current, status: 'error', error: message, warning: null,
      }));
      return null;
    }
  }, [projectId, applyCodeSelection]);

  const configureCodeCategories = useCallback(async (change: { enable?: string[]; disable?: string[]; visible?: boolean }) => {
    try {
      const response = await applicationFetch('/api/thinkgraph/code-categories', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, ...change, selectionId: selectionRef.current.selectionId }),
      });
      const result = await response.json();
      if (!response.ok || !result.active) throw new Error(result.error || 'codegraph_view_not_active');
      applyCodeSelection(result);
    } catch (error) {
      setCodeGraph(current => ({ ...current, warning: error instanceof Error ? error.message : String(error) }));
    }
  }, [projectId, applyCodeSelection]);

  const readCodeGraphFiles = useCallback(async (
    filePaths: string[],
  ): Promise<GraphProjectionV1 | null> => {
    const controller = new AbortController();
    codeFileReads.current.add(controller);
    try {
      const response = await applicationFetch('/api/codegraph/read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, mode: 'file', filePaths }),
        signal: controller.signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(String(payload?.error || `codegraph_http_${response.status}`));
      const envelope = validateCodeGraphReadEnvelope(payload, { projectId, mode: 'file' });
      if (controller.signal.aborted) return null;
      if (!envelope.projection || ['unavailable', 'not_found'].includes(envelope.status)) {
        throw new Error(codeGraphMessage(envelope, 'codegraph_file_unavailable'));
      }
      setCodeGraph(current => ({
        ...current,
        projection: mergeCodeGraphProjections(
          current.projection, envelope.projection!,
        ),
        status: 'ready',
        error: null,
        warning: envelope.status === 'partial'
          ? codeGraphMessage(envelope, 'codegraph_file_partial')
          : null,
        freshness: envelope.freshness.status,
      }));
      return envelope.projection;
    } catch (error) {
      if (controller.signal.aborted) return null;
      throw error;
    } finally {
      codeFileReads.current.delete(controller);
    }
  }, [projectId]);

  const readCodeGraphSource = useCallback(async (
    filePath: string,
  ): Promise<CodeGraphFileSource | null> => {
    const requestId = ++codeSourceRequestRef.current;
    codeSourceAbortRef.current?.abort();
    const controller = new AbortController();
    codeSourceAbortRef.current = controller;
    try {
      const response = await applicationFetch('/api/codegraph/read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, mode: 'source', filePath }),
        signal: controller.signal,
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(String(payload?.error || `codegraph_http_${response.status}`));
      const envelope = validateCodeGraphReadEnvelope(payload, { projectId, mode: 'source' });
      if (requestId !== codeSourceRequestRef.current) return null;
      if (!envelope.fileSource || ['unavailable', 'not_found'].includes(envelope.status)) {
        throw new Error(codeGraphMessage(envelope, 'codegraph_source_unavailable'));
      }
      if (envelope.projection || envelope.status === 'partial') {
        setCodeGraph(current => ({
          ...current,
          projection: envelope.projection
            ? mergeCodeGraphProjections(current.projection, envelope.projection) : current.projection,
          warning: envelope.status === 'partial'
            ? codeGraphMessage(envelope, 'codegraph_connections_partial') : null,
        }));
      }
      return envelope.fileSource;
    } catch (error) {
      if (controller.signal.aborted || requestId !== codeSourceRequestRef.current) return null;
      throw error;
    }
  }, [projectId]);

  const removeThinkGraphEvidence = useCallback(async (memoryId: string) => {
    const response = await applicationFetch('/api/thinkgraph/retire', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId, memoryId }),
    });
    if (!response.ok) throw new Error('Could not remove this item.');
    await refreshThinkGraph();
  }, [projectId, refreshThinkGraph]);

  const removeKnowGraphEvidence = useCallback(async (episodeId: string) => {
    const response = await applicationFetch('/api/knowgraph/delete-episode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        project_id: projectId,
        graphiti_episode_uuid: episodeId,
      }),
    });
    if (!response.ok) throw new Error('Could not delete this Know.');
    await Promise.all([refreshKnowGraph(), refreshThinkGraph()]);
  }, [projectId, refreshKnowGraph, refreshThinkGraph]);

  const removeEmptyEntity = useCallback(async (authority: KnowledgeGraphKind, entityId: string) => {
    const response = await applicationFetch(`/api/${authority}/remove-entity`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId, entityId, confirmed: true }) });
    const result = await response.json().catch(() => null);
    if (!response.ok || result?.ok !== true) throw new Error(String(result?.error || 'Entity removal failed.'));
    if (authority === 'knowgraph') await Promise.all([refreshKnowGraph(), refreshThinkGraph()]);
    else await refreshThinkGraph();
  }, [projectId, refreshKnowGraph, refreshThinkGraph]);

  return {
    projections,
    errors,
    statuses,
    removeThinkGraphEvidence,
    removeKnowGraphEvidence,
    removeEmptyEntity,
    activityRevision,
    refreshThinkGraph,
    codeGraph,
    loadCodeGraph,
    readCodeGraphFiles,
    readCodeGraphSource,
    configureCodeCategories,
  };
}
