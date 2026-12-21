// @vitest-environment jsdom
// Entity: Main Chat
// Relationship: Verifies native Bot Chat request/event mapping and Hermes-history author projection against a mocked generated Gateway client.

import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const host = vi.hoisted(() => ({
  handlers: new Map<string, (event: any) => void>(),
  recipientHandlers: new Map<string, Set<(event: any) => void>>(),
  recipientProfile: '',
  recipientState: 'open',
  recipientStateHandlers: new Set<(state: string) => void>(),
  stateHandlers: new Set<(state: string) => void>(),
  requestHandler: null as null | ((request: any) => boolean | void),
  request: vi.fn(),
}));

vi.mock('./hermesHost', () => ({
  hermesGateway: async (profile: string) => {
    return {
      get connectionState() { return profile === host.recipientProfile ? host.recipientState : 'open'; },
      on: (name: string, handler: (event: any) => void) => {
        if (profile === host.recipientProfile) {
          const handlers = host.recipientHandlers.get(name) ?? new Set();
          handlers.add(handler);
          host.recipientHandlers.set(name, handlers);
          return () => handlers.delete(handler);
        }
        host.handlers.set(name, handler);
        return () => host.handlers.delete(name);
      },
      onRequest: (handler: (request: any) => boolean | void) => {
        host.requestHandler = handler;
        return () => { if (host.requestHandler === handler) host.requestHandler = null; };
      },
      onState: (handler: (state: string) => void) => {
        const handlers = profile === host.recipientProfile ? host.recipientStateHandlers : host.stateHandlers;
        handlers.add(handler);
        handler('open');
        return () => handlers.delete(handler);
      },
      request: host.request,
    };
  },
}));

import useHermesMainChat, { HERMES_MAIN_SESSION_TITLE } from './useHermesMainChat';

const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe('Hermes Main chat binding', () => {
  beforeEach(() => {
    host.handlers.clear();
    host.recipientHandlers.clear();
    host.recipientProfile = '';
    host.recipientState = 'open';
    host.recipientStateHandlers.clear();
    host.stateHandlers.clear();
    host.requestHandler = null;
    host.request.mockReset();
  });

  it('keeps a blocked queue distinct from a running execution and resumes only on native confirmation', async () => {
    const ref = {profile_id:'main', session_id:'attached'};
    const old = {ref, admission_id:'old', sequence:1, status:'unknown', execution_generation:7, text:'First'};
    const next = {ref, admission_id:'next', sequence:2, status:'queued', execution_generation:null, text:'Next'};
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return {sessions:[{id:'attached'}]};
      if (method === 'session.resume') return {session_id:'attached',messages:[],running:false,pending:[old],execution_generation:7};
      if (method === 'prompt.submit') return next;
      throw new Error('Unexpected read ' + method);
    });
    const {result} = renderHook(() => useHermesMainChat('isolated-chat-fixture','main','Main'));
    await waitFor(() => expect(result.current.activity.queue?.pending).toHaveLength(1));
    await act(async () => { await result.current.send('Next'); });
    act(() => host.handlers.get('session.info')?.({session_id:'attached',payload:{
      execution_generation:7, running:false, pending:[old,next],
    }}));
    expect(result.current.activity.queue?.pending.map(p=>p.status)).toEqual(['unknown','queued']);
    expect(result.current.busy).toBe(false);
    act(() => host.handlers.get('session.info')?.({session_id:'another',payload:{
      execution_generation:8, running:true, pending:[],
    }}));
    expect(result.current.busy).toBe(false);
    act(() => host.handlers.get('session.info')?.({session_id:'attached',payload:{
      execution_generation:8, running:true, pending:[{...next, status:'started', execution_generation:8}],
    }}));
    expect(result.current.busy).toBe(true);
    act(() => host.stateHandlers.forEach(h=>h('closed')));
    expect(result.current.busy).toBe(false);
    expect(result.current.activity.phase).toBe('disconnected');
    expect(host.request.mock.calls.filter(([m])=>m==='prompt.submit')).toHaveLength(1);
  });

  it('submits literal punctuation and entity-like pasted text unchanged at the Hermes boundary', async () => {
    const pasted = "KnowGraph's report says 'keep it literal'; &amp; stays text, and &#39; is not rewritten.";
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'isolated-main-session' }] };
      if (method === 'session.resume') return { session_id: 'isolated-main-session', messages: [], running: false };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-chat-fixture', 'main', 'Main'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send(pasted)).toBe(true); });
    expect(host.request).toHaveBeenCalledWith('prompt.submit', expect.objectContaining({
      profile: 'main', session_id: 'isolated-main-session', text: pasted,
    }));
    expect(result.current.messages.at(-1)?.text).toBe(pasted);
  });

  it('queues literal direct messages independently and preserves their replies across a history refresh', async () => {
    host.recipientProfile = 'knowgraph';
    const publicHistory = [
      { role: 'user', text: 'What ASTS evidence should we check?', timestamp: 1 },
      { role: 'assistant', text: 'Start with issuer filings.', timestamp: 2 },
    ];
    let submitted = 0;
    const completed = new Set<string>();
    const ref = { profile_id: 'knowgraph', session_id: 'knowgraph-canonical' };
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return {
        sessions: [{ id: params.profile === 'main' ? 'main-canonical' : ref.session_id }],
      };
      if (method === 'session.resume') return {
        session_id: params.session_id, subscription_id: 'subscription', running: false,
        messages: params.profile === 'main' ? publicHistory : [{ role: 'assistant', text: 'Private older reply.' }],
      };
      if (method === 'prompt.submit') return {
        admission_id: `knowgraph-delivery-${++submitted}`, ref, status: 'queued', execution_generation: null,
      };
      if (method === 'prompt.receipt') {
        const id = String(params.admission_id);
        const done = completed.has(id);
        return { admission_id: id, ref, status: done ? 'terminal' : 'started', outcome: done ? 'completed' : null,
          execution_generation: 2, result: done ? { final_response: `Reply to ${id}`, messages: [{ content: 'Private history.' }] } : null };
      }
      if (method === 'session.detach') return { detached: true };
      if (method === 'session.history') return { messages: publicHistory };
      throw new Error('Unexpected method ' + method);
    });
    const roster = [{ address: 'KnowGraph', title: 'KnowGraph', profile: 'knowgraph' }];
    const literal = '@KnowGraph Which evidence tools can you use?';
    const followUp = '@KnowGraph What sources are available?';
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', roster));
    await waitFor(() => expect(result.current.messages).toHaveLength(2));
    await act(async () => { expect(await result.current.send(literal)).toBe(true); });
    expect(result.current.messages.at(-1)?.text).toBe(literal);
    expect(result.current.busy).toBe(true);
    expect(host.request).toHaveBeenCalledWith('session.resume', {
      session_id: ref.session_id, profile: 'knowgraph', source: 'gui', omit_messages: true,
    });
    expect(host.request).toHaveBeenCalledWith('prompt.submit', expect.objectContaining({
      text: literal, profile: 'knowgraph', session_id: ref.session_id, queued: true,
    }));
    await act(async () => { expect(await result.current.send(followUp)).toBe(true); });
    const submits = host.request.mock.calls.filter(([method]) => method === 'prompt.submit');
    expect(submits).toHaveLength(2);
    expect(submits.map(([, params]) => params.text)).toEqual([literal, followUp]);
    expect(submits.every(([, params]) => !('api_text' in params))).toBe(true);
    const notifyComplete = (admissionId: string) => {
      for (const handler of host.recipientHandlers.get('message.complete') ?? []) {
        handler({ session_id: ref.session_id, admission_id: admissionId });
      }
    };
    await act(async () => {
      completed.add('knowgraph-delivery-2');
      notifyComplete('unrelated');
      notifyComplete('knowgraph-delivery-2');
    });
    expect(result.current.busy).toBe(true);
    expect(result.current.messages.at(-1)?.text).toBe('Reply to knowgraph-delivery-2');
    await act(async () => {
      completed.add('knowgraph-delivery-1');
      notifyComplete('knowgraph-delivery-1');
    });
    await waitFor(() => expect(result.current.busy).toBe(false));
    expect(result.current.error).toBeNull();
    await act(async () => {
      host.handlers.get('message.complete')?.({ session_id: 'main-canonical', payload: { status: 'complete' } });
    });
    expect(result.current.messages.map(({ text, speaker }) => [text, speaker])).toEqual([
      ['What ASTS evidence should we check?', 'You'], ['Start with issuer filings.', 'Main'],
      [literal, 'You'], ['Reply to knowgraph-delivery-1', 'KnowGraph'],
      [followUp, 'You'], ['Reply to knowgraph-delivery-2', 'KnowGraph'],
    ]);
    expect(host.request.mock.calls.filter(([method, params]) => method === 'session.history' && params.profile !== 'main')).toHaveLength(0);
    await act(async () => { expect(await result.current.send('Explain order slippage.')).toBe(true); });
    expect(host.request).toHaveBeenLastCalledWith('prompt.submit', expect.objectContaining({
      profile: 'main', session_id: 'main-canonical', text: 'Explain order slippage.',
    }));
    expect(result.current.messages.at(-1)?.text).toBe('Explain order slippage.');
  });

  it.each(['completed', 'pending', 'failed', 'cancelled'] as const)('reconnects a %s directed admission without another submission', async (scenario) => {
    host.recipientProfile = 'knowgraph';
    const ref = { profile_id: 'knowgraph', session_id: 'knowgraph-canonical' };
    const admissionId = 'accepted-knowgraph-message';
    let outcome: string | null = null;
    let rejectOldReceipt: ((error: Error) => void) | undefined;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return {
        sessions: [{ id: params.profile === 'main' ? 'main-canonical' : ref.session_id }],
      };
      if (method === 'session.resume') return { session_id: params.session_id, messages: [] };
      if (method === 'prompt.submit') return { admission_id: admissionId, ref, status: 'queued', execution_generation: null };
      if (method === 'prompt.cancel') {
        outcome = 'cancelled';
        return { admission_id: admissionId, ref, status: 'terminal', outcome };
      }
      if (method === 'prompt.receipt') {
        if (scenario === 'completed' && !outcome) return new Promise((_resolve, reject) => { rejectOldReceipt = reject; });
        return {
          admission_id: admissionId, ref, status: outcome ? 'terminal' : 'started',
          outcome, execution_generation: 1,
          result: outcome === 'completed' ? { final_response: 'I found the saved source.' } : null,
        };
      }
      throw new Error('Unexpected method ' + method);
    });
    const roster = [{ address: 'KnowGraph', title: 'KnowGraph', profile: 'knowgraph' }];
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', roster));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('@KnowGraph Read the saved source.')).toBe(true); });
    expect(result.current.busy).toBe(true);

    const socketState = (state: string) => act(() => {
      host.recipientState = state;
      for (const handler of host.recipientStateHandlers) handler(state);
    });
    socketState('closed');
    expect(result.current.error).toContain('Waiting to confirm the original message.');
    if (scenario === 'pending') act(() => result.current.stop());
    if (scenario === 'completed' || scenario === 'failed') outcome = scenario;
    socketState('open');
    if (scenario === 'completed') {
      expect(rejectOldReceipt).toBeDefined();
      await act(async () => { rejectOldReceipt?.(new Error('Old socket disconnected')); });
    }

    if (scenario === 'pending' || scenario === 'cancelled') {
      await waitFor(() => expect(host.request.mock.calls.filter(([method, params]) =>
        method === 'session.resume' && params.profile === 'knowgraph',
      )).toHaveLength(2));
      expect(result.current.busy).toBe(true);
      expect(result.current.error).toBeNull();
      if (scenario === 'cancelled') act(() => result.current.stop());
    }
    if (scenario !== 'pending') await waitFor(() => expect(result.current.busy).toBe(false));
    if (scenario === 'completed') {
      expect(result.current.messages.at(-1)).toMatchObject({ text: 'I found the saved source.', speaker: 'KnowGraph' });
      expect(result.current.error).toBeNull();
    } else {
      expect(result.current.messages.at(-1)?.speaker).toBe('You');
      if (scenario !== 'pending') expect(result.current.error).toContain('(' + scenario + ')');
    }
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.cancel')).toEqual(scenario === 'cancelled'
      ? [['prompt.cancel', { session_id: ref.session_id, admission_id: admissionId }]] : []);
    expect(host.request).toHaveBeenCalledWith('prompt.receipt', {
      session_id: ref.session_id, admission_id: admissionId, include_result: true,
    });
  });

  it.each([
    ['explicit address', [
      { role: 'user', text: '@KnowGraph Check the issuer filings.' },
      { role: 'assistant', text: 'I have asked KnowGraph.' },
    ]],
    ['message_agent tool call', [
      { role: 'user', text: 'Ask a specialist to check the filings.' },
      { role: 'tool', name: 'message_agent', text: 'queued' },
      { role: 'assistant', text: 'I have asked KnowGraph.' },
    ]],
    ['automation completion', [
      { role: 'user', text: 'Check the issuer filings.' },
      { role: 'user', display_kind: 'process_complete', text: 'KnowGraph finished.' },
      { role: 'assistant', text: 'KnowGraph finished through the earlier handoff.' },
    ]],
  ])('omits context for a directed voice message after %s', async (_kind, recent) => {
    host.recipientProfile = 'knowgraph';
    const ref = { profile_id: 'knowgraph', session_id: 'knowgraph-canonical' };
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: params.profile === 'main' ? 'main-canonical' : ref.session_id }] };
      if (method === 'session.resume') return {
        session_id: params.session_id, running: false,
        messages: params.profile === 'main' ? [
          { role: 'user', text: 'What is a filing?' },
          { role: 'assistant', text: 'An older public exchange.' },
          ...recent,
        ] : [],
      };
      if (method === 'voice.record') return { status: 'recording' };
      if (method === 'prompt.submit') return {
        admission_id: 'voice-delivery', ref, status: 'queued', execution_generation: null,
      };
      if (method === 'prompt.receipt') return {
        admission_id: 'voice-delivery', ref, status: 'terminal', outcome: 'completed',
        result: { final_response: 'I can inspect the saved source.' },
      };
      throw new Error('Unexpected method ' + method);
    });
    const roster = [{ address: 'KnowGraph', title: 'KnowGraph', profile: 'knowgraph' }];
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', roster));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.startVoice('@KnowGraph', {})).toBe(true); });
    await act(async () => {
      host.handlers.get('voice.transcript')?.({
        session_id: 'main-canonical', payload: { text: 'Explain your evidence tools.' },
      });
    });
    await waitFor(() => expect(result.current.messages.at(-1)?.speaker).toBe('KnowGraph'));
    const submits = host.request.mock.calls.filter(([method]) => method === 'prompt.submit');
    expect(submits).toHaveLength(1);
    expect(submits[0][1]).toMatchObject({
      text: '@KnowGraph\nExplain your evidence tools.', voice_turn: true,
      profile: 'knowgraph', session_id: ref.session_id,
    });
    expect(submits[0][1]).not.toHaveProperty('api_text');
  });

  it('releases the unsent draft on Stop and detaches a late connection without submitting', async () => {
    host.recipientProfile = 'trading';
    const opening = deferred<unknown>();
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: params.profile + '-chat' }] };
      if (method === 'session.resume') return params.profile === 'trading'
        ? opening.promise : { session_id: 'main-chat', messages: [] };
      if (method === 'session.detach') return { detached: true };
      if (method === 'prompt.submit') return { status: 'started', admission_id: 'next' };
      throw new Error('Unexpected method ' + method);
    });
    const roster = [{ address: 'Trader', title: 'Trader', profile: 'trading' }];
    const { result } = renderHook(() => useHermesMainChat('isolated-project', 'main', 'Main', roster));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    let sent!: Promise<boolean>;
    await act(async () => { sent = result.current.send('@Trader Discuss slippage.'); });
    await waitFor(() => expect(host.request).toHaveBeenCalledWith('session.resume',
      expect.objectContaining({ session_id: 'trading-chat', omit_messages: true })));
    await act(async () => { result.current.stop(); expect(await sent).toBe(false); });
    expect(result.current.busy).toBe(false);
    await act(async () => {
      opening.resolve({ session_id: 'trading-chat', subscription_id: 'late', messages: [] });
    });
    expect(host.request).toHaveBeenCalledWith('session.detach', { session_id: 'trading-chat', subscription_id: 'late' });
    expect(host.request.mock.calls.some(([method]) => method === 'prompt.submit')).toBe(false);
    await act(async () => { expect(await result.current.send('What changed?')).toBe(true); });
    expect(result.current.messages.map(row => row.text)).toEqual(['What changed?']);
  });

  it('leaves the draft unsent when a Card address is unavailable', async () => {
    host.request.mockResolvedValue({ sessions: [] });
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', []));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('@Unavailable Explain your tools.')).toBe(false); });
    expect(result.current.error).toMatch(/unavailable/);
    expect(host.request.mock.calls.map(([method]) => method)).toEqual(['session.list']);
  });

  it('only reads on open, then creates the native Bot Chat on the first Send', async () => {
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [] };
      if (method === 'session.create') return { session_id: 'main-session', messages: [] };
      if (method === 'image.attach_bytes') return { ok: true };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}: ${JSON.stringify(params)}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    expect(host.request).toHaveBeenCalledWith('session.list', expect.objectContaining({
      profile: 'main',
      title: HERMES_MAIN_SESSION_TITLE,
    }));
    expect(host.request.mock.calls.map(([method]) => method)).toEqual(['session.list']);
    await act(async () => { expect(await result.current.send('   ')).toBe(false); });
    expect(host.request.mock.calls.map(([method]) => method)).toEqual(['session.list']);

    await act(async () => {
      expect(await result.current.send('  @KnowGraph exact text  ', { images: [{
        name: 'chart.png', mediaType: 'image/png', dataUrl: 'data:image/png;base64,AA==', kind: 'user-upload',
      }] })).toBe(true);
    });
    expect(host.request).toHaveBeenCalledWith('session.create', expect.objectContaining({
      profile: 'main',
      title: HERMES_MAIN_SESSION_TITLE,
      request_id: expect.stringMatching(UUID_V4),
      source: 'gui',
      hidden: true,
      follow_profile_config: true,
    }));
    expect(host.request.mock.calls.map(([method]) => method)).toEqual([
      'session.list', 'session.list', 'session.create', 'image.attach_bytes', 'prompt.submit',
    ]);
    expect(host.request).toHaveBeenCalledWith('image.attach_bytes', {
      session_id: 'main-session', profile: 'main', content_base64: 'AA==', filename: 'chart.png',
    });
    expect(host.request).toHaveBeenCalledWith('prompt.submit', {
      session_id: 'main-session',
      profile: 'main',
      submission_id: expect.stringMatching(UUID_V4),
      queued: true,
      text: '  @KnowGraph exact text  ',
    });
  });

  it('reuses a Bot Chat created elsewhere while the empty view was open', async () => {
    let createdElsewhere = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: createdElsewhere ? [{ id: 'bot-created' }] : [] };
      if (method === 'session.resume') return { session_id: 'bot-created', running: false,
        messages: [{ role: 'assistant', text: 'The earlier research.' }] };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'knowgraph', 'KnowGraph'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    createdElsewhere = true;
    await act(async () => { expect(await result.current.send('Explain that finding.')).toBe(true); });
    expect(host.request.mock.calls.map(([method]) => method)).toEqual([
      'session.list', 'session.list', 'session.resume', 'prompt.submit',
    ]);
    expect(result.current.messages.map(message => message.text)).toEqual([
      'The earlier research.', 'Explain that finding.',
    ]);
  });

  it('does not submit into a previous profile when creation finishes after switching Cards', async () => {
    let finishCreate!: (value: unknown) => void;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [] };
      if (method === 'session.create') return new Promise(resolve => { finishCreate = resolve; });
      throw new Error(`Unexpected method ${method}`);
    });
    const { result, rerender } = renderHook(({ profile }) => useHermesMainChat('trading-project', profile), {
      initialProps: { profile: 'main' },
    });
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    let sent!: Promise<boolean>;
    act(() => { sent = result.current.send('Question for Main.'); });
    await waitFor(() => expect(finishCreate).toBeTypeOf('function'));
    rerender({ profile: 'knowgraph' });
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => {
      finishCreate({ session_id: 'old-main', messages: [] });
      expect(await sent).toBe(false);
    });
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toEqual([]);
    expect(result.current.messages).toEqual([]);
    expect(host.request.mock.calls.filter(([method]) => method === 'session.create')).toHaveLength(1);
  });

  it('resumes the same Bot Chat before Send after a Gateway reconnect', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') {
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    act(() => {
      for (const handler of host.stateHandlers) handler('closed');
      for (const handler of host.stateHandlers) handler('open');
    });
    await waitFor(() => expect(host.request).toHaveBeenCalledWith('session.resume', {
      session_id: 'main-session',
      profile: 'main',
      source: 'gui',
      display_projection: true,
    }));

    await act(async () => {
      expect(await result.current.send('literal after reconnect')).toBe(true);
    });
    const methods = host.request.mock.calls.map(([method]) => method);
    expect(methods.lastIndexOf('session.resume')).toBeLessThan(
      methods.lastIndexOf('prompt.submit'),
    );
  });

  it('keeps literal submitted input when reopening Hermes history', async () => {
    const literal = 'Which forecasting models should we compare?';
    let submitted = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', running: false,
        messages: submitted ? [{ role: 'user', text: literal }] : [] };
      if (method === 'prompt.submit') { submitted = true; return { accepted: true }; }
      throw new Error(`Unexpected method ${method}`);
    });
    const first = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(first.result.current.historyLoading).toBe(false));
    await act(async () => { expect(await first.result.current.send(literal)).toBe(true); });
    const request = host.request.mock.calls.find(([method]) => method === 'prompt.submit')![1];
    expect(request.text).toBe(literal);
    expect(request).not.toHaveProperty('api_text');
    expect(first.result.current.messages.map(message => message.text)).toEqual([literal]);
    first.unmount();
    const reopened = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(reopened.result.current.historyLoading).toBe(false));
    expect(reopened.result.current.messages.map(message => message.text)).toEqual([literal]);
  });

  it('keeps Hermes protocol markers out of replies while preserving human and quoted text', async () => {
    const rows = [
      { role: 'user', text: '[SILENT]' },
      { role: 'assistant', text: 'The token [SILENT] suppresses delivery.' },
      { role: 'assistant', text: '[SILENT]', row_id: 1545 },
      { role: 'assistant', text: 'NO_REPLY' },
      { role: 'user', text: '(empty)' },
      { role: 'assistant', text: '(empty)', row_id: 1546 },
      { role: 'assistant', text: 'The literal marker is (empty).' },
    ];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', running: false, messages: rows };
      if (method === 'session.history') return { messages: rows };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    const expected = ['[SILENT]', 'The token [SILENT] suppresses delivery.', '(empty)', 'The literal marker is (empty).'];
    expect(result.current.messages.map(message => message.text)).toEqual(expected);
    await act(async () => {
      host.handlers.get('message.start')!({ session_id: 'existing', payload: {} });
      host.handlers.get('message.complete')!({ session_id: 'existing', payload: { text: '[SILENT]', status: 'complete' } });
    });
    expect(result.current.messages.map(message => message.text)).toEqual(expected);
    expect(result.current.busy).toBe(false);
    expect(result.current.error).toBeNull();
    await act(async () => {
      host.handlers.get('message.start')!({ session_id: 'existing', payload: {} });
      host.handlers.get('message.delta')!({ session_id: 'existing', payload: { text: '(empty)' } });
    });
    expect(result.current.messages.map(message => message.text)).toEqual(expected);
    await act(async () => {
      host.handlers.get('message.complete')!({ session_id: 'existing', payload: { text: '(empty)', status: 'complete' } });
    });
    expect(result.current.messages.map(message => message.text)).toEqual(expected);
    expect(result.current.busy).toBe(false);
    expect(result.current.error).toBe('Hermes finished the turn without a visible reply.');
    expect(rows).toHaveLength(7);
    expect(host.request.mock.calls.every(([method]) => ['session.list', 'session.resume', 'session.history'].includes(method))).toBe(true);
  });

  it('submits repeated literal Main inputs using the native queue', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', messages: [], running: false };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    host.request.mockClear();
    await act(async () => { expect(await result.current.send('  literal question  ')).toBe(true); });
    expect(host.request).toHaveBeenCalledTimes(1);
    expect(host.request).toHaveBeenCalledWith('prompt.submit', {
      session_id: 'existing', profile: 'main', submission_id: expect.stringMatching(UUID_V4), queued: true,
      text: '  literal question  ',
    });
    await act(async () => { expect(await result.current.send('Follow-up while Main is replying.')).toBe(true); });
    expect(host.request).toHaveBeenNthCalledWith(2, 'prompt.submit', {
      session_id: 'existing', profile: 'main', submission_id: expect.stringMatching(UUID_V4), queued: true,
      text: 'Follow-up while Main is replying.',
    });
  });

  it('gives a voice transcript its own Hermes submission identity', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [] };
      if (method === 'session.create') return { session_id: 'main-session', messages: [] };
      if (method === 'voice.record') return { status: 'recording' };
      if (method === 'image.attach_bytes') return { ok: true };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(host.request.mock.calls.map(([method]) => method)).toEqual(['session.list']);

    await act(async () => {
      expect(await result.current.startVoice('typed draft', { images: [{
        name: 'voice-chart.png', mediaType: 'image/png', dataUrl: 'data:image/png;base64,AQ==', kind: 'user-upload',
      }] })).toBe(true);
    });
    act(() => host.handlers.get('voice.transcript')?.({
      type: 'voice.transcript',
      session_id: 'main-session',
      payload: { text: 'spoken words' },
    }));

    await waitFor(() => expect(host.request).toHaveBeenCalledWith(
      'prompt.submit',
      {
        session_id: 'main-session',
        profile: 'main',
        submission_id: expect.stringMatching(UUID_V4),
        queued: true,
        text: 'typed draft\nspoken words',
        voice_turn: true,
      },
    ));
    expect(host.request).toHaveBeenCalledWith('image.attach_bytes', {
      session_id: 'main-session', profile: 'main', content_base64: 'AQ==', filename: 'voice-chart.png',
    });
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
  });

  it('resumes Hermes history and attributes structured internal notices without prose inference', async () => {
    const notifiedRow = {
      role: 'user',
      text: 'Message from 🤖 KnowGraph (@knowgraph): KnowGraph result',
      display_kind: 'internal_notification',
      display_metadata: { turn_author: { is_bot: true, name: 'KnowGraph', id: 'bot:knowgraph' } },
    };
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') {
        return { sessions: [{ id: 'stored-main', resolved_id: 'resolved-main' }] };
      }
      if (method === 'session.resume') {
        return { session_id: 'main-session', messages: [notifiedRow], running: false };
      }
      if (method === 'session.history') {
        return {
          count: 2,
          messages: [notifiedRow, { role: 'assistant', text: 'Later reply' }],
        };
      }
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(host.request).toHaveBeenCalledWith('session.resume', {
      session_id: 'resolved-main',
      profile: 'main',
      source: 'gui',
      display_projection: true,
    });
    expect(result.current.messages).toEqual([expect.objectContaining({
      role: 'system',
      notice: 'internal',
      speaker: 'KnowGraph',
      text: notifiedRow.text,
    })]);

    act(() => host.handlers.get('message.complete')?.({
      type: 'message.complete',
      session_id: 'main-session',
      payload: { text: 'Later reply', status: 'complete' },
    }));
    await waitFor(() => expect(result.current.messages.at(-1)).toEqual(expect.objectContaining({
      role: 'assistant',
      speaker: 'Main',
      text: 'Later reply',
    })));
    expect(result.current.messages[0]).toEqual(expect.objectContaining({
      role: 'system', notice: 'internal', speaker: 'KnowGraph',
    }));
  });

  it('keeps unmatched internal notifications and synthetic process notices out of human attribution', async () => {
    const rows = [{
      role: 'user', text: 'Unmatched teammate notice with no native sender metadata',
      display_kind: 'internal_notification',
    }, {
      role: 'user', text: 'Message from 🤖 KnowGraph (@knowgraph): prose-derived sender is not authoritative',
      display_kind: 'internal_notification',
    }, {
      role: 'assistant',
      text: 'Background Process Finished: python.exe',
      display_kind: 'process_complete',
      display_metadata: { display_text: 'Background Process Finished: python.exe' },
    }, {
      role: 'user', text: 'async delegation complete', display_kind: 'async_delegation_complete',
    }];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'stored-main' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: rows, running: false };
      if (method === 'session.history') return { messages: rows };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages).toHaveLength(4);
    expect(result.current.messages.every(message => message.role === 'system')).toBe(true);
    expect(result.current.messages.map(message => message.notice)).toEqual([
      'internal', 'internal', 'system', 'system',
    ]);
    expect(result.current.messages.map(message => message.speaker)).toEqual([
      undefined, undefined, undefined, undefined,
    ]);
    expect(result.current.messages.every(message => message.speaker !== 'You')).toBe(true);
    expect(result.current.messages.map(message => message.text)).toEqual(rows.map(row => row.text));
  });

  it('preserves native notices while skipping tool receipts', async () => {
    const rows = [{
      role: 'assistant',
      text: 'Background Process Finished: python.exe',
      display_kind: 'process_complete',
      display_metadata: { display_text: 'Background Process Finished: python.exe' },
    }, {
      role: 'tool',
      text: '{"status":"queued","delivery_id":"abc123"}',
    }, {
      role: 'user',
      text: 'Do the research.',
    }, {
      role: 'assistant',
      text: 'I will check.',
    }];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'stored-main', resolved_id: 'resolved-main' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: rows, running: false };
      if (method === 'session.history') return { messages: rows };
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages.map((message) => message.text)).toEqual([
      'Background Process Finished: python.exe',
      'Do the research.',
      'I will check.',
    ]);
    expect(result.current.messages[0]).toEqual(expect.objectContaining({
      role: 'system', notice: 'system',
    }));
    expect(result.current.messages[1]).toEqual(expect.objectContaining({ role: 'user' }));

    act(() => {
      host.handlers.get('message.start')?.({
        type: 'message.start', session_id: 'main-session',
        payload: { display_kind: 'process_complete', turn_id: 'process-one' },
      });
      host.handlers.get('message.delta')?.({
        type: 'message.delta', session_id: 'main-session',
        payload: { text: 'Background Process Finished', turn_id: 'process-one', segment: 0, offset: 0 },
      });
      host.handlers.get('message.complete')?.({
        type: 'message.complete', session_id: 'main-session',
        payload: { text: 'Background Process Finished', status: 'complete' },
      });
    });
    await waitFor(() => expect(result.current.messages.map((message) => message.text))
      .toEqual([
        'Background Process Finished: python.exe',
        'Do the research.',
        'I will check.',
      ]));
  });

  it('keeps the attributed answer once across completion visibility and reopen, and exposes failures', async () => {
    const answer = 'TradingAgents reported a historical evaluation. Background Process Finished is literal quoted text.';
    const rows = [{
      role: 'user', text: answer,
      display_metadata: { turn_author: { is_bot: true, name: 'KnowGraph', id: 'bot:knowgraph' } },
    }, {
      role: 'user', text: 'Background Process Finished: python.exe', display_kind: 'process_complete',
    }, {
      role: 'assistant', text: 'Source unavailable.', display_kind: 'failed_turn',
    }];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', messages: rows, running: false };
      if (method === 'session.history') return { messages: rows };
      throw new Error(`Unexpected method ${method}`);
    });
    const first = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(first.result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'existing', payload: { display_kind: 'process_complete' } });
      host.handlers.get('message.delta')?.({ session_id: 'existing', payload: { text: 'completion notice' } });
      host.handlers.get('message.complete')?.({ session_id: 'existing', payload: {
        status: 'error', error: 'Delivery failed.', text: 'completion notice',
      } });
    });
    await waitFor(() => expect(first.result.current.error).toBe('Delivery failed.'));
    expect(first.result.current.messages).toEqual([
      expect.objectContaining({ text: answer, speaker: 'KnowGraph', role: 'assistant' }),
      expect.objectContaining({ text: 'Background Process Finished: python.exe', role: 'system', notice: 'system' }),
      expect.objectContaining({ text: 'Source unavailable.', status: 'error' }),
    ]);
    first.unmount();
    const reopened = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(reopened.result.current.historyLoading).toBe(false));
    expect(reopened.result.current.messages).toHaveLength(3);
    expect(reopened.result.current.messages.filter(message => message.text === answer))
      .toEqual([expect.objectContaining({ speaker: 'KnowGraph' })]);
  });

  it('answers a Hermes approval request on the same generated request channel', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      throw new Error(`Unexpected method ${method}`);
    });
    const respond = vi.fn();
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    act(() => {
      expect(host.requestHandler?.({
        id: 'approval-1',
        method: 'approval',
        params: {
          session_id: 'main-session',
          command: 'python card.py',
          choices: ['once', 'deny'],
        },
        respond,
        fail: vi.fn(),
      })).toBe(true);
    });
    expect(result.current.pendingRequest).toEqual(expect.objectContaining({
      id: 'approval-1', kind: 'approval', command: 'python card.py',
    }));
    act(() => { expect(result.current.answerApproval('approval-1', 'once')).toBe(true); });
    expect(respond).toHaveBeenCalledWith({ choice: 'once' });
    expect(result.current.pendingRequest).toBeNull();
  });

  it('rejects sessionless events and interactive requests', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [] };
      if (method === 'session.create') return { session_id: 'main-session', messages: [] };
      throw new Error(`Unexpected method ${method}`);
    });
    const respond = vi.fn();
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    act(() => host.handlers.get('message.complete')?.({
      type: 'message.complete',
      payload: { text: 'foreign', status: 'complete' },
    }));
    expect(result.current.messages).toEqual([]);
    expect(host.requestHandler?.({
      id: 'approval-foreign',
      method: 'approval',
      params: { choices: ['once', 'deny'] },
      respond,
      fail: vi.fn(),
    })).toBe(false);
    expect(result.current.pendingRequest).toBeNull();
  });

  it('drops replayed delta bytes by Hermes turn segment and offset', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    act(() => {
      host.handlers.get('message.start')?.({
        type: 'message.start', session_id: 'main-session', payload: {},
      });
      host.handlers.get('message.delta')?.({
        type: 'message.delta', session_id: 'main-session',
        payload: { text: 'Hello', turn_id: 'turn-1', segment: 0, offset: 0 },
      });
      host.handlers.get('message.delta')?.({
        type: 'message.delta', session_id: 'main-session',
        payload: { text: 'Hello', turn_id: 'turn-1', segment: 0, offset: 0 },
      });
      host.handlers.get('message.delta')?.({
        type: 'message.delta', session_id: 'main-session',
        payload: { text: ' world', turn_id: 'turn-1', segment: 0, offset: 5 },
      });
    });
    expect(result.current.messages.at(-1)?.text).toBe('Hello world');
  });

  it('prevents stale history responses from overwriting newer messages', async () => {
    const firstHistory = deferred<{ messages: any[] }>();
    const secondHistory = deferred<{ messages: any[] }>();
    let historyCalls = 0;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'session.history') {
        historyCalls += 1;
        return historyCalls === 1 ? firstHistory.promise : secondHistory.promise;
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('session.replay_gap')?.({ session_id: 'main-session' });
      host.handlers.get('session.replay_gap')?.({ session_id: 'main-session' });
    });
    await waitFor(() => expect(historyCalls).toBe(2));
    await act(async () => {
      secondHistory.resolve({ messages: [{ role: 'assistant', text: 'Newer authoritative state', row_id: 2 }] });
      await secondHistory.promise;
    });
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['Newer authoritative state']));
    await act(async () => {
      firstHistory.resolve({ messages: [{ role: 'assistant', text: 'Stale earlier state', row_id: 1 }] });
      await firstHistory.promise;
    });
    expect(result.current.messages.map(message => message.text)).toEqual(['Newer authoritative state']);
  });

  it('never lets streaming chunks mutate a persisted message', async () => {
    const historyReply = deferred<{ messages: any[] }>();
    let historyCalls = 0;
    const initialRows = [{ role: 'assistant', text: 'Persisted answer', row_id: 1 }];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: initialRows, running: false };
      if (method === 'session.history') { historyCalls += 1; return historyReply.promise; }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', payload: { turn_id: 'turn-2' } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session',
        payload: { text: 'Start', turn_id: 'turn-2', segment: 0, offset: 0 } });
      host.handlers.get('session.replay_gap')?.({ session_id: 'main-session' });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await act(async () => {
      historyReply.resolve({ messages: initialRows });
      await historyReply.promise;
    });
    await waitFor(() => expect(result.current.messages.some(message => message.text === 'Start')).toBe(true));
    act(() => {
      host.handlers.get('message.delta')?.({ session_id: 'main-session',
        payload: { text: 'ing', turn_id: 'turn-2', segment: 0, offset: 5 } });
    });
    expect(result.current.messages.find(message => message.rowId === 1)?.text).toBe('Persisted answer');
    expect(result.current.messages.at(-1)?.text).toBe('Starting');
  });

  it('reconciles delta gaps from the authoritative transcript without losing or duplicating text', async () => {
    let historyCalls = 0;
    const authoritative = [
      { role: 'user', text: 'Question', row_id: 1 },
      { role: 'assistant', text: 'Hello world', row_id: 2 },
    ];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'session.history') { historyCalls += 1; return { messages: authoritative }; }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session',
        payload: { text: 'Hello ', turn_id: 'turn-1', segment: 0, offset: 0 } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session',
        payload: { text: 'world', turn_id: 'turn-1', segment: 0, offset: 12 } });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await waitFor(() => expect(result.current.messages.filter(message => message.role === 'assistant')
      .map(message => message.text)).toEqual(['Hello world']));
    act(() => {
      host.handlers.get('message.complete')?.({ session_id: 'main-session',
        payload: { text: 'Hello world', status: 'complete' } });
    });
    await waitFor(() => expect(historyCalls).toBe(2));
    expect(result.current.messages.filter(message => message.role === 'assistant')
      .map(message => message.text)).toEqual(['Hello world']);
  });

  it('keeps a newly submitted prompt when an earlier completion history refresh resolves', async () => {
    const historyReply = deferred<{ messages: any[] }>();
    let historyCalls = 0;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'prompt.submit') return { accepted: true };
      if (method === 'session.history') {
        historyCalls += 1;
        return historyCalls === 1 ? historyReply.promise : { messages: [] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session',
        payload: { text: 'Old answer', status: 'complete' } });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await act(async () => {
      expect(await result.current.send('New prompt while refresh resolves')).toBe(true);
    });
    expect(result.current.messages.filter(message => message.text === 'New prompt while refresh resolves'))
      .toHaveLength(1);
    await act(async () => {
      historyReply.resolve({ messages: [
        { role: 'user', text: 'Earlier question', row_id: 1 },
        { role: 'assistant', text: 'Old answer', row_id: 2 },
      ] });
      await historyReply.promise;
    });
    await waitFor(() => expect(result.current.messages.some(message => message.text === 'Earlier question')).toBe(true));
    expect(result.current.messages.filter(message => message.text === 'New prompt while refresh resolves'))
      .toHaveLength(1);
    expect(result.current.messages.some(message => message.text === 'Old answer')).toBe(true);
  });

  it('restores the authoritative final text across a reconnect resume', async () => {
    const finalRows = [
      { role: 'user', text: 'Question', row_id: 1 },
      { role: 'assistant', text: 'Final persisted answer', row_id: 2 },
    ];
    let resumeCalls = 0;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') {
        resumeCalls += 1;
        return {
          session_id: 'main-session',
          messages: resumeCalls === 1 ? [] : finalRows,
          running: false,
        };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      for (const handler of host.stateHandlers) handler('closed');
      for (const handler of host.stateHandlers) handler('open');
    });
    await waitFor(() => expect(resumeCalls).toBe(2));
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['Question', 'Final persisted answer']));
    expect(result.current.messages.filter(message => message.text === 'Final persisted answer'))
      .toHaveLength(1);
  });

  it('replaces the optimistic prompt by its stored submission id without duplicating it', async () => {
    let submissionId = '';
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'prompt.submit') { submissionId = String(params.submission_id); return { accepted: true }; }
      if (method === 'session.history') {
        return { messages: [{
          role: 'user', text: 'Stored prompt', row_id: 1,
          display_metadata: { submission_id: submissionId },
        }, { role: 'assistant', text: 'Stored answer', row_id: 2 }] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('Stored prompt')).toBe(true); });
    expect(result.current.messages.map(message => message.text)).toEqual(['Stored prompt']);
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session',
        payload: { text: 'Stored answer', status: 'complete' } });
    });
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['Stored prompt', 'Stored answer']));
    expect(result.current.messages.filter(message => message.role === 'user')).toHaveLength(1);
    expect(result.current.messages.filter(message => message.role === 'assistant')).toHaveLength(1);
  });

  it('does not reopen a completed Main turn when the submission acknowledgement arrives last', async () => {
    const admission = deferred<unknown>();
    let submissionId = '';
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'prompt.submit') {
        submissionId = String(params.submission_id);
        return admission.promise;
      }
      if (method === 'session.history') return { messages: [
        { role: 'user', text: 'Read this', row_id: 1, display_metadata: { submission_id: submissionId } },
        { role: 'assistant', text: 'Read it', row_id: 2 },
      ] };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    let sent!: Promise<boolean>;
    await act(async () => { sent = result.current.send('Read this'); });
    await waitFor(() => expect(submissionId).toMatch(UUID_V4));
    await act(async () => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'a', payload: {} });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'a',
        payload: { text: 'Read it', status: 'complete' } });
    });
    await act(async () => {
      admission.resolve({ status: 'started', admission_id: 'a', ref: { session_id: 'main-session' } });
      expect(await sent).toBe(true);
    });
    expect(result.current.busy).toBe(false);
    expect(result.current.messages.map(item => item.text)).toEqual(['Read this', 'Read it']);
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
  });

  it('uses the native display projection on open and reconnect instead of raw storage content', async () => {
    let count = 0;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') {
        expect(params.display_projection).toBe(true);
        return { session_id: 'main-session', running: false,
          messages: [{ role: 'user', content: 'internal compaction instructions' }],
          display_messages: [{ role: 'assistant', text: 'Display ' + ++count, row_id: count }] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.messages.map(item => item.text)).toEqual(['Display 1']));
    act(() => {
      for (const handler of host.stateHandlers) handler('closed');
      for (const handler of host.stateHandlers) handler('open');
    });
    await waitFor(() => expect(result.current.messages.map(item => item.text)).toEqual(['Display 2']));
  });

  it('does not stringify a structured tool envelope into the human transcript', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', running: false, messages: [
        { role: 'user', text: 'Show the evidence' },
        { role: 'assistant', content: [{ type: 'tool_use', id: 'internal' }] },
        { role: 'assistant', text: 'The literal [object Object] string is a useful clue.' },
      ] };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages.map(item => item.text)).toEqual([
      'Show the evidence', 'The literal [object Object] string is a useful clue.',
    ]);
  });

  it('rolls back the optimistic prompt when prompt.submit is rejected', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'prompt.submit') throw new Error('Queue full.');
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('Rejected prompt')).toBe(false); });
    expect(result.current.messages).toEqual([]);
    expect(result.current.error).toBe('Queue full.');
  });
});
