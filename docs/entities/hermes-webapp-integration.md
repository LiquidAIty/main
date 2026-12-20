# Hermes Webapp Integration

Starts the native Hermes web host with the selected compiled renderer and refreshes changed plugins and idle Bot Chat tool schemas.

## Card credentials

The [Webapp launcher](../../scripts/start-hermes-webapp.ps1) removes inherited OpenAI key settings from its child environment and supplies the explicit [application credential](account-credentials.md) when configured. Hermes owns the user’s ChatGPT authentication and validates profile model choices. The launcher does not change saved Cards.

## Source

- [`scripts/start-hermes-webapp.ps1`](../../scripts/start-hermes-webapp.ps1)

  Refreshes changed plugins and idle Bot Chat MCP schemas and starts the native host using the selected compiled renderer.
