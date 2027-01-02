# Spatial XR start

Status: **contract sketch only; not wired and not usable as a glasses feature yet.**

- `spatialXR.ts` is the source Entity descriptor for the idea, pitch, what is real today and the next steps. It is not yet rendered as a graph node.
- `interactionContract.ts` is the proposed versioned, typed action vocabulary. It has no dispatcher and deliberately exposes no arbitrary code or MCP action.
- The read-only VITURE SDK unpack, public headers, demo source review and next-step notes are in `C:\Users\jerem\OneDrive\Desktop\LiquidAIty-Spatial-XR-Start`.
- The next real slice is the simulator + shared dispatcher, then a typed native Windows bridge around the VITURE DLLs. Physical capabilities are unverified.
