// @vitest-environment jsdom

/**
 * Entity: Hermes
 * Relationship: Verifies the Magnetic Inspector's Hermes Kanban projections, scoped worker visibility and confirmation-gated native recovery calls.
 * Entity: Magnetic Tasks
 * Relationship: This file verifies Magnetic status renders the actual task hierarchy, diagnostics, native recovery receipts and applicable controls.
 * Entity: Run Ledger
 * Relationship: This file verifies task reads preserve the selected Run identity and that confirmation-gated recovery uses native Kanban operations.
 */

import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { act, type ReactElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const hermesHost = vi.hoisted(() => ({ fetchJSON: vi.fn(), request: vi.fn() }));

vi.mock('../../hermes/hermesHost', () => ({
  hermesWebappHost: () => ({ fetchJSON: hermesHost.fetchJSON }),
  hermesRequest: hermesHost.request,
}));

import MagneticTasksTab, {
  readKanbanTaskgraphStatus,
  taskStatusLabel,
  TaskgraphInspector,
  type MagneticTask,
} from './MagneticTasksTab';

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean })
  .IS_REACT_ACT_ENVIRONMENT = true;

const mounted = new Set<{ root: Root; container: HTMLDivElement }>();

function makeTask(overrides: Partial<MagneticTask> & Pick<MagneticTask, 'taskId' | 'title' | 'status'>): MagneticTask {
  return {
    assignee: null, executing: false, activitySessionId: null, activityEvents: [],
    creatorId: null, dependencyIds: [], instructions: '', result: '', error: '',
    attempts: [], diagnostics: [], ...overrides,
  };
}

beforeEach(() => {
  hermesHost.request.mockReset().mockResolvedValue({ sessions: [{ id: 'magnetic-session' }] });
  hermesHost.fetchJSON.mockReset().mockImplementation(async (path: string, init?: RequestInit) => {
    const response = await fetch(path, init);
    return response.json();
  });
});

function render(element: ReactElement) {
  const container = document.createElement('div');
  document.body.appendChild(container);
  const root = createRoot(container);
  const entry = { root, container };
  mounted.add(entry);
  act(() => root.render(element));
  return {
    unmount: () => {
      if (!mounted.delete(entry)) return;
      act(() => root.unmount());
      container.remove();
    },
  };
}

afterEach(() => {
  for (const entry of mounted) {
    act(() => entry.root.unmount());
    entry.container.remove();
  }
  mounted.clear();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('MagneticTasksTab', () => {
  it('keeps exact status data while presenting calm task meanings', () => {
    expect(taskStatusLabel('todo')).toBe('Waiting');
    expect(taskStatusLabel('ready')).toBe('Waiting');
    expect(taskStatusLabel('scheduled')).toBe('Waiting');
    expect(taskStatusLabel('triage')).toBe('Waiting');
    expect(taskStatusLabel('running')).toBe('Running');
    expect(taskStatusLabel('review')).toBe('Waiting');
    expect(taskStatusLabel('blocked')).toBe('Blocked');
    expect(taskStatusLabel('done')).toBe('Done');
    expect(taskStatusLabel('archived')).toBe('Stopped');
  });

  it('reads only exact task statuses', () => {
    const board = { columns: [{ tasks: [
      {
        id: 'root-1', title: 'Root', assignee: 'card_magentic', status: 'ready',
        session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
        current_step_key: 'magnetic-orchestration', created_at: 1,
      },
      {
        id: 'task-ready', title: 'Ready', assignee: 'signal', status: 'ready',
        session_id: 'magnetic-session', created_at: 2,
      },
      {
        id: 'task-invalid', title: 'Invalid', assignee: 'signal', status: 'unsupported',
        session_id: 'magnetic-session', created_at: 3,
      },
    ] }] };
    const result = readKanbanTaskgraphStatus(board, [
      { task: board.columns[0].tasks[0], events: [], links: { parents: [], children: [] }, runs: [] },
      {
        task: board.columns[0].tasks[1],
        events: [{ kind: 'created', payload: { creator_task_id: 'root-1' } }],
        links: { parents: [], children: [] },
        runs: [{ id: 'runtime-run-2', status: 'waiting' }],
      },
      {
        task: board.columns[0].tasks[2],
        events: [{ kind: 'created', payload: { creator_task_id: 'root-1' } }],
        links: { parents: [], children: [] },
        runs: [],
      },
    ], 'card_magentic', 'magnetic-session');
    expect(result?.rootTaskId).toBe('root-1');
    expect(result?.tasks.map((task) => task.taskId)).toEqual(['root-1', 'task-ready']);
    expect(result?.tasks[1]?.attempts[0]).toMatchObject({
      runId: 'runtime-run-2', status: 'waiting',
    });
    expect(result?.tasks[1]).toMatchObject({
      result: '',
      creatorId: 'root-1',
    });
  });

  it('shows the native hierarchy and independent expandable rows for concurrent tasks', async () => {
    vi.useFakeTimers();
    const publicTasks: Record<string, Record<string, unknown>> = {
      'task-root': {
        id: 'task-root', title: 'Synthesize', assignee: 'card_magentic', status: 'blocked',
        session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
        current_step_key: 'magnetic-orchestration', created_at: 1,
        body: 'Compare the available evidence before synthesis.',
        latest_summary: 'Waiting on the evidence reader.',
      },
      'task-running': {
        id: 'task-running', title: 'Collect evidence', assignee: 'research', status: 'running',
        session_id: 'magnetic-session', created_at: 2,
      },
      'task-parallel': {
        id: 'task-parallel', title: 'Check the denominator', assignee: 'signal', status: 'running',
        session_id: 'magnetic-session', created_at: 3,
      },
      'task-done': {
        id: 'task-done', title: 'Scope mission', assignee: 'card_magentic', status: 'done',
        session_id: 'magnetic-session', created_at: 4, result: 'Scoped.',
      },
      'task-failed': {
        id: 'task-failed', title: 'Read filing', assignee: 'research', status: 'blocked',
        session_id: 'magnetic-session', created_at: 5, last_failure_error: 'Source unavailable.',
      },
    };
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const path = String(input);
      if (path === '/api/plugins/kanban/board?include_archived=true') {
        return Response.json({ columns: [{ tasks: Object.values(publicTasks) }] });
      }
      const taskId = decodeURIComponent(path.split('/').pop() || '');
      const attempts: Record<string, Array<Record<string, unknown>>> = {
        'task-running': [{ id: 6, status: 'failed' }, { id: 7, status: 'running' }],
        'task-done': [{ id: 3, status: 'done', outcome: 'completed', summary: 'Scoped.' }],
        'task-failed': [{ id: 8, status: 'failed', outcome: 'failed', error: 'Provider refused the read.' }],
      };
      return Response.json({
        task: publicTasks[taskId],
        events: taskId === 'task-root' ? [] : [{ kind: 'created', payload: { creator_task_id: 'task-root' } }],
        links: { parents: taskId === 'task-root' ? ['task-running', 'task-parallel'] : [] },
        runs: attempts[taskId] ?? [],
      });
    });

    const view = render(<MagneticTasksTab
      profile="card_magentic"
      label="Magnetic"
      cardTitlesByProfile={{ research: 'Research', signal: 'Analyst', card_magentic: 'Magnetic' }}
    />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    const panel = screen.getByRole('region', { name: 'Magnetic tasks' });
    expect(within(panel).getByText('Latest update')).toBeTruthy();
    expect(within(panel).getByText('Waiting on')).toBeTruthy();
    expect(within(panel).getByText('Waiting on the evidence reader.')).toBeTruthy();
    const row = (id: string) => panel.querySelector(`[data-task-id="${id}"]`) as HTMLLIElement;
    const details = (id: string) => row(id).querySelector('details') as HTMLDetailsElement;
    const expand = (id: string) => fireEvent.click(details(id).querySelector('summary')!);
    expect(panel.querySelector('.react-flow, [data-testid=magnetic-task-layout], canvas')).toBeNull();
    expect(panel.querySelectorAll('[data-task-id]')).toHaveLength(5);
    expect(row('task-running').parentElement?.closest('[data-task-id]')).toBe(row('task-root'));
    expect(row('task-parallel').parentElement?.closest('[data-task-id]')).toBe(row('task-root'));
    expect(within(details('task-running')).getByText('Research')).toBeTruthy();
    expect(within(details('task-parallel')).getByText('Analyst')).toBeTruthy();
    expect(within(details('task-running')).getByText('Running')).toBeTruthy();
    expect(within(details('task-parallel')).getByText('Running')).toBeTruthy();
    expect(within(details('task-failed')).getByText('Failed attempt')).toBeTruthy();
    expect(details('task-root').open).toBe(true);
    expect(details('task-done').open).toBe(false);
    expect(details('task-failed').open).toBe(false);
    expect(within(details('task-root')).getByText('Compare the available evidence before synthesis.')).toBeTruthy();

    expand('task-done');
    expand('task-failed');
    expect(details('task-root').open).toBe(true);
    expect(details('task-done').open).toBe(true);
    expect(details('task-failed').open).toBe(true);
    expect(within(details('task-root')).getByText('Compare the available evidence before synthesis.')).toBeTruthy();
    expect(within(details('task-root')).getByText('Collect evidence, Check the denominator')).toBeTruthy();
    expect(within(details('task-done')).getByText('Scoped.')).toBeTruthy();
    expect(within(details('task-done')).getByText('3')).toBeTruthy();
    expect(within(details('task-failed')).getByText('Source unavailable.')).toBeTruthy();
    expect(within(details('task-failed')).getByText('Provider refused the read.')).toBeTruthy();
    expand('task-root');
    expect(details('task-root').open).toBe(false);
    expect(details('task-done').open).toBe(true);

    expect(fetchMock.mock.calls.map(([path]) => String(path))).toEqual([
      '/api/plugins/kanban/board?include_archived=true',
      '/api/plugins/kanban/tasks/task-root',
      '/api/plugins/kanban/tasks/task-running',
      '/api/plugins/kanban/tasks/task-parallel',
      '/api/plugins/kanban/tasks/task-done',
      '/api/plugins/kanban/tasks/task-failed',
    ]);
    expect(fetchMock.mock.calls[0][1]).toEqual(expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(fetchMock.mock.calls.every(([, init]) => (init?.method ?? 'GET') === 'GET')).toBe(true);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(details('task-done').open).toBe(true);
    expect(panel.querySelectorAll('[data-task-id]')).toHaveLength(5);
    view.unmount();
  });

  it('opens a scoped mission assignment and reads only the exact admitted Hermes session on demand', async () => {
    const mission = { id: 'task-root', title: 'Compare evidence', assignee: 'card_magentic', status: 'running',
      session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
      current_step_key: 'magnetic-orchestration', created_at: 1, current_run_id: 7,
      current_run_started_at: 2, body: 'Check the two existing reports.' };
    const foreign = { ...mission, id: 'task-foreign', title: 'Foreign mission', created_at: 3 };
    hermesHost.request.mockImplementation(async (_profile, operation, parameters) => {
      if (operation === 'session.list') return { sessions: [{ id: 'magnetic-session' }] };
      const frame = { session_id: 'exact-attempt-session', replay_epoch: 'epoch-1' };
      return { replay_epoch: 'epoch-1', latest_seq: 3, events: parameters.replay_epoch ? [
        { ...frame, seq: 1, type: 'message.delta', payload: { text: 'Reading the ', offset: 0 } },
        { ...frame, seq: 2, type: 'message.delta', payload: { text: 'existing reports.', offset: 12 } },
        { ...frame, seq: 3, type: 'tool.start', payload: { name: 'message_agent',
          args: { target: 'analyst', message: 'Compare the two reports.' } } },
      ] : [] };
    });
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.startsWith('/api/thinkgraph/card-missions?')) return Response.json({
        projectId: 'project-a', cardId: 'card_magentic', rootIds: ['task-root'],
      });
      if (url.includes('/board?')) return Response.json({ columns: [{ tasks: [mission, foreign] }] });
      if (url.endsWith('/task-root')) return Response.json({ task: mission,
        events: [{ kind: 'owner_admitted', run_id: 7, payload: { session_id: 'exact-attempt-session' } }],
        runs: [{ id: 7, profile: 'card_magentic', status: 'running' }],
      });
      throw new Error(url);
    });
    render(<MagneticTasksTab profile="card_magentic" label="Magnetic" cardTitlesByProfile={{ card_magentic: 'Magnetic', analyst: 'Analyst' }}
      scope={{ projectId: 'project-a', cardId: 'card_magentic' }} />);
    expect(await screen.findByText('Check the two existing reports.')).toBeTruthy();
    expect(screen.queryByText('Foreign mission')).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/task-foreign'))).toBe(false);
    expect(hermesHost.request.mock.calls.every(([, method]) => method === 'session.list')).toBe(true);
    fireEvent.click(screen.getByText('Activity', { selector: 'summary' }));
    expect(await screen.findByText('Reading the existing reports.')).toBeTruthy();
    expect(screen.getByText('From @Magnetic to @Analyst')).toBeTruthy();
    expect(hermesHost.request).toHaveBeenCalledWith('card_magentic', 'session.events.since', {
      session_id: 'exact-attempt-session', last_sequence: 0, replay_epoch: 'epoch-1',
    }, 8000);
    expect(hermesHost.request.mock.calls.every(([, method]) => ['session.list', 'session.events.since'].includes(method))).toBe(true);
    expect(fetchMock.mock.calls.every(([, init]) => (init?.method ?? 'GET') === 'GET')).toBe(true);
  });

  it('shows a calm empty state when Magnetic has no current run', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
      columns: [],
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    const view = render(<MagneticTasksTab
      profile="card_magentic"
      cardTitlesByProfile={{ card_magentic: 'Magnetic' }}
    />);
    await waitFor(() => expect(screen.getByText('Idle')).toBeTruthy());
    view.unmount();
  });

  it('shows completed Team synthesis from its durable Bot Chat without a live session snapshot', async () => {
    hermesHost.request.mockResolvedValue({ sessions: [{ id: 'team-original', resolved_id: 'team-bot-chat' }] });
    const task = {
      id: 'team-root', title: 'AutoTeam assignment', assignee: 'team', status: 'done',
      session_id: 'team-bot-chat', workflow_template_id: 'auto-team-v1', current_step_key: 'synthesis',
      created_at: 100,
    };
    hermesHost.fetchJSON.mockImplementation(async (path: string) => (
      path === '/api/plugins/kanban/board?include_archived=true'
        ? { columns: [{ tasks: [task, { ...task, id: 'different-session', session_id: 'worker-session', created_at: 200 }] }] }
        : { task, events: [], runs: [{ id: 23, status: 'done', summary: 'Same-root synthesis.' }] }
    ));
    render(<MagneticTasksTab profile="team" cardTitlesByProfile={{ team: 'Team' }} />);
    await waitFor(() => expect(screen.getByText('completed')).toBeTruthy());
    expect(screen.getByText('AutoTeam assignment')).toBeTruthy();
    expect(hermesHost.request).toHaveBeenCalledExactlyOnceWith('team', 'session.list', {
      profile: 'team', title: 'Bot Chat', limit: 10, include_hidden: true,
    }, 8_000);
    expect(hermesHost.fetchJSON.mock.calls.map(([path]) => path)).toEqual([
      '/api/plugins/kanban/board?include_archived=true', '/api/plugins/kanban/tasks/team-root',
    ]);
  });

  it('shows Unavailable when the Bot Chat identity lookup fails', async () => {
    hermesHost.request.mockRejectedValue(new Error('Hermes connection closed'));
    render(<MagneticTasksTab profile="team" cardTitlesByProfile={{ team: 'Team' }} />);
    await waitFor(() => expect(screen.getByText('Unavailable').getAttribute('title')).toBe('Hermes connection closed'));
  });

  it('bounds a stalled status read', async () => {
    vi.useFakeTimers();
    vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
    }));
    const view = render(<MagneticTasksTab
      profile="card_magentic"
      cardTitlesByProfile={{ card_magentic: 'Magnetic' }}
    />);
    expect(screen.getByText('Loading…')).toBeTruthy();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(8_000);
    });
    expect(screen.getByText('Unavailable').getAttribute('title')).toBe('timeout');
    view.unmount();
    vi.useRealTimers();
  });

  it('reads task diagnostics, run history details and the allowed Magnetic roster', () => {
    const task = {
      id: 't_00000001', title: 'Worker', assignee: 'worker', status: 'running',
      session_id: 'magnetic-session', allowed_assignees: ['card_magentic', 'worker'],
    };
    const result = readKanbanTaskgraphStatus(
      { columns: [{ tasks: [{
        id: 't_00000000', title: 'Root', assignee: 'card_magentic', status: 'blocked',
        session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
        current_step_key: 'magnetic-orchestration', created_at: 1,
      }, task] }] },
      [{
        task: task as unknown as Record<string, unknown>,
        events: [{ kind: 'created', payload: { creator_task_id: 't_00000000' } }],
        links: { parents: [] },
        runs: [{ id: 7, status: 'running', summary: 'Waiting for the next receipt.' }],
        comments: [],
      }],
      'card_magentic', 'magnetic-session',
    );
    // The root task detail is required for a complete mission read.
    expect(result).toBeNull();

    const full = readKanbanTaskgraphStatus(
      { columns: [{ tasks: [{
        id: 't_00000000', title: 'Root', assignee: 'card_magentic', status: 'blocked',
        session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
        current_step_key: 'magnetic-orchestration', created_at: 1,
      }, task] }] },
      [
        {
          task: {
            id: 't_00000000', title: 'Root', assignee: 'card_magentic', status: 'blocked',
            session_id: 'magnetic-session', workflow_template_id: 'liquidaity-magnetic-v1',
            current_step_key: 'magnetic-orchestration', created_at: 1,
          },
          events: [], links: { parents: [] }, runs: [], comments: [],
        },
        {
          task: {
            ...task,
            diagnostics: [{ kind: 'stalled', severity: 'warning', title: 'Stalled worker', detail: 'No heartbeat.' }],
          },
          events: [{ kind: 'created', payload: { creator_task_id: 't_00000000' } }],
          links: { parents: [] },
          runs: [{ id: 7, status: 'running', summary: 'Waiting for the next receipt.' }],
          comments: [],
        },
      ],
      'card_magentic', 'magnetic-session',
    );
    const worker = full?.tasks.find(item => item.taskId === 't_00000001');
    expect(worker).toMatchObject({
      allowedAssignees: ['card_magentic', 'worker'],
      diagnostics: [{ kind: 'stalled', severity: 'warning', title: 'Stalled worker', detail: 'No heartbeat.' }],
      attempts: [{ runId: 7, status: 'running', summary: 'Waiting for the next receipt.' }],
    });
  });

  it('shows applicable task recovery actions and routes them through Hermes Kanban handlers', async () => {
    const tasks = [
      makeTask({ taskId: 'root-1', title: 'Synthesize', status: 'blocked', assignee: 'card_magentic',
        allowedAssignees: ['card_magentic', 'worker', 'analyst'] }),
      makeTask({ taskId: 'running-1', title: 'Running child', status: 'running', assignee: 'worker',
        creatorId: 'root-1', allowedAssignees: ['worker', 'analyst'] }),
      makeTask({ taskId: 'blocked-1', title: 'Blocked child', status: 'blocked', assignee: 'worker',
        creatorId: 'root-1' }),
      makeTask({ taskId: 'todo-1', title: 'Todo child', status: 'todo', assignee: 'worker', creatorId: 'root-1' }),
      makeTask({ taskId: 'done-1', title: 'Completed child', status: 'done', assignee: 'worker', creatorId: 'root-1' }),
    ];
    const run = { rootTaskId: 'root-1', state: 'blocked', tasks };
    const refresh = vi.fn(async () => run);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    hermesHost.fetchJSON.mockImplementation(async (path: string, init?: RequestInit) => {
      if (path.endsWith('/reclaim') || path.endsWith('/promote') || path.endsWith('/reassign')) return { ok: true };
      if (path === '/api/plugins/kanban/tasks/blocked-1' && init?.method === 'PATCH') return { ok: true };
      throw new Error(`unexpected ${init?.method || 'GET'} ${path}`);
    });
    render(<TaskgraphInspector status={{ run, roots: [], loading: false, error: null, refresh }} showRecoveryControls
      label="Magnetic" cardTitlesByProfile={{ card_magentic: 'Magnetic', worker: 'Worker', analyst: 'Analyst' }} />);
    const panel = screen.getByRole('region', { name: 'Magnetic tasks' });
    const detailsOf = (id: string) => {
      const row = panel.querySelector(`[data-task-id="${id}"]`) as HTMLLIElement;
      const details = row?.querySelector('details') as HTMLDetailsElement;
      if (details && !details.open) fireEvent.click(details.querySelector('summary')!);
      return details;
    };
    const running = detailsOf('running-1');
    const blocked = detailsOf('blocked-1');
    const todo = detailsOf('todo-1');
    const done = detailsOf('done-1');
    expect(within(running).getByRole('button', { name: 'Reclaim' })).toBeTruthy();
    expect(within(running).queryByRole('button', { name: 'Unblock' })).toBeNull();
    expect(within(blocked).getByRole('button', { name: 'Unblock' })).toBeTruthy();
    expect(within(blocked).getByRole('button', { name: 'Promote' })).toBeTruthy();
    expect(within(todo).getByRole('button', { name: 'Promote' })).toBeTruthy();
    expect(within(done).queryByRole('button', { name: 'Reclaim' })).toBeNull();
    expect(within(detailsOf('root-1')).queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('button', { name: /force running/i })).toBeNull();

    fireEvent.click(within(running).getByRole('button', { name: 'Reclaim' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/tasks/running-1/reclaim',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ reason: 'Agent Manager Inspector' }) }),
    ));
    fireEvent.click(within(blocked).getByRole('button', { name: 'Unblock' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/tasks/blocked-1',
      expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ status: 'ready' }) }),
    ));
    fireEvent.click(within(todo).getByRole('button', { name: 'Promote' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/tasks/todo-1/promote',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ reason: 'Agent Manager Inspector' }) }),
    ));
    fireEvent.change(within(blocked).getByRole('combobox'), { target: { value: 'analyst' } });
    fireEvent.click(within(blocked).getByRole('button', { name: 'Reassign' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/tasks/blocked-1/reassign',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({
        profile: 'analyst', reclaim_first: false, reason: 'Agent Manager Inspector',
      }) }),
    ));
    expect(refresh).toHaveBeenCalled();
  });

  it('loads scoped active workers and routes run inspection, termination, dispatcher nudge and repair', async () => {
    const tasks = [
      makeTask({ taskId: 't_00000000', title: 'Root', status: 'blocked', assignee: 'card_magentic' }),
      makeTask({ taskId: 't_00000001', title: 'Running worker', status: 'running', assignee: 'worker',
        creatorId: 't_00000000' }),
    ];
    const run = { rootTaskId: 't_00000000', state: 'running', tasks };
    const refresh = vi.fn(async () => run);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    hermesHost.fetchJSON.mockImplementation(async (path: string, init?: RequestInit) => {
      if (path === '/api/plugins/kanban/workers/active') return {
        workers: [
          { run_id: 7, task_id: 't_00000001', task_title: 'Running worker', task_assignee: 'worker',
            profile: 'worker', worker_pid: 42 },
          { run_id: 8, task_id: 't_99999999', task_title: 'Foreign mission worker', profile: 'other', worker_pid: 43 },
        ],
        count: 2,
      };
      if (path === '/api/plugins/kanban/runs/7/inspect') return {
        alive: true, pid: 42, status: 'running', num_threads: 2,
        memory_rss_bytes: 10 * 1024 * 1024, cpu_percent: 1.2,
      };
      if (path === '/api/plugins/kanban/runs/7/terminate' && init?.method === 'POST') return { ok: true };
      if (path === '/api/plugins/kanban/dispatch?max=8' && init?.method === 'POST') return {
        spawned: [['t_00000001', 'worker', 'C:\\private-workspace']], reclaimed: 0, promoted: 0,
      };
      if (path === '/api/plugins/kanban/repair' && init?.method === 'POST') return {
        ok: true, status: 'repaired', reindexed: ['idx_runs_task'],
      };
      throw new Error(`unexpected ${init?.method || 'GET'} ${path}`);
    });
    render(<TaskgraphInspector status={{ run, roots: [], loading: false, error: null, refresh }} showRecoveryControls
      label="Magnetic" cardTitlesByProfile={{ card_magentic: 'Magnetic', worker: 'Worker' }} />);
    const recovery = screen.getByTestId('magnetic-kanban-recovery');
    await waitFor(() => expect(within(recovery).getByText('Running worker')).toBeTruthy());
    expect(screen.queryByText('Foreign mission worker')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Inspect' }));
    await waitFor(() => expect(screen.getByText(/1\.2% CPU/)).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Terminate run' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/runs/7/terminate',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ reason: 'Agent Manager Inspector' }) }),
    ));
    fireEvent.click(screen.getByRole('button', { name: 'Nudge dispatcher' }));
    await waitFor(() => expect(hermesHost.fetchJSON).toHaveBeenCalledWith(
      '/api/plugins/kanban/dispatch?max=8', expect.objectContaining({ method: 'POST' }),
    ));
    const receipt = await screen.findByText(/Dispatcher pass: 1 started · 0 reclaimed · 0 promoted\./);
    expect(receipt.textContent).not.toContain('private-workspace');
    fireEvent.click(screen.getByRole('button', { name: 'Repair board' }));
    await waitFor(() => expect(screen.getByText('Board indexes repaired: idx_runs_task.')).toBeTruthy());
    expect(screen.queryByRole('button', { name: /force running/i })).toBeNull();
  });
});
