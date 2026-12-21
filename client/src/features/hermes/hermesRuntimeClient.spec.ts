// Entity: Saved Cards
// Relationship: Verifies that Card activity reads only active sessions and the subagent roster on connection and activity events.

import { beforeEach, describe, expect, it, vi } from 'vitest';

const host = vi.hoisted(() => ({
  handlers: new Map<string, () => void>(),
  onEvent: vi.fn(),
  state: 'open',
  onState: vi.fn(),
  connect: vi.fn(),
  request: vi.fn(),
}));

vi.mock('./hermesHost', () => ({
  hermesRequest: host.request,
  hermesProfileClient: () => ({
    get connectionState() { return host.state; },
    on: host.onEvent,
    onState: host.onState,
  }),
  hermesGateway: host.connect,
}));

import {
  readHermesRuntimeSnapshot,
  subscribeHermesRuntime,
} from './hermesRuntimeClient';

describe('Hermes Card runtime projection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    host.handlers.clear();
    host.state = 'open';
    host.onState.mockImplementation(handler => {
      handler(host.state);
      return vi.fn();
    });
    host.onEvent.mockImplementation((
      eventName: string,
      handler: () => void,
    ) => {
      host.handlers.set(eventName, handler);
      return vi.fn();
    });
    host.request.mockImplementation(async (_profile: string, method: string) => {
      if (method === 'session.active_list') {
        return {
          sessions: [
            {
              current: true,
              id: 'session-main',
              last_active: 200,
              message_count: 4,
              model: 'gpt-6.1-sol',
              preview: 'working',
              session_key: 'session-main',
              started_at: 100,
              status: 'streaming',
              title: 'Trading',
            },
            {
              current: false,
              id: 'session-old',
              last_active: 50,
              message_count: 2,
              model: 'gpt-6-luna',
              preview: 'idle',
              session_key: 'session-old',
              started_at: 10,
              status: 'idle',
              title: 'Old',
            },
          ],
        };
      }
      if (method === 'subagent.roster') {
        return { sessions: [{ session_id: 'session-main', subagents: 2, background: 0 }] };
      }
      throw new Error(`Unexpected method: ${method}`);
    });
  });

  it('derives activity and live counts without requesting per-session details', async () => {
    await expect(readHermesRuntimeSnapshot('main')).resolves.toEqual({
      available: true,
      running: true,
      streamingSessionIds: ['session-main'],
      executingSessionIds: ['session-main'],
      activeModelCount: 3,
      activeSubagentCount: 2,
    });
    expect(host.request.mock.calls).toEqual([
      ['main', 'session.active_list', { profile: 'main' }, 15_000],
      ['main', 'subagent.roster', { profile: 'main' }, 15_000],
    ]);
  });

  it('preserves active workers with no visible root and never resumes a session', async () => {
    host.request.mockResolvedValueOnce({ sessions: [] });
    await expect(readHermesRuntimeSnapshot('main')).resolves.toEqual({
      available: true, running: true, streamingSessionIds: [], executingSessionIds: [],
      activeModelCount: 2, activeSubagentCount: 2,
    });
    expect(host.request.mock.calls.map(([, method]) => method)).toEqual([
      'session.active_list', 'subagent.roster',
    ]);
  });

  it.each([['starting', 'queued'], ['resuming', 'resuming'], ['waiting', 'input']])(
    'never counts %s as a running model', async (status, waiting) => {
      host.request.mockResolvedValueOnce({sessions:[{ id:'blocked', status }]})
        .mockResolvedValueOnce({sessions:[]});
      expect(await readHermesRuntimeSnapshot('main')).toMatchObject({
        available:true, running:false, activeModelCount:0, executingSessionIds:[], waiting,
      });
    },
  );

  it('keeps the subagent count unknown when the roster is unavailable', async () => {
    const request = host.request.getMockImplementation()!;
    host.request.mockImplementation((profile: string, method: string) => method === 'subagent.roster'
      ? Promise.reject(new Error('unavailable')) : request(profile, method));
    await expect(readHermesRuntimeSnapshot('main')).resolves.toMatchObject({
      running: true, activeSubagentCount: null,
    });
  });

  it('recovers missed activity after initial failure and reconnect without a new message', async () => {
    vi.useFakeTimers();
    try {
      host.state = 'idle';
      host.connect.mockRejectedValueOnce(new Error('offline'));
      const receive = vi.fn();
      const stop = await subscribeHermesRuntime('main', receive);
      const change = host.onState.mock.calls[0][0];
      expect(receive).toHaveBeenLastCalledWith(expect.objectContaining({ available: false }));
      change(host.state = 'open');
      await vi.runAllTimersAsync();
      expect(receive).toHaveBeenLastCalledWith(expect.objectContaining({ running: true }));
      change(host.state = 'closed');
      expect(receive).toHaveBeenLastCalledWith(expect.objectContaining({ available: false, running: false }));
      host.request.mockResolvedValue({ sessions: [] });
      change(host.state = 'open');
      await vi.runAllTimersAsync();
      expect(receive).toHaveBeenLastCalledWith(expect.objectContaining({ available: true, running: false }));
      stop();
      expect(host.onState.mock.results[0].value).toHaveBeenCalledOnce();
    } finally {
      vi.useRealTimers();
    }
  });

  it('refreshes from Hermes events instead of polling or maintaining another ledger', async () => {
    vi.useFakeTimers();
    const onSnapshot = vi.fn();
    const stop = await subscribeHermesRuntime('main', onSnapshot);
    await vi.runAllTimersAsync();
    expect(onSnapshot).toHaveBeenCalledTimes(1);
    expect(host.handlers.has('session.usage')).toBe(false);

    host.handlers.get('message.complete')?.();
    await vi.runAllTimersAsync();
    expect(onSnapshot).toHaveBeenCalledTimes(2);
    expect(host.request.mock.calls.map(([, method]) => method)).toEqual([
      'session.active_list', 'subagent.roster', 'session.active_list', 'subagent.roster',
    ]);
    stop();
    vi.useRealTimers();
  });
});
