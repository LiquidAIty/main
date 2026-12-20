# Building Geometry

Turns read-only OpenStudio geometry into selectable 3D surfaces and preserves accepted building shapes.

## Source

- [`agent-products/nrgsim/client/src/components/energy/EnergyFacadeSurface.tsx`](../../agent-products/nrgsim/client/src/components/energy/EnergyFacadeSurface.tsx)

  Retains the recovered Three.js controls and can display accepted OpenStudio geometry without regenerating it from preview parameters.

- [`agent-products/nrgsim/client/src/features/energy/openStudioGeometry.ts`](../../agent-products/nrgsim/client/src/features/energy/openStudioGeometry.ts)

  Turns Python's read-only OpenStudio geometry projection into selectable Three.js meshes.

- [`agent-products/nrgsim/services/floor_geometry.py`](../../agent-products/nrgsim/services/floor_geometry.py)

  Creates core/perimeter floor cases and edits their existing vertices while preserving model assignments and matched boundaries.

## Associated tests

- [`agent-products/nrgsim/client/src/features/energy/openStudioGeometry.spec.ts`](../../agent-products/nrgsim/client/src/features/energy/openStudioGeometry.spec.ts)
- [`agent-products/nrgsim/services/test_floor_geometry.py`](../../agent-products/nrgsim/services/test_floor_geometry.py)
- [`agent-products/nrgsim/services/test_openstudio_block.py`](../../agent-products/nrgsim/services/test_openstudio_block.py)

## Additional implementation files

- [`agent-products/nrgsim/services/openstudio_block.py`](../../agent-products/nrgsim/services/openstudio_block.py)
- [`agent-products/nrgsim/services/verify_floor_http.py`](../../agent-products/nrgsim/services/verify_floor_http.py)
- [`agent-products/nrgsim/services/weather_view.py`](../../agent-products/nrgsim/services/weather_view.py)
