// Entity: IDD
// Relationship: Reads the public provider model catalogs for the Card editor without exposing provider credentials.

import type { ConfiguredModelOption } from './models.config';

type CatalogProvider = 'openrouter' | 'nous';
type CatalogStatus = 'live' | 'stale' | 'unavailable';
type CatalogSnapshot = { models: ConfiguredModelOption[]; fetchedAt: number };

const CATALOG_URLS: Record<CatalogProvider, string> = {
  openrouter: 'https://openrouter.ai/api/v1/models',
  nous: 'https://inference-api.nousresearch.com/v1/models',
};
const CACHE_MS = 5 * 60_000;
const RETRY_MS = 30_000;
const snapshots = new Map<CatalogProvider, CatalogSnapshot>();
const attempts = new Map<CatalogProvider, number>();
const pending = new Map<CatalogProvider, Promise<{ models: ConfiguredModelOption[]; status: CatalogStatus }>>();

function pricingLabel(value: unknown): string {
  if (!value || typeof value !== 'object') return '';
  const pricing = value as Record<string, unknown>;
  if (typeof pricing.prompt !== 'string' || typeof pricing.completion !== 'string') return '';
  const input = Number(pricing.prompt) * 1_000_000;
  const output = Number(pricing.completion) * 1_000_000;
  if (!Number.isFinite(input) || !Number.isFinite(output) || input < 0 || output < 0) return '';
  return ` · $${Number(input.toFixed(6))} in / $${Number(output.toFixed(6))} out per 1M`;
}

/** Project only chat models; image-only and embedding endpoints cannot run a Card. */
export function projectCatalog(provider: CatalogProvider, payload: unknown): ConfiguredModelOption[] {
  const data = payload && typeof payload === 'object' ? (payload as { data?: unknown }).data : null;
  if (!Array.isArray(data)) throw new Error('model_catalog_invalid');
  const seen = new Set<string>();
  const models: ConfiguredModelOption[] = [];
  for (const item of data) {
    if (!item || typeof item !== 'object') continue;
    const row = item as Record<string, unknown>;
    const id = typeof row.id === 'string' ? row.id.trim() : '';
    if (!id || id.length > 256 || seen.has(id)) continue;
    const architecture = row.architecture && typeof row.architecture === 'object'
      ? row.architecture as Record<string, unknown> : {};
    const outputs = Array.isArray(architecture.output_modalities) ? architecture.output_modalities : [];
    const endpoints = Array.isArray(row.endpoints) ? row.endpoints : [];
    if (!outputs.includes('text') && !endpoints.some(value => typeof value === 'string' && value.endsWith('/chat/completions'))) continue;
    const name = typeof row.name === 'string' && row.name.trim() ? row.name.trim() : id;
    const parameters = Array.isArray(row.supported_parameters) ? row.supported_parameters : null;
    const note = parameters && !parameters.includes('tools') ? ' (tools not listed)' : '';
    seen.add(id);
    models.push({ provider, key: id, label: `${name}${note}${pricingLabel(row.pricing)}`, providerModelId: id, default: false });
  }
  if (!models.length) throw new Error('model_catalog_empty');
  return models.sort((left, right) => left.label.localeCompare(right.label));
}

async function readCatalog(provider: CatalogProvider): Promise<{ models: ConfiguredModelOption[]; status: CatalogStatus }> {
  const now = Date.now();
  const cached = snapshots.get(provider);
  if (cached && now - cached.fetchedAt < CACHE_MS) return { models: cached.models, status: 'live' };
  const ongoing = pending.get(provider);
  if (ongoing) return ongoing;
  if (now - (attempts.get(provider) || 0) < RETRY_MS) {
    return { models: cached?.models || [], status: cached ? 'stale' : 'unavailable' };
  }
  attempts.set(provider, now);
  const request = (async () => {
    try {
      const response = await fetch(CATALOG_URLS[provider], { signal: AbortSignal.timeout(8_000) });
      if (!response.ok) throw new Error('model_catalog_request_failed');
      const models = projectCatalog(provider, await response.json());
      snapshots.set(provider, { models, fetchedAt: Date.now() });
      return { models, status: 'live' as const };
    } catch {
      return { models: cached?.models || [], status: cached ? 'stale' as const : 'unavailable' as const };
    } finally {
      pending.delete(provider);
    }
  })();
  pending.set(provider, request);
  return request;
}

export async function listCardEditorModels() {
  const [openrouter, nous] = await Promise.all([readCatalog('openrouter'), readCatalog('nous')]);
  return {
    models: [
      ...openrouter.models,
      ...nous.models,
    ],
    status: { openrouter: openrouter.status, nous: nous.status },
  };
}
