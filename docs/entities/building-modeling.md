# Building Modeling

Connects the NRGSIM workspace and Inspector to project-authorized building modeling operations.

## Source

- [`agent-products/nrgsim/client/src/components/energy/ModelInputs.tsx`](../../agent-products/nrgsim/client/src/components/energy/ModelInputs.tsx)

  Renders contextual SDK-bound controls using the recovered slider, exact-entry and category patterns inside the shared inspector.

- [`agent-products/nrgsim/client/src/components/energy/NrgsimWorkspace.tsx`](../../agent-products/nrgsim/client/src/components/energy/NrgsimWorkspace.tsx)

  Connects the recovered Three.js viewport and the shared inspector to real Project-owned OSM edits, saved cases and SQL comparisons.

- [`agent-products/nrgsim/services/construction_library.py`](../../agent-products/nrgsim/services/construction_library.py)

  Supplies actual category-specific constructions from the installed Application OSM library with source identity, without applying a standards baseline.

## Associated tests

- [`agent-products/nrgsim/services/test_construction_controls.py`](../../agent-products/nrgsim/services/test_construction_controls.py)
- [`agent-products/nrgsim/services/test_input_controls.py`](../../agent-products/nrgsim/services/test_input_controls.py)
- [`agent-products/nrgsim/services/test_modeling_tools.py`](../../agent-products/nrgsim/services/test_modeling_tools.py)

## Additional implementation files

- [`agent-products/nrgsim/services/input_controls.py`](../../agent-products/nrgsim/services/input_controls.py)
- [`agent-products/nrgsim/services/modeling_tools.py`](../../agent-products/nrgsim/services/modeling_tools.py)
- [`agent-products/nrgsim/services/routes.py`](../../agent-products/nrgsim/services/routes.py)
- [`agent-products/nrgsim/services/sizing_controls.py`](../../agent-products/nrgsim/services/sizing_controls.py)
- [`agent-products/nrgsim/services/verify_construction_http.py`](../../agent-products/nrgsim/services/verify_construction_http.py)
- [`agent-products/nrgsim/services/verify_modeler_http.py`](../../agent-products/nrgsim/services/verify_modeler_http.py)
- [`agent-products/nrgsim/services/verify_workspace_http.py`](../../agent-products/nrgsim/services/verify_workspace_http.py)
- [`agent-products/nrgsim/services/workspace_operations.py`](../../agent-products/nrgsim/services/workspace_operations.py)
- [`apps/backend/src/routes/nrgsim.routes.ts`](../../apps/backend/src/routes/nrgsim.routes.ts)
- [`apps/backend/src/services/pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts)
- [`apps/python-models/app/application_operation_catalog.py`](../../apps/python-models/app/application_operation_catalog.py)
- [`client/src/pages/agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx)

## Related Entities

- [CodeGraph](codegraph.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
- [Agent Builder](agent-builder.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
- [Agent Input](agent-input.md) shares [`agentbuilder.tsx`](../../client/src/pages/agentbuilder.tsx).
- [Application Transport](application-transport.md) shares [`pythonRailsClient.ts`](../../apps/backend/src/services/pythonRailsClient.ts).
