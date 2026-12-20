// Entity: IDD
// Relationship: This file supplies current model choices to IDD materialization and returns validated runtime fields and catalogs for Card editing.

// Entity: Credentials
// Relationship: Reports the permitted OpenAI authentication method and rejects an invalid application key without exposing it.
import { cardOpenAIEnvironment, cardOpenAIMode } from '../config/env';
import { Router } from 'express';
import { listCardEditorModels } from '../llm/modelCatalog';
import { requestPythonRailsJson } from '../services/pythonRailsClient';

const cardOptionsRoutes = Router();
cardOptionsRoutes.get('/options', async (_req, res) => {
  try {
    const modelCatalog = await listCardEditorModels();
    const options = await requestPythonRailsJson('/card-editor/options', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        models: modelCatalog.models,
      }),
    }) as Record<string, unknown>;
    if (!Array.isArray(options?.fields) || !options.catalogs || typeof options.catalogs !== 'object') {
      throw new Error('runtime_options_invalid');
    }
    return res.json({
      ok: true,
      allowCodexAccount: res.locals.allowCodexAccount === true,
      openaiAccessMode: cardOpenAIMode(res.locals.allowCodexAccount === true),
      fields: options.fields,
      catalogs: options.catalogs,
      catalogStatus: modelCatalog.status,
    });
  } catch {
    return res.status(503).json({ ok: false, error: 'runtime_options_unavailable' });
  }
});

// Validate the selected API credential using metadata only. Never send a generation request.
cardOptionsRoutes.get('/openai-models', async (_req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  try {
    const key = cardOpenAIEnvironment().OPENAI_API_KEY;
    if (!key) return res.status(409).json({ error: 'openai_key_not_configured' });
    const result = await fetch('https://api.openai.com/v1/models', {
      method: 'GET', redirect: 'error', signal: AbortSignal.timeout(8000),
      headers: { Authorization: 'Bearer ' + key },
    });
    if (result.status === 401 || result.status === 403) return res.status(401).json({ error: 'openai_api_authentication_failed' });
    if (!result.ok) throw new Error('openai_catalog_unavailable');
    const catalog = await result.json() as { data?: Array<{id?: string}> };
    if (!Array.isArray(catalog.data)) throw new Error('openai_catalog_unavailable');
    return res.json({ models: catalog.data.flatMap(m => typeof m.id === 'string' ? [m.id] : []) });
  } catch {
    return res.status(503).json({ error: 'openai_catalog_unavailable' });
  }
});

export default cardOptionsRoutes;
