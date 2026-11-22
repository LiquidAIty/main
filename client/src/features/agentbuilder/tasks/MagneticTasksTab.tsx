/**
 * Entity: Magnetic Tasks
 * Relationship: This file displays the selected Team or Magnetic profile's Kanban tasks as an expandable creator hierarchy with recorded task and attempt details.
 * Entity: Run Ledger
 * Relationship: This file resolves the selected profile's saved Bot Chat and reads Hermes's Kanban APIs for its exact task creator lineage without mutating work.
 */
import { useCallback, useEffect, useState } from 'react';
import { GRAPH_THEME } from '../../../components/graph/graphVisualTokens';
import { hermesRequest, hermesWebappHost } from '../../hermes/hermesHost';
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
};

export type MagneticTask = {
  taskId: string;
  title: string;
  assignee: string | null;
  status: TaskStatus;
  creatorId: string | null;
  dependencyIds: string[];
  instructions: string;
  result: string;
  error: string;
  attempts: TaskAttempt[];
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

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function taskStatus(value: unknown): TaskStatus | null {
  const candidate = text(value).toLowerCase();
  return VALID_TASK_STATUSES.has(candidate) ? candidate as TaskStatus : null;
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
};

const TEAM_WORKFLOW_ID = 'auto-team-v1';
const MAGNETIC_WORKFLOW_ID = 'liquidaity-magnetic-v1';
const TEAM_ROOT_STEPS = new Set(['decomposition', 'synthesis']);
const MAGNETIC_ROOT_STEP = 'magnetic-orchestration';
const MAX_TASKGRAPH_STATUS_TASKS = 64;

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
  const root = roots[0];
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
    return [{
      taskId,
      title: text(task.title) || taskId,
      assignee: text(task.assignee) || null,
      status,
      creatorId: creatorTaskId(detail) || null,
      dependencyIds: Array.isArray(detail.links?.parents)
        ? detail.links.parents.map(text).filter(Boolean)
        : [],
      instructions: text(task.body),
      result: text(task.result) || text(task.latest_summary) || text(runs.at(-1)?.summary),
      error: text(task.last_failure_error),
      attempts: runs.flatMap((run) => (
        typeof run.id === 'string' || typeof run.id === 'number'
          ? [{ runId: run.id, status: text(run.status), outcome: text(run.outcome), error: text(run.error) }]
          : []
      )),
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

function TaskRows({
  rows,
  tasksById,
  childrenByCreator,
  cardTitlesByProfile,
}: {
  rows: MagneticTask[];
  tasksById: ReadonlyMap<string, MagneticTask>;
  childrenByCreator: ReadonlyMap<string, MagneticTask[]>;
  cardTitlesByProfile: Readonly<Record<string, string>>;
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

        return (
          <li key={task.taskId} data-task-id={task.taskId}>
            <details>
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
              <dl className="magnetic-task-details">
                {task.result && <><dt>Result</dt><dd>{task.result}</dd></>}
                {task.error && <><dt>Last failure</dt><dd>{task.error}</dd></>}
                {task.creatorId && <><dt>Parent task</dt><dd>{taskTitle(task.creatorId)}</dd></>}
                {children.length > 0 && <><dt>Child tasks</dt><dd>{children.map((child) => child.title).join(', ')}</dd></>}
                {task.dependencyIds.length > 0 && <><dt>Dependencies</dt><dd>{task.dependencyIds.map(taskTitle).join(', ')}</dd></>}
                {task.instructions && <><dt>Instructions</dt><dd className="magnetic-task-instructions" tabIndex={0}>{task.instructions}</dd></>}
                <dt>Task ID</dt><dd><code>{task.taskId}</code></dd>
                {task.attempts.length > 0 && (
                  <>
                    <dt>Attempt receipts</dt>
                    <dd>
                      <ul className="magnetic-task-attempts">
                        {task.attempts.map((run) => (
                          <li key={run.runId}>
                            <code>{run.runId}</code>
                            {run.status && ` · ${run.status}`}
                            {run.outcome && run.outcome !== run.status && ` · ${run.outcome}`}
                            {run.error && <div>{run.error}</div>}
                          </li>
                        ))}
                      </ul>
                    </dd>
                  </>
                )}
              </dl>
            </details>
            {children.length > 0 && (
              <TaskRows
                rows={children}
                tasksById={tasksById}
                childrenByCreator={childrenByCreator}
                cardTitlesByProfile={cardTitlesByProfile}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}

export default function MagneticTasksTab({
  profile,
  label,
  cardTitlesByProfile,
}: {
  profile: string;
  label?: string;
  cardTitlesByProfile: Readonly<Record<string, string>>;
}): React.ReactElement {
  const [run, setRun] = useState<MagneticRunStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal): Promise<MagneticRunStatus | null> => {
    const requestController = new AbortController();
    let timedOut = false;
    const forwardAbort = (): void => requestController.abort();
    if (signal?.aborted) requestController.abort();
    else signal?.addEventListener('abort', forwardAbort, { once: true });
    const timeout = window.setTimeout(() => {
      timedOut = true;
      requestController.abort();
    }, STATUS_REQUEST_TIMEOUT_MS);
    try {
      const { sessions } = await hermesRequest(profile, 'session.list', {
        profile, title: 'Bot Chat', limit: 10, include_hidden: false,
      }, STATUS_REQUEST_TIMEOUT_MS);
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
      const roots = tasks.filter((task) => isTaskgraphRoot(task, profile, sessionId));
      roots.sort((left, right) => (
        Number(right.created_at || 0) - Number(left.created_at || 0)
        || text(right.id).localeCompare(text(left.id))
      ));
      const root = roots[0];
      if (!root) return null;
      const rootCreatedAt = Number(root.created_at || 0);
      const candidates = tasks.filter((task) => (
        text(task.session_id) === sessionId
        && Number(task.created_at || 0) >= rootCreatedAt
      ));
      if (candidates.length > MAX_TASKGRAPH_STATUS_TASKS) {
        throw new Error('taskgraph_status_scope_too_large');
      }
      const details = await Promise.all(candidates.map((task) => fetchJSON<KanbanTaskDetail>(
        `/api/plugins/kanban/tasks/${encodeURIComponent(text(task.id))}`,
        { signal: requestController.signal },
      )));
      return readKanbanTaskgraphStatus(board, details, profile, sessionId);
    } catch (reason) {
      if (timedOut) throw new Error('timeout');
      throw reason;
    } finally {
      window.clearTimeout(timeout);
      signal?.removeEventListener('abort', forwardAbort);
    }
  }, [profile]);

  useEffect(() => {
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
  }, [refresh]);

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

  return (
    <section className="magnetic-tasks" aria-label={`${text(label) || 'Card'} tasks`}>
      <div className="magnetic-task-overview">
        <span>{run.tasks.length} {run.tasks.length === 1 ? 'task' : 'tasks'}</span>
        <span>{error && <span title={error}>Stale · </span>}{run.state}</span>
      </div>
      <TaskRows
        rows={rows}
        tasksById={tasksById}
        childrenByCreator={childrenByCreator}
        cardTitlesByProfile={cardTitlesByProfile}
      />
    </section>
  );
}
