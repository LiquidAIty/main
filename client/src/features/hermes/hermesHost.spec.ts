// @vitest-environment jsdom
// Entity: Hermes UI Integration
// Relationship: Verifies the standalone LiquidAIty Webapp host mints one-use Hermes Gateway tickets and authenticates plugin HTTP requests without a dashboard SDK global.

import { afterEach, describe, expect, it, vi } from 'vitest';

import { checkJoomlaSession, closeHermesClientsForTests, hermesWebappHost } from './hermesHost';

type HermesHostWindow = Window & {
  __HERMES_AUTH_REQUIRED__?: boolean;
  __HERMES_BASE_PATH__?: string;
  __HERMES_UI_SURFACE__?: string;
};

const token = 's'.repeat(43);
function sessionKey(basePath = '') {
  return `hermes.webapp.session.v1:${JSON.stringify([window.location.origin, basePath])}`;
}

afterEach(() => {
  const host = window as HermesHostWindow;
  delete host.__HERMES_AUTH_REQUIRED__;
  delete host.__HERMES_BASE_PATH__;
  delete host.__HERMES_UI_SURFACE__;
  window.sessionStorage.clear();
  closeHermesClientsForTests();
  vi.unstubAllGlobals();
});

describe('Hermes Webapp host', () => {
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
    const requests = vi.fn<typeof fetch>().mockResolvedValueOnce(health(true)).mockResolvedValueOnce(profiles());
    vi.stubGlobal('fetch', requests);
    expect(await checkJoomlaSession(local)).toBe('ready');
    expect(requests.mock.calls[1][1]?.credentials).toBe('same-origin');
    expect((requests.mock.calls[1][1]?.headers as Headers).has('X-Hermes-Session-Token')).toBe(false);
    expect(new URL(await hermesWebappHost().buildWsUrl('/api/pty')).searchParams.has('token')).toBe(false);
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
