/**
 * Entity: WorldView
 * Relationship: Exposes WorldView readiness, Project source controls and authorized reads of site evidence and WorldSignals observations.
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
  router.get('/projects/:projectId/observations', async (req, res) => {
    try {
      const projectId = String(req.params.projectId || '').trim();
      if (!await projectAuthorizer(req, res, projectId)) return;
      const source = req.query.source;
      if (typeof source !== 'string' || !/^[a-z_]{1,40}$/.test(source)) {
        return res.status(400).json({ error: 'worldview_source_invalid' });
      }
      const controls = await capabilityStore.list(projectId);
      if (controls.some(entry => entry.capabilityId === source && !entry.enabled)) {
        return res.status(403).json({ error: 'worldview_source_disabled' });
      }
      const query = new URLSearchParams({ projectId, source });
      const data = await requestPythonRailsJson('/worldview/observations?' + query, {
        method: 'GET',
        headers: { 'X-LiquidAIty-Internal-MCP-Secret': String(process.env.LIQUIDAITY_INTERNAL_MCP_SECRET || '').trim() },
      });
      return res.set('Cache-Control', 'private, no-store').json(data);
    } catch (error) {
      return res.status(error instanceof PythonRailsHttpError ? error.status : 503)
        .json({ error: 'worldview_observations_unavailable' });
    }
  });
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
