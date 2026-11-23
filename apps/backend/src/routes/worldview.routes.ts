/**
 * Entity: WorldView
 * Relationship: WorldView exposes readiness and persisted Project capability controls.
 */

import { Router } from 'express';
import { requestPythonRailsJson, PythonRailsHttpError } from '../services/pythonRailsClient';
import { requireOwnedProject } from './projectAccess';
import {
  createProjectWorldviewCapabilityStore,
  type ProjectWorldviewCapabilityStore,
} from './projectWorldviewCapabilities';
import {
  authorizeProject,
  patchProjectWorldviewCapabilityHandler,
  projectWorldviewCapabilitiesHandler,
  worldviewReadinessHandler,
  type ProjectAuthorizer,
} from './worldviewRouteHandlers';

export function createWorldviewRouter({
  fetcher = fetch,
  capabilityStore = createProjectWorldviewCapabilityStore(),
  projectAuthorizer = authorizeProject,
}: {
  fetcher?: typeof fetch;
  capabilityStore?: ProjectWorldviewCapabilityStore;
  projectAuthorizer?: ProjectAuthorizer;
} = {}) {
  const router = Router();

  router.get('/readiness', worldviewReadinessHandler(fetcher));
  router.get('/projects/:projectId/capabilities',
    projectWorldviewCapabilitiesHandler(projectAuthorizer, capabilityStore));
  router.get('/projects/:projectId/sites', async (req, res) => {
    try {
      const access = await requireOwnedProject(req, res, String(req.params.projectId || '').trim());
      if (!access) return;
      const query = new URLSearchParams({ projectId: access.projectId });
      for (const key of ['siteId', 'query', 'checkSources']) {
        if (typeof req.query[key] === 'string') query.set(key, req.query[key]);
      }
      return res.json(await requestPythonRailsJson('/knowgraph/sites?' + query, { method: 'GET' }));
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : 503)
        .json({ error: 'worldview_site_evidence_unavailable' });
    }
  });
  router.patch('/projects/:projectId/capabilities/:capabilityId',
    patchProjectWorldviewCapabilityHandler(projectAuthorizer, capabilityStore));

  return router;
}

export default createWorldviewRouter();
