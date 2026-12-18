// Entity: Development Harness
// Relationship: Connects the running DSH profile to the local LiquidAIty development stack through an independent OAuth MCP identity and read-only local owner tools.

import path from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const PLUGIN_NAME = 'liquidaity-dev-harness';
const PACKAGE_NAME = '@local/liquidaity-dev-harness';
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '::1', '[::1]']);

function pluginDefaultProjectRoot() {
  try {
    return fileURLToPath(new URL('../../../', import.meta.url));
  } catch {
    return process.cwd();
  }
}

function loopbackUrl(raw, fallback) {
  const url = new URL(typeof raw === 'string' && raw.trim() ? raw.trim() : fallback);
  if (!['http:', 'https:'].includes(url.protocol) || !LOOPBACK_HOSTS.has(url.hostname.toLowerCase())) {
    throw new Error('LiquidAIty dev bridge URLs must be local loopback addresses');
  }
  return url;
}

function normalizeConfig(raw) {
  const value = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const projectRoot = path.resolve(
    typeof value.projectRoot === 'string' && value.projectRoot.trim()
      ? value.projectRoot
      : pluginDefaultProjectRoot(),
  );
  const mcpServerName = typeof value.mcpServerName === 'string' && value.mcpServerName.trim()
    ? value.mcpServerName.trim()
    : 'liquidaity';
  if (!/^[A-Za-z0-9_-]{1,32}$/.test(mcpServerName)) {
    throw new Error('mcpServerName must match [A-Za-z0-9_-]{1,32}');
  }
  const credentialKey = typeof value.credentialKey === 'string' && value.credentialKey.trim()
    ? value.credentialKey.trim()
    : 'mcp-client/liquidaity';
  if (!/^mcp-client\/\S+$/.test(credentialKey)) {
    throw new Error('credentialKey must begin with mcp-client/');
  }
  const clientId = typeof value.clientId === 'string' && value.clientId.trim()
    ? value.clientId.trim()
    : '';
  const scope = typeof value.scope === 'string' && value.scope.trim()
    ? value.scope.trim()
    : 'liquidaity.main';
  const mcpUrl = typeof value.mcpUrl === 'string' && value.mcpUrl.trim()
    ? new URL(value.mcpUrl.trim())
    : new URL('http://127.0.0.1:8765/mcp');
  if (!['http:', 'https:'].includes(mcpUrl.protocol)) {
    throw new Error('mcpUrl must be an http or https URL');
  }
  return {
    projectRoot,
    backendUrl: loopbackUrl(value.backendUrl, 'http://127.0.0.1:4000'),
    pythonRailsUrl: loopbackUrl(value.pythonRailsUrl, 'http://127.0.0.1:8003'),
    mcpUrl,
    appUrl: loopbackUrl(value.appUrl, 'http://127.0.0.1:4173/'),
    mcpServerName,
    credentialKey,
    clientId,
    scope,
    deckId: typeof value.deckId === 'string' && value.deckId.trim() ? value.deckId.trim() : 'deck_builder',
    attachMcp: value.attachMcp !== false,
  };
}

function errorMessage(error) {
  return (error instanceof Error ? error.message : String(error)).slice(0, 500);
}

async function fetchWithTimeout(url, init, signal, timeoutMs) {
  const signals = [AbortSignal.timeout(timeoutMs)];
  if (signal) signals.push(signal);
  return fetch(url, { ...init, signal: AbortSignal.any(signals) });
}

async function probeJson(url, signal, timeoutMs = 6000) {
  try {
    const response = await fetchWithTimeout(url, { headers: { accept: 'application/json' } }, signal, timeoutMs);
    const text = await response.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = null; }
    return { reachable: true, ok: response.ok, httpStatus: response.status, data };
  } catch (error) {
    return { reachable: false, ok: false, error: errorMessage(error) };
  }
}

class DevOwnerApi {
  constructor(baseUrl, timeoutMs = 10000) {
    this.baseUrl = baseUrl;
    this.timeoutMs = timeoutMs;
    this.cookie = '';
    this.userId = '';
    this.starting = null;
  }

  async startSession(signal) {
    const response = await fetchWithTimeout(
      new URL('/api/auth/start', this.baseUrl),
      {
        method: 'POST',
        headers: { accept: 'application/json', 'content-type': 'application/json' },
        body: '{}',
      },
      signal,
      this.timeoutMs,
    );
    const text = await response.text();
    if (!response.ok) {
      throw new Error(`local dev owner sign-in returned HTTP ${response.status}`);
    }
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
    const values = typeof response.headers.getSetCookie === 'function'
      ? response.headers.getSetCookie()
      : [response.headers.get('set-cookie') || ''];
    const cookie = values.flatMap((entry) => entry.split(/,(?=\s*sid=)/))
      .map((entry) => entry.trim().split(';', 1)[0])
      .find((entry) => entry.startsWith('sid='));
    if (!cookie) throw new Error('local dev owner sign-in did not return a session cookie');
    this.cookie = cookie;
    this.userId = typeof data.userId === 'string' ? data.userId : '';
  }

  async ensureSession(signal) {
    if (this.cookie) return;
    if (!this.starting) {
      this.starting = this.startSession(signal).finally(() => { this.starting = null; });
    }
    await this.starting;
  }

  async request(pathValue, signal) {
    if (typeof pathValue !== 'string' || !pathValue.startsWith('/api/')) {
      throw new Error('API path must start with /api/');
    }
    if (pathValue.length > 500 || /[\r\n]/.test(pathValue)) {
      throw new Error('API path is invalid');
    }
    const url = new URL(pathValue, this.baseUrl);
    if (url.origin !== this.baseUrl.origin || !url.pathname.startsWith('/api/') || url.pathname.includes('..')) {
      throw new Error('API path must stay on the local LiquidAIty backend');
    }
    await this.ensureSession(signal);
    let response = await fetchWithTimeout(url, {
      headers: { accept: 'application/json', cookie: this.cookie },
    }, signal, this.timeoutMs);
    if (response.status === 401) {
      this.cookie = '';
      await this.ensureSession(signal);
      response = await fetchWithTimeout(url, {
        headers: { accept: 'application/json', cookie: this.cookie },
      }, signal, this.timeoutMs);
    }
    return response;
  }

  async getJson(pathValue, signal) {
    const response = await this.request(pathValue, signal);
    const text = await response.text();
    let data;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      throw new Error(`local LiquidAIty API returned non-JSON HTTP ${response.status}`);
    }
    if (!response.ok) {
      const detail = data && typeof data.error === 'string' ? `: ${data.error}` : '';
      throw new Error(`local LiquidAIty API returned HTTP ${response.status}${detail}`);
    }
    return data;
  }

  async getText(pathValue, signal) {
    const response = await this.request(pathValue, signal);
    let text = await response.text();
    if (!response.ok) {
      throw new Error(`local LiquidAIty API returned HTTP ${response.status}`);
    }
    const truncated = text.length > 50000;
    if (truncated) text = text.slice(0, 50000);
    return {
      status: response.status,
      contentType: response.headers.get('content-type') || '',
      body: text,
      truncated,
    };
  }
}

function parseArgs(args, allowedKeys = []) {
  if (args === undefined) return {};
  if (!args || typeof args !== 'object' || Array.isArray(args)) {
    throw new Error('Tool arguments must be a JSON object');
  }
  const extra = Object.keys(args).filter((key) => !allowedKeys.includes(key));
  if (extra.length) throw new Error(`Unexpected argument: ${extra[0]}`);
  return args;
}

function optionalString(args, key) {
  const value = args[key];
  if (value === undefined) return undefined;
  if (typeof value !== 'string' || !value.trim() || value.length > 200) {
    throw new Error(`${key} must be a non-empty string of at most 200 characters`);
  }
  return value.trim();
}

function textTool(name, description, parameters, execute) {
  return {
    name,
    description,
    parameters: {
      type: 'object',
      properties: parameters,
      additionalProperties: false,
    },
    host: 'independent',
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: String(value) }],
    },
    async execute(args, exec) {
      return JSON.stringify(await execute(args, exec), null, 2);
    },
  };
}

function compactMcpStatus(status) {
  if (!status || typeof status !== 'object') return status;
  const result = { state: status.state };
  for (const field of ['reason', 'attempt', 'toolCount', 'connectedAt', 'nextRetryAtMs', 'lastError', 'result']) {
    if (status[field] !== undefined) result[field] = status[field];
  }
  return result;
}

function mcpReadinessSubset(data) {
  if (!data || typeof data !== 'object') return null;
  const result = {};
  for (const field of [
    'ok', 'state', 'catalogState', 'catalogReady', 'completedCatalogFamilies',
    'unavailableCatalogFamilies', 'toolCount', 'uniqueToolCount', 'catalogVersion',
    'sourceRevision', 'sourceCurrent', 'sourceSha256', 'currentSourceSha256', 'processId',
  ]) {
    if (data[field] !== undefined) result[field] = data[field];
  }
  return result;
}

function accountCopy() {
  const title = 'LiquidAIty';
  const detail = {
    disconnected: 'Connect your own account to the LiquidAIty MCP server.',
    waitingBrowser: 'Finish signing in to LiquidAIty in the browser page that opened.',
    authorizing: 'Completing LiquidAIty authorization.',
    connecting: 'Connecting to LiquidAIty.',
    connected: 'Connected to LiquidAIty.',
    rejected: 'LiquidAIty rejected the authorization. Connect again.',
    scope: 'The authorization does not include the required permission. Connect again.',
  };
  return {
    title,
    connect: 'Connect LiquidAIty',
    activation: {
      title: 'Connect LiquidAIty',
      body: 'Connect your own account to use LiquidAIty Project tools in DeepSeek Harness.',
    },
    detail,
    signOut: {
      title: 'Disconnect LiquidAIty?',
      body: 'This removes the saved LiquidAIty authorization from DeepSeek Harness. LiquidAIty records remain in LiquidAIty.',
    },
    notice: {
      connected: 'LiquidAIty connected.',
      signedOut: 'LiquidAIty disconnected.',
    },
  };
}

function buildTools(ctx, config, api) {
  const webServer = typeof ctx.get === 'function' ? ctx.get('webServer') : undefined;
  const dshOrigin = typeof webServer?.getOrigin === 'function' ? webServer.getOrigin() : null;
  const oauthCallbackPath = `/mcp/oauth/callback/${createHash('sha256').update(config.credentialKey).digest('hex')}`;
  const oauthCallbackUrl = dshOrigin ? new URL(oauthCallbackPath, dshOrigin).href : null;
  const statusTool = textTool(
    'liquidaity_dev_status',
    'Check the local LiquidAIty development stack: backend and Python rails health, MCP readiness and source freshness, the local owner session, and this DSH profile\'s LiquidAIty MCP connection state. Read-only.',
    {},
    async (args, exec) => {
      parseArgs(args);
      const [backend, pythonRails, mcpHealth] = await Promise.all([
        probeJson(new URL('/api/health', config.backendUrl), exec.signal),
        probeJson(new URL('/health', config.pythonRailsUrl), exec.signal),
        probeJson(new URL('/health/ready', config.mcpUrl), exec.signal),
      ]);
      let ownerSession;
      try {
        const payload = await api.getJson('/api/projects', exec.signal);
        ownerSession = {
          authenticated: true,
          userId: api.userId || null,
          projectCount: Array.isArray(payload?.projects) ? payload.projects.length : 0,
        };
      } catch (error) {
        ownerSession = { authenticated: false, error: errorMessage(error) };
      }
      const dshMcpServers = (ctx.mcpManager?.list?.() || [])
        .filter((entry) => entry.name === config.mcpServerName)
        .map((entry) => ({
          name: entry.name,
          configured: entry.configured,
          status: compactMcpStatus(entry.status),
          ...(entry.authorization ? { authorization: entry.authorization } : {}),
        }));
      let dshPresets = null;
      let dshPresetError = null;
      try {
        const agentPresets = typeof ctx.get === 'function' ? ctx.get('agentPresets') : undefined;
        if (agentPresets && typeof agentPresets.list === 'function') {
          const presets = await agentPresets.list();
          dshPresets = presets.map((preset) => ({
            id: preset.id,
            name: preset.name ?? null,
            ...(preset.broken ? { broken: preset.broken } : {}),
          }));
        }
      } catch (error) {
        dshPresetError = errorMessage(error);
      }
      return {
        plugin: PLUGIN_NAME,
        checkedAt: new Date().toISOString(),
        urls: {
          app: config.appUrl.href,
          backend: config.backendUrl.origin,
          pythonRails: config.pythonRailsUrl.origin,
          mcp: config.mcpUrl.href,
        },
        services: {
          backend: backend.reachable
            ? { reachable: true, ok: backend.ok, httpStatus: backend.httpStatus }
            : backend,
          pythonRails: pythonRails.reachable
            ? { reachable: true, ok: pythonRails.ok, httpStatus: pythonRails.httpStatus }
            : pythonRails,
          mcp: {
            reachable: mcpHealth.reachable,
            ok: mcpHealth.ok,
            httpStatus: mcpHealth.httpStatus,
            readiness: mcpReadinessSubset(mcpHealth.data),
            ...(mcpHealth.error ? { error: mcpHealth.error } : {}),
          },
        },
        localOwnerSession: ownerSession,
        mcpBinding: {
          attachMcp: config.attachMcp,
          serverName: config.mcpServerName,
          credentialKey: config.credentialKey,
          scope: config.scope,
          clientIdConfigured: Boolean(config.clientId),
          oauthCallbackUrl,
        },
        dshMcpServers,
        dshPresets,
        ...(dshPresetError ? { dshPresetError } : {}),
      };
    },
  );

  const connectTool = textTool(
    'liquidaity_dev_connect',
    'Start or reuse the native DeepSeek Harness OAuth authorization for the LiquidAIty MCP connection. Returns the authorization page URL when one is waiting for the user in a browser; it does not approve or bypass consent. Use this only when the LiquidAIty account is not yet connected or needs reauthorization.',
    {},
    async (args, exec) => {
      parseArgs(args);
      if (!config.attachMcp) throw new Error('LiquidAIty MCP attachment is disabled in this bundle configuration');
      const attempt = await ctx.mcpManager.startAuthorization(config.mcpServerName);
      return {
        serverName: config.mcpServerName,
        phase: attempt.phase,
        authorizationUrl: attempt.authorizationUrl || null,
        lastError: attempt.lastError || null,
        note: attempt.authorizationUrl
          ? 'Open authorizationUrl in a browser on the machine running DeepSeek Harness and complete sign-in there.'
          : 'Authorization is in progress. Check liquidaity_dev_status for the current phase.',
      };
    },
  );

  const projectTool = textTool(
    'liquidaity_dev_project',
    'Read the selected local LiquidAIty Project\'s saved Card roster, enabled state, wire topology, and deck revision through DSH\'s own local owner session. Returns identifiers and configuration summaries, not prompts or secrets. Read-only.',
    {
      projectId: { type: 'string', description: 'Optional Project id. Omit when the local owner has exactly one Project.' },
      deckId: { type: 'string', description: 'Optional deck id. Defaults to deck_builder.' },
    },
    async (args, exec) => {
      const parsed = parseArgs(args, ['projectId', 'deckId']);
      const requestedProjectId = optionalString(parsed, 'projectId');
      const requestedDeckId = optionalString(parsed, 'deckId') || config.deckId;
      const payload = await api.getJson('/api/projects', exec.signal);
      const projects = (Array.isArray(payload?.projects) ? payload.projects : [])
        .filter((project) => project && typeof project.id === 'string');
      let project;
      if (requestedProjectId) {
        project = projects.find((candidate) => candidate.id === requestedProjectId);
        if (!project) throw new Error('Project was not found in the local owner session');
      } else if (projects.length === 1) {
        project = projects[0];
      } else {
        const choices = projects.map((candidate) => `${candidate.id} (${candidate.name})`).join(', ');
        throw new Error(projects.length
          ? `Pass projectId to choose one of: ${choices}`
          : 'The local owner session has no Projects');
      }
      const deckPayload = await api.getJson(
        `/api/projects/${encodeURIComponent(project.id)}/decks/${encodeURIComponent(requestedDeckId)}`,
        exec.signal,
      );
      const deck = deckPayload?.deck || {};
      const nodes = Array.isArray(deck.nodes) ? deck.nodes : [];
      const edges = Array.isArray(deck.edges) ? deck.edges : [];
      return {
        project: {
          id: project.id,
          name: typeof project.name === 'string' ? project.name : '',
          code: typeof project.code === 'string' ? project.code : null,
        },
        deckId: requestedDeckId,
        revision: deckPayload?.meta?.deckRevision ?? null,
        hermesBound: deckPayload?.meta?.hermesBound === true,
        cards: nodes.slice(0, 100).map((card) => ({
          id: String(card.id || ''),
          title: String(card.title || ''),
          enabled: card.enabled !== false,
          profile: card.runtime?.profile ?? null,
          mode: card.runtime?.mode ?? null,
          revision: card._cardRevisionId ?? null,
        })),
        wires: edges.slice(0, 200).map((edge) => ({
          id: String(edge.id || ''),
          source: String(edge.source || ''),
          target: String(edge.target || ''),
          edgeType: String(edge.edgeType || ''),
          enabled: edge.enabled !== false,
        })),
        truncated: {
          cards: nodes.length > 100,
          wires: edges.length > 200,
        },
      };
    },
  );

  const apiReadTool = textTool(
    'liquidaity_dev_api_read',
    'Read a bounded GET response from the local LiquidAIty owner API when no more specific tool exists. The path must start with /api/ and stays on the configured local backend. Read-only.',
    {
      path: { type: 'string', description: 'A GET path beginning with /api/, for example /api/projects.' },
    },
    async (args, exec) => {
      const parsed = parseArgs(args, ['path']);
      const pathValue = optionalString(parsed, 'path');
      if (!pathValue) throw new Error('path is required');
      return api.getText(pathValue, exec.signal);
    },
  );

  return [statusTool, connectTool, projectTool, apiReadTool];
}

export const name = PLUGIN_NAME;
export const inject = ['tools', 'mcpManager'];

export function apply(ctx, rawConfig) {
  const config = normalizeConfig(rawConfig);
  const api = new DevOwnerApi(config.backendUrl);

  if (config.attachMcp) {
    ctx.mcpManager.register(config.mcpServerName, {
      transport: 'streamable-http',
      url: config.mcpUrl.href,
      toolLoading: 'on-demand',
      toolCallTimeoutMs: 180000,
      startupTimeoutMs: 30000,
      oauth: {
        credentialKey: config.credentialKey,
        ...(config.clientId ? { clientId: config.clientId } : {}),
        scope: config.scope,
      },
    });
  }

  ctx.inject(['mcpAccounts'], (scope) => {
    scope.effect(() => scope.mcpAccounts.register({
      server: config.mcpServerName,
      packageName: PACKAGE_NAME,
      copy: accountCopy(),
    }), 'liquidaity-dev: DSH connector account');
  });

  for (const tool of buildTools(ctx, config, api)) {
    ctx.tools.register(tool);
  }
}
