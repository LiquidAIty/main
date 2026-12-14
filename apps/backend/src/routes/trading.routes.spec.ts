/**
 * Entity: Trading
 * Relationship: Verifies authenticated Trading routes scope evaluations and historical reads and reject retired intervention requests.
 */

import express from 'express';
import type { AddressInfo } from 'node:net';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('./projectAccess', () => ({
  requireOwnedProject: vi.fn(async () => ({ ownerUserId: 'owner-one' })),
}));

import { createTradingRouter } from './trading.routes';
import { PythonRailsHttpError, requestPythonRailsJson } from '../services/pythonRailsClient';
import { requireOwnedProject } from './projectAccess';

const closers: Array<() => Promise<void>> = [];

afterEach(async () => {
  await Promise.all(closers.splice(0).map((close) => close()));
});

async function serve(
  requestRails = vi.fn<typeof requestPythonRailsJson>(async () => ({ ok: true })),
) {
  const app = express();
  app.use(express.json());
  app.use((req, _res, next) => {
    (req as any).userId = 'user-123';
    next();
  });
  app.use('/trading', createTradingRouter({ requestRails }));
  const server = await new Promise<ReturnType<typeof app.listen>>((resolve) => {
    const listening = app.listen(0, '127.0.0.1', () => resolve(listening));
  });
  closers.push(() => new Promise<void>((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));
  return {
    base: `http://127.0.0.1:${(server.address() as AddressInfo).port}/trading`,
    requestRails,
  };
}

describe('authenticated Trading presentation transport', () => {
  it('routes chart studies only after resolving the owner and never forwards strategy actions', async () => {
    const { base, requestRails } = await serve();
    const query = () => fetch(base+'/forecast/indicators', {method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({projectId:'alias',deckId:'deck',cardId:'quant',history:[],lines:[],action:'submit'})});
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_, res) => { res.sendStatus(404); return null; });
    expect((await query()).status).toBe(404);
    expect(requestRails).not.toHaveBeenCalled();
    vi.mocked(requireOwnedProject).mockResolvedValueOnce({ownerUserId:'owner',projectId:'canonical'});
    expect((await query()).status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith('/trading/forecast/indicators',expect.objectContaining({
      body:JSON.stringify({projectId:'canonical',deckId:'deck',cardId:'quant',history:[],lines:[]})}));
  });
  it('preserves the exact Quant risk diagnostic for presentation', async () => {
    const diagnostic = { status: 'ERROR', operation: 'portfolio.risk_distribution',
      reference: { proposalIds: ['signed-contribution'] }, reason: 'portfolio_risk_proposal_reference_unresolved',
      correctiveAction: 'Supply the signed pair.' };
    const requestRails = vi.fn<typeof requestPythonRailsJson>().mockRejectedValueOnce(new PythonRailsHttpError(400,
      diagnostic.reason, diagnostic));
    const { base } = await serve(requestRails);
    vi.mocked(requireOwnedProject).mockResolvedValueOnce({ projectId: 'owned', ownerUserId: 'owner-one' });
    const response = await fetch(base + '/portfolio/risk', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId: 'owned', deckId: 'deck', cardId: 'quant', portfolioCardId: 'trader',
        proposalIds: ['signed-contribution'] }) });
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual(diagnostic);
  });
  it('forwards fixed-profile evaluation on the existing authenticated route with a bounded timeout', async () => {
    const { base, requestRails } = await serve();
    const payload = { projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader', symbol: 'RDW', timeframe: '1Day' };
    expect((await fetch(base + '/forecast', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })).status).toBe(200);
    expect(JSON.parse(String(requestRails.mock.calls[0][1]?.body))).toEqual(payload);
    expect(requestRails.mock.calls[0][2]).toEqual(expect.objectContaining({ timeoutMs: 300_000, dispatcher: expect.any(Object) }));
    await fetch(base + '/forecasts?projectId=project-1&deckId=deck_builder&cardId=trader&kind=validation');
    expect(requestRails.mock.calls[1][0]).toContain('kind=validation');
  });
  it('forwards read-only saved chart context without running a forecast', async () => {
    const { base, requestRails } = await serve();
    const params = new URLSearchParams({ projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader',
      symbol: 'RDW', timeframe: '1Month', context: 'true', forecastId: 'run-1' });
    expect((await fetch(base + '/forecast/history?' + params)).status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith('/trading/forecast/history?' + params, { method: 'GET' });
  });

  it('scopes the forecast model audit to the owned Project and Card', async () => {
    const { base, requestRails } = await serve();
    vi.mocked(requireOwnedProject).mockResolvedValueOnce({ projectId: 'project-1', ownerUserId: 'owner-one' });
    const query = 'projectId=project-1&deckId=deck_builder&cardId=quant&audit=true';
    expect((await fetch(base + '/forecast/models?' + query)).status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith('/trading/forecast/models?' + query, { method: 'GET' });
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_req, res) => {
      res.status(403).end();
      return null;
    });
    expect((await fetch(base + '/forecast/models?' + query.replace('project-1', 'foreign'))).status).toBe(403);
    expect(requestRails).toHaveBeenCalledTimes(1);
  });
  it('forwards a saved-run cutoff for weekly chart history without running a forecast', async () => {
    const { base, requestRails } = await serve();
    const params = new URLSearchParams({ projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader',
      symbol: 'RDW', timeframe: '1Week', end: '2026-11-10T21:00:00Z' });
    expect((await fetch(base + '/forecast/history?' + params)).status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith('/trading/forecast/history?' + params, { method: 'GET' });
  });
  it('retains an explicit comparison only for an owned Project and forwards no supplied result', async () => {
    const { base, requestRails } = await serve();
    const body = { projectId: 'project-1', deckId: 'deck', cardId: 'trader', forecastId: 'forecast-1' };
    const request = { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...body, metrics: { invented: true } }) };
    expect((await fetch(base + '/forecasts/compare', request)).status).toBe(200);
    expect(requestRails).toHaveBeenCalledWith('/trading/forecasts/compare', expect.objectContaining({ method: 'POST' }));
    expect(JSON.parse(String(requestRails.mock.calls[0][1]?.body))).toEqual(body);
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_req, res) => { res.status(403).json({ error: 'forbidden' }); return null; });
    expect((await fetch(base + '/forecasts/compare', request)).status).toBe(403);
    expect(requestRails).toHaveBeenCalledTimes(1);
  });
  it('reads chart history for the exact forecast Card and rejects another Project before fetching data', async () => {
    const { base, requestRails } = await serve();
    const path = '/forecast/history?projectId=project-1&deckId=deck_builder&cardId=quant&symbol=SPY&timeframe=1Hour';
    expect((await fetch(base + path)).status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith('/trading' + path, { method: 'GET' });
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_req, res) => { res.status(403).json({ error: 'forbidden' }); return null; });
    expect((await fetch(base + path.replace('project-1', 'foreign'))).status).toBe(403);
    expect(requestRails).toHaveBeenCalledTimes(1);
  });
  it('does not generate forecasts for an unowned Project', async () => {
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_req, res) => { res.status(403).json({ error: 'forbidden' }); return null; });
    const { base, requestRails } = await serve();
    const response = await fetch(base + '/forecast', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ projectId: 'foreign', symbol: 'SPY' }) });
    expect(response.status).toBe(403);
    expect(requestRails).not.toHaveBeenCalled();
  });

  it('forwards one explicit forecast and scopes later reads to the same Project and Card', async () => {
    const { base, requestRails } = await serve();
    const payload = { projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader', symbol: 'SPY', timeframe: '1Day' };
    expect((await fetch(base + '/forecast', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })).status).toBe(200);
    expect(JSON.parse(String(requestRails.mock.calls[0][1]?.body))).toEqual(payload);
    await fetch(base + '/forecasts?projectId=project-1&deckId=deck_builder&cardId=trader&forecastId=f-1&compare=true');
    expect(requestRails.mock.calls[1][0]).toBe('/trading/forecasts?projectId=project-1&deckId=deck_builder&cardId=trader&forecastId=f-1&compare=true');
  });
  it('passes only exact saved Card state selectors to Python rails', async () => {
    const { base, requestRails } = await serve();
    const response = await fetch(
      `${base}/state?projectId=project-1&deckId=deck_builder&cardId=card_trading_workbench`,
    );

    expect(response.status).toBe(200);
    expect(requestRails).toHaveBeenCalledExactlyOnceWith(
      '/trading/state?projectId=project-1&deckId=deck_builder&cardId=card_trading_workbench&timeframe=5Min',
      { method: 'GET' },
    );
  });

  it.each(['RESUME', 'ENTER'])('rejects the retired intervention route for %s without calling Python rails', async action => {
    const { base, requestRails } = await serve();
    const response = await fetch(`${base}/intervene`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action }),
    });
    expect(response.status).toBe(404);
    expect(requestRails).not.toHaveBeenCalled();
  });

  it('forwards an exact owned paper execution close and scopes its broker readback', async () => {
    const { base, requestRails } = await serve();
    vi.mocked(requireOwnedProject).mockResolvedValueOnce({ projectId: 'owned', ownerUserId: 'owner-one' });
    const payload = { projectId: 'owned', deckId: 'deck', cardId: 'trader', executionId: 'execution-1',
      quantity: 100, limitPrice: '1.50', requestId: 'request-1' };
    const request = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) };
    expect((await fetch(`${base}/paper-orders/executions/close`, request)).status).toBe(200);
    expect(requestRails.mock.calls[0][0]).toBe('/trading/paper-orders/executions/close');
    expect(JSON.parse(String(requestRails.mock.calls[0][1].body))).toEqual(payload);
    expect(requestRails.mock.calls[0][1].headers).toHaveProperty('X-LiquidAIty-Internal-MCP-Secret');
    vi.mocked(requireOwnedProject).mockResolvedValueOnce({ projectId: 'owned', ownerUserId: 'owner-one' });
    expect((await fetch(`${base}/paper-orders/executions/execution-1?projectId=owned&deckId=deck&cardId=trader`)).status).toBe(200);
    expect(requestRails.mock.calls[1][0]).toBe('/trading/paper-orders/executions/execution-1?projectId=owned&deckId=deck&cardId=trader');
    vi.mocked(requireOwnedProject).mockImplementationOnce(async (_req, res) => { res.status(403).json({ error: 'forbidden' }); return null; });
    expect((await fetch(`${base}/paper-orders/executions/close`, request)).status).toBe(403);
    expect((await fetch(`${base}/paper-orders/portfolio`, request)).status).toBe(404);
    expect(requestRails).toHaveBeenCalledTimes(2);
  });

});
