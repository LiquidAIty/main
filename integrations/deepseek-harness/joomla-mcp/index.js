// Entity: Development Harness
// Relationship: Registers the installed Joomla MCP server with DSH's native MCP client and exposes OAuth connect/status helpers without creating another Joomla server.

const SERVER_NAME = 'joomla';

function textTool(name, description, parameters, execute) {
  return {
    name,
    description,
    parameters: { type: 'object', properties: parameters, additionalProperties: false },
    host: 'independent',
    output: { schema: { type: 'string' }, render: (_args, value) => [{ type: 'text', text: String(value) }] },
    async execute(args, exec) {
      return JSON.stringify(await execute(args, exec), null, 2);
    },
  };
}

function compactStatus(entry) {
  return {
    name: entry.name,
    configured: entry.configured,
    status: entry.status,
    ...(entry.authorization ? { authorization: entry.authorization } : {}),
  };
}

export const name = 'joomla-mcp-connector';
export const inject = ['tools', 'mcpManager'];

export function apply(ctx) {
  ctx.mcpManager.register(SERVER_NAME, {
    transport: 'streamable-http',
    url: 'http://127.0.0.1:8087/api/index.php/v1/mcp',
    toolLoading: 'on-demand',
    toolCallTimeoutMs: 60000,
    startupTimeoutMs: 30000,
    oauth: {
      credentialKey: 'mcp-client/joomla',
      scope: 'mcp:read mcp:write',
    },
  });

  ctx.tools.register(textTool(
    'joomla_mcp_status',
    'Read DSH native MCP connection status for the installed Joomla MCP server. Read-only.',
    {},
    async () => {
      const entries = (ctx.mcpManager?.list?.() || []).filter((entry) => entry.name === SERVER_NAME);
      return { serverName: SERVER_NAME, connections: entries.map(compactStatus) };
    },
  ));

  ctx.tools.register(textTool(
    'joomla_mcp_connect',
    'Start or reuse the native DeepSeek Harness OAuth authorization for the Joomla MCP connection. Returns the authorization URL; it does not approve or bypass Joomla consent.',
    {},
    async () => {
      const attempt = await ctx.mcpManager.startAuthorization(SERVER_NAME);
      return {
        serverName: SERVER_NAME,
        phase: attempt.phase,
        authorizationUrl: attempt.authorizationUrl || null,
        lastError: attempt.lastError || null,
        note: attempt.authorizationUrl
          ? 'Open authorizationUrl in a browser, sign in to Joomla, and approve this DSH client. Do not share the URL or authorization code.'
          : 'Authorization is in progress. Check joomla_mcp_status.',
      };
    },
  ));
}
