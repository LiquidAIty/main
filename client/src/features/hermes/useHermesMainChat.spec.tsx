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
import { JsonRpcGatewayError } from '../../../../HermesLatest/apps/shared/src/json-rpc-channel';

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

  it('keeps an @Builder mention in the active Main Bot Chat and carries the native note only in api_text', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', messages: [], running: false };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error('Unexpected method ' + method);
    });
    const targets = [{ address: 'Builder', title: 'Builder', profile: 'builder' }];
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', targets));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    host.request.mockClear();
    await act(async () => { expect(await result.current.send('@Builder check this')).toBe(true); });
    const submit = host.request.mock.calls.find(([method]) => method === 'prompt.submit');
    expect(submit?.[1]).toMatchObject({ profile: 'main', session_id: 'existing', text: '@Builder check this' });
    expect(submit?.[1].api_text).toContain('[@mentions resolved from the Bot Mode roster — the user is referring to: @builder = agent profile "builder" ("Builder").');
    expect(submit?.[1].api_text).toContain('message_agent tool');
    expect(host.request.mock.calls.some(([method, params]) => method === 'prompt.submit' && params.profile === 'builder')).toBe(false);
    expect(host.request.mock.calls.some(([method]) => method === 'session.detach')).toBe(false);
    expect(result.current.messages.at(-1)).toMatchObject({ role: 'user', text: '@Builder check this' });
  });

  it('resolves friendly card names to their Hermes profile target and ignores mentions inside code', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', messages: [], running: false };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error('Unexpected method ' + method);
    });
    const targets = [{ address: 'Designer', title: 'Designer', profile: 'agent-gjt2ed' }];
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', targets));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    host.request.mockClear();
    await act(async () => { expect(await result.current.send('Ask @Designer to review this')).toBe(true); });
    const first = host.request.mock.calls.find(([method]) => method === 'prompt.submit')?.[1];
    expect(first).toMatchObject({ profile: 'main', text: 'Ask @Designer to review this' });
    expect(first?.api_text).toContain('@designer = agent profile "agent-gjt2ed" ("Designer") (message_agent target: "agent-gjt2ed")');
    host.request.mockClear();
    await act(async () => { expect(await result.current.send('Look at \u0060@Designer\u0060 in the docs')).toBe(true); });
    expect(host.request.mock.calls.find(([method]) => method === 'prompt.submit')?.[1]).not.toHaveProperty('api_text');
  });

  it('only reads on open, then creates the native Bot Chat on the first Send', async () => {
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [] };
      if (method === 'session.create') return { session_id: 'main-session', messages: [] };
      if (method === 'session.title') return { session_id: 'main-session', title: HERMES_MAIN_SESSION_TITLE };
      if (method === 'image.attach_bytes') return { attached: true, path: '/images/chart.png', mime: 'image/png' };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}: ${JSON.stringify(params)}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    expect(host.request).toHaveBeenCalledWith('session.list', expect.objectContaining({
      profile: 'main',
      title: HERMES_MAIN_SESSION_TITLE,
      include_hidden: true,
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
      hidden: true,
      follow_profile_config: true,
    }));
    expect(host.request).toHaveBeenCalledWith('session.title', {
      session_id: 'main-session', profile: 'main', title: HERMES_MAIN_SESSION_TITLE,
    });
    expect(host.request.mock.calls.map(([method]) => method)).toEqual([
      'session.list', 'session.list', 'session.create', 'session.title', 'image.attach_bytes', 'prompt.submit',
    ]);
    expect(host.request).toHaveBeenCalledWith('image.attach_bytes', {
      session_id: 'main-session', profile: 'main', content_base64: 'AA==', filename: 'chart.png',
    });
    expect(host.request).toHaveBeenCalledWith('prompt.submit', {
      session_id: 'main-session',
      profile: 'main',
      submission_id: expect.stringMatching(UUID_V4),
      attachments: [{ path: '/images/chart.png', mime: 'image/png' }],
      text: '  @KnowGraph exact text  ',
    });
  });

  it('carries a Markdown attachment in both the Main chat row and the @mention API prompt', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: [], running: false };
      if (method === 'file.attach') return {
        attached: true, name: 'calm-skill.md', path: '/profiles/main/attachments/calm-skill.md',
        ref_path: 'attachments/calm-skill.md', ref_text: '@file:attachments/calm-skill.md', uploaded: true,
      };
      if (method === 'prompt.submit') return { accepted: true };
      throw new Error(`Unexpected method ${method}`);
    });
    const targets = [{ address: 'Builder', title: 'Builder', profile: 'builder' }];
    const { result } = renderHook(() => useHermesMainChat('trading-project', 'main', 'Main', targets));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    await act(async () => {
      expect(await result.current.send('@Builder read this attachment.', {
        files: [{ name: 'calm-skill.md', text: '# Calm\nBehave calmly.' }],
      })).toBe(true);
    });
    expect(host.request).toHaveBeenCalledWith('file.attach', {
      session_id: 'main-session',
      profile: 'main',
      data_url: 'data:text/plain;charset=utf-8;base64,' + btoa('# Calm\nBehave calmly.'),
      name: 'calm-skill.md',
    });
    const submit = host.request.mock.calls.find(([method]) => method === 'file.attach');
    const prompt = host.request.mock.calls.find(([method]) => method === 'prompt.submit');
    expect(submit).toBeTruthy();
    expect(prompt?.[1]).toMatchObject({
      session_id: 'main-session', profile: 'main',
      text: '@Builder read this attachment.\n@file:attachments/calm-skill.md',
      api_text: expect.stringContaining('\n@file:attachments/calm-skill.md'),
    });
    expect(prompt?.[1]).not.toHaveProperty('attachments');
    expect(result.current.messages.at(-1)).toMatchObject({
      role: 'user', text: '@Builder read this attachment.\n@file:attachments/calm-skill.md',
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

  it('passes Hermes transcript messages through literally without interpreting protocol markers', async () => {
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
    expect(result.current.messages.map(message => message.text)).toEqual(rows.map(row => row.text));
    expect(result.current.messages.map(message => message.role)).toEqual(rows.map(row => row.role));
    expect(host.request.mock.calls.every(([method]) => ['session.list', 'session.resume', 'session.history'].includes(method))).toBe(true);
  });

  it('shows only the human text from a Hermes mixed queued-prompt and internal-notification row', async () => {
    const human = 'ALSO, IDENTIFY ANYTHING WE COULD ADD TO MAKE EVERYTHING WORK BETTER?';
    const raw = [
      '[User message]',
      human,
      '',
      '[Internal notification, not user input]',
      '[IMPORTANT: Background process proc_79abb2f5e381 completed normally (exit code 0).',
      'Command: dm_delivery.py --fan-out',
      'Output:',
      '{"outcome":"@builder answered.","replies":[{"to":"@builder","reply":"internal"}]}',
      '',
      '[INTERNAL NOTIFICATION — generated by the Hermes gateway, not written by a human user.]',
    ].join('\n');
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return {
        session_id: 'existing', running: false,
        messages: [{
          role: 'user', content: raw, row_id: 2246,
          display_metadata: { submission_id: 'queued-submission', submission_ids: ['queued-submission'] },
        }],
      };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages).toHaveLength(1);
    expect(result.current.messages[0]).toMatchObject({
      role: 'user', text: human, submissionId: 'queued-submission', humanSubmission: true,
    });
    const visible = JSON.stringify(result.current.messages);
    expect(visible).not.toContain('[Internal notification, not user input]');
    expect(visible).not.toContain('dm_delivery.py');
    expect(visible).not.toContain('@builder answered');
  });

  it('keeps a batched human prompt as the user message when the row also carries a machine-notice display kind', async () => {
    const human = 'run that audit again, mcp should be back up';
    const raw = [
      '[Internal notification, not user input]',
      '[IMPORTANT: Background process proc_abc completed normally (exit code 0).',
      'Command: python.exe]',
      '',
      '[User message]',
      human,
    ].join('\n');
    let submissionId = '';
    let stored: any[] = [];
    let opened = false;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') {
        submissionId = String(params.submission_id || '');
        return { admission_id: 'adm-1', status: 'started' };
      }
      if (method === 'session.resume') return { session_id: 'main-session', messages: stored };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    await act(async () => { expect(await result.current.send(human)).toBe(true); });
    expect(result.current.messages.filter(message => message.text === human)).toHaveLength(1);

    stored = [{
      role: 'user', text: raw, row_id: 2400, display_kind: 'process_complete',
      display_metadata: {
        submission_id: submissionId, submission_ids: [submissionId],
        display_text: 'Background Process Finished: python.exe',
      },
    }, { role: 'assistant', text: 'Audited.', row_id: 2401 }];
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { turn_id: 't1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { text: 'Audited.', status: 'complete' } });
    });
    await waitFor(() => expect(result.current.messages.some(message => message.rowId === 2400)).toBe(true));

    const userRows = result.current.messages.filter(message => message.role === 'user');
    expect(userRows).toHaveLength(1);
    expect(userRows[0]).toMatchObject({ role: 'user', text: human, submissionId, humanSubmission: true });
    expect(result.current.messages.some(message => message.role === 'system')).toBe(false);
    expect(result.current.messages.some(message => message.displayKind === 'process_complete')).toBe(false);
    const visible = JSON.stringify(result.current.messages);
    expect(visible).not.toContain('Background Process Finished');
    expect(visible).not.toContain('[Internal notification, not user input]');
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
      session_id: 'existing', profile: 'main', submission_id: expect.stringMatching(UUID_V4),
      text: '  literal question  ',
    });
    act(() => host.handlers.get('message.start')?.({
      session_id: 'existing', execution_generation: 1, admission_id: 'first', payload: { turn_id: 'turn-1' },
    }));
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
      if (method === 'session.title') return { session_id: 'main-session', title: HERMES_MAIN_SESSION_TITLE };
      if (method === 'voice.record') return { status: 'recording' };
      if (method === 'image.attach_bytes') return { attached: true, path: '/images/voice-chart.png', mime: 'image/png' };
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
        text: 'typed draft\nspoken words',
        voice_turn: true,
        attachments: [{ path: '/images/voice-chart.png', mime: 'image/png' }],
      },
    ));
    expect(host.request).toHaveBeenCalledWith('image.attach_bytes', {
      session_id: 'main-session', profile: 'main', content_base64: 'AQ==', filename: 'voice-chart.png',
    });
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
  });

  it('projects Hermes history with the Desktop hidden, machine-notice, and agent-message rules', async () => {
    const rows = [{
      role: 'user',
      text: 'Message from 🤖 KnowGraph (@knowgraph): KnowGraph result',
      display_kind: 'internal_notification',
      display_metadata: { turn_author: { is_bot: true, name: 'KnowGraph', id: 'bot:knowgraph' } },
    }, {
      role: 'user',
      text: '[IMPORTANT: Background process proc_abc completed normally\nCommand: python.exe]',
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
      text: 'hidden model scaffolding',
      display_kind: 'hidden',
    }, {
      role: 'assistant',
      text: 'I will check.',
      display_kind: 'failed_turn',
    }];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'stored-main', resolved_id: 'resolved-main' }] };
      if (method === 'session.resume') return { session_id: 'main-session', messages: rows, running: false };
      if (method === 'session.history') return { messages: rows };
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(host.request).toHaveBeenCalledWith('session.resume', {
      session_id: 'resolved-main', profile: 'main', source: 'gui', display_projection: true,
    });
    expect(result.current.messages).toEqual([
      expect.objectContaining({ role: 'system', text: rows[0].text, displayKind: 'internal_notification' }),
      expect.objectContaining({
        role: 'system', displayKind: 'process_complete',
        text: 'Background Process Finished: python.exe',
        asyncResult: 'Background process proc_abc completed normally\nCommand: python.exe',
      }),
      expect.objectContaining({ role: 'user', text: rows[3].text }),
      expect.objectContaining({ role: 'system', displayKind: 'failed_turn', text: rows[5].text, status: 'error' }),
    ]);
  });

  it('projects non-agent internal notifications as system timeline events, not human messages', async () => {
    const payload = '[internal notification payload]\nThe kernel wake fired.';
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', running: false, messages: [{
        role: 'user', content: payload, display_kind: 'internal_notification',
        display_metadata: { display_text: 'Kernel wake' },
      }] };
      throw new Error(`Unexpected method ${method}`);
    });

    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages).toEqual([expect.objectContaining({
      role: 'system', displayKind: 'internal_notification', text: 'Kernel wake', asyncResult: payload,
    })]);
  });

  it('streams and completes Hermes messages without display_kind gating and surfaces failures', async () => {
    let messages: any[] = [];
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'existing' }] };
      if (method === 'session.resume') return { session_id: 'existing', messages, running: false };
      throw new Error(`Unexpected method ${method}`);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));

    act(() => {
      host.handlers.get('message.start')?.({
        session_id: 'existing', admission_id: 'a', payload: { display_kind: 'process_complete', turn_id: 'native-turn' },
      });
      host.handlers.get('message.delta')?.({
        session_id: 'existing', admission_id: 'a', payload: { text: 'Native ', turn_id: 'native-turn', segment: 0, offset: 0 },
      });
    });
    await waitFor(() => expect(result.current.messages.at(-1)?.text).toBe('Native '));
    act(() => {
      messages = [{ role: 'assistant', text: 'Native reply', row_id: 1 }];
      host.handlers.get('message.complete')?.({
        session_id: 'existing', admission_id: 'a', payload: { text: 'Native reply', status: 'complete' },
      });
    });
    await waitFor(() => expect(result.current.messages.at(-1)).toEqual(expect.objectContaining({
      role: 'assistant', text: 'Native reply', status: 'complete',
    })));
    expect(result.current.busy).toBe(false);

    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'existing', admission_id: 'b', payload: {} });
      host.handlers.get('message.complete')?.({
        session_id: 'existing', admission_id: 'b', payload: {
          status: 'error', error: 'Delivery failed.', text: 'Failed reply',
          persisted_turn: { row_ids: [2], final_assistant_row_id: 2, complete: false },
        },
      });
    });
    await waitFor(() => expect(result.current.error).toBe('Delivery failed.'));
    expect(result.current.messages.at(-1)).toEqual(expect.objectContaining({
      role: 'assistant', text: 'Failed reply', status: 'error',
    }));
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
      if (method === 'session.title') return { session_id: 'main-session', title: HERMES_MAIN_SESSION_TITLE };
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
        type: 'message.start', session_id: 'main-session', payload: { turn_id: 'turn-1' },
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
    const firstHistory = deferred<{ session_id: string; messages: any[]; running?: boolean }>();
    const secondHistory = deferred<{ session_id: string; messages: any[]; running?: boolean }>();
    let historyCalls = 0;
    let opened = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'session.resume') {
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
      secondHistory.resolve({ session_id: 'main-session', messages: [{ role: 'assistant', text: 'Newer authoritative state', row_id: 2 }] });
      await secondHistory.promise;
    });
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['Newer authoritative state']));
    await act(async () => {
      firstHistory.resolve({ session_id: 'main-session', messages: [{ role: 'assistant', text: 'Stale earlier state', row_id: 1 }] });
      await firstHistory.promise;
    });
    expect(result.current.messages.map(message => message.text)).toEqual(['Newer authoritative state']);
  });

  it('never lets streaming chunks mutate a persisted message', async () => {
    const historyReply = deferred<{ session_id: string; messages: any[]; running?: boolean }>();
    let historyCalls = 0;
    const initialRows = [{ role: 'assistant', text: 'Persisted answer', row_id: 1 }];
    let opened = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: initialRows, running: false };
      }
      if (method === 'session.resume') { historyCalls += 1; return historyReply.promise; }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { turn_id: 'turn-2' } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Start', turn_id: 'turn-2', segment: 0, offset: 0 } });
      host.handlers.get('session.replay_gap')?.({ session_id: 'main-session' });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await act(async () => {
      historyReply.resolve({ session_id: 'main-session', messages: initialRows, running: true });
      await historyReply.promise;
    });
    await waitFor(() => expect(result.current.messages.some(message => message.text === 'Start')).toBe(true));
    act(() => {
      host.handlers.get('message.delta')?.({ session_id: 'main-session', admission_id: 'adm-1',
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
    let opened = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'session.resume') {
        historyCalls += 1;
        return { session_id: 'main-session', messages: authoritative, running: false };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Hello ', turn_id: 'turn-1', segment: 0, offset: 0 } });
      host.handlers.get('message.delta')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'world', turn_id: 'turn-1', segment: 0, offset: 12 } });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await waitFor(() => expect(result.current.messages.filter(message => message.role === 'assistant')
      .map(message => message.text)).toEqual(['Hello world']));
    act(() => {
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Hello world', status: 'complete' } });
    });
    expect(historyCalls).toBe(1);
    expect(result.current.messages.filter(message => message.role === 'assistant')
      .map(message => message.text)).toEqual(['Hello world']);
  });

  it('keeps a newly submitted prompt when an earlier completion history refresh resolves', async () => {
    const historyReply = deferred<{ session_id: string; messages: any[]; running?: boolean }>();
    let historyCalls = 0;
    let opened = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') return { accepted: true };
      if (method === 'session.resume') {
        historyCalls += 1;
        return historyCalls === 1 ? historyReply.promise : { messages: [] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Old answer', status: 'complete' } });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    await act(async () => {
      expect(await result.current.send('New prompt while refresh resolves')).toBe(true);
    });
    expect(result.current.messages.filter(message => message.text === 'New prompt while refresh resolves'))
      .toHaveLength(1);
    await act(async () => {
      historyReply.resolve({ session_id: 'main-session', messages: [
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
    let opened = false;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') { submissionId = String(params.submission_id); return { accepted: true }; }
      if (method === 'session.resume') {
        return { session_id: 'main-session', messages: [{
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
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Stored answer', status: 'complete' } });
    });
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['Stored prompt', 'Stored answer']));
    expect(result.current.messages.filter(message => message.role === 'user')).toHaveLength(1);
    expect(result.current.messages.filter(message => message.role === 'assistant')).toHaveLength(1);
  });

  it('does not append a queued prompt back after the answer when history groups submission ids', async () => {
    const submissionIds: string[] = [];
    let opened = false;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') {
        submissionIds.push(String(params.submission_id));
        return { status: 'started', admission_id: `admission-${submissionIds.length}` };
      }
      if (method === 'session.resume') {
        return { session_id: 'main-session', messages: [
          {
            role: 'user', text: 'First prompt\n\nSecond prompt', row_id: 1,
            timestamp: Date.now() / 1000 + 1,
            display_metadata: {
              submission_id: submissionIds[0], submission_ids: submissionIds,
            },
          },
          { role: 'assistant', text: 'Answer to the queued prompts', row_id: 2,
            timestamp: Date.now() / 1000 + 2 },
        ] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('First prompt')).toBe(true); });
    await act(async () => { expect(await result.current.send('Second prompt')).toBe(true); });
    expect(result.current.messages.map(message => message.text)).toEqual(['First prompt', 'Second prompt']);
    await act(async () => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'admission-2', payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'admission-2',
        payload: { text: 'Answer to the queued prompts', status: 'complete' } });
    });
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual(['First prompt\n\nSecond prompt', 'Answer to the queued prompts']));
    expect(result.current.messages.filter(message => message.role === 'user')).toHaveLength(1);
    expect(result.current.messages.filter(message => message.local)).toHaveLength(0);
  });

  it('does not show the original prompt below its reply before system submission metadata arrives', async () => {
    const prompt = 'Keep this prompt above its reply';
    let submissionId = '';
    let historyCalls = 0;
    let opened = false;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') {
        submissionId = String(params.submission_id);
        return { status: 'started', admission_id: 'adm-1' };
      }
      if (method === 'session.resume') {
        historyCalls += 1;
        if (historyCalls === 1) return { session_id: 'main-session', messages: [
          { role: 'user', text: prompt, row_id: 1 },
          { role: 'assistant', text: 'Stored reply', row_id: 2 },
        ] };
        return { session_id: 'main-session', messages: [
          { role: 'user', text: prompt, row_id: 1, display_metadata: { submission_id: submissionId } },
          { role: 'assistant', text: 'Stored reply', row_id: 2 },
          {
            role: 'user', text: '[IMPORTANT: Background process completed]',
            display_kind: 'process_complete', row_id: 3,
            display_metadata: { display_text: 'Background Process Finished' },
          },
        ] };
      }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send(prompt)).toBe(true); });
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'adm-1', payload: {} });
      host.handlers.get('message.complete')?.({ session_id: 'main-session', admission_id: 'adm-1',
        payload: { text: 'Stored reply', status: 'complete', persisted_turn: {
          row_ids: [1, 2], complete: true, submission_id: submissionId, user_row_id: 1, final_assistant_row_id: 2,
        } } });
    });
    await waitFor(() => expect(historyCalls).toBe(1));
    expect(result.current.messages.map(message => message.text))
      .toEqual([prompt, 'Stored reply']);
    expect(result.current.messages.filter(message => message.role === 'user')).toHaveLength(1);
    act(() => host.handlers.get('session.replay_gap')?.({ session_id: 'main-session' }));
    await waitFor(() => expect(result.current.messages.map(message => message.text))
      .toEqual([prompt, 'Stored reply', 'Background Process Finished']));
    expect(historyCalls).toBe(2);
    expect(result.current.messages.at(-1)).toMatchObject({
      role: 'system', displayKind: 'process_complete',
    });
    expect(result.current.messages.filter(message => message.role === 'user')).toHaveLength(1);
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
  });

  it('recovers a completed native wake once when its start frame was missed', async () => {
    let finished = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return {
        session_id: 'main-session', running: false, execution_generation: finished ? 5 : 4, pending: [],
        messages: finished ? [
          { role: 'user', row_id: 10, text: 'Process notice', display_kind: 'process_complete',
            display_metadata: { notification_category: 'diagnostic' } },
          { role: 'assistant', row_id: 11, text: 'Saved follow-up' },
        ] : [],
      };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    finished = true;
    const completion = { session_id: 'main-session', execution_generation: 5,
      admission_id: 'native-wake', payload: { text: 'Saved follow-up', outcome: 'completed' } };
    act(() => {
      host.handlers.get('message.complete')?.(completion);
      host.handlers.get('message.complete')?.(completion);
    });
    await waitFor(() => expect(result.current.messages.map(row => row.text))
      .toEqual(['background process finished', 'Saved follow-up']));
    expect(host.request.mock.calls.filter(([method]) => method === 'session.resume')).toHaveLength(2);
  });

  it('does not reopen a completed Main turn when the submission acknowledgement arrives last', async () => {
    const admission = deferred<unknown>();
    let submissionId = '';
    let opened = false;
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume' && !opened) {
        opened = true;
        return { session_id: 'main-session', messages: [], running: false };
      }
      if (method === 'prompt.submit') {
        submissionId = String(params.submission_id);
        return admission.promise;
      }
      if (method === 'session.resume') return { session_id: 'main-session', messages: [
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

  it('restores every accepted pending prompt from a canonical Bot Chat snapshot', async () => {
    const ref = { profile_id: 'main', session_id: 'main-session' };
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return {
        session_id: 'main-session', running: true,
        messages: [],
        display_messages: [{ role: 'assistant', text: 'Earlier reply.', row_id: 1 }],
        pending: [
          { admission_id: 'admission-2', input_id: 'send-2', ref, sequence: 2,
            status: 'queued', outcome: null, authority_epoch: 1, execution_generation: null, text: 'Second' },
          { admission_id: 'admission-3', input_id: 'send-3', ref, sequence: 3,
            status: 'queued', outcome: null, authority_epoch: 1, execution_generation: null, text: 'Third' },
        ],
      };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    expect(result.current.messages.map(message => message.text)).toEqual(['Earlier reply.', 'Second', 'Third']);
    expect(result.current.messages[1]).toMatchObject({ role: 'user', submissionId: 'send-2', status: 'pending' });
    expect(result.current.busy).toBe(true);
  });

  it('keeps compacted display rows when a turn settles', async () => {
    const archived = { role: 'user', text: 'Archived prompt', row_id: 1 };
    const reply = { role: 'assistant', text: 'New reply', row_id: 3 };
    let settled = false;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return {
        session_id: 'main-session', running: !settled, pending: [],
        messages: settled ? [reply] : [],
        display_messages: settled ? [archived, reply] : [archived],
      };
      if (method === 'session.history') return { messages: [reply] };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    act(() => {
      host.handlers.get('message.start')?.({ session_id: 'main-session', admission_id: 'a' });
      settled = true;
      host.handlers.get('message.complete')?.({
        session_id: 'main-session', admission_id: 'a', payload: { text: reply.text },
      });
    });
    await waitFor(() => expect(result.current.messages.map(message => message.rowId)).toEqual([1, 3]));
  });

  it('keeps the foreground stream and other queued prompts after a queued cancellation', async () => {
    let sent = 0;
    const ref = { profile_id: 'main', session_id: 'main-session' };
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: ref.session_id }] };
      if (method === 'session.resume') return { session_id: ref.session_id, display_messages: [],
        messages: [], running: false, pending: [], execution_generation: 0 };
      if (method === 'prompt.submit') return { status: 'queued', admission_id: 'queued-' + ++sent,
        ref, sequence: sent + 1, outcome: null, authority_epoch: 1, execution_generation: null };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    const turn = { session_id: ref.session_id, admission_id: 'active', execution_generation: 1 };
    act(() => host.handlers.get('message.start')?.({ ...turn, payload: { turn_id: 'turn-1' } }));
    await act(async () => {
      await result.current.send('Cancel this prompt');
      await result.current.send('Keep this prompt');
    });
    act(() => {
      host.handlers.get('message.delta')?.({ ...turn, payload: { turn_id: 'turn-1', offset: 0, segment: 0, text: 'Hello' } });
      host.handlers.get('message.complete')?.({
        session_id: ref.session_id, admission_id: 'queued-1', payload: { outcome: 'cancelled' },
      });
      host.handlers.get('message.start')?.({ ...turn, payload: { turn_id: 'turn-1' } });
      host.handlers.get('message.delta')?.({ ...turn, payload: { turn_id: 'turn-1', offset: 0, segment: 0, text: 'Hello' } });
      host.handlers.get('message.complete')?.({ ...turn, admission_id: 'old', execution_generation: 0,
        payload: { text: 'Stale reply', status: 'complete' } });
      host.handlers.get('message.delta')?.({ ...turn, payload: { turn_id: 'turn-1', offset: 5, segment: 0, text: ' world' } });
    });
    expect(result.current.busy).toBe(true);
    expect(result.current.messages.filter(row => row.role === 'assistant').map(row => row.text)).toEqual(['Hello world']);
    expect(result.current.messages.some(row => row.text === 'Keep this prompt')).toBe(true);
  });

  it('recovers partial output from native replay for the snapshot execution generation', async () => {
    const turn = { session_id: 'main-session', admission_id: 'active', execution_generation: 4, replay_epoch: 'epoch' };
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: turn.session_id }] };
      if (method === 'session.resume') return { session_id: turn.session_id, display_messages: [],
        messages: [], running: true, pending: [], execution_generation: 4, replay_epoch: 'epoch', last_sequence: 3 };
      if (method === 'session.events.since') return {
        snapshot_required: false, replay_epoch: 'epoch', last_sequence: 3, events: [
          { ...turn, execution_generation: 3, type: 'message.delta', seq: 1, payload: { text: 'Old reply' } },
          { ...turn, type: 'message.start', seq: 2, payload: { turn_id: 'turn-4' } },
          { ...turn, type: 'message.delta', seq: 3, payload: { turn_id: 'turn-4', offset: 0, segment: 0, text: 'Partial' } },
        ],
      };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.messages.map(row => row.text)).toEqual(['Partial']));
    act(() => {
      for (const handler of host.stateHandlers) handler('closed');
      for (const handler of host.stateHandlers) handler('open');
    });
    await waitFor(() => expect(host.request.mock.calls.filter(([method]) => method === 'session.events.since')).toHaveLength(2));
    act(() => host.handlers.get('message.delta')?.({
      ...turn, payload: { turn_id: 'turn-4', offset: 7, segment: 0, text: ' reply' },
    }));
    expect(result.current.messages.map(row => row.text)).toEqual(['Partial reply']);
  });

  it('ignores old conversation events when switching agents during execution', async () => {
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: params.profile + '-session' }] };
      if (method === 'session.resume') return { session_id: params.session_id, display_messages: [],
        messages: [], running: false, pending: [], execution_generation: 0 };
      throw new Error('Unexpected method ' + method);
    });
    const { result, rerender } = renderHook(({ profile }) => useHermesMainChat('project-a', profile),
      { initialProps: { profile: 'main' } });
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    const old = { session_id: 'main-session', admission_id: 'a', execution_generation: 1 };
    act(() => host.handlers.get('message.start')?.(old));
    expect(result.current.busy).toBe(true);
    rerender({ profile: 'builder' });
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    const current = { session_id: 'builder-session', admission_id: 'b', execution_generation: 1 };
    act(() => {
      host.handlers.get('message.start')?.(current);
      host.handlers.get('message.complete')?.({ ...old, payload: { text: 'Late Main reply' } });
      host.handlers.get('message.delta')?.({ ...current, payload: { turn_id: 'builder-1', text: 'Builder reply', offset: 0 } });
    });
    expect(result.current.busy).toBe(true);
    expect(result.current.messages.map(row => row.text)).toEqual(['Builder reply']);
  });

  it('resolves a lost submit acknowledgement via the original input and its native receipt', async () => {
    const ref = { profile_id: 'main', session_id: 'main-session' };
    let inputId = '';
    const accepted = { admission_id: 'admitted', ref, sequence: 1, status: 'queued',
      outcome: null, authority_epoch: 1, execution_generation: null };
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: ref.session_id }] };
      if (method === 'session.resume') return { session_id: ref.session_id, display_messages: [],
        messages: [], running: false, pending: inputId ? [{ ...accepted, input_id: inputId, text: 'Send once' }] : [] };
      if (method === 'prompt.submit') {
        inputId = String(params.submission_id);
        throw new Error('WebSocket disconnected');
      }
      if (method === 'prompt.receipt') return accepted;
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('Send once')).toBe(true); });
    expect(result.current.messages).toMatchObject([{ text: 'Send once', submissionId: inputId, admissionId: 'admitted' }]);
    expect(host.request).toHaveBeenCalledWith('prompt.receipt', { session_id: ref.session_id, admission_id: 'admitted' });
    expect(host.request.mock.calls.filter(([method]) => method === 'prompt.submit')).toHaveLength(1);
    expect(result.current.busy).toBe(false);
  });

  it('holds and resumes queued work through the native Stop and resume operations', async () => {
    let held = false;
    let running = true;
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return {
        session_id: 'main-session', messages: [], execution_generation: 7, running, queue_held: held,
        pending: [{ admission_id: 'queued', input_id: 'queued-input', text: 'Next prompt', status: 'queued' }],
      };
      if (method === 'session.interrupt') { held = true; running = false; return { execution_state: 'running' }; }
      if (method === 'prompt.resume_queue') { held = false; return { execution_state: 'idle' }; }
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.busy).toBe(true));
    act(() => result.current.stop());
    await waitFor(() => expect(host.request).toHaveBeenCalledWith('session.interrupt', {
      session_id: 'main-session', profile: 'main', execution_generation: 7, hold_queue: true,
    }));
    act(() => host.handlers.get('session.info')?.({
      session_id: 'main-session', payload: { execution_generation: 7, running: false, queue_held: true, pending: [
        { admission_id: 'queued', input_id: 'queued-input', text: 'Next prompt', status: 'queued' },
      ] },
    }));
    expect(result.current.queueHeld).toBe(true);
    expect(result.current.busy).toBe(false);
    await act(async () => { await result.current.resumeQueue(); });
    expect(host.request).toHaveBeenCalledWith('prompt.resume_queue', { session_id: 'main-session', profile: 'main' });
    expect(result.current.queueHeld).toBe(false);
    expect(result.current.messages.map(row => row.text)).toEqual(['Next prompt']);
  });

  it('submits multiple images without a caption using explicit Hermes attachment paths', async () => {
    const images = ['one.png', 'two.png'].map(name => ({
      name, kind: 'user-upload' as const, mediaType: 'image/png', dataUrl: 'data:image/png;base64,eA==',
    }));
    host.request.mockImplementation(async (method: string, params: Record<string, unknown>) => {
      if (method === 'session.list') return { sessions: [{ id: 'agent-session' }] };
      if (method === 'session.resume') return {
        session_id: 'agent-session', messages: [], pending: [], running: false,
      };
      if (method === 'image.attach_bytes') return { attached: true, path: '/profile/images/' + params.filename, mime: 'image/png' };
      if (method === 'prompt.submit') return { status: 'queued', admission_id: 'images' };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project', 'worldview'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('', { images })).toBe(true); });
    expect(host.request).toHaveBeenCalledWith('prompt.submit', expect.objectContaining({
      session_id: 'agent-session', profile: 'worldview', text: '', attachments: [
        { path: '/profile/images/one.png', mime: 'image/png' },
        { path: '/profile/images/two.png', mime: 'image/png' },
      ],
    }));
  });

  it('projects persisted native image references on reload, including rows without a caption', async () => {
    host.request.mockImplementation(async (method: string) => {
      if (method === 'session.list') return { sessions: [{ id: 'main-session' }] };
      if (method === 'session.resume') return { session_id: 'main-session', running: false, messages: [],
        display_messages: [{ role: 'user', row_id: 9, text: '@image:`/profile/images/my chart.png`' }] };
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('isolated-project'));
    await waitFor(() => expect(result.current.messages).toMatchObject([
      { rowId: 9, text: '', images: [{ name: 'my chart.png', path: '/profile/images/my chart.png' }] },
    ]));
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
      if (method === 'prompt.submit') throw new JsonRpcGatewayError('Invalid prompt.', { code: 4000 });
      throw new Error('Unexpected method ' + method);
    });
    const { result } = renderHook(() => useHermesMainChat('trading-project'));
    await waitFor(() => expect(result.current.historyLoading).toBe(false));
    await act(async () => { expect(await result.current.send('Rejected prompt')).toBe(false); });
    expect(result.current.messages).toEqual([]);
    expect(result.current.error).toBe('Invalid prompt.');
  });
});
