/**
 * Entity: Hermes
 * Relationship: Projects Hermes Kanban task diagnostics, active workers and confirmation-gated native recovery controls into the Magnetic Inspector.
 * Entity: Magnetic Tasks
 * Relationship: Displays the selected mission’s input, attributed Hermes reports and child assignments from its authenticated task lineage, with recovery controls for each task's eligible native state.
 * Entity: Run Ledger
 * Relationship: This file resolves the selected profile's saved Bot Chat, reads Hermes's Kanban APIs for its exact task creator lineage and projects recovery receipts without owning task transitions.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { GRAPH_THEME } from '../../../components/graph/graphVisualTokens';
import { hermesRequest, hermesWebappHost } from '../../hermes/hermesHost';
import { applicationFetch } from '../../../lib/applicationApi';
import { yieldGraphStream } from '../state/useAgentBuilderKnowledgeGraphs';
import type { CanonicalReplayEvent } from '../../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import './MagneticTasksTab.css';

export const TASK_STATUSES = [
  'triage',
  'todo',
  'scheduled',
  'ready',
  'running',
  'blocked',
  'review',
  'done',
  'archived',
] as const;

export type TaskStatus = (typeof TASK_STATUSES)[number];

type TaskAttempt = {
  runId: string | number;
  status: string;
  outcome: string;
  error: string;
  summary?: string;
};

type TaskDiagnostic = {
  kind: string;
  severity: string;
  title: string;
  detail: string;
};

export type MagneticTask = {
  taskId: string;
  title: string;
  assignee: string | null;
  status: TaskStatus;
  executing: boolean;
  wasAdmitted?: boolean;
  activitySessionId: string | null;
  activityEvents: Array<{ id: string; label: string; timestamp: number }>;
  creatorId: string | null;
  dependencyIds: string[];
  instructions: string;
  result: string;
  resultRetained?: boolean;
  reports?: { id: number; body: string; author: string }[];
  summary?: string;
  blockReason?: string;
  error: string;
  attempts: TaskAttempt[];
  diagnostics: TaskDiagnostic[];
  allowedAssignees?: string[];
};

type MagneticRunStatus = {
  rootTaskId: string;
  state: string;
  tasks: MagneticTask[];
};

const VALID_TASK_STATUSES = new Set<string>(TASK_STATUSES);
const ACTIVE_REFRESH_MS = 2_000;
const QUIET_REFRESH_MS = 10_000;
const STATUS_REQUEST_TIMEOUT_MS = 8_000;
const ACTIVITY_REFRESH_MS = 500;

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function taskStatus(value: unknown): TaskStatus | null {
  const candidate = text(value).toLowerCase();
  return VALID_TASK_STATUSES.has(candidate) ? candidate as TaskStatus : null;
}

function taskDiagnostics(value: unknown): TaskDiagnostic[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((entry): TaskDiagnostic[] => {
    if (!entry || typeof entry !== 'object') return [];
    const item = entry as Record<string, unknown>;
    const kind = text(item.kind);
    const title = text(item.title);
    const detail = text(item.detail);
    if (!kind && !title && !detail) return [];
    return [{ kind, severity: text(item.severity) || 'warning', title: title || kind || 'Diagnostic', detail }];
  });
}

type KanbanTaskRecord = Record<string, unknown> & {
  id?: unknown;
  title?: unknown;
  assignee?: unknown;
  status?: unknown;
  session_id?: unknown;
  workflow_template_id?: unknown;
  current_step_key?: unknown;
  created_at?: unknown;
  body?: unknown;
  result?: unknown;
  latest_summary?: unknown;
  last_failure_error?: unknown;
};

type KanbanTaskDetail = {
  task?: KanbanTaskRecord;
  events?: Array<Record<string, unknown>>;
  links?: { parents?: unknown; children?: unknown };
  runs?: Array<Record<string, unknown>>;
  comments?: Array<Record<string, unknown>>;
};

const TEAM_WORKFLOW_ID = 'auto-team-v1';
const MAGNETIC_WORKFLOW_ID = 'liquidaity-magnetic-v1';
const TEAM_ROOT_STEPS = new Set(['decomposition', 'synthesis']);
const MAGNETIC_ROOT_STEP = 'magnetic-orchestration';
const MAX_TASKGRAPH_STATUS_TASKS = 64;
const ACTIVITY_EVENTS = new Map([
  ['created', 'Assignment created'], ['owner_admitted', 'Worker session admitted'],
  ['completed', 'Task completed'], ['blocked', 'Task blocked'], ['failed', 'Attempt failed'],
  ['archived', 'Task archived'], ['unblocked', 'Task unblocked'],
]);

function boardTasks(value: unknown): KanbanTaskRecord[] {
  if (!value || typeof value !== 'object') return [];
  const columns = (value as Record<string, unknown>).columns;
  if (!Array.isArray(columns)) return [];
  return columns.flatMap((column): KanbanTaskRecord[] => {
    if (!column || typeof column !== 'object') return [];
    const tasks = (column as Record<string, unknown>).tasks;
    return Array.isArray(tasks)
      ? tasks.filter((task): task is KanbanTaskRecord => Boolean(task) && typeof task === 'object')
      : [];
  });
}

function isTaskgraphRoot(task: KanbanTaskRecord, profile: string, sessionId: string): boolean {
  const workflow = text(task.workflow_template_id);
  const step = text(task.current_step_key);
  return (
    text(task.assignee) === profile
    && text(task.session_id) === sessionId
    && (
      (workflow === TEAM_WORKFLOW_ID && TEAM_ROOT_STEPS.has(step))
      || (workflow === MAGNETIC_WORKFLOW_ID && step === MAGNETIC_ROOT_STEP)
    )
  );
}

function creatorTaskId(detail: KanbanTaskDetail): string {
  for (const event of detail.events || []) {
    if (text(event.kind) !== 'created') continue;
    const payload = event.payload;
    if (!payload || typeof payload !== 'object') continue;
    const creator = text((payload as Record<string, unknown>).creator_task_id);
    if (creator) return creator;
  }
  return '';
}

function createdEventId(detail: KanbanTaskDetail | undefined): number {
  return Math.max(0, ...(detail?.events || []).flatMap((event) => (
    text(event.kind) === 'created' && Number.isSafeInteger(Number(event.id))
      ? [Number(event.id)]
      : []
  )));
}

export function readKanbanTaskgraphStatus(
  board: unknown,
  details: readonly KanbanTaskDetail[],
  profile: string,
  sessionId: string,
  rootTaskId?: string,
): MagneticRunStatus | null {
  const allTasks = boardTasks(board);
  const detailById = new Map(details.flatMap((detail): Array<[string, KanbanTaskDetail]> => {
    const taskId = text(detail.task?.id);
    return taskId ? [[taskId, detail]] : [];
  }));
  const roots = allTasks.filter((task) => isTaskgraphRoot(task, profile, sessionId));
  roots.sort((left, right) => (
    Number(right.created_at || 0) - Number(left.created_at || 0)
    || createdEventId(detailById.get(text(right.id)))
      - createdEventId(detailById.get(text(left.id)))
    || text(right.id).localeCompare(text(left.id))
  ));
  const root = rootTaskId ? roots.find(task => text(task.id) === rootTaskId) : roots[0];
  const rootId = text(root?.id);
  if (!root || !rootId) return null;
  const included = new Set([rootId]);
  let changed = true;
  while (changed) {
    changed = false;
    for (const [taskId, detail] of detailById) {
      if (included.has(taskId) || !included.has(creatorTaskId(detail))) continue;
      included.add(taskId);
      changed = true;
    }
  }
  const tasks = [...included].flatMap((taskId): MagneticTask[] => {
    const detail = detailById.get(taskId);
    const task = detail?.task;
    const status = taskStatus(task?.status);
    if (!detail || !task || !status) return [];
    const runs = [...(Array.isArray(detail.runs) ? detail.runs : [])]
      .sort((left, right) => Number(left.id) - Number(right.id));
    const latest = runs.at(-1);
    const metadata = latest?.metadata as Record<string, unknown> | undefined;
    const admission = latest && detail.events?.find(event => event.kind === 'owner_admitted' && event.run_id === latest.id);
    const activitySessionId = latest?.profile === task.assignee
      ? text((admission?.payload as Record<string, unknown> | undefined)?.session_id) || null : null;
    const assignedRuns = new Set(runs.filter(run => run.profile === task.assignee).map(run => String(run.id)));
    const wasAdmitted = (detail.events || []).some(event => {
      const session = (event.payload as Record<string, unknown> | undefined)?.session_id;
      return event.kind === 'owner_admitted' && assignedRuns.has(String(event.run_id)) && Boolean(text(session));
    });
    const blockedEvent = status === 'blocked'
      ? [...(detail.events ?? [])].reverse().find(event => event.kind === 'blocked')
      : undefined;
    const reason = text((blockedEvent?.payload as Record<string, unknown> | undefined)?.reason);
    const commentId = metadata?.report_comment_id || metadata?.handoff_comment_id;
    const report = typeof commentId === 'number'
      ? detail.comments?.find(comment => comment.id === commentId)?.body : null;
    return [{
      taskId,
      title: text(task.title) || taskId,
      assignee: text(task.assignee) || null,
      status,
      wasAdmitted,
      activitySessionId,
      activityEvents: (detail.events || []).flatMap(event => {
        const label = ACTIVITY_EVENTS.get(text(event.kind));
        const timestamp = Number(event.created_at);
        return label && Number.isFinite(timestamp) && timestamp > 0
          ? [{ id: String(event.id ?? `${event.kind}:${timestamp}`), label, timestamp }] : [];
      }).slice(-12),
      executing: status === 'running' && Number(task.current_run_started_at) > 0
        && latest?.id === task.current_run_id && latest?.profile === task.assignee
        && latest?.status === 'running' && !latest?.ended_at && Boolean(activitySessionId),
      creatorId: creatorTaskId(detail) || null,
      dependencyIds: Array.isArray(detail.links?.parents)
        ? detail.links.parents.map(text).filter(Boolean)
        : [],
      instructions: text(task.body),
      result: text(task.result) || text(report),
      reports: (detail.comments ?? []).flatMap(comment => typeof comment.id === 'number'
        && text(comment.body) && task.assignee && comment.author === task.assignee
        ? [{id: comment.id, body: text(comment.body), author: text(comment.author)}] : []),
      summary: text(task.latest_summary) || text(latest?.summary),
      blockReason: reason === 'initial_status' ? '' : reason,
      resultRetained: Boolean(text(task.result) || text(report)),
      error: text(task.last_failure_error),
      attempts: runs.flatMap((run) => (
        typeof run.id === 'string' || typeof run.id === 'number'
          ? [{
            runId: run.id, status: text(run.status), outcome: text(run.outcome), error: text(run.error),
            ...(text(run.summary) ? { summary: text(run.summary) } : {}),
          }]
          : []
      )),
      diagnostics: taskDiagnostics(task.diagnostics),
      ...(Array.isArray(task.allowed_assignees)
        ? { allowedAssignees: task.allowed_assignees.filter((name): name is string => typeof name === 'string' && Boolean(name)) }
        : {}),
    }];
  });
  const rootTask = tasks.find((task) => task.taskId === rootId);
  if (!rootTask) return null;
  const descendants = tasks.filter((task) => task.taskId !== rootId);
  const liveStatuses = new Set<TaskStatus>([
    'triage', 'todo', 'scheduled', 'ready', 'running', 'review',
  ]);
  const state = tasks.some((task) => task.status === 'running')
    ? 'running'
    : descendants.some((task) => liveStatuses.has(task.status))
      ? 'pending'
      : rootTask.status === 'done'
        && descendants.every((task) => ['done', 'archived'].includes(task.status))
        ? 'completed'
        : rootTask.status === 'archived'
          ? 'stopped'
          : rootTask.status === 'blocked'
            || descendants.some((task) => task.status === 'blocked')
            ? 'blocked'
            : 'pending';
  return {
    rootTaskId: rootId,
    state,
    tasks,
  };
}

export function taskStatusLabel(status: TaskStatus): string {
  switch (status) {
    case 'triage': return 'Waiting';
    case 'todo': return 'Waiting';
    case 'scheduled': return 'Waiting';
    case 'ready': return 'Waiting';
    case 'running': return 'Running';
    case 'blocked': return 'Blocked';
    case 'review': return 'Waiting';
    case 'done': return 'Done';
    case 'archived': return 'Stopped';
  }
}

const KANBAN_API = '/api/plugins/kanban';
const RECOVERY_REASON = 'Agent Manager Inspector';

type RepairResult = {
  ok?: boolean;
  status?: string;
  reindexed?: unknown;
};

type ActiveKanbanWorker = {
  runId: number;
  taskId: string;
  taskTitle: string;
  profile: string;
  workerPid: number | null;
};

type RunInspection = {
  alive?: boolean;
  pid?: number | null;
  reason?: string;
  error?: string;
  cpu_percent?: number | null;
  memory_rss_bytes?: number | null;
  num_threads?: number | null;
  status?: string | null;
};

type DispatcherResult = {
  spawned?: unknown[];
  reclaimed?: number;
  promoted?: number;
  skipped_locked?: boolean;
  skipped_unassigned?: unknown[];
  skipped_per_profile_capped?: unknown[];
  rate_limited?: unknown[];
  memory_pressure?: string | null;
};

function recoveryError(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error);
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown } | null;
    if (parsed && typeof parsed.detail === 'string') return parsed.detail;
  } catch { /* not a JSON API error */ }
  return raw || 'Kanban recovery failed.';
}

async function kanbanAction<T>(method: string, path: string, body?: unknown): Promise<T> {
  const fetchJSON = hermesWebappHost().fetchJSON;
  if (!fetchJSON) throw new Error('Hermes Webapp fetchJSON is unavailable.');
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.headers = { 'Content-Type': 'application/json' };
    init.body = JSON.stringify(body);
  }
  return fetchJSON<T>(`${KANBAN_API}${path}`, init);
}

function activeKanbanWorkers(value: unknown): ActiveKanbanWorker[] {
  const rows = value && typeof value === 'object' && Array.isArray((value as { workers?: unknown }).workers)
    ? (value as { workers: unknown[] }).workers : [];
  return rows.flatMap((entry): ActiveKanbanWorker[] => {
    if (!entry || typeof entry !== 'object') return [];
    const row = entry as Record<string, unknown>;
    const runId = Number(row.run_id);
    const taskId = text(row.task_id);
    if (!Number.isSafeInteger(runId) || runId < 1 || !taskId) return [];
    return [{
      runId,
      taskId,
      taskTitle: text(row.task_title) || taskId,
      profile: text(row.profile),
      workerPid: Number.isSafeInteger(Number(row.worker_pid)) ? Number(row.worker_pid) : null,
    }];
  });
}

function runInspectionText(value: RunInspection): string {
  if (value.alive === false) {
    return [text(value.reason) || 'Worker is not running.', value.pid ? `PID ${value.pid}` : ''].filter(Boolean).join(' · ');
  }
  const parts = [
    value.pid ? `PID ${value.pid}` : '',
    text(value.status),
    typeof value.num_threads === 'number' ? `${value.num_threads} threads` : '',
    typeof value.memory_rss_bytes === 'number'
      ? `${(value.memory_rss_bytes / 1024 / 1024).toFixed(1)} MB` : '',
    typeof value.cpu_percent === 'number' ? `${value.cpu_percent.toFixed(1)}% CPU` : '',
    text(value.error),
  ];
  return parts.filter(Boolean).join(' · ') || 'Worker is alive.';
}

function repairResultText(report: RepairResult): string {
  const status = text(report.status);
  if (status === 'ok') return 'Integrity check passed.';
  if (status === 'missing') return 'No Kanban database was present to check.';
  if (status === 'repaired') {
    const indexes = Array.isArray(report.reindexed)
      ? report.reindexed.filter((value): value is string => typeof value === 'string' && value.trim() !== '') : [];
    return indexes.length ? `Board indexes repaired: ${indexes.join(', ')}.` : 'Board indexes repaired.';
  }
  if (status === 'corrupt') return 'Integrity check found corruption the native repair did not change.';
  return status ? `Integrity status: ${status}.` : 'Integrity check completed.';
}

function dispatcherResultText(value: unknown): string {
  const report = value && typeof value === 'object' ? value as DispatcherResult : {};
  const count = (list: unknown[] | undefined) => Array.isArray(list) ? list.length : 0;
  const number = (field: unknown) => typeof field === 'number' && Number.isFinite(field) ? field : 0;
  const parts = [
    `${count(report.spawned)} started`,
    `${number(report.reclaimed)} reclaimed`,
    `${number(report.promoted)} promoted`,
  ];
  if (report.skipped_locked) parts.push('another dispatcher held the lock');
  if (count(report.skipped_unassigned)) parts.push(`${count(report.skipped_unassigned)} unassigned skipped`);
  if (count(report.skipped_per_profile_capped)) {
    parts.push(`${count(report.skipped_per_profile_capped)} at profile capacity`);
  }
  if (count(report.rate_limited)) parts.push(`${count(report.rate_limited)} rate-limited`);
  if (report.memory_pressure) parts.push(`memory pressure: ${report.memory_pressure}`);
  return `Dispatcher pass: ${parts.join(' · ')}.`;
}

function TaskRecoveryControls({ task, profiles, onRecovered, allowedAssignees, allowReassign = true }: {
  task: MagneticTask;
  profiles: Readonly<Record<string, string>>;
  onRecovered: () => void;
  allowedAssignees?: string[];
  allowReassign?: boolean;
}): React.ReactElement | null {
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [profile, setProfile] = useState('');
  const roster = allowedAssignees && allowedAssignees.length > 0 ? new Set(allowedAssignees) : null;
  const alternatives = [...new Set([...Object.keys(profiles), ...(allowedAssignees ?? [])])]
    .filter(name => name && name !== task.assignee && (!roster || roster.has(name)));
  const canReclaim = task.status === 'running';
  const canUnblock = task.status === 'blocked' || task.status === 'scheduled';
  const canPromote = task.status === 'todo' || task.status === 'blocked';
  const canReassign = allowReassign && !['done', 'archived'].includes(task.status) && alternatives.length > 0;

  if (!canReclaim && !canUnblock && !canPromote && !canReassign) return null;

  const act = async (key: string, work: () => Promise<string>): Promise<void> => {
    setBusy(key);
    setNotice('');
    setError('');
    try {
      setNotice(await work());
      onRecovered();
    } catch (reason) {
      setError(recoveryError(reason));
    } finally {
      setBusy('');
    }
  };
  const taskPath = `/tasks/${encodeURIComponent(task.taskId)}`;
  const reclaim = (): void => {
    if (!window.confirm('Reclaim this task? This stops its current worker and returns the task to the queue.')) return;
    void act('reclaim', async () => {
      await kanbanAction('POST', `${taskPath}/reclaim`, { reason: RECOVERY_REASON });
      return 'Claim released.';
    });
  };
  const unblock = (): void => {
    void act('unblock', async () => {
      await kanbanAction('PATCH', taskPath, { status: 'ready' });
      return 'Task unblocked.';
    });
  };
  const promote = (): void => {
    if (!window.confirm('Promote this task to Ready? This bypasses its saved source phase.')) return;
    void act('promote', async () => {
      await kanbanAction('POST', `${taskPath}/promote`, { reason: RECOVERY_REASON });
      return 'Task promoted to Ready.';
    });
  };
  const reassign = (): void => {
    if (!profile) return;
    if (task.status === 'running'
        && !window.confirm('Reclaim the current worker and reassign this task?')) return;
    void act('reassign', async () => {
      await kanbanAction('POST', `${taskPath}/reassign`, {
        profile, reclaim_first: task.status === 'running', reason: RECOVERY_REASON,
      });
      setProfile('');
      return `Reassigned to ${text(profiles[profile]) || profile}.`;
    });
  };

  return (
    <div className="magnetic-recovery-actions" aria-label={`${task.title} recovery`}>
      {canReclaim && <button type="button" className="magnetic-recovery-button"
        disabled={Boolean(busy)} onClick={reclaim}>Reclaim</button>}
      {canUnblock && <button type="button" className="magnetic-recovery-button"
        disabled={Boolean(busy)} onClick={unblock}>Unblock</button>}
      {canPromote && <button type="button" className="magnetic-recovery-button"
        disabled={Boolean(busy)} onClick={promote}>Promote</button>}
      {canReassign && <>
        <select className="magnetic-recovery-select" aria-label={`Reassign ${task.title}`}
          value={profile} disabled={Boolean(busy)} onChange={event => setProfile(event.target.value)}>
          <option value="">Reassign to…</option>
          {alternatives.map(name => <option key={name} value={name}>
            {text(profiles[name]) || name}
          </option>)}
        </select>
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy) || !profile} onClick={reassign}>Reassign</button>
      </>}
      {notice && <span role="status" className="magnetic-recovery-notice">{notice}</span>}
      {error && <span role="alert" className="magnetic-recovery-error">{error}</span>}
    </div>
  );
}

function ActiveWorkerRow({ worker, onRecovered }: {
  worker: ActiveKanbanWorker;
  onRecovered: () => void;
}): React.ReactElement {
  const [inspection, setInspection] = useState<RunInspection | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const inspect = async (): Promise<void> => {
    setBusy('inspect');
    setError('');
    try {
      setInspection(await kanbanAction<RunInspection>('GET', `/runs/${worker.runId}/inspect`));
    } catch (reason) {
      setInspection(null);
      setError(recoveryError(reason));
    } finally {
      setBusy('');
    }
  };
  const terminate = (): void => {
    if (!window.confirm(`Terminate worker run ${worker.runId} and return its task to the queue?`)) return;
    setBusy('terminate');
    setError('');
    void kanbanAction('POST', `/runs/${worker.runId}/terminate`, { reason: RECOVERY_REASON })
      .then(() => onRecovered())
      .catch((reason) => setError(recoveryError(reason)))
      .finally(() => setBusy(''));
  };
  return (
    <li className="magnetic-recovery-worker">
      <div>
        <strong>{worker.taskTitle}</strong> <code>{worker.taskId}</code>
        {worker.profile && <span> · @{worker.profile}</span>}
        <span className="magnetic-recovery-worker-run">
          {' '}· run {worker.runId}{worker.workerPid ? ` · PID ${worker.workerPid}` : ''}
        </span>
      </div>
      <div className="magnetic-recovery-actions">
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy)} onClick={() => void inspect()}>Inspect</button>
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy)} onClick={terminate}>Terminate run</button>
      </div>
      {inspection && <div className="magnetic-recovery-inspection">{runInspectionText(inspection)}</div>}
      {error && <div role="alert" className="magnetic-recovery-error">{error}</div>}
    </li>
  );
}

export function KanbanRecoveryBody({ tasks, refreshVersion, onRecovered }: {
  tasks: MagneticTask[];
  refreshVersion: number;
  onRecovered: () => void;
}): React.ReactElement {
  const [workers, setWorkers] = useState<ActiveKanbanWorker[] | null>(null);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const taskIds = new Set(tasks.map(task => task.taskId));
  const taskKey = [...taskIds].sort().join(',');
  const loadWorkers = useCallback(async () => {
    try {
      setWorkers(activeKanbanWorkers(await kanbanAction<unknown>('GET', '/workers/active')));
    } catch (reason) {
      setWorkers([]);
      setError(recoveryError(reason));
    }
  }, []);
  useEffect(() => { void loadWorkers(); }, [loadWorkers, refreshVersion, taskKey]);

  const act = async (key: string, work: () => Promise<string>): Promise<void> => {
    setBusy(key);
    setNotice('');
    setError('');
    try {
      setNotice(await work());
      onRecovered();
    } catch (reason) {
      setError(recoveryError(reason));
    } finally {
      setBusy('');
    }
  };
  const nudge = (): void => {
    if (!window.confirm('Nudge the dispatcher now? This runs one dispatch pass and may start eligible work on this board.')) return;
    void act('dispatch', async () => {
      const report = await kanbanAction<unknown>('POST', '/dispatch?max=8');
      return dispatcherResultText(report);
    });
  };
  const repair = (): void => {
    if (!window.confirm('Check the Kanban database and repair only supported index corruption? The native handler creates a backup before any repair.')) return;
    void act('repair', async () => {
      const report = await kanbanAction<RepairResult>('POST', '/repair');
      const result = repairResultText(report);
      if (report.ok === false) throw new Error(result);
      return result;
    });
  };
  const visibleWorkers = (workers ?? []).filter(worker => taskIds.has(worker.taskId));

  return (
    <div className="magnetic-recovery">
      <div className="magnetic-recovery-actions">
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy)} onClick={nudge}>Nudge dispatcher</button>
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy)} onClick={repair}>Repair board</button>
      </div>
      {notice && <p role="status" className="magnetic-recovery-notice">{notice}</p>}
      {error && <p role="alert" className="magnetic-recovery-error">{error}</p>}
      <div className="magnetic-recovery-heading">
        <span>Active workers{workers !== null ? ` (${visibleWorkers.length})` : ''}</span>
        <button type="button" className="magnetic-recovery-button"
          disabled={Boolean(busy)} onClick={() => void loadWorkers()}>Refresh workers</button>
      </div>
      {workers === null
        ? <div className="magnetic-recovery-note">Loading active workers…</div>
        : visibleWorkers.length === 0
          ? <div className="magnetic-recovery-note">No active workers for this mission.</div>
          : <ul className="magnetic-recovery-workers">
            {visibleWorkers.map(worker => <ActiveWorkerRow key={worker.runId}
              worker={worker} onRecovered={onRecovered} />)}
          </ul>}
    </div>
  );
}

function TaskRows({
  rows,
  tasksById,
  childrenByCreator,
  cardTitlesByProfile,
  openTaskId,
  rootTaskId,
  compact = false,
  renderText = content => content,
  onRecovered,
  recoveryControls = false,
}: {
  rows: MagneticTask[];
  tasksById: ReadonlyMap<string, MagneticTask>;
  childrenByCreator: ReadonlyMap<string, MagneticTask[]>;
  cardTitlesByProfile: Readonly<Record<string, string>>;
  openTaskId?: string | null;
  rootTaskId: string;
  compact?: boolean;
  renderText?: (content: string) => React.ReactNode;
  onRecovered: () => void;
  recoveryControls?: boolean;
}): React.ReactElement {
  const taskTitle = (id: string) => tasksById.get(id)?.title || id;

  return (
    <ul className="magnetic-task-rows">
      {rows.map((task) => {
        const children = childrenByCreator.get(task.taskId) ?? [];
        const attempt = task.attempts.at(-1);
        const failed = task.status !== 'done' && task.status !== 'running'
          && (attempt?.status === 'failed' || attempt?.outcome === 'failed' || Boolean(task.error));
        const assignee = task.assignee
          ? text(cardTitlesByProfile[task.assignee]) || task.assignee
          : 'Unassigned';
        const dependencies = task.dependencyIds
          .map(id => tasksById.get(id))
          .filter((dependency): dependency is MagneticTask => Boolean(dependency && dependency.status !== 'done'
            && dependency.status !== 'archived'));
        const recoveryAllowed = task.allowedAssignees?.length
          ? task.allowedAssignees : tasksById.get(rootTaskId)?.allowedAssignees;
        const technicalDetails = <dl className="magnetic-task-details">
          {task.creatorId && <><dt>Parent task</dt><dd>{taskTitle(task.creatorId)}</dd></>}
          {children.length > 0 && <><dt>Child tasks</dt><dd>{children.map((child) => child.title).join(', ')}</dd></>}
          {task.dependencyIds.length > 0 && <><dt>Dependencies</dt><dd>{task.dependencyIds.map(taskTitle).join(', ')}</dd></>}
          <dt>Task ID</dt><dd><code>{task.taskId}</code></dd>
          {task.attempts.length > 0 && <><dt>Run history</dt><dd>
            <ul className="magnetic-task-attempts">
              {task.attempts.map((run) => <li key={run.runId}>
                <code>{run.runId}</code>
                {run.status && ` · ${run.status}`}
                {run.outcome && run.outcome !== run.status && ` · ${run.outcome}`}
                {run.error && <div>{run.error}</div>}
                {run.summary && run.summary !== task.result && <div>{renderText(run.summary)}</div>}
              </li>)}
            </ul>
          </dd></>}
          {task.diagnostics.length > 0 && <><dt>Diagnostics</dt><dd>
            <ul className="magnetic-task-diagnostics">
              {task.diagnostics.map((diagnostic, index) => (
                <li key={`${diagnostic.kind}:${index}`} data-severity={diagnostic.severity}>
                  <strong>{diagnostic.title}</strong>
                  {diagnostic.detail && <span> · {renderText(diagnostic.detail)}</span>}
                </li>
              ))}
            </ul>
          </dd></>}
        </dl>;

        const taskBody = <>
          <dl className="magnetic-task-details">
            {dependencies.length > 0 && !['done','archived'].includes(task.status) && <>
              <dt>Waiting on</dt>
              {dependencies.map(dependency => {
                const profile = dependency.assignee || '';
                const reason = dependency.blockReason || dependency.error;
                return <dd key={dependency.taskId}>
                  <strong>{cardTitlesByProfile[profile] || profile || dependency.title}</strong>
                  {' · '}{taskStatusLabel(dependency.status)} · <code>{dependency.taskId}</code>
                  {reason && <div>{renderText(reason)}</div>}
                </dd>;
              })}
            </>}
            {task.blockReason && <><dt>Blocked because</dt><dd>{renderText(task.blockReason)}</dd></>}
            {task.error && task.error !== task.blockReason && <><dt>Last failure</dt><dd>{task.error}</dd></>}
            {task.result && <><dt>{task.status === 'done' ? 'Result' : 'Worker report'}</dt><dd>{renderText(task.result)}</dd></>}
            {task.summary && task.summary !== task.result && task.summary !== task.blockReason && <>
              <dt>Latest update</dt><dd>{renderText(task.summary)}</dd>
            </>}
            {task.instructions && <><dt>Assignment</dt><dd className="magnetic-task-instructions" tabIndex={0}>{renderText(task.instructions)}</dd></>}
          </dl>
          {compact ? <details><summary>Task details</summary>{technicalDetails}</details> : technicalDetails}
          {recoveryControls ? <TaskRecoveryControls task={task} profiles={cardTitlesByProfile} onRecovered={onRecovered}
            allowedAssignees={recoveryAllowed} allowReassign={task.taskId !== rootTaskId} /> : null}
        </>;
        return (
          <li key={task.taskId} data-task-id={task.taskId}>
            {compact ? <section><h4>{task.title}</h4>{taskBody}</section> : <details open={task.taskId === openTaskId || undefined}>
              <summary className="magnetic-task-row">
                <span className="magnetic-task-chevron" aria-hidden="true" />
                <span className="magnetic-task-description">
                  <span className="magnetic-task-title">{task.title}</span>
                  <span className="magnetic-task-assignee">{assignee}</span>
                </span>
                <span className="magnetic-task-status" data-status={task.status} data-failed={failed}>
                  {taskStatusLabel(task.status)}
                  {failed && <span className="magnetic-task-failure">Failed attempt</span>}
                </span>
              </summary>
              {taskBody}
            </details>}
            {children.length > 0 && (
              <TaskRows
                rows={children}
                tasksById={tasksById}
                childrenByCreator={childrenByCreator}
                cardTitlesByProfile={cardTitlesByProfile}
                openTaskId={openTaskId}
                rootTaskId={rootTaskId}
                compact={compact}
                renderText={renderText}
                recoveryControls={recoveryControls}
                onRecovered={onRecovered}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}

type TaskgraphCardScope = { projectId: string; cardId: string };

export function useTaskgraphStatus(profile: string, selectedRootId = '', scope?: TaskgraphCardScope, through = Infinity) {
  const projectId = scope?.projectId || '', cardId = scope?.cardId || '';
  const [run, setRun] = useState<MagneticRunStatus | null>(null);
  const [roots, setRoots] = useState<Array<{ id: string; title: string; createdAt?: number }>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal): Promise<MagneticRunStatus | null> => {
    const requestController = new AbortController();
    let timedOut = false;
    let awaitingProject = false;
    const forwardAbort = (): void => requestController.abort();
    if (signal?.aborted) requestController.abort();
    else signal?.addEventListener('abort', forwardAbort, { once: true });
    const timeout = window.setTimeout(() => {
      timedOut = true;
      if (awaitingProject) yieldGraphStream(projectId);
      requestController.abort();
    }, STATUS_REQUEST_TIMEOUT_MS);
    try {
      const allowedRoots = projectId && cardId ? async () => {
        const query = new URLSearchParams({ projectId, cardId });
        awaitingProject = true;
        const response = await applicationFetch(`/api/thinkgraph/card-missions?${query}`, { signal: requestController.signal });
        awaitingProject = false;
        if (!response.ok) throw new Error('Project mission read is unavailable.');
        const value = await response.json();
        if (value.projectId !== projectId || value.cardId !== cardId || !Array.isArray(value.rootIds)) {
          throw new Error('Project mission scope could not be confirmed.');
        }
        return new Set<string>(value.rootIds);
      } : null;
      const [{ sessions }, observed] = await Promise.all([hermesRequest(profile, 'session.list', {
        profile, title: 'Bot Chat', limit: 10, include_hidden: true,
      }, STATUS_REQUEST_TIMEOUT_MS), allowedRoots?.()]);
      requestController.signal.throwIfAborted();
      const session = sessions[0];
      if (!session) return null;
      const sessionId = session.resolved_id || session.id;
      const fetchJSON = hermesWebappHost().fetchJSON;
      if (!fetchJSON) throw new Error('Hermes Webapp fetchJSON is unavailable.');
      const board = await fetchJSON<unknown>('/api/plugins/kanban/board?include_archived=true', {
        signal: requestController.signal,
      });
      const tasks = boardTasks(board);
      const roots = tasks.filter((task) => isTaskgraphRoot(task, profile, sessionId)
        && (!observed || observed.has(text(task.id))));
      roots.sort((left, right) => (
        Number(right.created_at || 0) - Number(left.created_at || 0)
        || text(right.id).localeCompare(text(left.id))
      ));
      if (requestController.signal.aborted) return null;
      setRoots(roots.map(task => ({ id: text(task.id), title: text(task.title) || text(task.id),
        createdAt: Number(task.created_at || 0) * 1000 })));
      const root = roots.find(task => (!selectedRootId || text(task.id) === selectedRootId)
        && Number(task.created_at || 0) * 1000 <= through);
      if (!root && selectedRootId) throw new Error('The selected mission is unavailable.');
      if (!root) return null;
      const rootCreatedAt = Number(root.created_at || 0);
      // A mission tick selects the entire run. Stop before the next admitted root
      // and retain the normal creator-lineage check on every candidate.
      const nextRoot = roots[roots.indexOf(root) - 1];
      const upper = nextRoot ? Number(nextRoot.created_at) : Infinity;
      const candidates = tasks.filter((task) => (
        text(task.session_id) === sessionId
        && Number(task.created_at || 0) >= rootCreatedAt
        && (!Number.isFinite(through) || Number(task.created_at || 0) < upper || text(task.id) === text(root.id))
        && (text(task.id) === text(root.id) || !isTaskgraphRoot(task, profile, sessionId))
      ));
      if (candidates.length > MAX_TASKGRAPH_STATUS_TASKS) {
        throw new Error('taskgraph_status_scope_too_large');
      }
      const details = await Promise.all(candidates.map((task) => fetchJSON<KanbanTaskDetail>(
        `/api/plugins/kanban/tasks/${encodeURIComponent(text(task.id))}`,
        { signal: requestController.signal },
      )));
      return readKanbanTaskgraphStatus(board, details, profile, sessionId, text(root.id));
    } catch (reason) {
      if (timedOut) throw new Error('timeout');
      throw reason;
    } finally {
      window.clearTimeout(timeout);
      signal?.removeEventListener('abort', forwardAbort);
    }
  }, [profile, selectedRootId, projectId, cardId, through]);

  useEffect(() => {
    setRun(null);
    setRoots([]);
    setLoading(Boolean(profile));
    setError(null);
    if (!profile) return;
    const controller = new AbortController();
    let disposed = false;
    let timer: number | null = null;
    const load = async (): Promise<void> => {
      try {
        const next = await refresh(controller.signal);
        if (disposed) return;
        setRun(next);
        setError(null);
        setLoading(false);
        if (Number.isFinite(through)) return;
        const active = next && ['pending', 'running'].includes(next.state);
        timer = window.setTimeout(() => { void load(); }, active ? ACTIVE_REFRESH_MS : QUIET_REFRESH_MS);
      } catch (reason) {
        if (disposed || controller.signal.aborted) return;
        setError(reason instanceof Error ? reason.message : 'magnetic_tasks_unavailable');
        setLoading(false);
        timer = window.setTimeout(() => { void load(); }, QUIET_REFRESH_MS);
      }
    };
    void load();
    return () => {
      disposed = true;
      controller.abort();
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [profile, refresh, through]);

  const reload = useCallback(async (): Promise<MagneticRunStatus | null> => {
    try {
      const next = await refresh();
      setRun(next);
      setError(null);
      setLoading(false);
      return next;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'magnetic_tasks_unavailable');
      setLoading(false);
      return null;
    }
  }, [refresh]);

  return { run, roots, loading, error, refresh: reload };
}

export function TaskgraphInspector({ status, label, cardTitlesByProfile, openTaskId, renderText, view, showRecoveryControls = false }: {
  status: ReturnType<typeof useTaskgraphStatus>;
  label?: string;
  cardTitlesByProfile: Readonly<Record<string, string>>;
  openTaskId?: string | null;
  renderText?: (content: string) => React.ReactNode;
  view?: 'activity' | 'mission' | 'reports';
  showRecoveryControls?: boolean;
}): React.ReactElement {
  const { run, loading, error } = status;
  const [recoveryVersion, setRecoveryVersion] = useState(0);
  const refreshStatus = status.refresh;
  const refreshRecovery = useCallback((): void => {
    setRecoveryVersion(value => value + 1);
    void refreshStatus();
  }, [refreshStatus]);

  if (loading) {
    return <div role="status" style={{ color: GRAPH_THEME.drawer.inputMuted, fontSize: 12 }}>Loading…</div>;
  }
  if (error && !run) {
    return (
      <div role="alert" title={error} style={{ color: GRAPH_THEME.drawer.inputMuted, fontSize: 12 }}>
        Unavailable
      </div>
    );
  }
  if (!run) {
    return <div style={{ color: GRAPH_THEME.drawer.inputMuted, fontSize: 12 }}>Idle</div>;
  }

  const tasksById = new Map(run.tasks.map((task) => [task.taskId, task]));
  const childrenByCreator = new Map<string, MagneticTask[]>();
  const rows: MagneticTask[] = [];
  for (const task of run.tasks) {
    if (task.taskId === run.rootTaskId || !task.creatorId || !tasksById.has(task.creatorId)) {
      rows.push(task);
      continue;
    }
    const children = childrenByCreator.get(task.creatorId) ?? [];
    children.push(task);
    childrenByCreator.set(task.creatorId, children);
  }
  const focused = openTaskId ? tasksById.get(openTaskId) : undefined;
  const root = tasksById.get(run.rootTaskId);

  return (
    <section className="magnetic-tasks" aria-label={`${text(label) || 'Card'} tasks`}>
      <div className="magnetic-task-overview">
        <span>{run.tasks.length} {run.tasks.length === 1 ? 'task' : 'tasks'}</span>
        <span>{error && <span title={error}>Stale · </span>}{run.state}</span>
      </div>
      {showRecoveryControls ? <div data-testid="magnetic-kanban-recovery">
        <KanbanRecoveryBody tasks={run.tasks} refreshVersion={recoveryVersion} onRecovered={refreshRecovery} />
      </div> : null}
      {view === 'activity' ? <>
        <ul className="magnetic-task-rows" aria-label="Worker tasks">
          {run.tasks.filter(task => task.taskId !== run.rootTaskId).map(task => <li key={task.taskId}>
            <strong>{task.title}</strong> <code>{task.taskId}</code>
            <div>{task.assignee ? cardTitlesByProfile[task.assignee] || task.assignee : 'Unassigned'} · {taskStatusLabel(task.status)}</div>
            {task.instructions ? <div className="magnetic-task-instructions">{renderText?.(task.instructions) ?? task.instructions}</div> : null}
            {!error ? <TaskActivityOption task={task} names={cardTitlesByProfile} inline /> : null}
            {showRecoveryControls ? <TaskRecoveryControls task={task} profiles={cardTitlesByProfile} onRecovered={refreshRecovery}
              allowedAssignees={task.allowedAssignees?.length ? task.allowedAssignees : root?.allowedAssignees} /> : null}
          </li>)}
        </ul>
        {!error ? <TaskActivityOption task={root} names={cardTitlesByProfile} inline /> : null}
        {showRecoveryControls && !error && root ? <TaskRecoveryControls task={root} profiles={cardTitlesByProfile}
          onRecovered={refreshRecovery} allowedAssignees={root.allowedAssignees} allowReassign={false} /> : null}
      </> : null}
      {!error && !view ? <TaskActivityOption key={openTaskId || run.rootTaskId} task={tasksById.get(openTaskId || run.rootTaskId)}
        names={cardTitlesByProfile} /> : null}
      {view === 'mission' && root ? <section className="magnetic-task-instructions" data-task-id={root.taskId}>
        <h4>{root.title}</h4>
        <code>{root.taskId}</code> · {taskStatusLabel(root.status)}
        {root.instructions && <div>{renderText?.(root.instructions) ?? root.instructions}</div>}
        {root.blockReason && <div>Blocked · {renderText?.(root.blockReason) ?? root.blockReason}</div>}
        {showRecoveryControls ? <TaskRecoveryControls task={root} profiles={cardTitlesByProfile} onRecovered={refreshRecovery}
          allowedAssignees={root.allowedAssignees} allowReassign={false} /> : null}
      </section> : null}
      {view === 'reports' ? <ul className="magnetic-task-rows" aria-label="Mission reports">
        {[...(root ? [root] : []), ...run.tasks.filter(task => task !== root)].map(task => {
          const comments = task.reports ?? [];
          const output = task.result || task.summary;
          if (!comments.length && !output) return null;
          return <li key={task.taskId} data-task-id={task.taskId}>
            <h4>{task.assignee ? cardTitlesByProfile[task.assignee] || task.assignee : task.title}</h4>
            <code>{task.taskId}</code> · {taskStatusLabel(task.status)}
            {comments.map(comment => <section key={comment.id}>
              <h5>Comment {comment.id}</h5>
              <div className="magnetic-task-instructions">{renderText?.(comment.body) ?? comment.body}</div>
            </section>)}
            {output && !comments.some(comment => comment.body === output) &&
              <div className="magnetic-task-instructions">{renderText?.(output) ?? output}</div>}
            {showRecoveryControls ? <TaskRecoveryControls task={task} profiles={cardTitlesByProfile} onRecovered={refreshRecovery}
              allowedAssignees={task.allowedAssignees?.length ? task.allowedAssignees : root?.allowedAssignees}
              allowReassign={task.taskId !== run.rootTaskId} /> : null}
          </li>;
        })}
        {!run.tasks.some(task => task.reports?.length || task.result || task.summary) && <li>No reports yet.</li>}
      </ul> : null}
      {!view ? <TaskRows
        key={`${run.rootTaskId}:${openTaskId || ''}`}
        rows={focused ? [focused] : rows}
        tasksById={tasksById}
        childrenByCreator={childrenByCreator}
        cardTitlesByProfile={cardTitlesByProfile}
        openTaskId={openTaskId || run.rootTaskId}
        rootTaskId={run.rootTaskId}
        renderText={renderText}
        onRecovered={refreshRecovery}
        recoveryControls={showRecoveryControls}
      /> : null}
    </section>
  );
}

function TaskActivityOption({ task, names, inline = false }: {
  task: MagneticTask | undefined; names: Readonly<Record<string, string>>; inline?: boolean;
}) {
  const [open, setOpen] = useState(false);
  if (!task || (!task.activityEvents.length && !task.activitySessionId)) return null;
  const events = <>
      {task.activityEvents.length ? <ol aria-label="Hermes task events">
        {task.activityEvents.map(event => <li key={event.id}>
          {event.label} <small>{new Date(event.timestamp * 1000).toLocaleTimeString()}</small>
        </li>)}
      </ol> : null}
      {task.assignee && task.activitySessionId && (!inline || task.executing) ? <TaskActivity key={task.activitySessionId} profile={task.assignee}
        sessionId={task.activitySessionId} running={task.executing} names={names} /> : null}
    </>;
  return inline ? events : <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Activity</summary>{open ? events : null}
  </details>;
}

function TaskActivity({ profile, sessionId, running, names }: {
  profile: string; sessionId: string; running: boolean; names: Readonly<Record<string, string>>;
}) {
  const [rows, setRows] = useState<ActivityLine[]>([]);
  const [connected, setConnected] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const active = useRef(running);
  active.current = running;
  const cardNames = useRef(names);
  cardNames.current = names;
  useLayoutEffect(() => {
    if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [rows]);
  useEffect(() => {
    let stale = false;
    let timer = 0;
    let epoch: string | null = null;
    let sequence = 0;
    let segment = '';
    async function read() {
      try {
        const result = await hermesRequest(profile, 'session.events.since', {
          session_id: sessionId, last_sequence: sequence, replay_epoch: epoch,
        }, STATUS_REQUEST_TIMEOUT_MS);
        if (stale) return;
        if (!epoch && result.replay_epoch) {
          epoch = result.replay_epoch;
          void read();
          return;
        }
        if (epoch !== result.replay_epoch || result.snapshot_required) segment = '';
        const updates: ActivityUpdate[] = [];
        for (const event of result.events) {
          if (event.session_id !== sessionId || event.seq <= sequence) continue;
          if (event.type === 'message.start' || (event.type === 'message.delta' && event.payload.text === null)) segment = '';
          const update = activityUpdate(event, segment, profile, cardNames.current);
          if (!update) continue;
          if (event.type === 'message.delta') segment = update.id;
          if (event.type === 'message.complete' || event.type === 'message.interim') segment = '';
          updates.push(update);
        }
        if (updates.length) setRows(current => {
          const next = [...current];
          for (const { id, label, body, offset, append } of updates) {
            const at = next.findIndex(line => line.id === id);
            if (at === -1) next.push({ id, label, body });
            else if (!append) next[at] = { id, label, body };
            else if (offset === undefined || offset <= next[at].body.length) {
              next[at] = { id, label, body: next[at].body + (offset === undefined ? body : body.slice(next[at].body.length - offset)) };
            }
          }
          return next;
        });
        sequence = result.latest_seq;
        epoch = result.replay_epoch;
        setConnected(true);
        setUnavailable(false);
      } catch {
        if (!stale) setUnavailable(true);
      }
      if (!stale && active.current) timer = window.setTimeout(() => { void read(); }, ACTIVITY_REFRESH_MS);
    }
    void read();
    return () => { stale = true; window.clearTimeout(timer); };
  }, [profile, sessionId]);
  return <div className="magnetic-task-activity" ref={viewport} tabIndex={0} aria-label="Read-only Hermes task activity"
    onScroll={event => {
      const view = event.currentTarget;
      follow.current = view.scrollHeight - view.scrollTop - view.clientHeight < 30;
    }}>
    {unavailable ? <p role="status">{rows.length ? 'Activity could not be refreshed.' : 'Activity is unavailable.'}</p> : null}
    {rows.length ? rows.map(row => <div key={row.id}><strong>{row.label}</strong><p>{row.body}</p></div>)
      : !unavailable ? <p role="status">{connected ? 'No live messages are available.' : 'Connecting to live activity…'}</p> : null}
  </div>;
}

type ActivityLine = { id: string; label: string; body: string };
type ActivityUpdate = ActivityLine & { offset?: number; append?: boolean };

function activityUpdate(event: CanonicalReplayEvent, segment: string, profile: string,
  names: Readonly<Record<string, string>>): ActivityUpdate | null {
  const { payload, type } = event;
  const id = `${event.replay_epoch}:${event.seq}`;
  const address = (identity: string) => `@${(names[identity] || identity).replace(/^@/, '')}`;
  const speaker = address(profile);
  const assistant = typeof payload.text === 'string' ? payload.text : '';
  if (type === 'message.delta' && assistant) return { id: segment || id, label: speaker, body: assistant, append: true,
    offset: typeof payload.offset === 'number' ? payload.offset : undefined };
  if (type === 'message.interim' && assistant && !payload.already_streamed) return { id, label: speaker, body: assistant };
  if (type === 'message.complete' && assistant) return { id: segment || id, label: speaker, body: assistant };
  const received = text(payload.display_text);
  if (type === 'message.start' && received && payload.display_kind !== 'hidden' && payload.display_kind !== 'process_complete') {
    const author = payload.turn_author as Record<string, unknown> | undefined;
    const sender = text(author?.name || author?.id);
    return { id, label: sender ? `From ${address(sender)} to ${speaker}` : `To ${speaker}`, body: received };
  }
  if (type === 'tool.start' && (payload.name === 'message_agent' || payload.name === 'kanban_create')) {
    const args = payload.args as Record<string, unknown> | undefined;
    const recipient = text(args?.target || args?.assignee);
    const body = text(args?.message || args?.body || args?.title);
    if (body) return { id, label: recipient ? `From ${speaker} to ${address(recipient)}` : speaker, body };
  }
  return null;
}

export default function MagneticTaskHistory({ profile, label, cardTitlesByProfile, current, openTaskId, scope, initialRootId = '', renderText, view, onInspectedRun }: {
  profile: string;
  label?: string;
  cardTitlesByProfile: Readonly<Record<string, string>>;
  current?: ReturnType<typeof useTaskgraphStatus>;
  openTaskId?: string | null;
  scope?: TaskgraphCardScope;
  initialRootId?: string;
  onInspectedRun?: (run: MagneticRunStatus | null | undefined) => void;
  renderText?: (content: string) => React.ReactNode;
  view?: 'activity' | 'mission' | 'reports';
}) {
  const [rootId, setRootId] = useState(initialRootId);
  const history = useTaskgraphStatus(!current || rootId ? profile : '', rootId, scope);
  const state = current && !rootId ? current : history;
  useEffect(() => {
    onInspectedRun?.(rootId
      ? !history.error && history.run?.rootTaskId === rootId ? history.run : null
      : undefined);
    return () => onInspectedRun?.(undefined);
  }, [rootId, view, history.run, history.error, onInspectedRun]);
  const roots = current?.roots || history.roots;
  return <>
    {roots.length > 1 && !view ? <label>Mission <select value={rootId} onChange={event => setRootId(event.target.value)}>
      <option value="">Current mission</option>
      {roots.map(root => <option key={root.id} value={root.id}>{root.title}{roots.some(other=>other.id!==root.id&&other.title===root.title)?' · '+root.id:''}</option>)}
    </select></label> : null}
    <TaskgraphInspector status={state} label={label} cardTitlesByProfile={cardTitlesByProfile} openTaskId={openTaskId}
      renderText={renderText} view={view} />
    {roots.length > 1 && view === 'mission' ? <nav aria-label="Mission history">
      <ul className="magnetic-task-rows">
        <li><button type="button" aria-pressed={!rootId} onClick={() => setRootId('')}>Current mission</button></li>
        {roots.map(root => <li key={root.id}><button type="button" aria-pressed={rootId === root.id}
          onClick={() => setRootId(root.id)}>{root.title}{roots.some(other=>other.id!==root.id&&other.title===root.title)?' · '+root.id:''}</button></li>)}
      </ul>
    </nav> : null}
  </>;
}
