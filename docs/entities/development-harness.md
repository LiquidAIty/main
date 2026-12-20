# Development Harness

Connects the development harness to project tools, MCP services, Joomla and shared appearance settings.

## Source

- [`integrations/deepseek-harness/joomla-mcp/index.js`](../../integrations/deepseek-harness/joomla-mcp/index.js)

  Registers the installed Joomla MCP server with DSH's native MCP client and exposes OAuth connect/status helpers without creating another Joomla server.

- [`integrations/deepseek-harness/liquidaity-creator-theme/client.js`](../../integrations/deepseek-harness/liquidaity-creator-theme/client.js)

  Applies LiquidAIty's shared dark/blue/orange color tokens to DSH Creator through the official ThemeRuntime override service, with no layout or control changes.

- [`integrations/deepseek-harness/liquidaity-creator-theme/index.js`](../../integrations/deepseek-harness/liquidaity-creator-theme/index.js)

  Host half of the LiquidAIty Creator theme bundle. The client module owns the supported DSH theme token overlay.

## Additional implementation files

- [`integrations/deepseek-harness/liquidaity-dev/index.js`](../../integrations/deepseek-harness/liquidaity-dev/index.js)
