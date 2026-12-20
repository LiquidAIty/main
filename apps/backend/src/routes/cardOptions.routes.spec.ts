// Entity: Credentials
// Relationship: Checks that a missing or rejected OpenAI key cannot fetch models from a different authentication route.
// Entity: IDD
// Relationship: This file verifies the Card options route returns the Python-owned projection and catalog status and fails closed on malformed output.

import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import express from 'express';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  requestPythonRailsJson: vi.fn(),
  listCardEditorModels: vi.fn(),
  cardOpenAIEnvironment:vi.fn(),cardOpenAIMode:vi.fn(),
}));

vi.mock('../config/env',()=>({cardOpenAIEnvironment:mocks.cardOpenAIEnvironment,cardOpenAIMode:mocks.cardOpenAIMode}));
vi.mock('../services/pythonRailsClient', () => ({
  requestPythonRailsJson: mocks.requestPythonRailsJson,
}));
vi.mock('../llm/modelCatalog', () => ({ listCardEditorModels: mocks.listCardEditorModels }));

import router from './cardOptions.routes';

async function getOptions(resource='options'): Promise<Response> {
  const localFetch = fetch;
  const app = express();
  app.use('/api/cards', router);
  const server = await new Promise<Server>((resolve) => {
    const listening = app.listen(0, '127.0.0.1', () => resolve(listening));
  });
  try {
    const address = server.address() as AddressInfo;
    return await localFetch(`http://127.0.0.1:${address.port}/api/cards/${resource}`);
  } finally {
    await new Promise<void>((resolve, reject) => server.close(
      error => error ? reject(error) : resolve(),
    ));
  }
}

afterEach(() => {
  vi.resetAllMocks();
});
beforeEach(() => {
  mocks.cardOpenAIMode.mockReturnValue('unavailable');
  mocks.listCardEditorModels.mockResolvedValue({ models: [], status: { openrouter: 'live', nous: 'live' } });
});

describe('Card editor options route', () => {
  it('returns only the Python-owned field and catalog projection', async () => {
    mocks.requestPythonRailsJson.mockResolvedValue({
      fields: [{ id: 'modelKey', type: 'select' }],
      catalogs: { models: [{ id: 'model-one' }] },
    });

    const response = await getOptions();

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({
      ok: true,
      allowCodexAccount: false,
      openaiAccessMode: 'unavailable',
      fields: [{ id: 'modelKey', type: 'select' }],
      catalogs: { models: [{ id: 'model-one' }] },
      catalogStatus: { openrouter: 'live', nous: 'live' },
    });
    expect(mocks.requestPythonRailsJson).toHaveBeenCalledWith(
      '/card-editor/options',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('does not request API models without an explicitly configured credential',async()=>{
    mocks.cardOpenAIEnvironment.mockReturnValue({});
    const response=await getOptions('openai-models');
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({error:'openai_key_not_configured'});
  });

  it('treats a rejected API key as an authentication error without trying an account',async()=>{
    mocks.cardOpenAIEnvironment.mockReturnValue({OPENAI_API_KEY:'invalid-test-value'});
    const real=globalThis.fetch;
    const remote=vi.spyOn(globalThis,'fetch').mockImplementation((url,opts)=>{
      if(String(url).startsWith('http://127.0.0.1:'))return real(url,opts);
      return Promise.resolve(new Response('{}',{status:401}));
    });
    try{
      const response=await getOptions('openai-models');
      expect(response.status).toBe(401);
      expect(await response.json()).toEqual({error:'openai_api_authentication_failed'});
      expect(remote.mock.calls.filter(([url])=>String(url).startsWith('https:'))).toHaveLength(1);
    }finally{remote.mockRestore();}
  });

  it('fails closed when the Python projection is malformed', async () => {
    mocks.requestPythonRailsJson.mockResolvedValue({ fields: [] });

    const response = await getOptions();

    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({
      ok: false,
      error: 'runtime_options_unavailable',
    });
  });
});
