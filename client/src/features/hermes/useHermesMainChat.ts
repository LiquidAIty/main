/**
 * Entity: Main Chat
 * Relationship: Projects Hermes Bot Chat display history and native session events, admitting human conversation and reconciling native turn receipts.
 * Entity: Main Attachments
 * Relationship: Associates uploaded images with their native prompt admission and sends text or Markdown through Hermes file references.
 * Entity: Agent Messaging
 * Relationship: Adds resolved @agent identity context only to the active prompt's Hermes agent-only api_text; Hermes owns message_agent delivery.
 * Entity: Project Knowledge Graph
 * Relationship: Requests visual attention for human Main turns and reads and changes their session-scoped automatic Think capture setting.
 * Entity: Hermes
 * Relationship: Keeps replayed Hermes transcript row IDs numeric so admitted human submissions retain their exact history identity.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AdmissionStatus,
  ApprovalChoice,
  CanonicalAttachedImageResult,
  CanonicalAttachment,
  CanonicalRpcMethods,
  CanonicalEventsResult,
  CanonicalPendingAdmission,
  CanonicalSessionHandle,
  CanonicalSnapshot,
  CanonicalSubmitResult,
  ClarifyQuestion,
  SessionCreateResult,
  SessionListResult,
  TranscriptMessage,
  VoiceRecordResult,
} from '../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import { JsonRpcGatewayError, type ServerRequest } from '../../../../HermesLatest/apps/shared/src/json-rpc-channel';
import { randomUuid } from '../../../../HermesLatest/apps/shared/src/session-http-mutations';
import { hermesGateway } from './hermesHost';
import { graphMessageMetadata, type GraphMessageTimeline, type VisualAttentionEntity } from './graphMessageMetadata';
import {
  hermesDisplayMetadata, isHermesBotDelivery, projectHermesDisplayRow,
  type HermesDisplayProjection,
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
  admissionId?: string;
  local?: boolean;
  status?: 'pending' | 'complete' | 'error';
  rowId?: number;
  committedRowId?: number;
  deliveryUnconfirmed?: boolean;
  submissionIds?: string[];
  timestamp?: number;
  displayKind?: string;
  asyncResult?: string;
  messageUid?: string;
  liveId?: string;
  images?: HermesDisplayProjection['images'];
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
type TurnIdentity = { botDelivery?: boolean; generation?: number; admissionId?: string; turnId?: string };
type TurnEvent = {
  session_id?: string;
  execution_generation?: number | null;
  admission_id?: string | null;
  payload?: unknown;
  seq?: number;
  replay_epoch?: string | null;
};
type DeltaCursor = { turnId: string; segment: number; offset: number; seq?: number; epoch?: string };
export const HERMES_MAIN_SESSION_TITLE = 'Bot Chat';

function objectRecord(value: unknown): Record<string, any> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, any>
    : {};
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function eventTurn(event: TurnEvent): TurnIdentity {
  return {
    botDelivery: isHermesBotDelivery(objectRecord(event.payload))
      || isHermesBotDelivery(hermesDisplayMetadata(objectRecord(event.payload).display_metadata))
      || objectRecord(event.payload).notification_category === 'diagnostic',
    generation: event.execution_generation ?? undefined,
    admissionId: event.admission_id ?? undefined,
    turnId: text(objectRecord(event.payload).turn_id) || undefined,
  };
}

function belongsToTurn(active: TurnIdentity, incoming: TurnIdentity): boolean {
  if (active.generation !== undefined && incoming.generation !== undefined
      && active.generation !== incoming.generation) return false;
  if (active.admissionId && incoming.admissionId && active.admissionId !== incoming.admissionId) return false;
  if (active.turnId && incoming.turnId && active.turnId !== incoming.turnId) return false;
  return Boolean((active.generation !== undefined && incoming.generation === active.generation)
    || (active.admissionId && incoming.admissionId === active.admissionId)
    || (active.turnId && incoming.turnId === active.turnId));
}

function transcriptMessage(row: TranscriptMessage): HermesChatMessage | null {
  const projected = projectHermesDisplayRow(row);
  if (!projected) return null;
  const metadata = hermesDisplayMetadata(row.display_metadata);
  const timestamp = typeof row.timestamp === 'number' ? row.timestamp : undefined;
  const rowId = typeof row.row_id === 'number' ? row.row_id
    : typeof row._row_id === 'number' ? row._row_id : undefined;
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
    messageUid: text(row.message_uid) || undefined,
    ...(projected.images ? { images: projected.images } : {}),
    ...(submissionId ? { submissionId } : {}),
    ...(submissionIds?.length ? { submissionIds } : {}),
    ...(linkedEvidenceIds ? { linkedEvidenceIds } : {}),
    status: 'complete',
    rowId,
    timestamp,
    ...(projected.role === 'user' && submissionId ? { humanSubmission: true } : {}),
  };
}

function historyMessages(
  rows: TranscriptMessage[], nativeRows = rows, accepted: HermesChatMessage[] = [],
): HermesChatMessage[] {
  const nativeById = new Map(nativeRows.map(row => [row.row_id ?? row._row_id, row]));
  const seen = new Set<string | number>();
  let botDelivery = false;
  return rows.flatMap((row) => {
    const rowKey = row.row_id ?? row._row_id;
    const native = typeof rowKey === 'number' ? nativeById.get(rowKey) : undefined;
    const metadata = { ...hermesDisplayMetadata(row.display_metadata), ...hermesDisplayMetadata(native?.display_metadata) };
    if (row.role === 'user' && metadata.model_only !== true) {
      botDelivery = isHermesBotDelivery(metadata) || metadata.notification_category === 'diagnostic';
    }
    let mapped = transcriptMessage({
      ...row, display_kind: native?.display_kind || row.display_kind,
      display_metadata: metadata, message_uid: native?.message_uid ?? row.message_uid,
    });
    if (!mapped && row.role === 'user' && !botDelivery && typeof metadata.submission_id === 'string') {
      // A synthetic row may name a real submission. Recover its literal admitted
      // text from the human message already in this session, never from the wake.
      const human = accepted.find(item => item.role === 'user' && item.submissionId === metadata.submission_id);
      if (human) mapped = { ...human, local: false, humanSubmission: true,
        rowId: typeof rowKey === 'number' ? rowKey : undefined, status: 'complete' };
    }
    if (!mapped) return [];
    // These replies belong to a worker delivery or diagnostic wake.
    if (mapped.role === 'assistant' && botDelivery) return [];
    const identity = mapped.messageUid ?? mapped.rowId;
    if (identity !== undefined) {
      if (seen.has(identity)) return [];
      seen.add(identity);
    }
    return [mapped];
  });
}

function pendingMessages(history: HermesChatMessage[], pending: CanonicalPendingAdmission[]): HermesChatMessage[] {
  const stored = new Set(history.flatMap(row => [row.submissionId, ...(row.submissionIds ?? [])]));
  return pending.flatMap(entry => {
    if (entry.status === 'terminal' || entry.steering || entry.automation || stored.has(entry.input_id)) return [];
    const projected = projectHermesDisplayRow({
      role: 'user', text: entry.text, display_kind: entry.display_kind,
    });
    return projected ? [{
      ...projected, submissionId: entry.input_id, admissionId: entry.admission_id,
      status: 'pending' as const,
      ...(entry.status === 'unknown' ? { deliveryUnconfirmed: true } : {}),
    }] : [];
  });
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
  return gateway.request<CanonicalSnapshot>('session.resume', {
    session_id: sessionId, profile, source: 'gui',
    ...(omitMessages ? { omit_messages: true } : { display_projection: true }),
  });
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
  const deltaCursorRef = useRef<DeltaCursor>({ turnId: '', segment: -1, offset: 0 });
  const historyRevisionRef = useRef(0);
  const snapshotVersionRef = useRef<{ session: string; epoch: number; revision: number } | null>(null);
  const activeTurnRef = useRef<TurnIdentity | null>(null);
  const executionGenerationRef = useRef(-1);
  const messagesRef = useRef<HermesChatMessage[]>([]);
  const pendingVoiceRef = useRef<{ draft: string; input: ComposerInput } | null>(null);
  const resumePromiseRef = useRef<Promise<void> | null>(null);
  const openPromiseRef = useRef<Promise<string> | null>(null);
  const serverRequestsRef = useRef(new Map<string, ServerRequest>());
  const sendRef = useRef<(literal: string, input?: ComposerInput) => Promise<boolean>>(async () => false);
  const [messages, setMessages] = useState<HermesChatMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [queueHeld, setQueueHeld] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voicePhase, setVoicePhase] = useState<VoicePhase>('idle');
  const [pendingRequests, setPendingRequests] = useState<HermesChatRequest[]>([]);
  const [timelineState, setTimelineState] = useState<{ projectId: string; timeline: GraphMessageTimeline } | null>(null);
  const graphSessionId = sessionRef.current;
  const persistedRows = messages.filter(row => row.rowId !== undefined && row.status !== 'pending');
  const persistedKey = persistedRows.map(row => `${row.rowId}:${row.text.length}:${row.linkedEvidenceIds?.join(',') || ''}`).join(';');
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
    const confirmedSubmissions = new Set(current.flatMap(row => row.role === 'user'
      && (row.rowId !== undefined || row.committedRowId !== undefined)
      ? [row.submissionId, ...(row.submissionIds ?? [])] : []));
    rows = rows.filter(row => row.status !== 'pending' || !confirmedSubmissions.has(row.submissionId));
    const historySubmissions = new Set<string>(rows.flatMap(row => [
      ...(row.submissionId ? [row.submissionId] : []),
      ...(row.submissionIds ?? []),
    ]));
    const stream = preserveStream && streamingIndexRef.current != null
      ? current[streamingIndexRef.current] : undefined;
    const messageUids = new Set(rows.map(row => row.messageUid).filter(Boolean));
    const rowIds = new Set(rows.flatMap(row => row.rowId === undefined ? [] : [row.rowId]));
    const retained = current.filter(row => {
      if (row.messageUid && messageUids.has(row.messageUid)) return false;
      const id = row.rowId ?? row.committedRowId;
      if (id !== undefined && rowIds.has(id)) return false;
      if (row.role === 'user' && row.submissionId && historySubmissions.has(row.submissionId)) return false;
      return id !== undefined || (row.role === 'user' && Boolean(row.submissionId));
    });
    const hydrate = (row: HermesChatMessage) => {
      const local = row.submissionId && current.find(message => message.submissionId === row.submissionId);
      return local ? { ...row, images: row.images ?? local.images } : row;
    };
    const confirmed = rows.filter(row => row.status !== 'pending').map(hydrate);
    const queued = rows.filter(row => row.status === 'pending').map(hydrate);
    for (const row of retained) {
      const id = row.rowId ?? row.committedRowId;
      if (id === undefined) {
        queued.push(row);
        continue;
      }
      const after = confirmed.findIndex(next => (next.rowId ?? next.committedRowId ?? -1) > id);
      confirmed.splice(after < 0 ? confirmed.length : after, 0, row);
    }
    // An admission may vanish from pending before its durable user row is visible.
    // Keep its previous position relative to any already-visible successor.
    const next = [...confirmed, ...queued];
    for (const row of retained) {
      if (row.role !== 'user' || row.rowId !== undefined || row.committedRowId !== undefined) continue;
      const successor = current.slice(current.indexOf(row) + 1).find(item => {
        const id = item.rowId ?? item.committedRowId;
        return id !== undefined && next.some(candidate => (candidate.rowId ?? candidate.committedRowId) === id);
      });
      if (!successor) continue;
      const id = successor.rowId ?? successor.committedRowId;
      next.splice(next.indexOf(row), 1);
      next.splice(next.findIndex(item => (item.rowId ?? item.committedRowId) === id), 0, row);
    }
    streamingIndexRef.current = null;
    if (stream?.status === 'pending') {
      const firstQueued = next.findIndex(row => row.role === 'user' && row.status === 'pending'
        && row.admissionId !== activeTurnRef.current?.admissionId);
      const index = firstQueued < 0 ? next.length : firstQueued;
      next.splice(index, 0, stream);
      streamingIndexRef.current = index;
    }
    commitMessages(next);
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
      const next = [...current];
      const active = activeTurnRef.current;
      const cursor = deltaCursorRef.current;
      const queued = next.findIndex(row => row.role === 'user' && row.status === 'pending'
        && row.admissionId && row.admissionId !== activeTurnRef.current?.admissionId);
      const start = queued < 0 ? next.length : queued;
      next.splice(start, 0, {
        role: 'assistant', text: value,
        liveId: `turn:${active?.turnId ?? active?.admissionId ?? active?.generation ?? randomUuid()}:${cursor.segment}`, speaker: ownerName, status: 'pending', local: true,
      });
      streamingIndexRef.current = start;
      return next;
    });
  }, [commitMessages, ownerName]);

  const applySnapshot = useCallback((snapshot: CanonicalSnapshot) => {
    if (snapshot.messages_omitted || (!Array.isArray(snapshot.messages)
      && !Array.isArray(snapshot.display_messages))) return false;
    if (typeof snapshot.execution_generation === 'number'
      && snapshot.execution_generation < executionGenerationRef.current) return false;
    const last = snapshotVersionRef.current;
    const { authority_epoch: epoch, revision } = snapshot;
    if (typeof epoch === 'number' && typeof revision === 'number') {
      if (last?.session === snapshot.session_id && (epoch < last.epoch
        || (epoch === last.epoch && revision < last.revision))) return false;
      snapshotVersionRef.current = { session: snapshot.session_id, epoch, revision };
    }
    const previous = activeTurnRef.current;
    const generation = snapshot.execution_generation;
    const sameActive = Boolean(snapshot.running && previous
      && (generation === undefined || previous.generation === generation));
    if (!sameActive) clearDeltaCursor();
    const started = snapshot.pending?.find(entry => entry.status === 'started'
      && entry.execution_generation === generation && !entry.steering);
    activeTurnRef.current = snapshot.running
      ? { ...(sameActive ? previous : {}), generation, ...(started ? { admissionId: started.admission_id } : {}) }
      : null;
    if (typeof generation === 'number') executionGenerationRef.current = generation;
    const history = historyMessages(snapshot.display_messages ?? snapshot.messages, snapshot.messages, messagesRef.current);
    applyHistory([...history, ...pendingMessages(history, snapshot.pending ?? [])], sameActive);
    setQueueHeld(snapshot.queue_held === true);
    setBusy(snapshot.running === true);
    return true;
  }, [applyHistory, clearDeltaCursor]);

  const openChat = useCallback((createIfMissing = false, replay?: (snapshot: CanonicalSnapshot) => Promise<void>): Promise<string> => {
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
      if ('running' in opened) {
        applySnapshot(opened);
        await replay?.(opened);
      } else commitMessages(historyMessages(opened.messages));
      return opened.session_id;
    })();
    const tracked = pending.finally(() => {
      if (openPromiseRef.current === tracked) openPromiseRef.current = null;
    });
    openPromiseRef.current = tracked;
    return tracked;
  }, [applySnapshot, commitMessages, profile]);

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
    streamingIndexRef.current = null;
    deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
    historyRevisionRef.current += 1;
    snapshotVersionRef.current = null;
    activeTurnRef.current = null;
    executionGenerationRef.current = -1;
    setQueueHeld(false);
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
      const belongs = (event: Pick<TurnEvent, 'session_id'>) => (
        Boolean(sessionRef.current) && event.session_id === sessionRef.current
      );
      const replayActive = async (snapshot: CanonicalSnapshot) => {
        if (!snapshot.running || !snapshot.replay_epoch) return;
        const cursor = deltaCursorRef.current;
        const result = await gateway.request<CanonicalEventsResult>('session.events.since', {
          session_id: snapshot.session_id, replay_epoch: snapshot.replay_epoch,
          last_seen: cursor.epoch === snapshot.replay_epoch ? (cursor.seq ?? 0) : 0,
        });
        if (disposed || generationRef.current !== generation
          || sessionRef.current !== snapshot.session_id || result.snapshot_required) return;
        for (const frame of result.events) {
          if (frame.execution_generation !== activeTurnRef.current?.generation) continue;
          if (frame.type === 'message.start' && activeTurnRef.current && eventTurn(frame).botDelivery) {
            activeTurnRef.current = { ...activeTurnRef.current, botDelivery: true };
          }
          if (frame.type === 'message.delta') onDelta(frame, false);
          if (frame.type === 'message.interim') onInterim(frame);
        }
      };
      const refreshHistory = async (sessionId = sessionRef.current): Promise<void> => {
        if (!sessionId) return;
        const revision = ++historyRevisionRef.current;
        const current = () => !disposed && generationRef.current === generation
          && sessionRef.current === sessionId && revision === historyRevisionRef.current;
        try {
          const snapshot = await resumeChat(gateway, sessionId, profile);
          if (!current() || !applySnapshot(snapshot)) return;
          sessionRef.current = snapshot.session_id;
          await replayActive(snapshot);
        } catch (cause) {
          if (current()) showError(cause);
        }
      };
      const resumeAfterReconnect = (sessionId: string): Promise<void> => {
        const tracked = refreshHistory(sessionId).finally(() => {
          if (resumePromiseRef.current === tracked) resumePromiseRef.current = null;
        });
        resumePromiseRef.current = tracked;
        return tracked;
      };
      const showError = (cause: unknown) => {
        if (!disposed && generationRef.current === generation) {
          setError(cause instanceof Error ? cause.message : String(cause));
        }
      };
      const onDelta = (event: TurnEvent, recoverGap = true) => {
        const active = activeTurnRef.current;
        const identity = eventTurn(event);
        const payload = objectRecord(event.payload);
        if (!belongs(event) || !active || active.botDelivery || identity.botDelivery
          || payload.display_kind || !belongsToTurn(active, identity)) return;
        let chunk = text(payload.text);
        const turnId = identity.turnId;
        const segment = typeof payload.segment === 'number' ? payload.segment : 0;
        const offset = payload.offset;
        if (turnId && typeof offset === 'number' && Number.isSafeInteger(offset) && offset >= 0) {
          const cursor = deltaCursorRef.current;
          if (cursor.turnId === turnId && segment < cursor.segment) return;
          const applied = cursor.turnId === turnId && cursor.segment === segment ? cursor.offset : 0;
          if (offset > applied) {
            if (recoverGap && !resumePromiseRef.current) void resumeAfterReconnect(sessionRef.current).catch(showError);
            return;
          }
          const end = offset + chunk.length;
          if (end <= applied) return;
          chunk = chunk.slice(applied - offset);
          deltaCursorRef.current = { turnId, segment, offset: end,
            seq: event.seq, epoch: event.replay_epoch ?? undefined };
        }
        appendAssistantDelta(chunk);
      };
      let lastInterim: { epoch?: string | null; turn: TurnIdentity; seq: number } | undefined;
      const onInterim = (event: TurnEvent) => {
        const active = activeTurnRef.current;
        const payload = objectRecord(event.payload);
        const identity = eventTurn(event);
        if (!belongs(event) || !active || active.botDelivery || identity.botDelivery
          || payload.display_kind || !belongsToTurn(active, identity)) return;
        if (typeof event.seq === 'number') {
          if (lastInterim?.epoch === event.replay_epoch && lastInterim
            && belongsToTurn(lastInterim.turn, active) && event.seq <= lastInterim.seq) return;
          lastInterim = { epoch: event.replay_epoch, turn: active, seq: event.seq };
        }
        if (!payload.already_streamed) appendAssistantDelta(text(payload.text));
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
      unsubscribers.push(gateway.on('session.info', (event) => {
        const info = event.payload;
        if (!belongs(event) || !Array.isArray(info?.pending)) return;
        const generation = info.execution_generation;
        if (typeof generation === 'number' && generation < executionGenerationRef.current) return;
        if (typeof info.queue_held === 'boolean') setQueueHeld(info.queue_held);
        if (typeof info.running === 'boolean' && (!activeTurnRef.current
          || (generation !== undefined && generation === activeTurnRef.current.generation))) {
          setBusy(info.running);
        }
        const history = messagesRef.current.filter(row => row.rowId !== undefined || (!row.local && !row.admissionId));
        applyHistory([...history, ...pendingMessages(history, info.pending)], true);
      }));
      unsubscribers.push(gateway.on('message.start', (event) => {
        if (!belongs(event)) return;
        const next = eventTurn(event);
        const active = activeTurnRef.current;
        if (active && belongsToTurn(active, next)) {
          if (next.botDelivery) activeTurnRef.current = { ...active, botDelivery: true };
          return;
        }
        if (next.generation !== undefined && next.generation <= executionGenerationRef.current) return;
        if (next.generation !== undefined) executionGenerationRef.current = next.generation;
        activeTurnRef.current = next;
        historyRevisionRef.current += 1;
        streamingIndexRef.current = null;
        clearDeltaCursor();
        setBusy(true);
      }));
      unsubscribers.push(gateway.on('message.delta', onDelta));
      unsubscribers.push(gateway.on('message.interim', onInterim));
      unsubscribers.push(gateway.on('message.complete', (event) => {
        if (!belongs(event)) return;
        const active = activeTurnRef.current;
        const payload = objectRecord(event.payload);
        const identity = eventTurn(event);
        if (!active || !belongsToTurn(active, identity)) {
          if (event.admission_id && payload.outcome === 'cancelled') {
            commitMessages(current => {
              const stream = streamingIndexRef.current == null ? undefined : current[streamingIndexRef.current];
              const next = current.filter(row => row.admissionId !== event.admission_id
                || row.status !== 'pending' || row.rowId !== undefined || row.committedRowId !== undefined);
              if (stream) streamingIndexRef.current = next.indexOf(stream);
              return next;
            });
          }
          // A native wake can finish while the socket is attaching. Recover its
          // persisted rows once when the start frame was missed.
          if (!active && identity.generation !== undefined
            && identity.generation > executionGenerationRef.current && payload.outcome !== 'cancelled') {
            executionGenerationRef.current = identity.generation;
            void refreshHistory().catch(showError);
          }
          return;
        }
        activeTurnRef.current = null;
        const failed = payload.status === 'error' || payload.status === 'interrupted'
          || Boolean(payload.error_surface);
        const executionOnly = active.botDelivery || identity.botDelivery || Boolean(payload.display_kind);
        const finalText = executionOnly || payload.response_reused
          || (failed && payload.partial !== true) ? '' : text(payload.text);
        const persisted = event.payload?.persisted_turn;
        const index = streamingIndexRef.current;
        streamingIndexRef.current = null;
        clearDeltaCursor();
        commitMessages(current => {
          const next = current.flatMap((row, position): HermesChatMessage[] => {
            if (position === index) return executionOnly ? [] : [{
              ...row, text: finalText || row.text, status: 'complete',
              committedRowId: !failed || payload.partial === true ? persisted?.final_assistant_row_id ?? undefined : undefined,
            }];
            if (row.role === 'user' && persisted?.user_row_id != null
              && ((persisted.submission_id && row.submissionId === persisted.submission_id)
                || (identity.admissionId && row.admissionId === identity.admissionId))) {
              return [{ ...row, committedRowId: persisted.user_row_id }];
            }
            return [row];
          });
          if (index == null && finalText) {
            const queued = next.findIndex(row => row.role === 'user' && row.status === 'pending'
              && row.admissionId && row.admissionId !== identity.admissionId);
            next.splice(queued < 0 ? next.length : queued, 0, {
              role: 'assistant', text: finalText,
              liveId: `turn:${identity.turnId ?? identity.admissionId ?? identity.generation ?? randomUuid()}:final`, speaker: ownerName, status: 'complete',
              committedRowId: persisted?.final_assistant_row_id ?? undefined, local: true,
            });
          }
          return next;
        });
        setBusy(false);
        if (failed) setError(text(payload.error || payload.warning || (failed && !payload.partial ? payload.text : '') || 'Hermes turn did not complete.'));
        void refreshHistory().catch(showError);
      }));
      unsubscribers.push(gateway.on('session.replay_gap', (event) => {
        if (belongs(event)) void refreshHistory().catch(showError);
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
        if (!literal && !pending.input.files?.length && !pending.input.images?.length) return;
        void sendRef.current(literal, { ...pending.input, voiceTurn: true });
      }));

      boundProfileRef.current = profile;
      await openChat(false, replayActive);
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
  }, [appendAssistantDelta, applySnapshot, clearDeltaCursor, commitMessages,
    projectId, profile, ownerName, openChat, presentRequest]);

  const send = useCallback(async (literal: string, input?: ComposerInput) => {
    const body = String(literal || '');
    if ((!body.trim() && !input?.files?.length && !input?.images?.length) || boundProfileRef.current !== profile) return false;
    const generation = generationRef.current;
    try {
      const apiText = hermesMentionApiText(body, mentionTargets, profile);
      const submissionId = randomUuid();
      const gateway = await hermesGateway(profile);
      if (resumePromiseRef.current) await resumePromiseRef.current;
      if (generationRef.current !== generation || boundProfileRef.current !== profile) return false;
      const sessionId = await openChat(true);
      if (!sessionId || generationRef.current !== generation) return false;
      const attachments: CanonicalAttachment[] = [];
      for (const image of input?.images ?? []) {
        if (generationRef.current !== generation) return false;
        const saved = await gateway.request<CanonicalAttachedImageResult>('image.attach_bytes', {
          session_id: sessionId, profile,
          content_base64: base64(image.dataUrl), filename: image.name,
        });
        if (!saved.attached || !saved.path || !saved.mime) throw new Error(`Hermes did not upload ${image.name}.`);
        attachments.push({ path: saved.path, mime: saved.mime });
      }
      const fileRefs: string[] = [];
      for (const file of input?.files || []) {
        if (generationRef.current !== generation) return false;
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
        submissionId, local: true,
        images: input?.images?.map((image, index) => ({ name: image.name, path: attachments[index].path, dataUrl: image.dataUrl })),
      }]);
      setError(null);
      let admission: AdmissionStatus | undefined;
      try {
        const reply = await gateway.request<CanonicalSubmitResult>('prompt.submit', {
          session_id: sessionId,
          profile,
          submission_id: submissionId,
          ...(busy ? { queued: true } : {}),
          text: promptText,
          ...(attachments.length ? { attachments } : {}),
          ...(apiText ? { api_text: [apiText, ...fileRefs].join('\n') } : {}),
          ...(input?.voiceTurn ? { voice_turn: true } : {}),
        });
        if ('voice_stopped' in reply) {
          if (generationRef.current === generation) {
            commitMessages(current => current.filter(row => row.submissionId !== submissionId || !row.local));
          }
          return true;
        }
        admission = reply;
      } catch (cause) {
        if (generationRef.current !== generation) return true;
        if (cause instanceof JsonRpcGatewayError && cause.code !== undefined
          && [-32601, -32602, 4000, 4001, 4003, 4004].includes(cause.code)) {
          commitMessages(current => current.filter(row => row.submissionId !== submissionId || !row.local));
          throw cause;
        }
        // The admission ID is assigned by Hermes. Only the original input ID
        // can locate it after the acknowledgement was lost.
        try {
          const revision = historyRevisionRef.current;
          const snapshot = await resumeChat(gateway, sessionId, profile);
          const matched = snapshot.pending?.find(entry => entry.input_id === submissionId);
          if (matched) {
            admission = matched;
            admission = await gateway.request<AdmissionStatus>('prompt.receipt', {
              session_id: snapshot.session_id, admission_id: matched.admission_id,
            });
          } else {
            const stored = historyMessages(snapshot.display_messages ?? snapshot.messages, snapshot.messages, messagesRef.current);
            if (stored.some(row => row.submissionId === submissionId || row.submissionIds?.includes(submissionId))) {
              if (generationRef.current === generation && sessionRef.current === sessionId
                && revision === historyRevisionRef.current) {
                applyHistory([...stored, ...pendingMessages(stored, snapshot.pending ?? [])], true);
              }
              return true;
            }
          }
        } catch {
          // Reconnect still reconciles this optimistic row by its original input ID.
        }
      }
      if (generationRef.current !== generation) return true;
      const unconfirmed = !admission || admission.status === 'unknown';
      const cancelled = admission?.status === 'terminal' && admission.outcome === 'cancelled';
      commitMessages(current => current.flatMap(row => {
        if (!row.local || row.submissionId !== submissionId) return [row];
        if (cancelled) return [];
        return [{
          ...row, admissionId: admission?.admission_id,
          status: admission?.status === 'terminal' ? row.status : 'pending',
          deliveryUnconfirmed: unconfirmed,
        }];
      }));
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
  }, [profile, openChat, mentionTargets, commitMessages, applyHistory, busy]);
  sendRef.current = send;

  const stop = useCallback(() => {
    const sessionId = sessionRef.current;
    const requestGeneration = generationRef.current;
    const executionGeneration = activeTurnRef.current?.generation ?? executionGenerationRef.current;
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
      if (snapshot.session_id !== sessionId || snapshot.execution_generation !== executionGeneration) return;
      if (!snapshot.running) {
        setBusy(false);
        return;
      }
      const result = await gateway.request<CanonicalSessionHandle & { hold_stored?: boolean }>('session.interrupt', {
        session_id: snapshot.session_id,
        profile,
        execution_generation: snapshot.execution_generation,
        ...(typeof snapshot.queue_held === 'boolean' ? { hold_queue: true } : {}),
      } satisfies CanonicalRpcMethods['session.interrupt']['params']);
      if (generationRef.current === requestGeneration && result.hold_stored === false) {
        setError('Hermes paused the queue, but could not save the pause across a restart.');
      }
      // Keep the running state until Hermes reports actual execution completion.
    })().catch((cause) => {
      if (generationRef.current === requestGeneration && sessionRef.current === sessionId) {
        setError(cause instanceof Error ? cause.message : String(cause));
      }
    });
  }, [profile]);

  const resumeQueue = useCallback(async () => {
    const sessionId = sessionRef.current;
    const generation = generationRef.current;
    if (!queueHeld || !sessionId || boundProfileRef.current !== profile) return;
    try {
      const gateway = await hermesGateway(profile);
      if (resumePromiseRef.current) await resumePromiseRef.current;
      if (generationRef.current !== generation || sessionRef.current !== sessionId) return;
      await gateway.request('prompt.resume_queue', { session_id: sessionId, profile });
      if (generationRef.current === generation) setQueueHeld(false);
    } catch (cause) {
      if (generationRef.current === generation) setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, [profile, queueHeld]);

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
    messages, busy, queueHeld, historyLoading: historyLoading || Boolean(projectId && boundProfileRef.current !== profile && !error),
    error: error ?? (messages.some(row => row.deliveryUnconfirmed)
      ? 'Delivery is unconfirmed. Hermes may already have received this message.' : null),
    voiceError, voicePhase,
    messageTimeline, captureEnabled: capture?.scope === captureScope ? capture.enabled : graphSessionId ? null : true,
    changeCapture, savingCapture,
    pendingRequest: pendingRequests[0] || null,
    answerApproval, answerClarify, cancelRequest,
    send, stop, resumeQueue, startVoice, stopVoice,
  };
}
