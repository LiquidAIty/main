/**
 * Entity: Main Chat
 * Relationship: Separates addressed turns from verified worker deliveries, maps dispatches to their originating turns and suppresses replay notices in Main's history.
 * Entity: Project Knowledge Graph
 * Relationship: Requests visual attention for human Main turns and reads and changes their session-scoped automatic Think capture setting.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type {
  AdmissionStatus,
  ApprovalChoice,
  CanonicalControlParams,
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
import { hermesGateway, hermesWebappHost } from './hermesHost';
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
  deliveryId?: string;
  deliveryProfile?: string;
  worker?: WorkerReply;
  directId?: string;
  linkedEvidenceIds?: string[];
  humanSubmission?: boolean;
  submissionId?: string;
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
type ActiveDirectTurn = { dispose: () => void; stop?: () => Promise<unknown> };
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
// Hermes Bot Mode persists an inbound teammate delivery as a user-role
// internal_notification so the recipient model can answer it. The exact
// transport prefix is the same contract Hermes Desktop renders as an
// inter-agent notice; it is not the human speaking.
const HERMES_AGENT_MESSAGE_RE =
  /^(?:Message from (?:🤖\s*)?([^:\n(]{1,64}?)(?:\s*\(@([a-z0-9][a-z0-9_-]{0,63})(?:@[a-zA-Z0-9][a-zA-Z0-9_-]{0,63})?\))?:\s*|\[Message from agent '([^']{1,64})'\]\s*)([\s\S]*)$/u;

function objectRecord(value: unknown): Record<string, any> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, any>
    : {};
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value);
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
  if (!body.trim() || displayKind === 'hidden' || displayKind === 'process_complete') return null;
  if (displayKind === 'internal_notification') {
    const delivery = HERMES_AGENT_MESSAGE_RE.exec(body);
    if (!delivery) return null;
    return {
      role: 'assistant',
      text: text(delivery[4]),
      speaker: text(delivery[1] || delivery[3] || delivery[2]) || 'Agent',
      status: 'complete',
      rowId: typeof row.row_id === 'number' ? row.row_id : undefined,
      timestamp,
    };
  }
  const role = botAuthored ? 'assistant' : text(row.role).trim().toLowerCase();
  if (role !== 'user' && role !== 'assistant') return null;
  if (role === 'assistant' && (isSilentReply(body) || isEmptyReply(body))) return null;
  return {
    role,
    text: body,
    ...(role === 'user' && typeof metadata.submission_id === 'string' && metadata.submission_id
      ? { humanSubmission: true, submissionId: metadata.submission_id } : {}),
    speaker: botAuthored
      ? text(author.name || author.id)
      : role === 'assistant' ? ownerName : 'You',
    status: row.display_kind === 'failed_turn' ? 'error' : 'complete',
    rowId: typeof row.row_id === 'number' ? row.row_id : undefined,
    timestamp,
    linkedEvidenceIds: Array.isArray(metadata.linkedEvidenceIds)
      ? metadata.linkedEvidenceIds.filter((value): value is string => typeof value === 'string')
      : undefined,
  };
}

type ReplyTurn = { id: string; label: string; mission?: string };
type WorkerReply = { id?: string; turn?: ReplyTurn; mission?: string; fresh?: boolean };

function missionId(record: Record<string, unknown>): string | undefined {
  const value = record.mission_id ?? record.root_task_id ?? record.rootTaskId;
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

// One mounted Main session. Only identifiers and labels survive a compact
// history refresh. Resume and replay always establish a quiet baseline.
function replyContext() {
  return {
    origins: new Map<string, { target: string; turn?: ReplyTurn; mission?: string }>(),
    calls: new Set<string>(),
    seen: new Set<string>(), active: new Set<string>(), lastRow: 0,
  };
}

function historyMessages(rows: TranscriptMessage[], ownerName: string,
  context: ReturnType<typeof replyContext>, liveDelivery = false): HermesChatMessage[] {
  const deliveries = new Set<string>();
  const requested = new Set<string>();
  const previousRow = context.lastRow;
  if (!liveDelivery) context.active.clear();
  let turn: ReplyTurn | undefined;
  const messages = rows.flatMap((row): HermesChatMessage[] => {
    const metadata = objectRecord(row.display_metadata);
    const rowId = typeof row.row_id === 'number' ? row.row_id : 0;
    context.lastRow = Math.max(context.lastRow, rowId);
    function worker(id?: string, mission?: string): WorkerReply {
      const origin = id ? context.origins.get(id) : undefined;
      if (id && liveDelivery && !context.seen.has(id) && rowId > previousRow
          && (!origin?.turn || origin.turn.id === turn?.id)) context.active.add(id);
      if (id) context.seen.add(id);
      return { id, turn: origin?.turn, mission: mission ?? origin?.mission ?? origin?.turn?.mission };
    }
    // Associate the dispatch with the human turn that requested it. An
    // out-of-order completion must never be attached to a later question.
    if (row.role === 'tool' && row.tool_name === 'message_agent' && typeof row.content === 'string') {
      try {
        const ack = objectRecord(JSON.parse(row.content));
        if (ack.status === 'queued' && typeof ack.to === 'string' && /^[a-f0-9]{64}$/.test(ack.delivery_id)) {
          if (row.tool_call_id) context.calls.add(row.tool_call_id);
          if (!context.origins.has(ack.delivery_id)) context.origins.set(ack.delivery_id, {
            target: ack.to.replace(/^@/, '').toLowerCase(), turn, mission: missionId(ack) ?? missionId(metadata),
          });
        }
      } catch { /* Tool diagnostics are never chat content. */ }
    }
    if (row.role === 'tool' && row.name === 'message_agent' && typeof row.args?.target === 'string') {
      requested.add(row.args.target.replace(/^@/, '').toLowerCase());
    }
    if (row.role === 'user' && row.display_kind === 'process_complete'
        && typeof objectRecord(row.display_metadata).gateway_input_owner === 'string') {
      // Hermes can batch settled Bot outputs. Never display the command or generic process output.
      const lines = text(row.text ?? row.content).split(/\r?\n/);
      const replies: HermesChatMessage[] = [];
      for (let i = 0; i + 4 < lines.length; i++) {
        if (!/^\[IMPORTANT: Background process proc_[a-z0-9]+ completed normally \(exit code 0\)\.$/.test(lines[i])
            || lines[i+2] !== 'Output:' || lines[i+4] !== ']') continue;
        const target = /^Command: .*[\\/]bot_mode_dm\.py["']? --run-delivery .* -p ([a-z0-9_-]+)$/.exec(lines[i+1])?.[1];
        if (!target) continue;
        let receipt: Record<string, unknown>;
        try { receipt = objectRecord(JSON.parse(lines[i+3])); } catch { continue; }
        const id = text(receipt.delivery_id);
        if (context.origins.has(id) ? context.origins.get(id)?.target !== target : !requested.has(target)) continue;
        if (receipt.status !== 'settled' || receipt.outcome !== '@'+target+' answered.'
          || typeof receipt.reply !== 'string' || !receipt.reply.trim() || isSilentReply(receipt.reply)
          || !/^[a-f0-9]{64}$/.test(id) || deliveries.has(id)) continue;
        deliveries.add(id);
        replies.push({ role: 'assistant', speaker: target, deliveryId: id, deliveryProfile: target,
          worker: worker(id, missionId(receipt) ?? missionId(metadata)),
          text: receipt.reply, status: 'complete', timestamp: row.timestamp ?? undefined });
      }
      return replies;
    }
    const mapped = transcriptMessage(row, ownerName);
    if (!mapped) return [];
    if (row.display_kind === 'internal_notification' || objectRecord(metadata.turn_author || row.turn_author).is_bot === true) {
      const id = text(metadata.delivery_id || row.delivery_id) || (rowId ? 'row-' + rowId : text(row.message_uid));
      if (id && deliveries.has(id)) return [];
      if (id) deliveries.add(id);
      mapped.worker = worker(id || undefined, missionId(metadata));
    } else if (mapped.role === 'user') {
      turn = mapped.humanSubmission ? {
        id: metadata.submission_id, label: mapped.text.trim().replace(/\s+/g, ' ').slice(0, 74),
        mission: missionId(metadata),
      } : undefined;
    }
    return [mapped];
  });
  // Only contributions since the most recent user turn or finished Main
  // answer can still be awaiting synthesis. Never infer completion from prose.
  const fresh = new Set<string>();
  for (let i = messages.length - 1; i >= 0; i--) {
    const row = messages[i];
    if (!row.worker && (row.role === 'user' || row.status === 'complete')) break;
    if (row.worker?.id && context.active.has(row.worker.id)) {
      row.worker.fresh = true;
      fresh.add(row.worker.id);
    }
  }
  context.active = fresh;
  return messages;
}

function base64(dataUrl: string): string {
  const marker = dataUrl.indexOf(',');
  return marker >= 0 ? dataUrl.slice(marker + 1) : dataUrl;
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
    return gateway.request<SessionResumeResult & Pick<CanonicalSnapshot, 'subscription_id'>>('session.resume', {
      session_id: existing.resolved_id || existing.id, profile, source: 'gui',
      ...(omitMessages ? { omit_messages: true } : {}),
    });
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
  const historyRevision = useRef(0);
  const boundProfileRef = useRef('');
  const sessionRef = useRef('');
  const streamingIndexRef = useRef<number | null>(null);
  const visibleTurnRef = useRef(true);
  const replyHistory = useRef(replyContext());
  const workerTurn = useRef(false);
  const deltaCursorRef = useRef({ turnId: '', segment: -1, offset: 0 });
  const pendingVoiceRef = useRef<{ draft: string; images: ComposerImage[] } | null>(null);
  const resumePromiseRef = useRef<Promise<void> | null>(null);
  const openPromiseRef = useRef<Promise<string> | null>(null);
  const serverRequestsRef = useRef(new Map<string, ServerRequest>());
  const directTurnsRef = useRef(new Map<string, ActiveDirectTurn>());
  const sendRef = useRef<(literal: string, input?: ComposerInput) => Promise<boolean>>(async () => false);
  const [messages, setMessages] = useState<HermesChatMessage[]>([]);
  const [directExchanges, setDirectExchanges] = useState<DirectExchange[]>([]);
  const [directBusy, setDirectBusy] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [voicePhase, setVoicePhase] = useState<VoicePhase>('idle');
  const [pendingRequests, setPendingRequests] = useState<HermesChatRequest[]>([]);
  const visibleMessages = useMemo(() => {
    const view = messages.map(row => {
      if (!row.deliveryProfile) return row;
      const author=directTargets?.find(card=>card.profile===row.deliveryProfile);
      return author ? {...row,speaker:author.title} : row;
    });
    for (const exchange of [...directExchanges].reverse()) {
      const nextMain = messages.findIndex((row) => row.timestamp !== undefined && row.timestamp > exchange.submittedAt);
      const index = nextMain === -1 ? Math.min(exchange.mainRowCount, messages.length) : nextMain;
      view.splice(index, 0, { ...exchange.user, directId: exchange.submissionId },
        ...(exchange.reply ? [{ ...exchange.reply, directId: exchange.submissionId }] : []));
    }
    return view;
  }, [messages, directExchanges, directTargets]);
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
    setMessages((current) => {
      const index = streamingIndexRef.current;
      if (index != null && current[index]?.role === 'assistant' && current[index].status === 'pending' && current[index].rowId == null) {
        const next = [...current];
        next[index] = { ...next[index], text: next[index].text + value, status: 'pending' };
        return next;
      }
      const next = [...current, { role: 'assistant', text: value, speaker: ownerName, status: 'pending' as const }];
      streamingIndexRef.current = next.length - 1;
      return next;
    });
  }, [ownerName]);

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
      setMessages(historyMessages(opened.messages, ownerName, replyHistory.current));
      if ('running' in opened && opened.running) setBusy(true);
      return opened.session_id;
    })();
    const tracked = pending.finally(() => {
      if (openPromiseRef.current === tracked) openPromiseRef.current = null;
    });
    openPromiseRef.current = tracked;
    return tracked;
  }, [profile, ownerName]);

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
    replyHistory.current = replyContext();
    workerTurn.current = false;
    streamingIndexRef.current = null;
    visibleTurnRef.current = true;
    deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
    pendingVoiceRef.current = null;
    resumePromiseRef.current = null;
    openPromiseRef.current = null;
    serverRequestsRef.current.clear();
    setPendingRequests([]);
    setMessages([]);
    setDirectExchanges([]);
    setDirectBusy(false);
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
      const refreshHistory = async (liveDelivery = false): Promise<void> => {
        const sessionId = sessionRef.current;
        if (!sessionId) return;
        const revision = ++historyRevision.current;
        const history = await gateway.request<SessionHistoryResult>('session.history', {
          session_id: sessionId,
          profile,
        });
        // Compact history omits the dispatch receipt. Join the exact native call within this session.
        let rows = history.messages;
        const missing = new Set(rows.flatMap(row => row.role === 'tool' && row.name === 'message_agent'
          && row.tool_call_id && !replyHistory.current.calls.has(row.tool_call_id) ? [row.tool_call_id] : []));
        if (missing.size && !disposed && generationRef.current === generation && revision === historyRevision.current) {
          try {
            const params = new URLSearchParams({ profile, order: 'latest', limit: '500', inline_images: 'false' });
            const page = await hermesWebappHost().fetchJSON?.<{session_id:string;profile:string;messages:TranscriptMessage[]}>(
              '/api/sessions/' + encodeURIComponent(sessionId) + '/messages?' + params, {cache:'no-store'});
            if (page?.session_id === sessionId && page.profile === profile) {
              const receipts = new Map(page.messages.flatMap(item => item.role === 'tool' && item.tool_name === 'message_agent'
                && item.tool_call_id && missing.has(item.tool_call_id) ? [[item.tool_call_id, item.content] as const] : []));
              rows = rows.map(row => row.name === 'message_agent' && row.tool_call_id && receipts.has(row.tool_call_id)
                ? { ...row, tool_name: 'message_agent', content: receipts.get(row.tool_call_id) } : row);
            }
          } catch { /* The next native resume can supply the missing receipt. */ }
        }
        if (
          disposed
          || generationRef.current !== generation
          || sessionRef.current !== sessionId
          || revision !== historyRevision.current
        ) return;
        streamingIndexRef.current = null;
        setMessages(historyMessages(rows, ownerName, replyHistory.current, liveDelivery));
      };
      const resumeAfterReconnect = (sessionId: string): Promise<void> => {
        const revision = ++historyRevision.current;
        const pending = gateway.request<SessionResumeResult>('session.resume', {
          session_id: sessionId,
          profile,
          source: 'gui',
        }).then((opened) => {
          if (
            disposed
            || generationRef.current !== generation
            || sessionRef.current !== sessionId
            || revision !== historyRevision.current
          ) return;
          sessionRef.current = opened.session_id;
          streamingIndexRef.current = null;
          workerTurn.current = false;
          visibleTurnRef.current = true;
          setMessages(historyMessages(opened.messages, ownerName, replyHistory.current));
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
        // A prior completion read must never replace the stream or a later worker contribution.
        historyRevision.current += 1;
        const displayKind = text(event.payload?.display_kind).trim().toLowerCase();
        workerTurn.current = displayKind === 'process_complete' || displayKind === 'internal_notification';
        visibleTurnRef.current = displayKind !== 'hidden' && !workerTurn.current;
        if (!visibleTurnRef.current) return;
        streamingIndexRef.current = null;
        deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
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
            void refreshHistory().catch(() => undefined);
            return;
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
        const failed = event.payload?.status === 'error' || event.payload?.status === 'interrupted';
        const delivery = workerTurn.current && !resumePromiseRef.current;
        workerTurn.current = false;
        const persisted = event.payload?.persisted_turn;
        const replay = persisted?.complete && persisted.row_ids.length > 0 &&
          persisted.row_ids.every(id => id <= replyHistory.current.lastRow);
        if (!visibleTurnRef.current || replay) {
          visibleTurnRef.current = true;
          streamingIndexRef.current = null;
          deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
          setBusy(false);
          if (failed) setError(text(event.payload?.error || event.payload?.warning || 'Hermes turn did not complete.'));
          else setError(current => current === 'stale_generation' || current === EMPTY_REPLY_ERROR ? null : current);
          void refreshHistory(delivery && !failed && !replay).catch(() => undefined);
          return;
        }
        const returnedText = text(event.payload?.text);
        const emptyReply = isEmptyReply(returnedText);
        const finalText = emptyReply ? '' : returnedText;
        setMessages((current) => {
          const index = streamingIndexRef.current;
          if (!failed && isSilentReply(finalText)) {
            return index != null && current[index]?.role === 'assistant' && current[index].status === 'pending' && current[index].rowId == null
              ? current.filter((_, rowIndex) => rowIndex !== index)
              : current;
          }
          if (index != null && current[index]?.role === 'assistant' && current[index].status === 'pending' && current[index].rowId == null) {
            if (emptyReply && isEmptyReply(current[index].text)) {
              return current.filter((_, rowIndex) => rowIndex !== index);
            }
            const next = [...current];
            next[index] = {
              ...next[index],
              text: finalText || next[index].text,
              status: failed || emptyReply ? 'error' : 'complete',
            };
            return next;
          }
          return finalText ? [...current, {
            role: 'assistant', text: finalText, speaker: ownerName,
            status: failed ? 'error' : 'complete',
          }] : current;
        });
        streamingIndexRef.current = null;
        deltaCursorRef.current = { turnId: '', segment: -1, offset: 0 };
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
        void refreshHistory().catch((cause) => {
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
      setError(cause instanceof Error ? cause.message : String(cause));
    });
    return () => {
      disposed = true;
      generationRef.current += 1;
      boundProfileRef.current = '';
      sessionRef.current = '';
      for (const turn of directTurnsRef.current.values()) turn.dispose();
      for (const unsubscribe of unsubscribers) unsubscribe();
    };
  }, [appendAssistantDelta, projectId, profile, ownerName, openChat, presentRequest]);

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
    const active: ActiveDirectTurn = {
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
        if (generationRef.current === generation) setDirectBusy(directTurnsRef.current.size > 0);
      },
    };
    const current = () => generation === generationRef.current && directTurnsRef.current.get(submissionId) === active;
    directTurnsRef.current.set(submissionId, active);
    setDirectBusy(true);
    setError(null);

    const showRequest = () => setDirectExchanges((view) => [...view, {
      submissionId, mainRowCount: messages.length, submittedAt,
      user: { role: 'user', text: body, speaker: 'You', status: 'complete' },
    }]);
    try {
      gateway = await hermesGateway(target.profile);
      if (!current()) return false;
      const recipient = gateway;
      attachment = await openBotChat(recipient, target.profile, true, true, current);
      if (!attachment || !current()) {
        active.dispose();
        return false;
      }
      const sessionId = attachment.session_id;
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
          if (current() && admission && (state === 'closed' || state === 'error')) setError(disconnected);
          return;
        }
        if (!needsReattach || !current()) return;
        needsReattach = false;
        const reattachGeneration = connectionGeneration;
        void checkReceipt().then(async () => {
          if (!current() || connectionGeneration !== reattachGeneration) return;
          const opened = await recipient.request<SessionResumeResult & Pick<CanonicalSnapshot, 'subscription_id'>>('session.resume', {
            session_id: sessionId, profile: target.profile, source: 'gui', omit_messages: true,
          });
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
      void checkReceipt();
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
      await gateway.request('prompt.submit', {
        session_id: sessionId,
        profile,
        submission_id: submissionId,
        queued: true,
        text: body,
        ...(input?.voiceTurn ? { voice_turn: true } : {}),
      });
      if (generationRef.current !== generation) return true;
      setMessages((current) => [...current, {
        role: 'user', text: body, speaker: 'You', status: 'complete', timestamp: Date.now() / 1000,
      }]);
      setBusy(true);
      setError(null);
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
  }, [profile, openChat, directTargets, ownerName, sendDirect]);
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
      } satisfies CanonicalControlParams);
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
    messages: visibleMessages, busy: busy || directBusy, historyLoading: historyLoading || Boolean(projectId && boundProfileRef.current !== profile && !error), error, voiceError, voicePhase,
    messageTimeline, captureEnabled: capture?.scope === captureScope ? capture.enabled : graphSessionId ? null : true,
    changeCapture, savingCapture,
    pendingRequest: pendingRequests[0] || null,
    answerApproval, answerClarify, cancelRequest,
    send, stop, startVoice, stopVoice,
  };
}
