/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: Manages provider reads and yields this tab’s passive event stream for Home media or a stalled mission lookup.
 * Entity: ThinkGraph
 * Relationship: Reads Engraphis projections, retries transient Python rails startup failures, and subscribes to graph commits independently of Main chat.
 * Entity: KnowGraph
 * Relationship: Validates Entity-only Graphiti projections, bounds read retries, and refreshes on KnowGraph change notifications or confirmed Know removal.
 * Entity: CodeGraph
 * Relationship: Refreshes CodeGraph on scoped checkout changes and exposes those changes to the CodeForest workbench.
 * Entity: Jev Decisions
 * Relationship: This file applies validated Jev relationship physics locally to the KnowGraph presentation without modifying provider data.
 * Entity: WorldView
 * Relationship: Delivers scoped globe commands from the existing Project stream to its mounted view and returns the actual result without replaying commands.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import type { GraphProjectionV1 } from '../../../components/knowledge/knowledgeGraphProjection';
import {
  codeIndexHealth,
  type CodeIndexHealth,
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
  codeRevision: number;
  viewRevision: number;
  deepthought: string | null;
  clearDeepthought: () => void;
  projections: Record<KnowledgeGraphKind, GraphProjectionV1>;
  errors: Partial<Record<KnowledgeGraphKind | 'stream', string>>;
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
    index?: CodeIndexHealth;
    checkoutRevision?: number;
    refreshing?: boolean;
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

// HTTP/1 event streams share the browser's per-origin connection pool with
// authenticated Project reads. Only yield this document's own passive stream.
const passiveStreams = new Map<string, () => void>();
export function yieldGraphStream(projectId: string) {
  passiveStreams.get(projectId)?.();
}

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

function codeCategories(projection: GraphProjectionV1) {
  return projection.nodes.filter(node => node.properties?.recordKind === 'feature')
    .map(node => ({ id: node.id, label: node.label, memberFilePaths: node.properties?.memberFilePaths || [] }));
}

async function postCodeSelection(projectId: string, change: object, signal?: AbortSignal) {
  const response = await applicationFetch('/api/thinkgraph/code-categories', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ projectId, ...change }), signal,
  });
  const result = await response.json();
  if (!response.ok || !result?.active) throw new Error(result?.error || 'codegraph_view_not_active');
  return result;
}

function codeGraphMessage(value: {
  status: string;
  errors: Array<{ code: string; filePath?: unknown }>;
}, fallback: string): string {
  const counts = new Map<string, number>();
  const missing = new Set<string>();
  for (const { code, filePath } of value.errors) {
    if (code === 'codegraph_file_not_indexed' && typeof filePath === 'string' && filePath)
      missing.add(filePath);
    else if (code) counts.set(code, (counts.get(code) || 0) + 1);
  }
  const details = [...counts].map(([code, count]) => count > 1 ? `${code} (${count} reads)` : code);
  if (missing.size) {
    const names = [...missing].slice(0, 3).map(path => path.split('/').pop()).join(', ');
    const more = missing.size > 3 ? ` and ${missing.size - 3} more` : '';
    details.unshift(`The index is missing ${names}${more}. Callers and dependencies are unknown for ${missing.size === 1 ? 'this file' : 'these files'}.`);
  }
  return details.join(' · ')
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
  homeVisible = false,
  worldView,
}: {
  projectId: string;
  deckId: string;
  conversationId: string;
  homeVisible?: boolean;
  worldView?: { cardId: string; bridge: Pick<GodsEyeBridge, 'executeAction'> } | null;
}): KnowledgeGraphState {
  const worldViewRef = useRef(worldView);
  worldViewRef.current = worldView;
  const [projections, setProjections] = useState(() => emptyGraphs(projectId));
  const [activityRevision, setActivityRevision] = useState(0);
  const [codeRevision, setCodeRevision] = useState(0);
  const [streamPaused, setStreamPaused] = useState(false);
  useEffect(() => {
    const foreground = () => setStreamPaused(document.hidden);
    document.addEventListener('visibilitychange', foreground);
    window.addEventListener('focus', foreground);
    return () => {
      document.removeEventListener('visibilitychange', foreground);
      window.removeEventListener('focus', foreground);
    };
  }, [projectId]);
  const [viewRevision, setViewRevision] = useState(0);
  const [deepthought, setDeepthought] = useState<string | null>(null);
  const clearDeepthought = useCallback(() => setDeepthought(null), []);
  const recovering = useRef(false);
  const [errors, setErrors] = useState<KnowledgeGraphState['errors']>({});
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
  const refreshCodeRef = useRef<() => void>(() => undefined);
  const codeRef = useRef(codeGraph);
  codeRef.current = codeGraph;
  const selectionRef = useRef({ projectId, revision: -1, selectionId: '' });
  const applyCodeSelection = useCallback((value: any, reconciled = false) => {
    if (selectionRef.current.projectId !== projectId) return;
    if (!value.active || !Array.isArray(value.selectedIds) || typeof value.revision !== 'number'
      || (!reconciled && value.revision < selectionRef.current.revision)) return;
    selectionRef.current = { projectId, revision: value.revision, selectionId: value.selectionId };
    setCodeGraph(current => ({ ...current, selectedCategoryIds: value.selectedIds,
      visible: value.visible, selectionId: value.selectionId, warning: value.reason || (reconciled ? current.warning : null) }));
  }, [projectId]);
  const restoreSelection = useCallback(async (signal: AbortSignal) => {
    const graph = codeRef.current;
    if (graph.status !== 'ready' || graph.projection.projectId !== projectId) return;
    const expected = selectionRef.current;
    const current = () => !signal.aborted && expected === selectionRef.current;
    try {
      let value = await postCodeSelection(projectId, {}, signal);
      if (!current()) return;
      // A new rails process starts at revision zero. A surviving selection,
      // including a deliberate clear, always wins over the previous display.
      if (value.revision === 0 && value.selectionId && !value.selectedIds?.length && !value.categories?.length) {
        value = await postCodeSelection(projectId, {
          categories: codeCategories(graph.projection), selectionId: value.selectionId,
          visible: graph.visible ?? value.visible, enable: graph.selectedCategoryIds ?? [],
        }, signal);
      }
      if (current()) applyCodeSelection(value, true);
    } catch (error) {
      if (current()) setCodeGraph(state => ({ ...state, warning: error instanceof Error ? error.message : String(error) }));
    }
  }, [projectId, applyCodeSelection]);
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
      if (recovering.current) {
        setViewRevision(revision => revision + 1);
        // A newer projection can supersede this one while the selection is in flight.
        void restoreSelection(controller.signal).finally(() => {
          if (!controller.signal.aborted) recovering.current = false;
        });
      }
    } catch (error) {
      if (controller.signal.aborted || requestId !== thinkRequestRef.current) return;
      setErrors((current) => ({
        ...current,
        thinkgraph: error instanceof Error ? error.message : String(error),
      }));
      setStatuses((current) => ({ ...current, thinkgraph: 'error' }));
    }
  }, [projectId, restoreSelection]);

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
    recovering.current = false;
    setDeepthought(null);
    selectionRef.current = { projectId, revision: -1, selectionId: '' };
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
    if ((streamPaused || homeVisible) && !mountedWorldView) return;
    if (mountedWorldView) query.set('worldViewCardId', mountedWorldView.cardId);
    const stream = new EventSource(applicationApiUrl(`/api/thinkgraph/events?${query}`), { withCredentials: true });
    const pause = () => setStreamPaused(true);
    if (!mountedWorldView) passiveStreams.set(projectId, pause);
    let connectionId = '';
    let disposed = false;
    const actions = new Map<string, AbortController>();
    const refresh = (event: Event) => {
      void refreshThinkGraph();
      if (disposed) return;
      try {
        const payload = JSON.parse((event as MessageEvent).data);
        if (payload?.projectId === projectId && typeof payload.deepthought === 'string') {
          setDeepthought(payload.deepthought.trim() || null);
        }
      } catch { /* Ignore a malformed graph-change payload. */ }
    };
    const refreshActivity = () => setActivityRevision(revision => revision + 1);
    const sourceChanged = (event: MessageEvent) => {
      if (!disposed && JSON.parse(event.data).projectId === projectId) {
        setCodeRevision(revision=>revision+1);
        refreshCodeRef.current();
      }
    };
    const refreshKnow = () => {
      void refreshKnowGraph();
      // The shared Entity directory is returned with the Think projection.
      // A newly stored Know Entity must become linkable in the same update.
      void refreshThinkGraph();
    };
    const disconnected = () => {
      setErrors(current => ({ ...current, stream: 'Live updates disconnected. Reconnecting.' }));
    };
    const categoriesChanged = (event: MessageEvent) => {
      const value = JSON.parse(event.data);
      if (value.projectId === projectId) applyCodeSelection(value);
    };
    const ready = (event: MessageEvent) => {
      if (mountedWorldView) connectionId = JSON.parse(event.data).connectionId || '';
      setErrors(current => current.stream ? { ...current, stream: undefined } : current);
      recovering.current = true;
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
    stream.addEventListener('codegraph-changed', sourceChanged as EventListener);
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
      stream.removeEventListener('codegraph-changed', sourceChanged as EventListener);
      stream.removeEventListener('error', disconnected);
      stream.removeEventListener('worldview-action', runWorldViewAction as EventListener);
      stream.removeEventListener('worldview-cancel', cancelAction as EventListener);
      if (passiveStreams.get(projectId) === pause) passiveStreams.delete(projectId);
      stream.close();
    };
  }, [projectId, refreshKnowGraph, refreshThinkGraph, applyCodeSelection, worldView?.cardId, worldView?.bridge, streamPaused, homeVisible]);

  const loadCodeGraph = useCallback(async (background = false, confirmOnly = false): Promise<GraphProjectionV1 | null> => {
    const requestId = ++codeProjectionRequestRef.current;
    codeProjectionAbortRef.current?.abort();
    const controller = new AbortController();
    codeProjectionAbortRef.current = controller;
    if (!projectId.trim()) {
      setCodeGraph(current => ({ ...current, status: 'ready' }));
      return emptyCodeGraphProjection(projectId);
    }
    setCodeGraph(current => background ? { ...current, refreshing: true }
      : { ...current, status: 'loading', error: null, warning: null });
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
      const index = codeIndexHealth(envelope.freshness.coverage);
      // Incremental publication can retain the full build's generation time.
      if (confirmOnly && index?.recordedAt && index.generation === codeRef.current.index?.generation
        && index.recordedAt === codeRef.current.index?.recordedAt
        && !codeRef.current.error && envelope.errors.length === 0) {
        setCodeGraph(current => ({ ...current, refreshing: false }));
        return codeRef.current.projection;
      }
      const metadata = (envelope.projection as GraphProjectionV1 & { metadata?: { unclassifiedFiles?: string[] } }).metadata;
      const unclassified = metadata?.unclassifiedFiles;
      let warning = envelope.errors.length
        ? codeGraphMessage(envelope, 'codegraph_projection_partial')
        : unclassified?.length ? `Missing source annotations in ${unclassified.length} files.` : null;
      let selection: Record<string, unknown> | null = null;
      const expected = selectionRef.current;
      try {
        const prior = selectionRef.current.selectionId;
        selection = await postCodeSelection(projectId, { categories: codeCategories(envelope.projection),
          ...(background && prior ? { selectionId: prior } : {}) }, controller.signal);
      } catch (error) {
        warning ||= error instanceof Error ? error.message : String(error);
      }
      if (controller.signal.aborted || requestId !== codeProjectionRequestRef.current) return null;
      // A fresh inventory replaces the old generation. Subsequent selected-file
      // reads repopulate its edges. No removed path can survive via an old merge.
      for (const read of codeFileReads.current) read.abort();
      codeSourceRequestRef.current += 1;
      codeSourceAbortRef.current?.abort();
      setCodeGraph(current => ({
        ...current,
        projection: envelope.projection!,
        checkoutRevision: (current.checkoutRevision ?? 0) + 1,
        refreshing: false,
        index,
        status: 'ready',
        error: null,
        warning,
        freshness: envelope.freshness.status,
      }));
      if (selection && selectionRef.current === expected) applyCodeSelection(selection, true);
      return envelope.projection;
    } catch (error) {
      if (controller.signal.aborted || requestId !== codeProjectionRequestRef.current) return null;
      const message = error instanceof Error ? error.message : String(error);
      setCodeGraph(current => ({
        ...current, status: 'error', error: message, warning: null, refreshing: false,
      }));
      return null;
    }
  }, [projectId, applyCodeSelection]);

  useEffect(() => {
    let timer: number | undefined;
    let version = 0;
    const refresh = async (token: number, attempt = 0) => {
      const graph = codeRef.current;
      if (graph.projection.projectId !== projectId || graph.visible === false || graph.status === 'idle') return;
      const previous = graph.index?.recordedAt;
      await loadCodeGraph(true, attempt > 0);
      if (version !== token) return;
      // CBM's Git scan can trail the source event by a minute. Confirm
      // convergence with bounded reads; never start an index from the UI.
      const delay = [15000, 60000, 120000, 120000, 180000, 180000][attempt];
      if (delay) timer = window.setTimeout(() => {
        if (version === token && (codeRef.current.error ||
          (codeRef.current.freshness !== 'current' && codeRef.current.index?.recordedAt === previous))) {
          void refresh(token, attempt + 1);
        }
      }, delay);
    };
    refreshCodeRef.current = () => {
      window.clearTimeout(timer);
      void refresh(++version);
    };
    return () => {
      version += 1;
      refreshCodeRef.current = () => undefined;
      window.clearTimeout(timer);
    };
  }, [loadCodeGraph, projectId, deckId, conversationId]);

  const configureCodeCategories = useCallback(async (change: { enable?: string[]; disable?: string[]; visible?: boolean }) => {
    const expected = selectionRef.current;
    try {
      const result = await postCodeSelection(projectId, { ...change, selectionId: expected.selectionId });
      if (selectionRef.current === expected) applyCodeSelection(result);
    } catch (error) {
      if (selectionRef.current === expected) setCodeGraph(current => ({ ...current, warning: error instanceof Error ? error.message : String(error) }));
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
        warning: envelope.errors.length || envelope.truncated
          ? codeGraphMessage(envelope, 'codegraph_file_partial')
          : null,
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
      if (envelope.projection) {
        setCodeGraph(current => ({
          ...current,
          projection: mergeCodeGraphProjections(current.projection, envelope.projection!),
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
    deepthought,
    clearDeepthought,
    removeThinkGraphEvidence,
    removeKnowGraphEvidence,
    removeEmptyEntity,
    activityRevision,
    codeRevision,
    viewRevision,
    refreshThinkGraph,
    codeGraph,
    loadCodeGraph,
    readCodeGraphFiles,
    readCodeGraphSource,
    configureCodeCategories,
  };
}
