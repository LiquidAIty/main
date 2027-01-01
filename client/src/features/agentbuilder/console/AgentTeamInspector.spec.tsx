/**
 * Entity: Agent Canvas
 * Relationship: Verifies the team inspector reads existing health and starts sessions only on request.
 */
// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import AgentTeamInspector from './AgentTeamInspector';

const gateway = vi.hoisted(() => vi.fn());
vi.mock('../../hermes/hermesHost', () => ({ hermesGateway: gateway }));

const agents = [
  { cardId: 'main-card', title: 'Main', profile: 'main', runtime: { running: true } },
  { cardId: 'builder-card', title: 'Builder', profile: 'builder', runtime: { available: true } },
  { cardId: 'learner-card', title: 'Learner', profile: 'agent-xvhztm' },
];

beforeEach(() => gateway.mockReset());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('shows existing health without opening or resuming a session', () => {
  render(<AgentTeamInspector agents={agents} />);
  const [main, builder, learner] = screen.getAllByRole('listitem');
  expect(within(main).getByText('Working')).toBeTruthy();
  expect(within(builder).getByText('Idle')).toBeTruthy();
  expect(within(learner).getByText('Status unavailable')).toBeTruthy();
  expect(gateway).not.toHaveBeenCalled();
});

it('creates a separate session through the selected profile only', async () => {
  const request = vi.fn().mockResolvedValue({ session_id: 'new-session' });
  gateway.mockResolvedValue({ request });
  render(<AgentTeamInspector agents={agents} />);
  fireEvent.click(screen.getByRole('button', { name: 'Start new session for Builder' }));
  await screen.findByText('New session started for Builder.');
  expect(gateway).toHaveBeenCalledExactlyOnceWith('builder');
  expect(request).toHaveBeenCalledExactlyOnceWith('session.create', {
    source: 'gui', follow_profile_config: true, request_id: expect.any(String),
  });
});

it('reports a create error without falling back to another action', async () => {
  const request = vi.fn().mockRejectedValue(new Error('Gateway unavailable'));
  gateway.mockResolvedValue({ request });
  render(<AgentTeamInspector agents={agents} />);
  fireEvent.click(screen.getByRole('button', { name: 'Start new session for Learner' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Learner: Gateway unavailable');
  expect(request).toHaveBeenCalledTimes(1);
});

it('checks canonical Bot Chat context without resuming existing sessions', async () => {
  const request = vi.fn()
    .mockResolvedValueOnce({ profiles: [{ name: 'main', canonical_session: { id: 'main-chat' } }] })
    .mockResolvedValueOnce({ context_tokens: 82000, context_length: 100000 });
  gateway.mockResolvedValue({ request });
  render(<AgentTeamInspector agents={agents} />);
  fireEvent.click(screen.getByRole('button', { name: 'Check context' }));
  await screen.findByText('Bot Chat context 82%');
  expect(request.mock.calls).toEqual([
    ['profiles.list', {}],
    ['session.stats', { session_id: 'main-chat' }],
  ]);
});

it('creates sessions for every agent after confirmation', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true);
  const request = vi.fn().mockResolvedValue({ session_id: 'new-session' });
  gateway.mockResolvedValue({ request });
  render(<AgentTeamInspector agents={agents} />);
  fireEvent.click(screen.getByRole('button', { name: 'New sessions for all' }));
  await screen.findByText('3 new sessions started.');
  expect(gateway.mock.calls).toEqual([['main'], ['builder'], ['agent-xvhztm']]);
  expect(request.mock.calls.map(([method]) => method)).toEqual(Array(3).fill('session.create'));
});
