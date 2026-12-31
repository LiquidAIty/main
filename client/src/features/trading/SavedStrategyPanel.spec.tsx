// @vitest-environment jsdom
/**
 * Entity: Automated Trading Bots
 * Relationship: Verifies that Quant copies current strategy definitions into their own named saved definitions and reopens recorded versions.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { SavedStrategyPanel } from './SavedStrategyPanel';
import type { BotStrategy } from './TradingBotPanel';

vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const strategy: BotStrategy = {
  entry: { rules: [{ indicator: 'ema', comparison: 'above', length: 12 }] },
  short: { rules: [] }, exit: { rules: [] },
};

it('saves a named copy of the current rule draft as its own definition', async () => {
  const api = vi.mocked(applicationFetch);
  api.mockImplementation(async (_url, options) => {
    if (options?.method === 'POST') return new Response(JSON.stringify({ definition: { version: 1 } }));
    return new Response(JSON.stringify({ bots: [] }));
  });
  render(<SavedStrategyPanel scope={{ projectId: 'p', deckId: 'd', cardId: 'c' }} strategy={strategy}
    sourceName="Swing" canSave onOpen={() => undefined} onOpenBot={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: 'Make a copy' }));
  expect(screen.getByLabelText('Strategy name')).toHaveProperty('value', 'Swing copy');
  fireEvent.click(screen.getByRole('button', { name: 'Save new strategy' }));
  await waitFor(() => expect(api.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(true));
  const request = api.mock.calls.find(([, options]) => options?.method === 'POST');
  const body = JSON.parse(String(request?.[1]?.body));
  expect(body).toMatchObject({ projectId: 'p', deckId: 'd', name: 'Swing copy', rules: strategy });
  expect(await screen.findByText(/Saved Swing copy/)).toBeTruthy();
});

it('opens a saved strategy and its previous version without changing the definitions', async () => {
  const api = vi.mocked(applicationFetch);
  const previous = { ...strategy, entry: { rules: [{ indicator: 'ema', comparison: 'above', length: 20 }] } } as BotStrategy;
  api.mockResolvedValue(new Response(JSON.stringify({ bots: [{ botId: 'saved-swing', name: 'My copy', version: 2,
    rules: strategy, previousVersions: [{ version: 1, rules: previous }] }] })));
  const onOpen = vi.fn();
  render(<SavedStrategyPanel scope={{ projectId: 'p', deckId: 'd', cardId: 'c' }} strategy={strategy}
    canSave onOpen={onOpen} onOpenBot={() => undefined} />);
  fireEvent.click(screen.getByText('Saved strategies'));
  fireEvent.click(await screen.findByRole('button', { name: 'My copy · v2' }));
  expect(onOpen).toHaveBeenCalledWith(strategy, 'saved-swing');
  fireEvent.change(screen.getByLabelText('My copy previous versions'), { target: { value: '1' } });
  expect(onOpen).toHaveBeenCalledWith(previous, 'saved-swing');
});
