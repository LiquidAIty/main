# Material references and implementation

## Light and perception

- [Apple Materials](https://developer.apple.com/design/human-interface-guidelines/materials), [Meet Liquid Glass](https://developer.apple.com/videos/play/wwdc2025/219/) and [spatial interfaces](https://developer.apple.com/videos/play/wwdc2023/10076/) describe foreground controls that respond to surroundings. Apply this to a small set of interactive layers. A chat document needs its own reading treatment. Avoid repeating glass on every paragraph.
- [Physically Based Rendering, §9.3](https://www.pbr-book.org/4ed/Reflection_Models/Specular_Reflection_and_Transmission) explains refraction and angle-dependent reflection. A thin bright edge and a largely clear center suggest grazing reflection. A fixed CSS highlight approximates the effect and cannot reproduce view-dependent refraction.
- [OpenStax on thin films](https://openstax.org/books/college-physics/pages/27-7-thin-film-interference) links interference to wavelength, thickness and refractive index. Preserve the existing Code iridescence. A rainbow perimeter on every object destroys its meaning.
- [Surface tension](https://openstax.org/books/college-physics/pages/11-8-cohesion-and-adhesion-in-liquids-surface-tension-and-capillary-action), [viscosity](https://openstax.org/books/college-physics/pages/12-4-viscosity-and-laminar-flow-poiseuilles-law) and [caustics](https://developer.nvidia.com/gpugems/gpugems/part-i-natural-effects/chapter-2-rendering-water-caustics) suggest continuity, damping and concentrated light. A wall can catch the light while grabbed. Windows do not need simulated water, oscillation or idle waves.

## Browser choices

Use a single [backdrop filter](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/backdrop-filter) per outer surface. The following is an illustrative starting point for a panel token, subject to contrast checks on the actual application. Keep the foreground outside the filter.

```css
.instrument {
  background: rgba(28, 38, 43, .96);
  box-shadow: inset 1px 1px rgba(231, 252, 255, .3), inset -1px -1px rgba(9, 18, 25, .24);
}
@supports (backdrop-filter: blur(2px)) {
  .instrument {
    background: linear-gradient(130deg, #ffffff12, transparent 27%), rgba(23, 32, 37, .26);
    backdrop-filter: blur(2px) saturate(112%);
  }
}
@media (prefers-reduced-transparency: reduce) {
  .instrument { background: #1d282f; backdrop-filter: none; }
}
@media (prefers-reduced-motion: reduce) {
  .instrument { transition: none; animation: none; }
}
```

Keep fallback declarations first. Support for [reduced transparency](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/prefers-reduced-transparency) varies. Test [reduced motion](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/prefers-reduced-motion) separately. The [SVG displacement primitive](https://developer.mozilla.org/en-US/docs/Web/SVG/Reference/Element/feDisplacementMap) shifts sampled pixels. Support for a primitive alone does not establish that an SVG URL works in backdrop filtering. Reject it if it distorts content or requires a second full scene. Keep WebGL materials in the existing renderer.

Use [composited transitions](https://web.dev/articles/animations-guide) where possible. A direct resize still needs layout. Coalesce changes within a frame and end transient rendering when the gesture or verified activity stops. Never promote every control into its own permanent GPU layer.
