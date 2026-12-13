// @vitest-environment jsdom
// @vitest-environment-options {"url":"https://workspace.example.org/agentbuilder"}
// Entity: Authentication
// Relationship: Exercises both Joomla login decisions and verifies that logout reaches each session owner independently.
// Entity: Projects
// Relationship: Checks that Project access requires a real authenticated list and preserves the requested workspace across account navigation.

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { checkWorkspaceAccess, signOutOfWorkspace, workspaceDestination } from './workspaceSession';

const send = vi.fn<typeof fetch>();
const health = () => Response.json({ ok: true, auth_required: true });
const grant = () => Response.json({ profiles: [] });

beforeEach(() => {
  vi.stubEnv('MODE', 'joomla');
  vi.stubGlobal('fetch', send);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  send.mockReset();
  window.history.replaceState(null, '', '/agentbuilder');
});

it('requests no Project data before a workspace sign-in', async () => {
  send.mockResolvedValueOnce(health()).mockResolvedValueOnce(new Response(null, { status: 401 }));
  expect(await checkWorkspaceAccess()).toBe('login');
  expect(send.mock.calls.map(c=>c[0])).toEqual(['/api/health','/api/profiles']);
});

it('distinguishes a missing Project login, refusal, downtime and an authenticated empty account', async () => {
  for (const [reply, expected] of [
    [new Response(null, {status:401}), 'account'],
    [new Response(null, {status:403}), 'blocked'],
    [new Response(null, {status:503}), 'unavailable'],
    [new Response('<html>Sign in</html>'), 'unavailable'],
    [Response.json({ ok: false, projects: [] }), 'unavailable'],
    [Response.json({ ok: true, projects: {} }), 'unavailable'],
    [Response.json({ ok: true, projects: [] }), 'ready'],
    [Response.json({ ok: true, projects: [{id:'a'}] }), 'ready'],
  ] as const) {
    send.mockResolvedValueOnce(health()).mockResolvedValueOnce(grant()).mockResolvedValueOnce(reply);
    expect(await checkWorkspaceAccess()).toBe(expected);
    expect(send).toHaveBeenLastCalledWith('/product/api/projects',expect.objectContaining({
      cache:'no-store', redirect:'error', credentials:'same-origin',
    }));
  }
  send.mockResolvedValueOnce(health()).mockResolvedValueOnce(grant()).mockRejectedValueOnce(new Error('offline'));
  expect(await checkWorkspaceAccess()).toBe('unavailable');
});

it('preserves the Project, view and fragment while ignoring untrusted return paths', () => {
  const target = '/tradingui?projectId=second&workspace=chart#watch';
  window.history.replaceState({}, '', target);
  expect(workspaceDestination()).toBe(target);
  for (const state of [{destination:target}, {usr:{destination:target}}]) {
    window.history.replaceState(state, '', '/login');
    expect(workspaceDestination()).toBe(target);
  }
  for (const destination of ['//other.example','/agentbuilder/../admin','/tradingui\\evil','/login','https://other.example']) {
    window.history.replaceState({destination}, '', '/signup?projectId=private#hold');
    expect(workspaceDestination()).toBe('/agentbuilder?projectId=private#hold');
  }
  window.history.replaceState({destination:target}, '', '/agentbuilder?projectId=explicit');
  expect(workspaceDestination()).toBe('/agentbuilder?projectId=explicit');
});

it.each([0,1])('attempts both logout requests if service %i cannot be reached', async failed => {
  send.mockImplementation(async url => {
    if (url === ['/product/api/auth/logout','/auth/logout'][failed]) throw new Error('offline');
    return Response.json({ok:true});
  });
  await expect(signOutOfWorkspace()).rejects.toThrow();
  expect(send.mock.calls.map(c=>c[0])).toEqual(['/product/api/auth/logout','/auth/logout']);
});

it('requires a confirmed Project logout and accepts the browser manual redirect from the Gateway', async () => {
  const redirect = {ok:false,type:'opaqueredirect'} as Response;
  send.mockResolvedValueOnce(new Response('not a receipt')).mockResolvedValueOnce(redirect);
  await expect(signOutOfWorkspace()).rejects.toThrow();
  send.mockResolvedValueOnce(Response.json({ok:true})).mockResolvedValueOnce(redirect);
  await expect(signOutOfWorkspace()).resolves.toBeUndefined();
  expect(send.mock.calls.at(-1)).toEqual(['/auth/logout',expect.objectContaining({redirect:'manual',method:'POST'})]);
});
