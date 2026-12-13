// Entity: IDD
// Relationship: Verifies provider catalog projection keeps chat models and their exact routing identities.

import { afterEach, describe, expect, it, vi } from 'vitest';
import { listCardEditorModels, projectCatalog } from './modelCatalog';

const chat = (id: string, name = id) => ({ id, name,
  architecture: { output_modalities: ['text'] }, supported_parameters: ['tools'] });

afterEach(() => vi.unstubAllGlobals());

describe('provider model catalogs', () => {
  it('keeps distinct provider identities and excludes models that cannot run a chat Card', () => {
    const models = projectCatalog('nous', { data: [chat('org/new'), chat('org/new'),
      { id: 'org/embedding', architecture: { output_modalities: ['embeddings'] }, endpoints: ['/api/v1/embeddings'] },
      { ...chat('org/no-tools'), supported_parameters: [] },
    ] });
    expect(models.map(model => model.key)).toEqual(['org/new', 'org/no-tools']);
    expect(models[0]).toMatchObject({ provider: 'nous', providerModelId: 'org/new' });
    expect(models[1].label).toContain('(tools not listed)');
    expect(projectCatalog('openrouter', { data: [{ ...chat('org/priced'), pricing: {
      prompt: '0.00000014', completion: '0.00000054',
    } }] })[0].label).toContain('$0.14 in / $0.54 out per 1M');
  });

  it('reads both catalogs and preserves the provider for overlapping models', async () => {
    const request = vi.fn(async () => ({ ok: true, json: async () => ({ data: [chat('org/shared')] }) }));
    vi.stubGlobal('fetch', request);
    const catalog = await listCardEditorModels();
    expect(catalog.status).toEqual({ openrouter: 'live', nous: 'live' });
    expect(catalog.models.filter(model => model.key === 'org/shared').map(model => model.provider))
      .toEqual(['openrouter', 'nous']);
    expect(request).toHaveBeenCalledTimes(2);
    expect(catalog.models.some(model => model.provider === 'openai')).toBe(false);
  });

  it('keeps the available list when the other catalog is offline', async () => {
    vi.resetModules();
    const fresh = await import('./modelCatalog.js');
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.includes('nousresearch.com')) throw new Error('offline');
      return { ok: true, json: async () => ({ data: [chat('org/available')] }) };
    }));
    const catalog = await fresh.listCardEditorModels();
    expect(catalog.status).toEqual({ openrouter: 'live', nous: 'unavailable' });
    expect(catalog.models.some(model => model.provider === 'openrouter' && model.key === 'org/available')).toBe(true);
    expect(catalog.models.some(model => model.provider === 'nous')).toBe(false);
  });
});
