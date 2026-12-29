// @vitest-environment jsdom
// Entity: Hermes UI Integration
// Relationship: Verifies independent Gateway and Card terminal authentication, valid terminal channels and plugin HTTP requests through the Webapp.
// Entity: Projects
// Relationship: Checks that a stale tab, pending ticket or equal profile name cannot attach a different Project to the previous workspace.

import { webcrypto } from 'node:crypto';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { bindHermesWorkspace, checkJoomlaSession, hermesGateway, hermesPtyUrl, hermesWebappHost } from './hermesHost';

type HermesHostWindow = Window & {
  __HERMES_AUTH_REQUIRED__?: boolean;
  __HERMES_BASE_PATH__?: string;
  __HERMES_UI_SURFACE__?: string;
};

const token = 's'.repeat(43);
function sessionKey(basePath = '') {
  return `hermes.webapp.session.v1:${JSON.stringify([window.location.origin, basePath])}`;
}

const terminal = { channel: 'card:project-a:deck_builder:builder', attach: 'tab-a' };
beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
  return bindHermesWorkspace('project-a', 'deck_builder', true);
});

afterEach(() => {
  const host = window as HermesHostWindow;
  delete host.__HERMES_AUTH_REQUIRED__;
  delete host.__HERMES_BASE_PATH__;
  delete host.__HERMES_UI_SURFACE__;
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe('Hermes Webapp host', () => {
  it('denies another Project before requesting any session, setting or terminal', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: true });
    const http = vi.fn<typeof fetch>();
    vi.stubGlobal('fetch', http);
    const original = hermesWebappHost();
    await expect(original.buildWsUrl('/api/pty', {channel:'card:project-b:deck_builder:builder'}))
      .rejects.toThrow('different Project');
    await expect(original.buildWsUrl('/api/pty')).rejects.toThrow('different Project');
    await expect(hermesPtyUrl('builder', {channel:terminal.channel})).rejects.toThrow('terminal attachment');
    await expect(hermesPtyUrl(' ', terminal)).rejects.toThrow('Card profile');
    const release = bindHermesWorkspace('project-b', 'deck_builder', false);
    try {
      await expect(original.fetchJSON?.('/api/plugins')).rejects.toThrow('no connected agent workspace');
      await expect(hermesWebappHost().buildWsUrl('/api/pty')).rejects.toThrow('no connected agent workspace');
      await expect(hermesWebappHost().buildWsUrl('/api/ws', {profile:'main'})).rejects.toThrow('no connected agent workspace');
      await expect(hermesGateway('main')).rejects.toThrow('no connected agent workspace');
      expect(http).not.toHaveBeenCalled();
    } finally { release(); }
  });

  it('rejects a ticket that arrives after switching Projects, even on return to the same ID', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: true });
    let complete!: (response: Response) => void;
    vi.stubGlobal('fetch', vi.fn<typeof fetch>()
      .mockImplementationOnce(() => new Promise<Response>(resolve => { complete = resolve; }))
      .mockResolvedValueOnce(Response.json({ticket: 'new'})));
    const pending = hermesWebappHost().buildWsUrl('/api/ws', {profile:'main'});
    const leave = bindHermesWorkspace('project-b', 'deck_builder', true);
    const restored = bindHermesWorkspace('project-a', 'deck_builder', true);
    leave();
    try {
      complete(Response.json({ticket: 'old'}));
      await expect(pending).rejects.toThrow('no connected agent workspace');
      const url = new URL(await hermesPtyUrl('builder', terminal));
      expect(url.searchParams.get('channel')).toMatch(/^card\.[a-f0-9]{64}$/);
      expect(url.searchParams.get('ticket')).toBe('new');
    } finally { restored(); }
  });

  const local = 'http://127.0.0.1:4173';
  const health = (auth_required: boolean) => Response.json({ok: true, auth_required});
  const profiles = () => Response.json({profiles: [{name: 'main'}]});

  it('keeps an authorized Joomla tab usable across reloads without another launch', async () => {
    window.sessionStorage.setItem(sessionKey(), token);
    const requests = vi.fn<typeof fetch>(async path => path === '/api/health' ? health(false) : profiles());
    vi.stubGlobal('fetch', requests);
    expect(await checkJoomlaSession(local)).toBe('ready');
    expect(await checkJoomlaSession(local)).toBe('ready');
    expect(requests.mock.calls.filter(([path]) => path === '/api/profiles')
      .map(([,init]) => (init?.headers as Headers).get('X-Hermes-Session-Token'))).toEqual([token, token]);
    expect(requests.mock.calls.every(([,init]) => !init?.method || init.method === 'GET')).toBe(true);
  });

  it('accepts a gated browser login without forwarding a stale private tab credential', async () => {
    window.sessionStorage.setItem(sessionKey(), 'stale');
    const requests = vi.fn<typeof fetch>().mockResolvedValueOnce(health(true)).mockResolvedValueOnce(profiles())
      .mockResolvedValueOnce(Response.json({ticket:'one-use'}));
    vi.stubGlobal('fetch', requests);
    expect(await checkJoomlaSession(local)).toBe('ready');
    expect(requests.mock.calls[1][1]?.credentials).toBe('same-origin');
    expect((requests.mock.calls[1][1]?.headers as Headers).has('X-Hermes-Session-Token')).toBe(false);
    const url = new URL(await hermesPtyUrl('builder', terminal));
    expect(url.searchParams.has('token')).toBe(false);
    expect(url.searchParams.get('ticket')).toBe('one-use');
    expect((requests.mock.calls[2][1]?.headers as Headers).has('X-Hermes-Session-Token')).toBe(false);
  });

  it('mints a fresh signed-in terminal ticket for each attach and keeps the native channel stable only within the same tab and Card', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: true, __HERMES_BASE_PATH__: '/root/' });
    let number = 0;
    const requests = vi.fn<typeof fetch>(async () => Response.json({ ticket: 'once-' + ++number }));
    vi.stubGlobal('fetch', requests);
    const open = async (params: Record<string,string> = terminal) => new URL(await hermesPtyUrl('builder', params));
    const first = await open({ ...terminal, resume: 'builder-bot-chat-tip' });
    const second = await open();
    expect(first.pathname).toBe('/root/api/pty');
    expect(first.searchParams.get('profile')).toBe('builder');
    expect(first.searchParams.get('attach')).toBe('tab-a');
    expect(first.searchParams.get('resume')).toBe('builder-bot-chat-tip');
    expect(second.searchParams.has('resume')).toBe(false);
    expect(first.searchParams.get('ticket')).toBe('once-1');
    expect(second.searchParams.get('ticket')).toBe('once-2');
    expect(first.searchParams.has('native_dial')).toBe(false);
    const channel = first.searchParams.get('channel');
    expect(channel).toMatch(/^[A-Za-z0-9._-]{1,128}$/);
    expect(second.searchParams.get('channel')).toBe(channel);
    expect((await open({...terminal, attach:'tab-b'})).searchParams.get('channel')).not.toBe(channel);
    expect((await open({...terminal, channel:terminal.channel+'-other'})).searchParams.get('channel')).not.toBe(channel);
    expect(requests).toHaveBeenCalledTimes(4);
    expect(requests.mock.calls.every(([path,init]) => path === '/root/api/auth/ws-ticket'
      && init?.credentials === 'same-origin' && init.method === 'POST')).toBe(true);
  });

  it('never falls back to a bare terminal URL or another authentication path after ticket denial', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: true });
    const requests = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(null,{status:401}))
      .mockResolvedValueOnce(Response.json({ticket:' '}));
    vi.stubGlobal('fetch', requests);
    await expect(hermesPtyUrl('builder', terminal)).rejects.toThrow('401');
    await expect(hermesPtyUrl('builder', terminal)).rejects.toThrow('terminal ticket');
    expect(requests).toHaveBeenCalledTimes(2);
  });

  it('keeps a private terminal on the launch grant and fails closed without one', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: false });
    const requests = vi.fn<typeof fetch>();
    vi.stubGlobal('fetch', requests);
    await expect(hermesPtyUrl('builder', terminal)).rejects.toThrow('Run hermes webapp');
    window.sessionStorage.setItem(sessionKey(), token);
    const url = new URL(await hermesPtyUrl('builder', terminal));
    expect(url.searchParams.get('token')).toBe(token);
    expect(url.searchParams.has('ticket')).toBe(false);
    expect(requests).not.toHaveBeenCalled();
  });

  it('retires a terminal request on a Project switch before it can attach', async () => {
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp', __HERMES_AUTH_REQUIRED__: true });
    let complete!: (response:Response) => void;
    const requested = new Promise<void>(resolve => vi.stubGlobal('fetch', () =>
      new Promise<Response>(done => { complete = done; resolve(); })));
    const pending = hermesPtyUrl('builder', terminal);
    await requested;
    const leave = bindHermesWorkspace('project-b', 'deck_builder', true);
    try {
      complete(Response.json({ticket:'old'}));
      await expect(pending).rejects.toThrow('no connected agent workspace');
    } finally { leave(); }
  });

  it('requires the native Webapp and a verified login on the local gateway', async () => {
    const gateway = 'http://127.0.0.1:9120';
    const http = vi.fn<typeof fetch>().mockResolvedValueOnce(health(false))
      .mockResolvedValueOnce(health(true)).mockResolvedValueOnce(profiles());
    vi.stubGlobal('fetch', http);
    expect(await checkJoomlaSession(gateway)).toBe('blocked');
    expect(http).not.toHaveBeenCalled();
    Object.assign(window, { __HERMES_UI_SURFACE__: 'webapp' });
    expect(await checkJoomlaSession(gateway)).toBe('blocked');
    expect(await checkJoomlaSession(gateway)).toBe('ready');
  });

  it('keeps private launches on the exact workstation and refuses missing and revoked grants', async () => {
    const requests = vi.fn<typeof fetch>().mockResolvedValueOnce(health(false))
      .mockResolvedValueOnce(health(false)).mockResolvedValueOnce(new Response(null, {status:401}));
    vi.stubGlobal('fetch', requests);
    expect(await checkJoomlaSession('http://example.org')).toBe('blocked');
    expect(requests).not.toHaveBeenCalled();
    expect(await checkJoomlaSession(local)).toBe('launch');
    expect(requests).toHaveBeenCalledTimes(1);
    window.sessionStorage.setItem(sessionKey(), 'revoked');
    expect(await checkJoomlaSession(local)).toBe('launch');
    expect(requests).toHaveBeenCalledTimes(3);
  });

  it('separates sign-in, denial and a service outage and never admits an unverified response', async () => {
    const requests = vi.fn<typeof fetch>().mockRejectedValueOnce(new TypeError('offline'))
      .mockResolvedValueOnce(health(false));
    vi.stubGlobal('fetch', requests);
    const hosted = 'https://workspace.example.org';
    expect(await checkJoomlaSession(local)).toBe('unavailable');
    expect(await checkJoomlaSession(hosted)).toBe('blocked');
    for (const [result, state] of [
      [new Response(null, {status:401}), 'login'], [new Response(null, {status:403}), 'blocked'],
      [new Response(null, {status:503}), 'unavailable'], [new Response('<html>'), 'unavailable'],
      [Response.json({error:'wrong response'}), 'unavailable'], [profiles(), 'ready'],
    ] as const) {
      requests.mockResolvedValueOnce(health(true)).mockResolvedValueOnce(result);
      expect(await checkJoomlaSession(hosted)).toBe(state);
    }
  });

  it('connects automatically with the authenticated Webapp cookie without a tab grant', async () => {
    const host = window as HermesHostWindow;
    host.__HERMES_UI_SURFACE__ = 'webapp';
    host.__HERMES_AUTH_REQUIRED__ = true;
    const fetcher = vi.fn<typeof fetch>(async () => new Response('{}'));
    vi.stubGlobal('fetch', fetcher);
    await hermesWebappHost().fetchJSON?.('/api/plugins');
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][1]?.credentials).toBe('same-origin');
    expect((fetcher.mock.calls[0][1]?.headers as Headers).has('X-Hermes-Session-Token')).toBe(false);
  });

  it('requires the official launch on a private host with no browser grant', async () => {
    (window as HermesHostWindow).__HERMES_UI_SURFACE__ = 'webapp';
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    await expect(hermesWebappHost().fetchJSON?.('/api/plugins')).rejects.toThrow('Run hermes webapp');
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('reconnects automatically when the local runtime replaces its credential', async () => {
    (window as HermesHostWindow).__HERMES_UI_SURFACE__ = 'webapp';
    window.sessionStorage.setItem(sessionKey(), 'expired');
    const fetcher = vi.fn<typeof fetch>(async () => {
      const expired = window.sessionStorage.getItem(sessionKey()) !== token;
      window.sessionStorage.setItem(sessionKey(), token);
      return new Response('{}', { status: expired ? 401 : 200 });
    });
    vi.stubGlobal('fetch', fetcher);
    await expect(hermesWebappHost().fetchJSON?.('/api/plugins')).resolves.toEqual({});
    expect(fetcher.mock.calls.map(([,init]) => (init?.headers as Headers).get('X-Hermes-Session-Token')))
      .toEqual(['expired', token]);
  });

  it('rejects an expired write and refuses a signed-out tab credential', async () => {
    (window as HermesHostWindow).__HERMES_UI_SURFACE__ = 'webapp';
    window.sessionStorage.setItem(sessionKey(), token);
    const session = hermesWebappHost();
    const fetcher = vi.fn<typeof fetch>(async () => {
      window.sessionStorage.setItem(sessionKey(), 'replacement');
      return new Response('{}', {status:401});
    });
    vi.stubGlobal('fetch', fetcher);
    await expect(session.fetchJSON?.('/api/plugins', {method:'POST'})).rejects.toThrow();
    window.sessionStorage.clear();
    await expect(session.fetchJSON?.('/api/plugins')).rejects.toThrow('Run hermes webapp');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('mints a profile-scoped one-use ticket for the generated Gateway client', async () => {
    const host = window as HermesHostWindow;
    host.__HERMES_UI_SURFACE__ = 'webapp';
    host.__HERMES_AUTH_REQUIRED__ = false;
    window.sessionStorage.setItem(sessionKey(), token);
    const fetcher = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ ticket: 'one-use-ticket' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }));
    vi.stubGlobal('fetch', fetcher);

    const url = new URL(await hermesWebappHost().buildWsUrl('/api/ws', { profile: 'main' }));

    expect(url.pathname).toBe('/api/ws');
    expect(url.searchParams.get('profile')).toBe('main');
    expect(url.searchParams.get('native_dial')).toBe('browser');
    expect(url.searchParams.get('ticket')).toBe('one-use-ticket');
    expect(fetcher).toHaveBeenCalledWith(
      '/api/webapp/socket-ticket?socket=gateway&profile=main',
      expect.objectContaining({
        method: 'POST',
        credentials: 'same-origin',
        headers: expect.any(Headers),
      }),
    );
    const headers = fetcher.mock.calls[0][1]?.headers as Headers;
    expect(headers.get('X-Hermes-Session-Token')).toBe(token);
  });

  it('uses the Webapp browser credential for authenticated plugin HTTP', async () => {
    const host = window as HermesHostWindow;
    host.__HERMES_UI_SURFACE__ = 'webapp';
    window.sessionStorage.setItem(sessionKey(), token);
    const fetcher = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }));
    vi.stubGlobal('fetch', fetcher);

    await expect(hermesWebappHost().fetchJSON?.('/api/plugins'))
      .resolves.toEqual({ ok: true });
    const headers = fetcher.mock.calls[0][1]?.headers as Headers;
    expect(headers.get('X-Hermes-Session-Token')).toBe(token);
  });
});
