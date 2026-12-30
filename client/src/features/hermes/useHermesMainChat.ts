/**
 * Entity: Main Chat
 * Relationship: Projects Hermes Bot Chat display history and native session events, including Hermes Desktop's display rules and active-turn cancellation.
 * Entity: Main Attachments
 * Relationship: Stages composer images and text or Markdown files with Hermes and adds their @file: references beside the unchanged message text in the submitted prompt.
 * Entity: Agent Messaging
 * Relationship: Adds resolved @agent identity context only to the active prompt's Hermes agent-only api_text; Hermes owns message_agent delivery.
 * Entity: Project Knowledge Graph
 * Relationship: Requests visual attention for human Main turns and reads and changes their session-scoped automatic Think capture setting.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AdmissionStatus,
  ApprovalChoice,
  CanonicalRpcMethods,
  CanonicalSessionHandle,
  CanonicalSnapshot,
  ClarifyQuestion,
  SessionCreateResult,
  SessionHistoryResult,
  SessionListResult,
  SessionResumeResult,
  InflightTurn,
  TranscriptMessage,
  VoiceRecordResult,
} from '../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import type { GatewayEvent } from '../../../../HermesLatest/apps/shared/src/gateway-events';
import { type ServerRequest } from '../../../../HermesLatest/apps/shared/src/json-rpc-channel';
import { randomUuid } from '../../../../HermesLatest/apps/shared/src/session-http-mutations';
import { hermesGateway } from './hermesHost';
import { graphMessageMetadata, type GraphMessageTimeline, type VisualAttentionEntity } from './graphMessageMetadata';
import {
  hermesDisplayMetadata, projectHermesDisplayRow,
} from './hermesChatPresentation';
import {
  hermesMentionApiText, type HermesMentionTarget,
} from './hermesMentions';
import { applicationFetch } from '../../lib/applicationApi';

type ComposerImage = {
  name: string;
  mediaType: string;
  dataUrl: string;
  kind: 'user-upload';
};
type ComposerFile = { name: string; text: string };
type ComposerInput = { images?: ComposerImage[]; files?: ComposerFile[]; voiceTurn?: boolean };

export type HermesChatMessage = {
  role: string;
  text: string;
  speaker?: string;
  linkedEvidenceIds?: string[];
  humanSubmission?: boolean;
  submissionId?: string;
  local?: boolean;
  status?: 'pending' | 'complete' | 'error';
  rowId?: number;
  submissionIds?: string[];
  timestamp?: number;
  displayKind?: string;
  asyncResult?: string;
};

type HermesGateway = Awaited<ReturnType<typeof hermesGateway>>;

export type HermesChatRequest = {
  id: string;
  kind: 'approval' | 'clarify';
  command?: string;
  description?: string;
  choices?: ApprovalChoice[];
  questions?: ClarifyQuestion[];
};

type VoicePhase = 'idle' | 'requesting' | 'listening' | 'processing' | 'speaking' | 'error';
export const HERMES_MAIN_SESSION_TITLE = 'Bot Chat';

function objectRecord(value: unknown): Record<string, any> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, any>
    : {};
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function transcriptMessage(row: TranscriptMessage): HermesChatMessage | null {
  const projected = projectHermesDisplayRow(row);
  if (!projected) return null;
  const metadata = hermesDisplayMetadata(row.display_metadata);
  const timestamp = typeof row.timestamp === 'number' ? row.timestamp : undefined;
  const rowId = typeof row.row_id === 'number' ? row.row_id : undefined;
  const submissionId = typeof metadata.submission_id === 'string' && metadata.submission_id
    ? metadata.submission_id : undefined;
  const submissionIds = Array.isArray(metadata.submission_ids)
    ? metadata.submission_ids.filter((value): value is string => typeof value === 'string' && value !== '')
    : undefined;
  const linkedEvidenceIds = Array.isArray(metadata.linkedEvidenceIds)
    ? metadata.linkedEvidenceIds.filter((value): value is string => typeof value === 'string')
    : undefined;
  return {
    role: projected.role,
    text: projected.text,
    ...(projected.displayKind ? { displayKind: projected.displayKind } : {}),
    ...(projected.asyncResult ? { asyncResult: projected.asyncResult } : {}),
    ...(submissionId ? { submissionId } : {}),
    ...(submissionIds?.length ? { submissionIds } : {}),
    ...(linkedEvidenceIds ? { linkedEvidenceIds } : {}),
    status: projected.displayKind === 'failed_turn' ? 'error' : 'complete',
    rowId,
    timestamp,
    ...(projected.role === 'user' && submissionId ? { humanSubmission: true } : {}),
  };
}

function historyMessages(rows: TranscriptMessage[]): HermesChatMessage[] {
  return rows.flatMap((row) => {
    const mapped = transcriptMessage(row);
    return mapped ? [mapped] : [];
  });
}

function inflightMessages(
  turn: InflightTurn | null | undefined,
  existing: HermesChatMessage[],
): HermesChatMessage[] {
  if (!turn) return [];
  const added: HermesChatMessage[] = [];
  const rawUser = text(turn.user);
  if (rawUser) {
    const projected = projectHermesDisplayRow({
      role: 'user', text: rawUser, display_kind: turn.display_kind,
      display_metadata: turn.display_metadata ?? undefined,
    });
    const existingRow = projected && existing.some(row => (
      row.role === projected.role && row.text === projected.text
      && (row.displayKind || '') === (projected.displayKind || '')
    ));
    if (projected && !existingRow) {
      added.push({
        ...projected,
        status: projected.displayKind === 'failed_turn' ? 'error' : 'complete',
        local: true,
      });
    }
  }
  const assistant = text(turn.assistant);
  if (assistant) {
    const previous = [...existing, ...added].at(-1);
    if (!(previous?.role === 'assistant' && previous.text === assistant)) {
      added.push({
        role: 'assistant', text: assistant, local: true,
        status: turn.streaming ? 'pending' : 'complete',
      });
    }
  }
  return added;
}

function base64(dataUrl: string): string {
  const marker = dataUrl.indexOf(',');
  return marker >= 0 ? dataUrl.slice(marker + 1) : dataUrl;
}

function textBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function resumeChat(gateway: HermesGateway, sessionId: string, profile: string, omitMessages = false) {
  const resume = gateway.request<SessionResumeResult & Pick<CanonicalSnapshot, 'subscription_id' | 'display_messages'>>('session.resume', {
    session_id: sessionId, profile, source: 'gui',
    ...(omitMessages ? { omit_messages: true } : { display_projection: true }),
  });
  // session.history already returns display rows. A canonical resume may also
  // carry raw storage rows, including multipart content and compaction inputs.
  if (omitMessages) return resume;
  return resume.then(opened => ({ ...opened, messages: opened.display_messages ?? opened.messages }));
}

export async function openBotChat(
  gateway: HermesGateway, profile: string, createIfMissing: boolean, omitMessages = false,
  isCurrent: () => boolean = () => true,
) {
  const listed = await gateway.request<SessionListResult>('session.list', {
    profile, title: HERMES_MAIN_SESSION_TITLE, limit: 10, include_hidden: true,
  });
  if (!isCurrent()) return null;
  const existing = listed.sessions[0];
  if (existing) {
    return resumeChat(gateway, existing.resolved_id || existing.id, profile, omitMessages);
  }
  if (!createIfMissing) return null;
  const created = await gateway.request<SessionCreateResult & Pick<CanonicalSnapshot, 'subscription_id'>>('session.create', {
    profile, title: HERMES_MAIN_SESSION_TITLE,
    hidden: true, follow_profile_config: true,
  });
  if (!isCurrent()) return null;
  // Hermes Desktop materializes the lazy session under its canonical title
  // before the first prompt; it prevents a title race and a duplicate Bot Chat.
  await gateway.request('session.title', {
    session_id: created.session_id, profile, title: HERMES_MAIN_SESSION_TITLE,
  });
  return isCurrent() ? created : null;
}

export default function useHermesMainChat(
  projectId: string, profile = 'main', ownerName = 'Main', mentionTargets?: readonly HermesMentionTarget[],
) {
  const generationRef = useRef(0);
  const boundProfileRef = useRef('');
  const sessionRef = useRef('');
  const streamingIndexRef = useRef<number | null>(null);
  const deltaCursorRef = useRef({ turnId: '', segment: -1, offset: 0 });
  const historyRevisionRef = useRef(0);
  const completedAdmissionRef = useRef<string | undefined>(undefined);
  const messagesRef = useRef<HermesChatMessage[]>([]);
  const streamBaseAssistantsRef = useRef<Set<string>>(new Set());
  const pendingVoiceRef = useRef<{ draft: string; input: ComposerInput } | null>(null);
  const resumePromiseRef = useRef<Promise<void> | null>(null);
  const openPromiseRef = useRef<Promise<string> | null>(null);
  const serverRequestsRef = useRef(new Map<string, ServerRequest>());
  const sendRef = useRef<(literal: string, input?: ComposerInput) => Promise<boolean>>(async () => false);
  const [messages, setMessages] = useState<HermesChatMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voicePhase, setVoicePhase] = useState<VoicePhase>('idle');
  const [pendingRequests, setPendingRequests] = useState<HermesChatRequest[]>([]);
  const [timelineState, setTimelineState] = useState<{ projectId: string; timeline: GraphMessageTimeline } | null>(null);
  const graphSessionId = sessionRef.current;
  const persistedRows = messages.filter(row => row.rowId !== undefined && row.status !== 'pending');
  const persistedKey = persistedRows.map(row => `${row.rowId}:${row.timestamp}:${row.text.length}:${row.linkedEvidenceIds?.join(',') || ''}`).join(';');
  const attentionScope = projectId && graphSessionId ? JSON.stringify([projectId, graphSessionId]) : '';
  const latestHuman = persistedRows.filter(row => row.humanSubmission && row.status === 'complete').at(-1);
  const attentionRow = latestHuman?.rowId;
  const attentionQuery = latestHuman?.text.trim().slice(0, 800) || '';
  const seenAttention = useRef<{ scope: string; row: number | undefined } | null>(null);
  const [visualAttention, setVisualAttention] = useState<{ scope: string; row: number | undefined; entities: VisualAttentionEntity[] } | null>(null);
  useEffect(() => {
    if (profile !== 'main' || !projectId || !attentionScope || historyLoading) return undefined;
    const previous = seenAttention.current;
    seenAttention.current = { scope: attentionScope, row: attentionRow };
    if (previous?.scope !== attentionScope || previous.row === attentionRow || !attentionQuery) return undefined;
    const controller = new AbortController();
    void applicationFetch('/api/thinkgraph/visual-attention', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
      body: JSON.stringify({ projectId, query: attentionQuery }),
    }).then(async response => {
      if (!response.ok) return;
      const result = await response.json();
      if (controller.signal.aborted || !Array.isArray(result?.entities)) return;
      const entities = result.entities.filter((value: unknown): value is VisualAttentionEntity => {
        if (!value || typeof value !== 'object') return false;
        const entry = value as Partial<VisualAttentionEntity>;
        return (entry.authority === 'thinkgraph' || entry.authority === 'knowgraph') && typeof entry.nativeId === 'string'
          && typeof entry.probability === 'number' && entry.probability > 0 && entry.probability <= 1;
      });
      setVisualAttention({ scope: attentionScope, row: attentionRow, entities });
    }).catch(() => undefined);
    return () => controller.abort();
  }, [attentionQuery, attentionRow, attentionScope, historyLoading, profile, projectId]);
  useEffect(() => {
    if (!projectId || !graphSessionId) return undefined;
    let current = true;
    void graphMessageMetadata(persistedRows, graphSessionId).then(timeline => {
      if (current) setTimelineState({ projectId, timeline });
    }).catch(() => undefined);
    return () => { current = false; };
  }, [projectId, graphSessionId, persistedKey]);
  const messageTimeline = useMemo(() => timelineState?.projectId === projectId && timelineState.timeline.sessionId === graphSessionId
    ? { ...timelineState.timeline, visualAttention: visualAttention?.scope === attentionScope
      && visualAttention.row === attentionRow ? visualAttention.entities : undefined } : null,
  [timelineState, projectId, graphSessionId, attentionScope, attentionRow, visualAttention]);

  const clearDeltaCursor = useCallback(() => {
    deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
  }, []);
  const commitMessages = useCallback((next: HermesChatMessage[] | ((current: HermesChatMessage[]) => HermesChatMessage[])) => {
    const resolved = typeof next === 'function' ? next(messagesRef.current) : next;
    messagesRef.current = resolved;
    setMessages(resolved);
  }, []);
  const applyHistory = useCallback((rows: HermesChatMessage[], preserveStream = false) => {
    const current = messagesRef.current;
    const historySubmissions = new Set<string>(rows.flatMap(row => [
      ...(row.submissionId ? [row.submissionId] : []),
      ...(row.submissionIds ?? []),
    ]));
    const newestHistoryTimestamp = rows.reduce((latest, row) => (
      typeof row.timestamp === 'number' && Number.isFinite(row.timestamp)
        ? Math.max(latest, row.timestamp) : latest
    ), Number.NEGATIVE_INFINITY);
    const lastHistoryAssistant = rows.slice().reverse().find(row => row.role === 'assistant');
    const keptLocal = current.filter((row, index) => {
      if (!row.local || row.rowId !== undefined || row.status === 'pending') return false;
      if (row.role === 'user') {
        if (!row.submissionId || historySubmissions.has(row.submissionId)) return false;
        // The stored reply already completed this optimistic prompt. Its submission
        // metadata can arrive with a later system row, so do not restore the prompt
        // below that reply in the meantime.
        if (lastHistoryAssistant && current.slice(index + 1).some(localRow => (
          localRow.local && localRow.role === 'assistant'
          && localRow.text === lastHistoryAssistant.text
        ))) return false;
        // A server history already containing rows newer than this local prompt has
        // placed it. Re-appending it after those rows is stale frontend state.
        return typeof row.timestamp !== 'number' || row.timestamp >= newestHistoryTimestamp;
      }
      if (row.role === 'assistant') {
        return !lastHistoryAssistant || lastHistoryAssistant.text !== row.text;
      }
      return false;
    });
    let next = [...rows, ...keptLocal];
    let nextStreamIndex: number | null = null;
    if (preserveStream && streamingIndexRef.current != null) {
      const pendingRow = current[streamingIndexRef.current];
      if (pendingRow?.local && pendingRow.role === 'assistant'
          && pendingRow.status === 'pending' && pendingRow.rowId === undefined) {
        const historyHasNewerLocalPrompt = keptLocal.some(row => row.role === 'user');
        const last = next.at(-1);
        const lastKey = last?.role === 'assistant' ? `${last.rowId ?? ''}:${last.text}` : '';
        const lastIsSameTurn = !historyHasNewerLocalPrompt && last?.role === 'assistant'
          && last.status !== 'pending' && !streamBaseAssistantsRef.current.has(lastKey);
        if (lastIsSameTurn && last) {
          const chosen = last.text.length >= pendingRow.text.length ? last.text : pendingRow.text;
          next = [...next.slice(0, -1), { ...pendingRow, text: chosen }];
          if (chosen.length > deltaCursorRef.current.offset) {
            deltaCursorRef.current = { ...deltaCursorRef.current, offset: chosen.length };
          }
          nextStreamIndex = next.length - 1;
        } else {
          next = [...next, { ...pendingRow }];
          nextStreamIndex = next.length - 1;
        }
      }
    }
    commitMessages(next);
    streamingIndexRef.current = nextStreamIndex;
  }, [commitMessages]);

  const removePendingRequest = useCallback((id: string) => {
    serverRequestsRef.current.delete(id);
    setPendingRequests((current) => current.filter((request) => request.id !== id));
  }, []);

  const presentRequest = useCallback((request: ServerRequest) => {
    if (request.method === 'approval') {
      const allowed = new Set<ApprovalChoice>(['once', 'session', 'always', 'deny']);
      const choices = Array.isArray(request.params.choices)
        ? request.params.choices.filter((choice): choice is ApprovalChoice => (
          typeof choice === 'string' && allowed.has(choice as ApprovalChoice)
        ))
        : ['once', 'deny'] as ApprovalChoice[];
      serverRequestsRef.current.set(request.id, request);
      setPendingRequests((current) => current.some((item) => item.id === request.id)
        ? current
        : [...current, {
            id: request.id,
            kind: 'approval',
            command: text(request.params.command),
            description: text(request.params.description),
            choices,
          }]);
      return true;
    }
    if (request.method === 'clarify') {
      const questions = Array.isArray(request.params.questions)
        ? request.params.questions.filter((question): question is ClarifyQuestion => (
          Boolean(question) && typeof question === 'object'
          && typeof (question as ClarifyQuestion).qid === 'string'
          && typeof (question as ClarifyQuestion).question === 'string'
        ))
        : [];
      if (!questions.length) return false;
      serverRequestsRef.current.set(request.id, request);
      setPendingRequests((current) => current.some((item) => item.id === request.id)
        ? current
        : [...current, { id: request.id, kind: 'clarify', questions }]);
      return true;
    }
    return false;
  }, []);

  const answerApproval = useCallback((id: string, choice: ApprovalChoice) => {
    const request = serverRequestsRef.current.get(id);
    if (!request || request.method !== 'approval') return false;
    request.respond({ choice });
    removePendingRequest(id);
    return true;
  }, [removePendingRequest]);

  const answerClarify = useCallback((id: string, answers: Record<string, string | null>) => {
    const request = serverRequestsRef.current.get(id);
    if (!request || request.method !== 'clarify') return false;
    request.respond({ answers, outcome: 'submitted' });
    removePendingRequest(id);
    return true;
  }, [removePendingRequest]);

  const cancelRequest = useCallback((id: string) => {
    const request = serverRequestsRef.current.get(id);
    if (!request) return false;
    if (request.method === 'approval') request.respond({ choice: 'deny' });
    else if (request.method === 'clarify') request.respond({ outcome: 'cancelled' });
    else return false;
    removePendingRequest(id);
    return true;
  }, [removePendingRequest]);

  const appendAssistantDelta = useCallback((value: string) => {
    if (!value) return;
    commitMessages((current) => {
      const index = streamingIndexRef.current;
      const target = index != null ? current[index] : undefined;
      if (index != null && target?.role === 'assistant'
          && target.status === 'pending' && target.rowId === undefined) {
        const next = [...current];
        next[index] = { ...target, text: target.text + value, status: 'pending', local: true };
        return next;
      }
      const next: HermesChatMessage[] = [...current, {
        role: 'assistant', text: value, speaker: ownerName, status: 'pending', local: true,
      }];
      streamingIndexRef.current = next.length - 1;
      return next;
    });
  }, [commitMessages, ownerName]);

  const openChat = useCallback((createIfMissing = false): Promise<string> => {
    if (boundProfileRef.current !== profile) return Promise.resolve('');
    if (sessionRef.current) return Promise.resolve(sessionRef.current);
    if (openPromiseRef.current) return openPromiseRef.current;
    const generation = generationRef.current;
    const pending = (async () => {
      const gateway = await hermesGateway(profile);
      const current = () => generationRef.current === generation && boundProfileRef.current === profile;
      if (!current()) return '';
      // Recheck at invocation: Bot Mode may have created the canonical chat since this view opened.
      const opened = await openBotChat(gateway, profile, createIfMissing, false, current);
      if (!opened || !current()) return '';
      sessionRef.current = opened.session_id;
      historyRevisionRef.current += 1;
      const history = historyMessages(opened.messages);
      const inflight = 'inflight' in opened
        ? inflightMessages(opened.inflight, history)
        : [];
      const rows = [...history, ...inflight];
      commitMessages(rows);
      const pendingIndex = rows.length - 1;
      const pending = rows[pendingIndex];
      streamingIndexRef.current = pending?.role === 'assistant' && pending.status === 'pending'
        ? pendingIndex : null;
      deltaCursorRef.current = streamingIndexRef.current == null
        ? { turnId: '', segment: -1, offset: 0 }
        : { turnId: '', segment: -1, offset: pending.text.length };
      if ('running' in opened && opened.running) setBusy(true);
      return opened.session_id;
    })();
    const tracked = pending.finally(() => {
      if (openPromiseRef.current === tracked) openPromiseRef.current = null;
    });
    openPromiseRef.current = tracked;
    return tracked;
  }, [commitMessages, profile, ownerName]);

  const [capture, setCapture] = useState<{ scope: string; enabled: boolean } | null>(null);
  const [savingCapture, setSavingCapture] = useState(false);
  const captureScope = JSON.stringify([projectId, graphSessionId]);
  const captureWrite = useRef(0);
  useEffect(() => {
    if (!graphSessionId || !projectId || profile !== 'main') return;
    const abort = new AbortController();
    const load = async () => {
      const epoch = captureWrite.current;
      try {
        const response = await applicationFetch('/api/thinkgraph/capture?' + new URLSearchParams({ projectId, sessionId: graphSessionId }), { signal: abort.signal });
        if (!response.ok) throw Error();
        const value = await response.json();
        if (!abort.signal.aborted && epoch === captureWrite.current && value.sessionId === graphSessionId && typeof value.enabled === 'boolean')
          setCapture({ scope: captureScope, enabled: value.enabled });
      } catch { if (!abort.signal.aborted && epoch === captureWrite.current) setCapture(null); }
    };
    void load();
    window.addEventListener('focus', load);
    return () => { abort.abort(); window.removeEventListener('focus', load); };
  }, [projectId, graphSessionId, captureScope, profile]);
  const changeCapture = async (enabled: boolean) => {
    if (savingCapture || profile !== 'main') return;
    setSavingCapture(true);
    try {
      const sessionId = await openChat(true);
      if (!sessionId) throw Error();
      captureWrite.current++;
      const response = await applicationFetch('/api/thinkgraph/capture', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ projectId, sessionId, enabled }) });
      if (!response.ok) throw Error();
      const saved = await response.json();
      if (saved.sessionId !== sessionId || saved.enabled !== enabled) throw Error();
      captureWrite.current++;
      setCapture({ scope: JSON.stringify([projectId, sessionId]), enabled });
    } catch { setError('Automatic Think capture setting could not be confirmed.'); setCapture(null); }
    finally { setSavingCapture(false); }
  };

  useEffect(() => {
    const project = String(projectId || '').trim();
    generationRef.current += 1;
    const generation = generationRef.current;
    boundProfileRef.current = '';
    sessionRef.current = '';
    completedAdmissionRef.current = undefined;
    streamingIndexRef.current = null;
    deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
    historyRevisionRef.current += 1;
    streamBaseAssistantsRef.current = new Set();
    pendingVoiceRef.current = null;
    resumePromiseRef.current = null;
    openPromiseRef.current = null;
    serverRequestsRef.current.clear();
    setPendingRequests([]);
    commitMessages([]);
    setBusy(false);
    setError(null);
    setVoiceError(null);
    setVoicePhase('idle');
    if (!project) {
      setHistoryLoading(false);
      return;
    }
    let disposed = false;
    const unsubscribers: Array<() => void> = [];
    setHistoryLoading(true);
    void hermesGateway(profile).then(async (gateway) => {
      if (disposed || generationRef.current !== generation) return;
      const belongs = (event: GatewayEvent) => (
        Boolean(sessionRef.current) && event.session_id === sessionRef.current
      );
      const refreshHistory = async (options: { preserveStream?: boolean } = {}): Promise<void> => {
        const sessionId = sessionRef.current;
        if (!sessionId) return;
        const revision = ++historyRevisionRef.current;
        const history = await gateway.request<SessionHistoryResult>('session.history', {
          session_id: sessionId,
          profile,
        });
        if (
          disposed
          || generationRef.current !== generation
          || sessionRef.current !== sessionId
          || revision !== historyRevisionRef.current
        ) return;
        const rows = historyMessages(history.messages);
        if (!options.preserveStream) {
          streamingIndexRef.current = null;
          clearDeltaCursor();
        }
        applyHistory(rows, options.preserveStream === true);
      };
      const resumeAfterReconnect = (sessionId: string): Promise<void> => {
        const revision = ++historyRevisionRef.current;
        const pending = resumeChat(gateway, sessionId, profile).then((opened) => {
          if (
            disposed
            || generationRef.current !== generation
            || sessionRef.current !== sessionId
            || revision !== historyRevisionRef.current
          ) return;
          sessionRef.current = opened.session_id;
          streamingIndexRef.current = null;
          clearDeltaCursor();
          const history = historyMessages(opened.messages);
          const inflight = 'inflight' in opened
            ? inflightMessages(opened.inflight, history)
            : [];
          applyHistory([...history, ...inflight]);
          const current = messagesRef.current;
          const pendingIndex = current.length - 1;
          const pending = current[pendingIndex];
          if (pending?.role === 'assistant' && pending.status === 'pending') {
            streamingIndexRef.current = pendingIndex;
            deltaCursorRef.current = { turnId: '', segment: -1, offset: pending.text.length };
          }
          setBusy(opened.running === true);
          setError(null);
        });
        const tracked = pending.finally(() => {
          if (resumePromiseRef.current === tracked) resumePromiseRef.current = null;
        });
        resumePromiseRef.current = tracked;
        return tracked;
      };
      unsubscribers.push(gateway.onState((state) => {
        const sessionId = sessionRef.current;
        if (state !== 'open' || !sessionId || resumePromiseRef.current) return;
        void resumeAfterReconnect(sessionId).catch((cause) => {
          if (!disposed && generationRef.current === generation) {
            setError(cause instanceof Error ? cause.message : String(cause));
          }
        });
      }));
      unsubscribers.push(gateway.onRequest((request) => (
        Boolean(sessionRef.current && request.params.session_id === sessionRef.current && presentRequest(request))
      )));
      unsubscribers.push(gateway.on('message.start', (event) => {
        if (!belongs(event)) return;
        historyRevisionRef.current += 1;
        streamingIndexRef.current = null;
        clearDeltaCursor();
        streamBaseAssistantsRef.current = new Set(
          messagesRef.current.filter(row => row.role === 'assistant')
            .map(row => `${row.rowId ?? ''}:${row.text}`),
        );
        setBusy(true);
      }));
      unsubscribers.push(gateway.on('message.delta', (event) => {
        if (!belongs(event)) return;
        let chunk = text(event.payload?.text);
        const turnId = text(event.payload?.turn_id);
        const segment = typeof event.payload?.segment === 'number'
          ? event.payload.segment
          : 0;
        const offset = typeof event.payload?.offset === 'number'
          ? event.payload.offset
          : null;
        if (turnId && offset !== null && Number.isSafeInteger(offset) && offset >= 0) {
          const chunkEnd = offset + chunk.length;
          const cursor = deltaCursorRef.current;
          if (cursor.turnId !== turnId || cursor.segment !== segment) {
            deltaCursorRef.current = {
              turnId, segment,
              offset: !cursor.turnId && cursor.offset > 0 ? cursor.offset : 0,
            };
          }
          const current = deltaCursorRef.current;
          if (offset > current.offset) {
            // A missing chunk cannot be dropped silently. Keep this chunk on the
            // pending stream and reconcile from the authoritative transcript.
            void refreshHistory({ preserveStream: true }).catch(() => undefined);
          }
          if (chunkEnd <= current.offset) return;
          if (offset < current.offset) chunk = chunk.slice(current.offset - offset);
          current.offset = chunkEnd;
        }
        appendAssistantDelta(chunk);
      }));
      unsubscribers.push(gateway.on('message.interim', (event) => {
        if (!belongs(event) || event.payload?.already_streamed) return;
        appendAssistantDelta(text(event.payload?.text));
      }));
      unsubscribers.push(gateway.on('message.complete', (event) => {
        if (!belongs(event)) return;
        completedAdmissionRef.current = event.admission_id;
        const failed = event.payload?.status === 'error' || event.payload?.status === 'interrupted';
        const finalText = text(event.payload?.text);
        commitMessages((current) => {
          const index = streamingIndexRef.current;
          const target = index != null ? current[index] : undefined;
          const pendingTarget = index != null && target?.role === 'assistant'
            && target.status === 'pending' && target.rowId === undefined;
          if (pendingTarget && index != null && target) {
            const next = [...current];
            next[index] = {
              ...target,
              text: finalText || target.text,
              status: failed ? 'error' : 'complete',
              local: true,
            };
            return next;
          }
          return finalText ? [...current, {
            role: 'assistant', text: finalText, speaker: ownerName,
            status: failed ? 'error' : 'complete', local: true,
          }] : current;
        });
        streamingIndexRef.current = null;
        clearDeltaCursor();
        setBusy(false);
        if (failed) {
          setError(text(event.payload?.error || event.payload?.warning || 'Hermes turn did not complete.'));
        } else {
          setError(current => current === 'stale_generation' ? null : current);
        }
        void refreshHistory().catch((cause) => {
          if (!disposed && generationRef.current === generation) {
            setError(cause instanceof Error ? cause.message : String(cause));
          }
        });
      }));
      unsubscribers.push(gateway.on('session.replay_gap', (event) => {
        if (!belongs(event)) return;
        void refreshHistory({
          preserveStream: streamingIndexRef.current != null,
        }).catch((cause) => {
          if (!disposed && generationRef.current === generation) {
            setError(cause instanceof Error ? cause.message : String(cause));
          }
        });
      }));
      unsubscribers.push(gateway.on('voice.status', (event) => {
        if (!belongs(event)) return;
        const state = text(event.payload?.state).toLowerCase();
        setVoicePhase(state === 'listening' || state === 'recording' ? 'listening'
          : state === 'transcribing' || state === 'processing' ? 'processing'
            : state === 'speaking' ? 'speaking' : 'idle');
      }));
      unsubscribers.push(gateway.on('voice.transcript', (event) => {
        if (!belongs(event)) return;
        const pending = pendingVoiceRef.current;
        pendingVoiceRef.current = null;
        setVoicePhase('idle');
        if (event.payload?.stop_phrase || !pending) return;
        const spoken = text(event.payload?.text).trim();
        const literal = [pending.draft.trim(), spoken].filter(Boolean).join('\n');
        if (!literal && !pending.input.files?.length) return;
        void sendRef.current(literal, { ...pending.input, voiceTurn: true });
      }));

      boundProfileRef.current = profile;
      await openChat();
      if (disposed || generationRef.current !== generation) return;
      setHistoryLoading(false);
    }).catch((cause) => {
      if (disposed || generationRef.current !== generation) return;
      setHistoryLoading(false);
      setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => {
      disposed = true;
      generationRef.current += 1;
      boundProfileRef.current = '';
      sessionRef.current = '';
      for (const unsubscribe of unsubscribers) unsubscribe();
    };
  }, [appendAssistantDelta, applyHistory, clearDeltaCursor, commitMessages,
    projectId, profile, ownerName, openChat, presentRequest]);

  const send = useCallback(async (literal: string, input?: ComposerInput) => {
    const body = String(literal || '');
    if ((!body.trim() && !input?.files?.length) || boundProfileRef.current !== profile) return false;
    const generation = generationRef.current;
    try {
      const apiText = hermesMentionApiText(body, mentionTargets, profile);
      const submissionId = randomUuid();
      const gateway = await hermesGateway(profile);
      if (resumePromiseRef.current) await resumePromiseRef.current;
      if (generationRef.current !== generation || boundProfileRef.current !== profile) return false;
      const sessionId = await openChat(true);
      if (!sessionId || generationRef.current !== generation) return false;
      for (const image of input?.images || []) {
        await gateway.request('image.attach_bytes', {
          session_id: sessionId, profile,
          content_base64: base64(image.dataUrl), filename: image.name,
        });
      }
      const fileRefs: string[] = [];
      for (const file of input?.files || []) {
        const attached = await gateway.request<{ ref_text?: string }>('file.attach', {
          session_id: sessionId, profile,
          data_url: `data:text/plain;charset=utf-8;base64,${textBase64(file.text)}`,
          name: file.name,
        });
        if (!attached?.ref_text) throw new Error(`Hermes did not attach ${file.name}.`);
        fileRefs.push(attached.ref_text);
      }
      if (generationRef.current !== generation || boundProfileRef.current !== profile) return false;
      // Hermes reads attached text and Markdown files through these staged @file: refs.
      const promptText = fileRefs.length ? [body, ...fileRefs].filter(Boolean).join('\n') : body;
      // Hermes persists this submission_id on the user row. Showing the local row
      // first keeps prompt/stream order stable; an exact failure rolls it back.
      commitMessages((current) => [...current, {
        role: 'user', text: promptText, speaker: 'You', status: 'complete',
        timestamp: Date.now() / 1000, submissionId, local: true,
      }]);
      setError(null);
      let admission: AdmissionStatus;
      try {
        admission = await gateway.request<AdmissionStatus>('prompt.submit', {
          session_id: sessionId,
          profile,
          submission_id: submissionId,
          ...(busy ? { queued: true } : {}),
          text: promptText,
          ...(apiText ? { api_text: [apiText, ...fileRefs].join('\n') } : {}),
          ...(input?.voiceTurn ? { voice_turn: true } : {}),
        });
      } catch (cause) {
        if (generationRef.current === generation) {
          commitMessages((current) => current.filter(row => (
            !(row.local && row.role === 'user' && row.submissionId === submissionId)
          )));
        }
        throw cause;
      }
      if (generationRef.current !== generation) return true;
      // An event for this admission can overtake its JSON-RPC response.
      // Preserve its terminal state and any failure already shown.
      if (admission?.admission_id && completedAdmissionRef.current === admission.admission_id) return true;
      if (admission?.status === 'unknown') {
        setError('Hermes could not confirm delivery. Check the conversation before resending.');
      } else if (admission?.status !== 'terminal') {
        setBusy(true);
      }
      return true;
    } catch (cause) {
      if (generationRef.current === generation) {
        const message = cause instanceof Error ? cause.message : String(cause);
        if (input?.voiceTurn) {
          setVoicePhase('error');
          setVoiceError(message);
        } else {
          setError(message);
        }
      }
      return false;
    }
  }, [profile, openChat, mentionTargets, commitMessages, busy]);
  sendRef.current = send;

  const stop = useCallback(() => {
    const sessionId = sessionRef.current;
    const requestGeneration = generationRef.current;
    if (!sessionId || boundProfileRef.current !== profile) return;
    setError(null);
    void (async () => {
      const gateway = await hermesGateway(profile);
      if (resumePromiseRef.current) await resumePromiseRef.current;
      // Hermes owns the current execution identity, including compaction continuations.
      const snapshot = await gateway.request<CanonicalSnapshot>('session.resume', {
        session_id: sessionId, profile, omit_messages: true,
      });
      if (generationRef.current !== requestGeneration || sessionRef.current !== sessionId) return;
      if (!snapshot.running) {
        setBusy(false);
        return;
      }
      await gateway.request<CanonicalSessionHandle>('session.interrupt', {
        session_id: snapshot.session_id,
        profile,
        execution_generation: snapshot.execution_generation,
      } satisfies CanonicalRpcMethods['session.interrupt']['params']);
      // Keep the running state until Hermes reports actual execution completion.
    })().catch((cause) => {
      if (generationRef.current === requestGeneration && sessionRef.current === sessionId) {
        setError(cause instanceof Error ? cause.message : String(cause));
      }
    });
  }, [profile, busy]);

  const startVoice = useCallback(async (draft: string, input: ComposerInput) => {
    if (boundProfileRef.current !== profile) return false;
    const generation = generationRef.current;
    setVoiceError(null);
    setVoicePhase('requesting');
    pendingVoiceRef.current = { draft, input };
    try {
      const gateway = await hermesGateway(profile);
      if (resumePromiseRef.current) await resumePromiseRef.current;
      if (generationRef.current !== generation || boundProfileRef.current !== profile) return false;
      const sessionId = await openChat(true);
      if (!sessionId || generationRef.current !== generation) return false;
      const result = await gateway.request<VoiceRecordResult>('voice.record', {
        action: 'start', session_id: sessionId, profile,
      });
      if (generationRef.current !== generation) return false;
      if (result.status !== 'recording') throw new Error(result.reason || 'Hermes microphone is busy.');
      setVoicePhase('listening');
      return true;
    } catch (cause) {
      if (generationRef.current !== generation) return false;
      pendingVoiceRef.current = null;
      setVoicePhase('error');
      setVoiceError(cause instanceof Error ? cause.message : String(cause));
      return false;
    }
  }, [profile, openChat]);

  const stopVoice = useCallback(() => {
    const sessionId = sessionRef.current;
    const generation = generationRef.current;
    if (!sessionId || boundProfileRef.current !== profile) return;
    void hermesGateway(profile).then((gateway) => gateway.request('voice.record', {
      action: 'stop', session_id: sessionId, profile,
    })).catch((cause) => {
      if (generationRef.current !== generation) return;
      setVoicePhase('error');
      setVoiceError(cause instanceof Error ? cause.message : String(cause));
    });
  }, [profile]);

  return {
    messages, busy, historyLoading: historyLoading || Boolean(projectId && boundProfileRef.current !== profile && !error), error, voiceError, voicePhase,
    messageTimeline, captureEnabled: capture?.scope === captureScope ? capture.enabled : graphSessionId ? null : true,
    changeCapture, savingCapture,
    pendingRequest: pendingRequests[0] || null,
    answerApproval, answerClarify, cancelRequest,
    send, stop, startVoice, stopVoice,
  };
}
