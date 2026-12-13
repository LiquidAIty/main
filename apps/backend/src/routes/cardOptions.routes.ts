// Entity: IDD
// Relationship: This file supplies current model choices to IDD materialization and returns validated runtime fields and catalogs for Card editing.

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
      fields: options.fields,
      catalogs: options.catalogs,
      catalogStatus: modelCatalog.status,
    });
  } catch {
    return res.status(503).json({ ok: false, error: 'runtime_options_unavailable' });
  }
});

export default cardOptionsRoutes;
