# Spatial XR

**Status: in development — early source scaffold; not a working glasses feature.**

LiquidAIty Spatial XR is the canvas-first glasses direction: one shared LiquidAIty workspace, with the graph fully open, chat as a pull-out translucent reading layer, floating inspectors and the Lunar Bioluminescence Optical Film material. The same Projects, agents, tools, history and trading authority stay behind it.

The source seed [`client/src/features/spatial/spatialXR.ts`](../../client/src/features/spatial/spatialXR.ts) carries the pitch and honest status. [`interactionContract.ts`](../../client/src/features/spatial/interactionContract.ts) is an unwired typed vocabulary for future mouse, touch, voice, gesture, phone-controller and simulated-XR adapters.

## What is real today

- The existing Liquid Film inspector has the Optical Film profile, shared lunar palette and 29-section wheel.
- The supplied VITURE Windows x64 SDK and demo source are unpacked for inspection outside the repository.

## What is next

- A simulator adapter emitting normalized interactions through one shared dispatcher.
- Display profiles for Desktop, Phone, Tablet and Spatial XR.
- A native Windows bridge around the VITURE SDK DLLs with explicit capability detection.
- Physical hardware checks for pose, camera, display mode and transparent composition.

No simulator, native bridge or physical-hardware result exists yet.
