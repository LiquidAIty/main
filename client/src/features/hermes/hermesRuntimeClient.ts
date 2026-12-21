/**
 * Entity: Saved Cards
 * Relationship: Distinguishes executing sessions from waiting and reconnecting Cards using bounded native activity reads.
 */

import { hermesGateway, hermesProfileClient, hermesRequest } from './hermesHost';

export type HermesRuntimeSnapshot = {
  available: boolean;
  running: boolean;
  streamingSessionIds?: readonly string[];
  executingSessionIds?: readonly string[];
  activeSubagentCount?: number | null;
  activeModelCount: number;
  waiting?: 'queued' | 'input' | 'resuming';
  stale?: boolean;
  lastConfirmedAt?: number;
};

const RUNNING_STATUSES = new Set(['working', 'streaming']);
const RUNTIME_EVENTS = [
  'session.info',
  'message.start',
  'message.complete',
  'subagent.start',
  'subagent.complete',
  'sessions.changed',
] as const;

function unavailableSnapshot(): HermesRuntimeSnapshot {
  return {
    available: false,
    running: false,
    activeModelCount: 0,
    activeSubagentCount: null,
  };
}

export async function readHermesRuntimeSnapshot(profile: string): Promise<HermesRuntimeSnapshot> {
  const [active, roster] = await Promise.all([
    hermesRequest(profile, 'session.active_list', { profile }, 15_000),
    hermesRequest(profile, 'subagent.roster', { profile }, 15_000).catch(() => null),
  ]);
  if (!Array.isArray(active?.sessions)) return unavailableSnapshot();
  const sessions = active.sessions;
  const waiting = sessions.some(s => s.status === 'waiting') ? 'input'
    : sessions.some(s => s.status === 'starting') ? 'queued'
    : sessions.some(s => s.status === 'resuming') ? 'resuming' : undefined;
  const entries = Array.isArray(roster?.sessions) ? roster.sessions : null;
  const activeSubagentCount = entries && entries.every(entry => Number.isSafeInteger(entry.subagents)
    && Number(entry.subagents) >= 0)
    ? entries.reduce((count, entry) => count + Number(entry.subagents), 0) : null;
  const liveSubagents = activeSubagentCount ?? 0;
  const runningRoots = sessions.filter((session) => RUNNING_STATUSES.has(session.status)).length;
  return {
    available: true,
    running: runningRoots + liveSubagents > 0,
    ...(waiting ? { waiting } : {}),
    streamingSessionIds: sessions.filter(session => session.status === 'streaming').map(session => session.id),
    executingSessionIds: sessions.filter(session => session.status === 'working' || session.status === 'streaming').map(session => session.id),
    activeModelCount: runningRoots + liveSubagents,
    activeSubagentCount,
  };
}

export async function subscribeHermesRuntime(
  profile: string,
  onSnapshot: (snapshot: HermesRuntimeSnapshot) => void,
): Promise<() => void> {
  let disposed = false;
  const client = hermesProfileClient(profile);
  let generation = 0;
  let last: HermesRuntimeSnapshot | undefined;
  const stale = () => {
    if (!disposed) onSnapshot({ ...unavailableSnapshot(), stale: true,
      lastConfirmedAt: last?.lastConfirmedAt, waiting: last?.waiting });
  };
  let refreshInFlight = false;
  let refreshAgain = false;
  let refreshTimer: ReturnType<typeof setTimeout> | null = null;

  const refresh = async () => {
    if (disposed || client.connectionState !== 'open') return;
    if (refreshInFlight) {
      refreshAgain = true;
      return;
    }
    refreshInFlight = true;
    const started = generation;
    try {
      const snapshot = await readHermesRuntimeSnapshot(profile);
      if (!disposed && started === generation) {
        if (!snapshot.available) return stale();
        last = { ...snapshot, lastConfirmedAt: Date.now() };
        onSnapshot(last);
      }
    } catch {
      if (started === generation) stale();
    } finally {
      refreshInFlight = false;
      if (refreshAgain && !disposed) {
        refreshAgain = false;
        void refresh();
      }
    }
  };
  const scheduleRefresh = () => {
    if (disposed || refreshTimer !== null) return;
    refreshTimer = setTimeout(() => {
      refreshTimer = null;
      void refresh();
    }, 180);
  };

  const removeListeners = RUNTIME_EVENTS.map(name => client.on(name, scheduleRefresh));
  // Hermes reports the current state immediately and retains listeners across reconnects.
  removeListeners.push(client.onState(state => {
    if (state === 'open') scheduleRefresh();
    if (state === 'closed' || state === 'error') {
      generation++;
      stale();
    }
  }));
  if (client.connectionState !== 'open') {
    void hermesGateway(profile).catch(() => {
      if (client.connectionState === 'idle') stale();
    });
  }

  return () => {
    disposed = true;
    if (refreshTimer !== null) clearTimeout(refreshTimer);
    for (const remove of removeListeners) remove();
  };
}
