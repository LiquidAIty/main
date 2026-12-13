# Liquid Films

## Owner-approved baseline, December 13, 2026

Choose **Projects → Appearance → Liquid Film → Approved glass** for the accepted Joomla 1.1.18 surface from `8ab931ab9`. It is the earlier Dark setting. The fallback values in `client/src/components/graph/graphVisualTokens.ts` and the original message fills in `MainProjectChat.tsx` own that appearance. `filmTokens(approvedGlass)` returns an empty object. Preserve the fallback and compare it before changing an optical variable. Reset follows the configured Joomla default, which may differ from Approved glass.

At 1360 × 816 CSS pixels the signed-in workspace showed a square Main wall 420 px wide, a 10 px full-height divider, a 300 × 440 graph Inspector and 27 px layer switches. Main used 6 px of blur at 110% saturation. Inspector used 9 px at 126%. These are comparison measurements, never fixed layout requirements. Keep both independent of the camera.

[The owner's illustration](liquid-films-concept.png) shows the film family and reflected light. Use it to compare optical character only. The real controls, layout, artwork, planet positions, knowledge colors, river geometry and Magnetic remain authoritative in the product.

## Choosing and adjusting a film

| Choice | Intent |
| --- | --- |
| Approved glass | Recover the exact approved defaults, including original reading contrast |
| Clear Film | Neutral, minimal pigment over a readable background |
| Black Film | Neutral absorption with a narrow light-catching edge |
| Aqua Film | Restrained cooler color, useful against warm art |
| Amethyst Film | Violet tint on the controls, separate from Code meaning |
| Solar Gold Film | Warm reflection over the same charcoal environment |
| Custom Film | A validated six-digit sRGB hex swatch, bounded before compositing |

Use **Transmission** for the light entering the layer. Open **Optics** for density, blur and reflection. A change of hue preserves those settings. The fixed approved preset deliberately bypasses them. Start with transmission 70%, density 10, blur 3 px and reflection 55%. Restore the default through Reset. Use Reduce transparency when the content needs a solid background.

### What informed the material

- [Polarizing lenses](https://www.zeiss.com/vision-care/en/eye-health-and-care/sports-leisure/polarised-sunglasses-comfortable-vision-without-distracting-glare.html) reduce distracting glare. For this interface, keep highlights off glyphs and avoid repeated white reflections. CSS here has no physical polarization.
- [Gradient tints](https://www.zeiss.com/vision-care/us/eye-care-professionals/lenses/sunglasses-and-outdoor-lenses/lens-tinting.html) suggested varying pigment strength along the face. Preserve an open reading area away from reflected edges.
- [Neutral density](https://www.edmundoptics.com/knowledge-center/application-notes/optics/understanding-neutral-density-filters/) relates density to transmission logarithmically. For each role use `T = transmission / 100 × 10^(-density × relativeThickness / 100)`. The fill alpha is `1 − T`. Main uses relative thickness 1.35, Inspector 1 and tools 0.7. These values describe one layer in a CSS composite. They cannot predict measured display radiance.
- [Thin optical coatings](https://www.edmundoptics.com/knowledge-center/application-notes/lasers/an-introduction-to-optical-coatings) and [transparent window film specifications](https://multimedia.3m.com/mws/media/1645153O/3m-neutral-35-solar-control-window-film.pdf) distinguish reflected and transmitted light. Adjust reflection independently. Keep edge illumination and the shaded opposing inset localized. The one-pixel offset gives a thickness cue. It does not refract scene pixels. A displacement filter would need to preserve foreground text, pointer targets and the single rendered scene at the same cost. No such advantage was demonstrated.

## Implementation and scope

Use the existing `WorkspaceFilm` once on the workspace root. Choose role variables from `liquidFilm.css` and keep the fallback on the owning component. Sample the backdrop once per independent wall. Preserve the panel's dimensions, input handlers and relationship semantics.

```tsx
const choice = validFilm({ ...approvedGlass, preset: 'custom', tint: '#37ac74', transmission: 71 });
const style = filmTokens(choice);
// WorkspaceFilm applies these variables. Children keep their own styles and keys.
```

Use the existing Joomla Workspace Paper template **Liquid Film** settings for site defaults and optional Project defaults. Keep Project IDs out of the public markup. Only hashes and public appearance values are emitted. Hashing serves lookup, never access control. The client uses the owner-listed active Project to read its browser override, then the matching template Project, then site settings, then Approved glass. Unlisted Projects cannot write. The earlier device-wide key remains untouched and is never imported across accounts. This preference is local to the browser. When storage fails, show the temporary status. An editor sharing one Project with another customer needs a separate authenticated user key before per-user isolation can be claimed.

## Comparative findings

Analyst's hierarchy review, KnowGraph's optics references and Builder's source trace informed the experiment. A design recommendation does not verify rendering. Compare in signed-in Preview with [these checks](preview.md).

- With fixed text and camera, the six alternatives preserved the data and restored more detail through the Inspector at 3 px than the approved 9 px. Aqua showed background detail along Main's exposed margin at 4.05 px. The first trial also lost 10 px of scrollbar reservation and widened three layer controls by roughly 3 px each. Check the content box as well as the outer wall whenever a filter changes.
- The real Slides Inspector painted an extra 59% dark backing on illustrated pages. Test underlay changes at the actual scroll position. Concentrate reading contrast near labels and retain the approved fallback. Home clips artwork at Main's edge. An image beside Main cannot prove light transmission beneath it.
- Keep the approved preset as the default. Clearer art through a control can cost reading contrast. Never use a larger blur, stronger blue wash, full-surface darkening or another canvas as a general correction.
- Preserve direct dragging, short settling on release and reduced motion. At rest the film starts no animation, timers or extra scene draws. Check frame duration and actual painted contrast independently. Use the static surface when transparency is reduced, high contrast or forced colors are active, or backdrop filtering is unsupported.

## Preview decision for Joomla 1.1.21

Keep Approved glass as the default. The revised alternatives made the artwork easier to recognize at the same dimensions. Clear and Aqua let the edge of the saved 26-close First Solar chart show through the Slides panel. The approved material carries more frost. The user's approval applies to the original surface. The alternatives remain selectable.

- At 1360 × 816, compare only after all graph data has loaded and Top fit has finished. The initial camera was still changing while the renderer reported settled. After explicit Top fit, cycling all six variants and returning to Approved glass left the camera, measured planet centers, Main scroll offset, panel rectangles, 10.5 px layer type and 63 × 27 px layer switches unchanged. A stable scrollbar gutter cured the earlier three-pixel switch drift.
- A dark patch and shadow behind each slide caption looked blotchy on the bright spread. Remove it. A single graded coating beneath the text columns lets the real illustration through the thumbnail column without boxing every word. Retain the original backing for Approved glass. The shared 252 px Slides shell remained the same width. The manual reduced-transparency switch removed the blur and opaque backing prevented chart bleed-through.
- The settled graph reported 479 draw calls and a 13.5 ms draw sample before and after the complete film cycle. These are the last recorded render's values. They cannot establish compositor frame rate, sustained GPU use or worst-case text contrast. No permanent animation or second scene was introduced. Test the operating system preferences and actual composited pixels on target devices before certifying accessibility.
