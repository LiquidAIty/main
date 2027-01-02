# Lunar Bioluminescence colour clock

The shared appearance clock is pure mathematics in `client/src/components/graph/lunarBioluminescence.ts` (mirrored in CodeForest's `src/codeforest/lunarBioluminescence.ts`).

## The wheel is the lunar month

- **P** is the existing MoonCycler phase in `[0,1)`: 0 is new moon, 0.25 first quarter, 0.5 full, 0.75 last quarter.
- The continuous palette position is P. It is never snapped in Lunar mode.
- The wheel has **29 visual sections**, each `1/29` wide. Section `j` is centered at `(j + 0.5) / 29`; its displayed number is `j + 1`.
- **Nine harmony anchors** sit at `k/9` for k = 0…8. They interpolate independently for atmosphere, film and illumination in OKLab, wrapping from anchor 8 (Sapphire Dream) back to anchor 0 (Morpho).

| # | Harmony | Atmosphere | Film | Illumination |
|---|---|---|---|---|
| 0 | Morpho | `#243E80` | `#597ADD` | `#B6C9F4` |
| 1 | Ultraviolet | `#392469` | `#8057CA` | `#C6ADFA` |
| 2 | Orchid | `#49306F` | `#B64BC9` | `#F0B0E3` |
| 3 | Magenta Fire | `#64245C` | `#D64B98` | `#FFB6A1` |
| 4 | Coral Eclipse | `#532D63` | `#DB716E` | `#F6C0A4` |
| 5 | Solar Opal | `#44417D` | `#DCA384` | `#F9E0B2` |
| 6 | Periwinkle | `#414D91` | `#8F9DE8` | `#E8C6E7` |
| 7 | Electric Indigo | `#302675` | `#6554DC` | `#B0A2F7` |
| 8 | Sapphire Dream | `#223E75` | `#497BC4` | `#C2A6E8` |

**Lunar mode** follows the actual phase from the existing MoonCycler calculation. **Locked** holds a wheel section. Selecting a section locks it. **Optical Film** is an independent experimental material flag; it can be used with either mode.

## Light and day are separate

- Illuminated fraction: `I = (1 − cos(2πP)) / 2`. It changes glow, frost and reflection, not hue.
- Daylight blend **D** comes from the best existing MoonCycler dawn/dusk transition frame (`1` day, `0` night, smoothstep once). **N = 1 − D**.
- Base charcoal `#17171F`. With strengths `a(atm), b(film), g(illum), f(frost), r(reflection)`:
  - `a = .18 + .10N + .04I`
  - `b = .08 + .08N + .04I`
  - `g = .12 + .12N + .10I`
  - `f = .015 + .020N + .015I`
  - `r = .12 + .12N + .08I`
- Atmosphere background blends charcoal toward anchor A by `a`; material surfaces blend their neutral base toward anchor B by `b`; anchor C drives fine reflection, edge glow and frost.

## The Earth-clock perimeter

The existing local clock's fractional day `q` puts a soft illumination point on the viewport perimeter. Noon is top centre, evening right, midnight bottom, morning left. `derivePerimeterState(q, width, height, radius)` walks the rounded rectangle by uniform distance, not uniform angle, with the perimeter offset for that orientation. The supplied position transitions via CSS to the next existing clock update, so midnight rollover stays continuous and there is no second JS clock or animation loop.

Existing agent activity is a separate localized sweep. The permanent Sea Blue, Amber Orange, Plant Green and Silver Gray identity colours and graph/trading semantics do not rotate with the lunar palette.

## Sources

[Spatial XR start](README.md) · [Palette reference images](images/butterflywheel-lunar-bioluminescence-wheel.png) · [Pure engine](../../client/src/components/graph/lunarBioluminescence.ts) · [Tests](../../client/src/components/graph/lunarBioluminescence.spec.ts)
