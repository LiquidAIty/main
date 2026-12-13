// @vitest-environment jsdom
// @vitest-environment-options {"url":"https://workspace.example.org/"}
// Entity: Application Shell
// Relationship: Tests the Joomla entry, account routes and protected workspace mounting with controlled HTTP responses.
// Entity: Authentication
// Relationship: Verifies that expired Project sessions, refused credentials and unavailable services never mount the signed-in UI.

import { act } from 'react';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Root } from 'react-dom/client';

let root: Root;
vi.mock('react-dom/client', async importOriginal => {
  const actual = await importOriginal<typeof import('react-dom/client')>();
  return { ...actual, createRoot: (el: HTMLElement) => (root = actual.createRoot(el)) };
});
vi.mock('./App', () => ({ default: () => <div>Mounted workspace</div> }));
vi.mock('./lib/frontendCrashDiagnostics', () => ({ installGlobalFrontendCrashHooks: vi.fn() }));

const send = vi.fn<typeof fetch>();
const target = '/tradingui?projectId=second&workspace=chart#watch';
function gateway() {
  return send.mockResolvedValueOnce(Response.json({ok:true,auth_required:true}))
    .mockResolvedValueOnce(Response.json({profiles:[]}));
}
beforeEach(() => {
  vi.resetModules();
  vi.stubEnv('MODE', 'joomla');
  vi.stubGlobal('fetch', send);
  window.history.replaceState(null, '', target);
  document.body.innerHTML = '<div id="root"></div>';
});
afterEach(() => {
  act(() => root?.unmount());
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  send.mockReset();
  document.body.innerHTML = '';
});

it('recovers an outage into the Project form, carries context through sign-up, and keeps credentials separate', async () => {
  gateway().mockResolvedValueOnce(new Response(null, {status:503}));
  await act(async () => { await import('./main'); });
  expect(screen.getByRole('status').textContent).toContain('temporarily unavailable');
  gateway().mockResolvedValueOnce(new Response(null, {status:401}));
  fireEvent.click(screen.getByRole('button', {name:'Retry'}));
  await screen.findByRole('heading', {name:'Sign in to your Projects'});
  expect(location.pathname).toBe('/login');
  expect(location.search + location.hash).toBe('?projectId=second&workspace=chart#watch');
  expect(screen.queryByText('Mounted workspace')).toBeNull();
  expect(screen.queryByLabelText('Username')).toBeNull();

  fireEvent.change(screen.getByLabelText('Email'), {target:{value:'fixture@example.invalid'}});
  const password = screen.getByLabelText('Password') as HTMLInputElement;
  fireEvent.change(password, {target:{value:'test input'}});
  send.mockResolvedValueOnce(Response.json({error:'Invalid email or password'}, {status:401}));
  fireEvent.click(screen.getByRole('button', {name:'Sign In'}));
  await screen.findByRole('alert');
  expect(password.value).toBe('');
  expect(send.mock.calls.at(-1)?.[0]).toBe('/product/api/auth/login');
  expect(JSON.parse(String(send.mock.calls.at(-1)?.[1]?.body))).toEqual({
    email:'fixture@example.invalid',password:'test input',
  });

  fireEvent.click(screen.getByRole('link', {name:'Sign up'}));
  await screen.findByRole('heading', {name:'Create a Project account'});
  expect(history.state.usr.destination).toBe(target);
  expect(location.pathname).toBe('/signup');
  fireEvent.change(screen.getByLabelText('Email'), {target:{value:'new@example.invalid'}});
  fireEvent.change(screen.getByLabelText('Password'), {target:{value:'separate input'}});
  send.mockResolvedValueOnce(Response.json({error:'Email already registered'}, {status:409}));
  fireEvent.click(screen.getByRole('button', {name:'Sign Up'}));
  expect((await screen.findByRole('alert')).textContent).toContain('already registered');
  expect(send.mock.calls.at(-1)?.[0]).toBe('/product/api/auth/signup');
  expect((screen.getByLabelText('Password') as HTMLInputElement).value).toBe('');
  fireEvent.click(screen.getByRole('link', {name:'Sign in'}));
  await waitFor(() => expect(location.pathname).toBe('/login'));
  expect(history.state.usr.destination).toBe(target);
  expect(screen.queryByText('Mounted workspace')).toBeNull();
  expect(send.mock.calls.some(([path])=>path==='/auth/password-login')).toBe(false);
});

it('restores the requested route on a valid Project session without relaunching a profile', async () => {
  history.replaceState({usr:{destination:target}}, '', '/login');
  gateway().mockResolvedValueOnce(Response.json({ok:true,projects:[{id:'second'}]}));
  await act(async () => { await import('./main'); });
  expect(screen.getByText('Mounted workspace')).toBeTruthy();
  expect(location.pathname + location.search + location.hash).toBe(target);
  expect(send.mock.calls.map(([url])=>url)).toEqual(['/api/health','/api/profiles','/product/api/projects']);
});

it('shows the workspace username first and preserves the whole incoming destination', async () => {
  send.mockResolvedValueOnce(Response.json({ok:true,auth_required:true}))
    .mockResolvedValueOnce(new Response(null,{status:401}));
  await act(async () => { await import('./main'); });
  expect(screen.getByLabelText('Username')).toBeTruthy();
  expect(screen.queryByLabelText('Email')).toBeNull();
  expect(history.state.destination).toBe(target);
  expect(send).toHaveBeenCalledTimes(2);
});
