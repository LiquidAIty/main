/**
 * Entity: Spatial XR
 * Relationship: Describes the in-development glasses display direction and its honest prototype status for the next implementation pass.
 */
// Source seed for the Spatial XR entity. No runtime adapter is connected yet.
export const SPATIAL_XR = Object.freeze({
  name: 'LiquidAIty Spatial XR',
  status: 'in-development',
  pitch: 'One LiquidAIty workspace, seen through a canvas-first smart-glasses mode: the whole graph opens up, chat becomes a pull-out reading layer, and the Lunar Bioluminescence Optical Film material lets the canvas breathe over the room instead of sitting on a black box.',
  why: 'Creators and innovators should be able to walk through their thinking, not read another dashboard.',
  today: [
    'Optical Film appearance profile, shared lunar palette and 29-section ButterflyWheel are implemented in the existing Liquid Film inspector.',
    'A versioned interaction-command vocabulary is sketched in interactionContract.ts; it is not wired to a dispatcher.',
    'The supplied VITURE Windows x64 SDK and demo source are unpacked for inspection outside this repository.',
  ],
  next: [
    'Simulated XR adapter: head pose plus normalized gestures drive the existing application actions.',
    'Display profiles: Desktop, Phone, Tablet, Spatial XR share the same state and authority paths.',
    'Native Windows bridge around the supplied VITURE DLLs, behind explicit capability detection.',
    'Physical hardware verification for pose, camera, display mode and compositor transparency.',
  ],
  honestLabel: 'In development — early source scaffold. No working XR simulator, native bridge or physical-device verification yet.',
} as const);
