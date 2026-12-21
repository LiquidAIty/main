/**
 * Entity: Main Chat
 * Relationship: Projects canonical chat history, queue events and confirmed execution separately and reconciles direct Card replies by native receipt.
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
  PromptReceiptResult,
  SessionCreateResult,
  SessionHistoryResult,
  SessionListResult,
  SessionResumeResult,
  TranscriptMessage,
  VoiceRecordResult,
} from '../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import type { GatewayEvent } from '../../../../HermesLatest/apps/shared/src/gateway-events';
import { JsonRpcGatewayError, type ServerRequest } from '../../../../HermesLatest/apps/shared/src/json-rpc-channel';
import { randomUuid } from '../../../../HermesLatest/apps/shared/src/session-http-mutations';
import { hermesGateway } from './hermesHost';
import { queueView, type QueueView } from './sessionQueue';
import { graphMessageMetadata, type GraphMessageTimeline, type VisualAttentionEntity } from './graphMessageMetadata';
import { applicationFetch } from '../../lib/applicationApi';

type ComposerImage = {
  name: string;
  mediaType: string;
  dataUrl: string;
  kind: 'user-upload';
};
type ComposerInput = { images?: ComposerImage[]; voiceTurn?: boolean };

export type HermesChatMessage = {
  role: string;
  text: string;
  speaker?: string;
  notice?: 'system' | 'internal';
  displayKind?: string;
  linkedEvidenceIds?: string[];
  humanSubmission?: boolean;
  submissionId?: string;
  local?: boolean;
  status?: 'pending' | 'complete' | 'error';
  rowId?: number;
  timestamp?: number;
};

type DirectTarget = { address: string; title: string; profile: string };
type DirectExchange = {
  submissionId: string;
  mainRowCount: number;
  submittedAt: number;
  user: HermesChatMessage;
  reply?: HermesChatMessage;
};
type ActiveDirectTurn = {
  dispose: () => void;
  stop?: () => Promise<unknown>;
  title: string;
  phase: 'connecting' | 'queued' | 'started' | 'disconnected';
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
const EMPTY_REPLY_ERROR = 'Hermes finished the turn without a visible reply.';
// Native synthetic rows never speak for the human. Native structured
// turn_author/delivery metadata supplies any real sender; otherwise the row
// stays a clearly labeled system/internal notice without discarding its text.
const SYNTHETIC_NOTICE_DISPLAY_KINDS = new Set([
  'process_complete',
  'async_delegation_complete',
  'model_switch',
  'personality_switch',
  'auto_continue',
  'plugin_card',
  'content_refused',
]);
const HUMAN_INPUT_DISPLAY_KINDS = new Set(['steer', 'skill_invocation']);

function objectRecord(value: unknown): Record<string, any> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, any>
    : {};
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

// Hermes keeps intentional-silence turns in history for model alternation.
// These exact protocol markers are not assistant prose to render.
function isSilentReply(value: string): boolean {
  return ['[SILENT]', 'SILENT', 'NO_REPLY', 'NO REPLY', '[静默]', '静默', '[沉默]', '沉默']
    .includes(value.trim().toUpperCase().replace(/\s+/g, ' '));
}

function isEmptyReply(value: string): boolean {
  return value.trim() === '(empty)';
}

function transcriptMessage(row: TranscriptMessage, ownerName: string): HermesChatMessage | null {
  const metadata = objectRecord(row.display_metadata);
  const author = objectRecord(metadata.turn_author || row.turn_author);
  const botAuthored = author.is_bot === true;
  const displayKind = text(row.display_kind).trim().toLowerCase();
  const displayText = text(metadata.display_text);
  const body = displayText || text(row.text ?? row.content);
  const timestamp = typeof row.timestamp === 'number' ? row.timestamp : undefined;
  const rowId = typeof row.row_id === 'number' ? row.row_id : undefined;
  const authorName = text(author.name || author.id).trim();
  const submissionId = typeof metadata.submission_id === 'string' && metadata.submission_id
    ? metadata.submission_id : undefined;
  const linkedEvidenceIds = Array.isArray(metadata.linkedEvidenceIds)
    ? metadata.linkedEvidenceIds.filter((value): value is string => typeof value === 'string')
    : undefined;
  if (!body.trim() || displayKind === 'hidden') return null;
  const common = {
    text: body,
    ...(displayKind ? { displayKind } : {}),
    ...(submissionId ? { submissionId } : {}),
    ...(linkedEvidenceIds ? { linkedEvidenceIds } : {}),
    status: displayKind === 'failed_turn' ? 'error' as const : 'complete' as const,
    rowId,
    timestamp,
  };
  if (displayKind === 'internal_notification') {
    return {
      ...common,
      role: 'system',
      notice: 'internal',
      speaker: botAuthored && authorName ? authorName : undefined,
    };
  }
  if (SYNTHETIC_NOTICE_DISPLAY_KINDS.has(displayKind) || (displayKind && !HUMAN_INPUT_DISPLAY_KINDS.has(displayKind) && displayKind !== 'failed_turn')) {
    return {
      ...common,
      role: 'system',
      notice: 'system',
      speaker: botAuthored && authorName ? authorName : undefined,
    };
  }
  const role = botAuthored ? 'assistant' : text(row.role).trim().toLowerCase();
  if (role !== 'user' && role !== 'assistant') return null;
  if (role === 'assistant' && (isSilentReply(body) || isEmptyReply(body))) return null;
  return {
    ...common,
    role,
    ...(role === 'user' && submissionId ? { humanSubmission: true } : {}),
    speaker: botAuthored
      ? text(author.name || author.id)
      : role === 'assistant' ? ownerName : 'You',
  };
}

export function historyMessages(rows: TranscriptMessage[], ownerName: string): HermesChatMessage[] {
  return rows.flatMap((row) => {
    const mapped = transcriptMessage(row, ownerName);
    return mapped ? [mapped] : [];
  });
}

function base64(dataUrl: string): string {
  const marker = dataUrl.indexOf(',');
  return marker >= 0 ? dataUrl.slice(marker + 1) : dataUrl;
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
    profile, title: HERMES_MAIN_SESSION_TITLE, limit: 10, include_hidden: false,
  });
  if (!isCurrent()) return null;
  const existing = listed.sessions[0];
  if (existing) {
    return resumeChat(gateway, existing.resolved_id || existing.id, profile, omitMessages);
  }
  if (!createIfMissing) return null;
  return gateway.request<SessionCreateResult & Pick<CanonicalSnapshot, 'subscription_id'>>('session.create', {
    profile, request_id: randomUuid(), source: 'gui', title: HERMES_MAIN_SESSION_TITLE,
    hidden: true, follow_profile_config: true,
  });
}

function requestedBot(body: string, targets: readonly DirectTarget[], ownerName: string) {
  const address = body.trimStart().toLowerCase();
  const candidates = targets.filter((target) => {
    const tag = '@' + target.address.toLowerCase();
    return address.startsWith(tag) && (address.length === tag.length || /\s/u.test(address[tag.length]));
  });
  const longest = Math.max(0, ...candidates.map((target) => target.address.length));
  const exact = candidates.filter((target) => target.address.length === longest);
  if (exact.length === 1 && exact[0].profile.trim()) return exact[0];
  if (exact.length) throw new Error('Choose a single available Card for this message.');
  const tag = /^@([a-z0-9_-]+)(?=\s|$)/u.exec(address)?.[1];
  if (tag && !['main', ownerName.toLowerCase(), 'diff', 'staged'].includes(tag)) {
    throw new Error('That Card is unavailable in this Project.');
  }
  return null;
}

export default function useHermesMainChat(
  projectId: string, profile = 'main', ownerName = 'Main', directTargets?: readonly DirectTarget[],
) {
  const generationRef = useRef(0);
  const boundProfileRef = useRef('');
  const sessionRef = useRef('');
  const streamingIndexRef = useRef<number | null>(null);
  const visibleTurnRef = useRef(true);
  const deltaCursorRef = useRef({ turnId: '', segment: -1, offset: 0 });
  const historyRevisionRef = useRef(0);
  const completedAdmissionRef = useRef<string | undefined>(undefined);
  const messagesRef = useRef<HermesChatMessage[]>([]);
  const streamBaseAssistantsRef = useRef<Set<string>>(new Set());
  const pendingVoiceRef = useRef<{ draft: string; images: ComposerImage[] } | null>(null);
  const resumePromiseRef = useRef<Promise<void> | null>(null);
  const openPromiseRef = useRef<Promise<string> | null>(null);
  const serverRequestsRef = useRef(new Map<string, ServerRequest>());
  const directTurnsRef = useRef(new Map<string, ActiveDirectTurn>());
  const sendRef = useRef<(literal: string, input?: ComposerInput) => Promise<boolean>>(async () => false);
  const [messages, setMessages] = useState<HermesChatMessage[]>([]);
  const [directExchanges, setDirectExchanges] = useState<DirectExchange[]>([]);
  const [direct, setDirect] = useState<Pick<ActiveDirectTurn, 'title' | 'phase'> | null>(null);
  const [queue, setQueue] = useState<QueueView | null>(null);
  const [phase, setPhase] = useState<'ready' | 'sending' | 'queued' | 'working' | 'tool' | 'completed' | 'failed' | 'interrupted' | 'disconnected' | 'uncertain'>('ready');
  const reconnect = useRef<(() => Promise<void>) | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voicePhase, setVoicePhase] = useState<VoicePhase>('idle');
  const [pendingRequests, setPendingRequests] = useState<HermesChatRequest[]>([]);
  const visibleMessages = useMemo(() => {
    if (!directExchanges.length) return messages;
    const view = [...messages];
    for (const exchange of [...directExchanges].reverse()) {
      const nextMain = messages.findIndex((row) => row.timestamp !== undefined && row.timestamp > exchange.submittedAt);
      const index = nextMain === -1 ? Math.min(exchange.mainRowCount, messages.length) : nextMain;
      view.splice(index, 0, exchange.user, ...(exchange.reply ? [exchange.reply] : []));
    }
    return view;
  }, [messages, directExchanges]);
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
    void graphMessageMetadata(persistedRows, graphSessionId, ownerName).then(timeline => {
      if (current) setTimelineState({ projectId, timeline });
    }).catch(() => undefined);
    return () => { current = false; };
  }, [projectId, graphSessionId, ownerName, persistedKey]);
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
    const historySubmissions = new Set<string>(rows.flatMap(row => row.submissionId ? [row.submissionId] : []));
    const lastHistoryAssistant = rows.slice().reverse().find(row => row.role === 'assistant');
    const keptLocal = current.filter((row) => {
      if (!row.local || row.rowId !== undefined || row.status === 'pending') return false;
      if (row.role === 'user') return row.submissionId ? !historySubmissions.has(row.submissionId) : false;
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
    if (!value || isEmptyReply(value)) return;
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
      streamingIndexRef.current = null;
      deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
      commitMessages(historyMessages(opened.messages, ownerName));
      setQueue(queueView(opened.session_id, opened));
      if ('running' in opened && opened.running) {
        setBusy(true);
        setPhase('working');
      }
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
    visibleTurnRef.current = true;
    deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
    historyRevisionRef.current += 1;
    streamBaseAssistantsRef.current = new Set();
    pendingVoiceRef.current = null;
    resumePromiseRef.current = null;
    openPromiseRef.current = null;
    serverRequestsRef.current.clear();
    setPendingRequests([]);
    commitMessages([]);
    setDirectExchanges([]);
    setDirect(null);
    setQueue(null);
    setPhase('ready');
    reconnect.current = null;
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
        const rows = historyMessages(history.messages, ownerName);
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
          visibleTurnRef.current = true;
          clearDeltaCursor();
          applyHistory(historyMessages(opened.messages, ownerName));
          setQueue(queueView(opened.session_id, opened));
          setBusy(opened.running === true);
          setPhase(opened.running ? 'working' : 'ready');
          setError(null);
        });
        const tracked = pending.finally(() => {
          if (resumePromiseRef.current === tracked) resumePromiseRef.current = null;
        });
        resumePromiseRef.current = tracked;
        return tracked;
      };
      reconnect.current = () => {
        if (resumePromiseRef.current) return resumePromiseRef.current;
        if (sessionRef.current) return resumeAfterReconnect(sessionRef.current);
        return openChat().then(() => { setError(null); setPhase('ready'); });
      };
      unsubscribers.push(gateway.onState((state) => {
        const sessionId = sessionRef.current;
        if (state === 'closed' || state === 'error') {
          setPhase('disconnected');
          setBusy(false);
        }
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
      unsubscribers.push(gateway.on('session.info', event => {
        if (!belongs(event)) return;
        const view = queueView(sessionRef.current, event.payload);
        if (!view) return;
        setQueue(view);
        setBusy(view.running);
        setPhase(current => view.running ? (current === 'tool' ? 'tool' : 'working')
          : view.pending.some(row => row.status === 'queued') ? 'queued'
          : current === 'completed' || current === 'interrupted' || current === 'failed' ? current : 'ready');
      }));
      unsubscribers.push(gateway.on('tool.start', event => {
        if (belongs(event)) setPhase('tool');
      }));
      unsubscribers.push(gateway.on('tool.complete', event => {
        if (belongs(event)) setPhase(current => current === 'tool' ? 'working' : current);
      }));
      unsubscribers.push(gateway.on('message.start', (event) => {
        if (!belongs(event)) return;
        setPhase('working');
        historyRevisionRef.current += 1;
        const displayKind = text(event.payload?.display_kind).trim().toLowerCase();
        visibleTurnRef.current = displayKind !== 'hidden' && displayKind !== 'process_complete';
        if (!visibleTurnRef.current) {
          streamingIndexRef.current = null;
          clearDeltaCursor();
          streamBaseAssistantsRef.current = new Set();
          return;
        }
        streamingIndexRef.current = null;
        clearDeltaCursor();
        streamBaseAssistantsRef.current = new Set(
          messagesRef.current.filter(row => row.role === 'assistant')
            .map(row => `${row.rowId ?? ''}:${row.text}`),
        );
        setBusy(true);
      }));
      unsubscribers.push(gateway.on('message.delta', (event) => {
        if (!belongs(event) || !visibleTurnRef.current) return;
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
            deltaCursorRef.current = { turnId, segment, offset: 0 };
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
        if (!belongs(event) || !visibleTurnRef.current || event.payload?.already_streamed) return;
        appendAssistantDelta(text(event.payload?.text));
      }));
      unsubscribers.push(gateway.on('message.complete', (event) => {
        if (!belongs(event)) return;
        completedAdmissionRef.current = event.admission_id;
        setPhase(event.payload?.status === 'interrupted' ? 'interrupted'
          : event.payload?.status === 'error' ? 'failed'
          : visibleTurnRef.current && !isEmptyReply(text(event.payload?.text)) && !isSilentReply(text(event.payload?.text))
            ? 'completed' : 'ready');
        const failed = event.payload?.status === 'error' || event.payload?.status === 'interrupted';
        if (!visibleTurnRef.current) {
          visibleTurnRef.current = true;
          streamingIndexRef.current = null;
          clearDeltaCursor();
          setBusy(false);
          if (failed) setError(text(event.payload?.error || event.payload?.warning || 'Hermes turn did not complete.'));
          else setError(current => current === 'stale_generation' || current === EMPTY_REPLY_ERROR ? null : current);
          void refreshHistory().catch(() => undefined);
          return;
        }
        const returnedText = text(event.payload?.text);
        const emptyReply = isEmptyReply(returnedText);
        const finalText = emptyReply ? '' : returnedText;
        commitMessages((current) => {
          const index = streamingIndexRef.current;
          const target = index != null ? current[index] : undefined;
          const pendingTarget = index != null && target?.role === 'assistant'
            && target.status === 'pending' && target.rowId === undefined;
          if (!failed && isSilentReply(finalText)) {
            return pendingTarget && index != null
              ? current.filter((_, rowIndex) => rowIndex !== index)
              : current;
          }
          if (pendingTarget && index != null && target) {
            if (emptyReply && isEmptyReply(target.text)) {
              return current.filter((_, rowIndex) => rowIndex !== index);
            }
            const next = [...current];
            next[index] = {
              ...target,
              text: finalText || target.text,
              status: failed || emptyReply ? 'error' : 'complete',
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
        if (failed || emptyReply) {
          setError(text(event.payload?.error || event.payload?.warning
            || (emptyReply ? EMPTY_REPLY_ERROR : 'Hermes turn did not complete.')));
        } else {
          setError(current => current === 'stale_generation' || current === EMPTY_REPLY_ERROR ? null : current);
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
          preserveStream: visibleTurnRef.current && streamingIndexRef.current != null,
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
        if (!literal) return;
        void sendRef.current(literal, { images: pending.images, voiceTurn: true });
      }));

      boundProfileRef.current = profile;
      await openChat();
      if (disposed || generationRef.current !== generation) return;
      setHistoryLoading(false);
    }).catch((cause) => {
      if (disposed || generationRef.current !== generation) return;
      setHistoryLoading(false);
      setPhase('disconnected');
      setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => {
      disposed = true;
      reconnect.current = null;
      generationRef.current += 1;
      boundProfileRef.current = '';
      sessionRef.current = '';
      for (const turn of directTurnsRef.current.values()) turn.dispose();
      for (const unsubscribe of unsubscribers) unsubscribe();
    };
  }, [appendAssistantDelta, applyHistory, clearDeltaCursor, commitMessages,
    projectId, profile, ownerName, openChat, presentRequest]);

  const sendDirect = useCallback(async (body: string, target: DirectTarget, input: ComposerInput = {}) => {
    const generation = generationRef.current;
    const submittedAt = Date.now() / 1000;
    const submissionId = randomUuid();
    const unsubscribers: Array<() => void> = [];
    const requests = new Set<string>();
    let attachment: Awaited<ReturnType<typeof openBotChat>>;
    let gateway: HermesGateway | undefined;
    let admission: AdmissionStatus | undefined;
    let submitting = false;
    let cancelOnAdmission = false;
    let cancelOpening!: () => void;
    const cancelled = new Promise<null>(resolve => { cancelOpening = () => resolve(null); });
    function refreshDirect() {
      if (generationRef.current !== generation) return;
      const last = Array.from(directTurnsRef.current.values()).at(-1);
      setDirect(last ? { title: last.title, phase: last.phase } : null);
    }
    const active: ActiveDirectTurn = {
      title: target.title, phase: 'connecting',
      stop: async () => {
        // Once submission starts, only the authority can cancel it. Until then,
        // release the composer and discard any late socket or attachment.
        if (submitting) {
          cancelOnAdmission = true;
          return;
        }
        active.dispose();
        cancelOpening();
      },
      dispose: () => {
        directTurnsRef.current.delete(submissionId);
        for (const unsubscribe of unsubscribers.splice(0)) unsubscribe();
        for (const id of requests) removePendingRequest(id);
        if (attachment?.subscription_id && gateway) {
          void gateway.request('session.detach', {
            session_id: attachment.session_id, subscription_id: attachment.subscription_id,
          }).catch(() => undefined);
        }
        attachment = null;
        refreshDirect();
      },
    };
    const current = () => generation === generationRef.current && directTurnsRef.current.get(submissionId) === active;
    directTurnsRef.current.set(submissionId, active);
    refreshDirect();
    setError(null);

    const showRequest = () => setDirectExchanges((view) => [...view, {
      submissionId, mainRowCount: messages.length, submittedAt,
      user: { role: 'user', text: body, speaker: 'You', status: 'complete' },
    }]);
    try {
      const recipient = await Promise.race([hermesGateway(target.profile), cancelled]);
      if (!recipient || !current()) return false;
      gateway = recipient;
      const opening = openBotChat(recipient, target.profile, true, true, current).then(opened => {
        attachment = opened;
        if (!current()) active.dispose();
        return opened;
      });
      const opened = await Promise.race([opening, cancelled]);
      if (!opened || !current()) {
        active.dispose();
        return false;
      }
      const sessionId = opened.session_id;
      for (const image of input.images || []) {
        if (!current()) return false;
        await recipient.request('image.attach_bytes', {
          session_id: sessionId, profile: target.profile,
          content_base64: base64(image.dataUrl), filename: image.name,
        });
      }
      if (!current()) return false;

      let checking: Promise<void> | null = null;
      let checkAgain = false;
      let executionGeneration: number | null = null;
      let connectionGeneration = 0;
      const disconnected = target.title + ': Hermes disconnected. Waiting to confirm the original message.';
      const clearDisconnect = (message: string | null) => message === disconnected ? null : message;
      const checkReceipt = async (): Promise<void> => {
        if (!current() || !admission) return;
        if (checking) { checkAgain = true; return checking; }
        const admissionId = admission.admission_id;
        const receiptGeneration = connectionGeneration;
        checking = recipient.request<PromptReceiptResult>('prompt.receipt', {
          session_id: sessionId, admission_id: admissionId, include_result: true,
        }).then((receipt) => {
          if (!current() || receiptGeneration !== connectionGeneration) return;
          if (receipt.admission_id !== admissionId || receipt.ref.session_id !== sessionId) {
            throw new Error('Hermes returned a receipt for a different message.');
          }
          executionGeneration = receipt.status === 'started' ? receipt.execution_generation : null;
          if (receipt.status === 'queued' || receipt.status === 'started') {
            active.phase = receipt.status;
            refreshDirect();
            setError(clearDisconnect);
            return;
          }
          if (receipt.status === 'terminal' && receipt.outcome === 'completed') {
            setError(clearDisconnect);
            const finalText = text(objectRecord(receipt.result).final_response);
            if (isEmptyReply(finalText)) {
              setError(target.title + ': ' + EMPTY_REPLY_ERROR);
            } else if (finalText.trim() && !isSilentReply(finalText)) {
              setDirectExchanges((view) => view.map((exchange) => exchange.submissionId === submissionId
                ? { ...exchange, reply: { role: 'assistant', text: finalText, speaker: target.title, status: 'complete' } }
                : exchange));
            } else {
              setError(target.title + ' completed the turn without a visible reply.');
            }
          } else {
            const outcome = receipt.status === 'unknown'
              ? 'delivery outcome is unknown. Check before resending.'
              : 'did not complete the message (' + (receipt.outcome || receipt.status) + ').';
            setError(target.title + ': ' + outcome);
          }
          active.dispose();
        }).catch((cause) => {
          if (!current() || receiptGeneration !== connectionGeneration || recipient.connectionState !== 'open') return;
          setError(target.title + ': could not confirm the reply. ' + (cause instanceof Error ? cause.message : ''));
          active.dispose();
        }).finally(() => {
          checking = null;
          if (checkAgain) {
            checkAgain = false;
            void checkReceipt();
          }
        });
        return checking;
      };
      const belongs = (event: GatewayEvent) => current() && Boolean(admission)
        && event.session_id === sessionId && event.admission_id === admission?.admission_id;
      unsubscribers.push(recipient.on('message.start', (event) => {
        if (event.session_id !== sessionId) return;
        if (belongs(event)) { active.phase = 'started'; refreshDirect(); }
        executionGeneration = belongs(event) && typeof event.execution_generation === 'number'
          ? event.execution_generation : null;
      }));
      unsubscribers.push(recipient.on('message.complete', (event) => {
        if (!belongs(event)) return;
        executionGeneration = null;
        void checkReceipt();
      }));
      unsubscribers.push(recipient.on('session.info', (event) => {
        if (event.session_id === sessionId) void checkReceipt();
      }));
      unsubscribers.push(recipient.on('session.replay_gap', (event) => {
        if (event.session_id === sessionId) void checkReceipt();
      }));
      unsubscribers.push(recipient.onRequest((request) => {
        if (!current() || request.params.session_id !== sessionId || executionGeneration == null
            || (request.params.execution_generation != null
                && request.params.execution_generation !== executionGeneration)) return false;
        if (!presentRequest(request)) return false;
        requests.add(request.id);
        return true;
      }));
      unsubscribers.push(recipient.on('request.cancel', (event) => {
        const id = text(event.payload?.id);
        if (event.session_id === sessionId && requests.delete(id)) removePendingRequest(id);
      }));
      let needsReattach = false;
      unsubscribers.push(recipient.onState((state) => {
        if (state !== 'open') {
          needsReattach = true;
          connectionGeneration++;
          executionGeneration = null;
          if (current() && admission && (state === 'closed' || state === 'error')) {
            active.phase = 'disconnected';
            refreshDirect();
            setError(disconnected);
          }
          return;
        }
        if (!needsReattach || !current()) return;
        needsReattach = false;
        const reattachGeneration = connectionGeneration;
        void checkReceipt().then(async () => {
          if (!current() || connectionGeneration !== reattachGeneration) return;
          const opened = await resumeChat(recipient, sessionId, target.profile, true);
          if (!current() || connectionGeneration !== reattachGeneration) {
            if (opened.subscription_id && recipient.connectionState === 'open') {
              void recipient.request('session.detach', {
                session_id: opened.session_id, subscription_id: opened.subscription_id,
              }).catch(() => undefined);
            }
            return;
          }
          attachment = opened;
          await checkReceipt();
        }).catch(() => { if (current()) void checkReceipt(); });
      }));

      submitting = true;
      admission = await recipient.request<AdmissionStatus>('prompt.submit', {
        session_id: sessionId, profile: target.profile, submission_id: submissionId,
        queued: true, text: body,
        ...(input.voiceTurn ? { voice_turn: true } : {}),
      });
      if (!current()) return true;
      if (!admission.admission_id || admission.ref.session_id !== sessionId) {
        throw new Error('Hermes did not identify the addressed delivery.');
      }
      executionGeneration = admission.execution_generation;
      if (admission.status === 'queued' || admission.status === 'started') {
        active.phase = admission.status;
        refreshDirect();
      }
      const admissionId = admission.admission_id;
      active.stop = async () => {
        if (recipient.connectionState !== 'open') {
          setError(disconnected);
          return;
        }
        await recipient.request('prompt.cancel', { session_id: sessionId, admission_id: admissionId });
        await checkReceipt();
      };
      showRequest();
      if (cancelOnAdmission) {
        void active.stop().catch((cause) => {
          if (!current()) return;
          setError(cause instanceof Error ? cause.message : String(cause));
          void checkReceipt();
        });
      } else void checkReceipt();
      return true;
    } catch (cause) {
      if (!current()) return false;
      const uncertain = submitting && !(cause instanceof JsonRpcGatewayError);
      if (uncertain) showRequest();
      setError(target.title + ': ' + (uncertain
        ? 'delivery could not be confirmed. Check before resending.'
        : cause instanceof Error ? cause.message : String(cause)));
      active.dispose();
      return uncertain;
    }
  }, [messages.length, presentRequest, removePendingRequest]);

  const send = useCallback(async (literal: string, input?: ComposerInput) => {
    const body = String(literal || '');
    if (!body.trim() || boundProfileRef.current !== profile) return false;
    const generation = generationRef.current;
    try {
      const target = directTargets && requestedBot(body, directTargets, ownerName);
      if (target) {
        return await sendDirect(body, target, input);
      }
      const submissionId = randomUuid();
      setPhase(current => current === 'working' || current === 'tool' ? current : 'sending');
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
      if (generationRef.current !== generation || boundProfileRef.current !== profile) return false;
      // Hermes persists this submission_id on the user row. Showing the local row
      // first keeps prompt/stream order stable; an exact failure rolls it back.
      commitMessages((current) => [...current, {
        role: 'user', text: body, speaker: 'You', status: 'complete',
        timestamp: Date.now() / 1000, submissionId, local: true,
      }]);
      setError(null);
      let admission: AdmissionStatus;
      try {
        admission = await gateway.request<AdmissionStatus>('prompt.submit', {
          session_id: sessionId,
          profile,
          submission_id: submissionId,
          queued: true,
          text: body,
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
        setPhase('uncertain');
        setError('Hermes could not confirm delivery. Check the conversation before resending.');
      } else if (admission?.status === 'started') {
        setBusy(true);
        setPhase('working');
      } else if (admission?.status === 'queued') {
        setPhase(current => current === 'sending' ? 'queued' : current);
      } else setPhase(current => current === 'sending' ? 'ready' : current);
      return true;
    } catch (cause) {
      if (generationRef.current === generation) {
        const message = cause instanceof Error ? cause.message : String(cause);
        setPhase(current => current === 'sending' ? 'uncertain' : current);
        if (input?.voiceTurn) {
          setVoicePhase('error');
          setVoiceError(message);
        } else {
          setError(message);
        }
      }
      return false;
    }
  }, [profile, openChat, directTargets, ownerName, sendDirect, commitMessages]);
  sendRef.current = send;

  const stop = useCallback(() => {
    const lastDirected = !busy ? Array.from(directTurnsRef.current.entries()).at(-1) : undefined;
    const [submissionId, directed] = lastDirected ?? [];
    if (directed) {
      void directed.stop?.().catch((cause) => {
        if (submissionId && directTurnsRef.current.get(submissionId) === directed) setError(cause instanceof Error ? cause.message : String(cause));
      });
      return;
    }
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

  const startVoice = useCallback(async (draft: string, input: { images?: ComposerImage[] }) => {
    if (boundProfileRef.current !== profile) return false;
    const generation = generationRef.current;
    setVoiceError(null);
    setVoicePhase('requesting');
    pendingVoiceRef.current = { draft, images: input.images || [] };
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
    messages: visibleMessages, busy: busy || Boolean(direct), historyLoading: historyLoading || Boolean(projectId && boundProfileRef.current !== profile && !error), error, voiceError, voicePhase,
    activity: { phase, direct, queue, running: busy, refresh: async () => {
      if (!reconnect.current) throw new Error('Main is disconnected.');
      await reconnect.current();
    } },
    messageTimeline, captureEnabled: capture?.scope === captureScope ? capture.enabled : graphSessionId ? null : true,
    changeCapture, savingCapture,
    pendingRequest: pendingRequests[0] || null,
    answerApproval, answerClarify, cancelRequest,
    send, stop, startVoice, stopVoice,
  };
}
