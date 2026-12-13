// @vitest-environment jsdom
// Entity: Projects
// Relationship: Checks URL selection, explicit changes, creation readback and lost authorization against the authenticated Project list.
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { applicationFetch } from '../../lib/applicationApi';
import { useBuilderProjects } from './useBuilderProjects';

vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
const request = vi.mocked(applicationFetch);
const projects = (...ids: string[]) => Response.json({ ok: true, projects: ids.map(id => ({ id })) });
const mount = () => renderHook(() => useBuilderProjects({ projectsApi: '/api/projects', workspaceView: 'canvas' }));
afterEach(() => {
  cleanup();
  request.mockReset();
  window.history.replaceState({}, '', '/agentbuilder');
});

it('keeps the workspace unbound until the URL is verified against the current account', async () => {
  let release!: (response: Response) => void;
  window.history.replaceState({}, '', '/agentbuilder?projectId=B&workspace=knowledge');
  request.mockReturnValueOnce(new Promise<Response>(resolve => { release = resolve; }));
  const { result } = mount();
  await waitFor(() => expect(request).toHaveBeenCalledOnce());
  expect(result.current.activeProject).toBe('');
  await act(async () => release(projects('A', 'B')));
  expect(result.current.activeProject).toBe('B');
  act(() => result.current.setActiveProjectWithUrl('unlisted'));
  expect(result.current.activeProject).toBe('B');
  expect(window.location.search).toBe('?projectId=B&workspace=knowledge');
});

it('never substitutes another Project for an explicitly unavailable destination', async () => {
  window.history.replaceState({}, '', '/agentbuilder?projectId=other-account');
  request.mockResolvedValueOnce(projects('A')).mockResolvedValueOnce(projects('A'));
  const initial = mount();
  await waitFor(() => expect(initial.result.current.builderProjects).toHaveLength(1));
  expect(initial.result.current.activeProject).toBe('');
  expect(window.location.search).toBe('?projectId=other-account');
  initial.unmount();
  const { result } = mount();
  await waitFor(() => expect(result.current.builderProjects).toHaveLength(1));
  expect(result.current.activeProject).toBe('');
  expect(result.current.projectsError).toBeTruthy();
  act(() => result.current.setActiveProjectWithUrl('A'));
  expect(result.current.activeProject).toBe('A');
  expect(result.current.projectsError).toBeNull();
  expect(window.location.search).toBe('?projectId=A');
});

it('honors a verified creation ahead of an old URL and clears access after revocation', async () => {
  request.mockResolvedValueOnce(projects('A')).mockResolvedValueOnce(projects('A', 'B'))
    .mockResolvedValueOnce(Response.json({ error: 'expired' }, { status: 401 }));
  const { result } = mount();
  await waitFor(() => expect(result.current.activeProject).toBe('A'));
  await act(async () => result.current.refreshProjects('after-create', 'B'));
  expect(result.current.activeProject).toBe('B');
  await act(async () => result.current.refreshProjects('check'));
  expect(result.current.activeProject).toBe('');
  expect(window.location.search).toBe('?projectId=B');
  expect(result.current.builderProjects).toEqual([]);
  expect(result.current.projectsError).toBeTruthy();
});

it('a late list cannot undo a newer selection or revive a former account', async () => {
  let release!: (response: Response) => void;
  request.mockReturnValueOnce(new Promise<Response>(resolve => { release = resolve; }))
    .mockResolvedValueOnce(projects('new-owner'));
  const { result } = mount();
  await waitFor(() => expect(request).toHaveBeenCalledOnce());
  await act(async () => result.current.refreshProjects('current', 'new-owner'));
  await act(async () => release(projects('old-owner')));
  expect(result.current.activeProject).toBe('new-owner');
  expect(result.current.builderProjects.map(row => row.id)).toEqual(['new-owner']);
});
