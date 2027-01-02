# LiquidAIty Spatial XR — start here

**Status: in development. Experimental visual Glasses Mode; physical hardware integration is not tested or complete.**

LiquidAIty Spatial XR is the canvas-first glasses direction for the same workspace: the graph fills the view, chat pulls aside, voice remains available, and Lunar Bioluminescence Optical Film turns the surface into a translucent HUD over the room.

## What actually works today

- CodeForest is built into LiquidAIty and shares its Liquid Film appearance.
- Projects → **Glasses mode** enables the transparent Optical Film for that Project.
- In Glasses Mode the chat is hidden without unmounting; its pull tab restores it. A floating Voice button uses the existing Main voice control while chat is hidden.
- The same graph data, labels, icons, agents and tools remain on their existing authorities.

## What is still a start

- Native VITURE SDK integration, a simulator, gesture recognition, phone-controller sessions and the full display-profile system are not implemented. The [interaction contract](../../client/src/features/spatial/interactionContract.ts) is an unwired vocabulary.
- [spatialXR.ts](../../client/src/features/spatial/spatialXR.ts) is the source Entity seed. [Spatial XR](../../docs/entities/spatial-xr.md) is its entity page.
- The supplied SDK is unpacked outside the repository at `C:\Users\jerem\OneDrive\Desktop\LiquidAIty-Spatial-XR-Start\vituresdk`; its README there records the inspected capabilities.

## Concept art

These are AI-generated pitch concepts, not current product screenshots.

![From screen-bound to spatial trading](images/from-screen-bound-to-spatial-trading.png)

![LiquidAIty across desktop, phone and glasses](images/liquidaity-across-desktop-phone-and-glasses.png)

An offline [concept mockup](mockup.html) is also in this folder. It is not wired to the app; it only sketches the desired canvas-first composition.

## Final Lunar Bioluminescence colour reference

The supplied final palette references: nine anchor harmonies and the 29-section ButterflyWheel direction.

![ButterflyWheel Lunar Bioluminescence palette key](images/butterflywheel-lunar-bioluminescence-keys.png)

![ButterflyWheel Lunar Bioluminescence wheel](images/butterflywheel-lunar-bioluminescence-wheel.png)
