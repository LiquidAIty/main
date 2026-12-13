// @vitest-environment jsdom
// Entity: Authentication
// Relationship: Checks the signed-out Joomla view submits only to its browser session owner while retaining the separate product login.
// Entity: Credentials
// Relationship: Verifies masked input, clearing on refusal and separation of the workstation and product credentials.

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import Login from './login';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('asks for workstation credentials in LiquidAIty without exposing the gateway or launch process', async () => {
  const send = vi.fn<typeof fetch>().mockResolvedValue(new Response('refused', { status: 401 }));
  vi.stubGlobal('fetch', send);
  render(<MemoryRouter><Login workspaceDestination="/agentbuilder?workspace=home" /></MemoryRouter>);
  expect(screen.getByRole('heading').textContent).toBe('LiquidAIty');
  expect(document.body.textContent).not.toMatch(/Hermes|PowerShell|ticket|launch link|sign up/i);
  const username = screen.getByLabelText('Username');
  const password = screen.getByLabelText('Password') as HTMLInputElement;
  expect(password.type).toBe('password');
  fireEvent.change(username, { target: { value: 'operator' } });
  fireEvent.change(password, { target: { value: 'test input' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
  expect((await screen.findByRole('alert')).textContent).toMatch(/username and password/i);
  expect(send).toHaveBeenCalledTimes(1);
  const [url, request] = send.mock.calls[0];
  expect(url).toBe('/auth/password-login');
  expect(request).toMatchObject({ method: 'POST', credentials: 'same-origin', redirect: 'error' });
  expect(JSON.parse(String(request?.body))).toEqual({provider: 'basic', username: 'operator', password: 'test input'});
  expect(password.value).toBe('');
});

it('keeps the separate product email login and signup route', async () => {
  const send = vi.fn<typeof fetch>().mockResolvedValue(Response.json({ error: 'Invalid login' }, {status: 401}));
  vi.stubGlobal('fetch', send);
  render(<MemoryRouter><Login /></MemoryRouter>);
  expect(screen.getByRole('link', { name: 'Sign up' }).getAttribute('href')).toBe('/signup');
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'test@example.invalid' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'test input' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Invalid login');
  expect(send.mock.calls[0][0]).toBe('/api/auth/login');
});
