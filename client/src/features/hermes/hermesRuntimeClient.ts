/**
 * Entity: Saved Cards
 * Relationship: Projects Card activity from profile-scoped live sessions and subagents when Hermes connects or reports activity.
 */

import { hermesGateway, hermesProfileClient, hermesRequest } from './hermesHost';

export type HermesRuntimeSnapshot = {
  available: boolean;
  running: boolean;
  streamingSessionIds?: readonly string[];
  executingSessionIds?: readonly string[];
  activeSubagentCount?: number | null;
  activeModelCount: number;
};

const RUNNING_STATUSES = new Set(['starting', 'working', 'streaming', 'resuming']);
const RUNTIME_EVENTS = [
  'session.info',
  'message.start',
  'message.complete',
  'subagent.start',
  'subagent.complete',
  'subagent.progress',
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
  const active = await hermesRequest(profile, 'session.active_list', { profile });
  const sessions = Array.isArray(active.sessions) ? active.sessions : [];
  const roster = await hermesRequest(profile, 'subagent.roster', { profile }).catch(() => null);
  const entries = Array.isArray(roster?.sessions) ? roster.sessions : null;
  const activeSubagentCount = entries && entries.every(entry => Number.isSafeInteger(entry.subagents)
    && Number(entry.subagents) >= 0)
    ? entries.reduce((count, entry) => count + Number(entry.subagents), 0) : null;
  const liveSubagents = activeSubagentCount ?? 0;
  const runningRoots = sessions.filter((session) => RUNNING_STATUSES.has(session.status)).length;
  return {
    available: true,
    running: runningRoots + liveSubagents > 0,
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
      if (!disposed && started === generation) onSnapshot(snapshot);
    } catch {
      if (!disposed && started === generation) onSnapshot(unavailableSnapshot());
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
    }, 25);
  };

  const removeListeners = RUNTIME_EVENTS.map(name => client.on(name, scheduleRefresh));
  // Hermes reports the current state immediately and retains listeners across reconnects.
  removeListeners.push(client.onState(state => {
    if (state === 'open') scheduleRefresh();
    if (state === 'closed' || state === 'error') {
      generation++;
      onSnapshot(unavailableSnapshot());
    }
  }));
  if (client.connectionState !== 'open') {
    void hermesGateway(profile).catch(() => {
      if (!disposed && client.connectionState === 'idle') onSnapshot(unavailableSnapshot());
    });
  }

  return () => {
    disposed = true;
    if (refreshTimer !== null) clearTimeout(refreshTimer);
    for (const remove of removeListeners) remove();
  };
}
