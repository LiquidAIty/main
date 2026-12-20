# WorldView

Presents selected data layers, geographic evidence and authorized agent actions on the shared globe.

## Source

- [`apps/backend/src/routes/mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts)

  Authorizes the saved WorldView Card's exact view-control grant before routing to its active Project globe.

- [`apps/backend/src/routes/projectWorldviewCapabilities.ts`](../../apps/backend/src/routes/projectWorldviewCapabilities.ts)

  WorldView reads effective Project source capabilities and persists explicit user or WorldView-Card overrides while retaining the separately owned Main recommendation fields.

- [`apps/backend/src/routes/thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts)

  Correlates one bounded globe command and its exact mounted-view result over the existing authenticated Project stream, without retaining or replaying commands.

## Associated tests

- [`apps/backend/src/routes/worldview.routes.spec.ts`](../../apps/backend/src/routes/worldview.routes.spec.ts)
- [`apps/python-models/app/python_models/test_project_worldview.py`](../../apps/python-models/app/python_models/test_project_worldview.py)
- [`apps/python-models/app/python_models/test_worldview_operations.py`](../../apps/python-models/app/python_models/test_worldview_operations.py)

## Additional implementation files

- [`apps/backend/src/routes/worldview.routes.ts`](../../apps/backend/src/routes/worldview.routes.ts)
- [`apps/backend/src/routes/worldviewRouteHandlers.ts`](../../apps/backend/src/routes/worldviewRouteHandlers.ts)
- [`apps/python-models/app/graph_routes.py`](../../apps/python-models/app/graph_routes.py)
- [`apps/python-models/app/main.py`](../../apps/python-models/app/main.py)
- [`apps/python-models/app/main_worldview_operations.py`](../../apps/python-models/app/main_worldview_operations.py)
- [`apps/python-models/app/python_models/project_worldview.py`](../../apps/python-models/app/python_models/project_worldview.py)
- [`apps/python-models/app/python_models/worldsignals_client.py`](../../apps/python-models/app/python_models/worldsignals_client.py)
- [`apps/python-models/app/python_models/worldview_oil.py`](../../apps/python-models/app/python_models/worldview_oil.py)
- [`apps/python-models/app/python_models/worldview_oil_study.py`](../../apps/python-models/app/python_models/worldview_oil_study.py)
- [`client/src/components/worldsignal/GodsEyeSurface.tsx`](../../client/src/components/worldsignal/GodsEyeSurface.tsx)
- [`client/src/components/worldsignal/loadWorldViewNative.ts`](../../client/src/components/worldsignal/loadWorldViewNative.ts)
- [`client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts`](../../client/src/features/agentbuilder/state/useAgentBuilderKnowledgeGraphs.ts)
- [`client/src/features/worldview/WorldViewSiteEvidence.tsx`](../../client/src/features/worldview/WorldViewSiteEvidence.tsx)
- [`client/src/features/worldview/WorldViewSurface.tsx`](../../client/src/features/worldview/WorldViewSurface.tsx)
- [`client/src/features/worldview/projectWorldview.ts`](../../client/src/features/worldview/projectWorldview.ts)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)
- [`client/src/worldview-native.d.ts`](../../client/src/worldview-native.d.ts)
- [`client/vite.config.ts`](../../client/vite.config.ts)
- [`deploy/oci/worldview-server.mjs`](../../deploy/oci/worldview-server.mjs)
- [`scripts/start-worldview.ps1`](../../scripts/start-worldview.ps1)
- [`vite.config.ts`](../../vite.config.ts)

## Related Entities

- [CodeGraph](codegraph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [Project Knowledge Graph](project-knowledge-graph.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
- [ThinkGraph](thinkgraph.md) shares [`thinkGraph.routes.ts`](../../apps/backend/src/routes/thinkGraph.routes.ts).
- [Authentication](authentication.md) shares [`mcpInternal.routes.ts`](../../apps/backend/src/routes/mcpInternal.routes.ts).
