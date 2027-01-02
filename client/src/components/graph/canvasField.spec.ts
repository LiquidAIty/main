// Entity: Application Shell
// Relationship: Verifies the exact normalized field math and the directional OKLab grid colors consumed by the canvas renderer.
import { describe, expect, it } from 'vitest';
import { canvasFieldColor, fieldStrength, fieldT, hexChannels, horizontalGridColor, verticalGridColor } from '../../../../../../CodeForest/graph-ui/src/appearance/canvasField';
import { DEFAULT_DESIGN_TOKENS } from '../../../../../../CodeForest/graph-ui/src/appearance/designSystem';
import { interpolateOKLab } from './lunarBioluminescence';

describe('CodeForest canvas field', () => {
  it('uses t(x,y) = smoothstep(0.55x + 0.45(1-y))', () => {
    expect(fieldT(0, 1)).toBe(0);
    expect(fieldT(1, 0)).toBe(1);
    expect(fieldT(0.5, 0.5)).toBeCloseTo(0.5, 10);
    expect(fieldT(0, 0)).toBeCloseTo(0.42525, 10);
    expect(fieldT(1, 1)).toBeCloseTo(0.57475, 10);
  });

  it('uses right-weighted intensity and mixes paper over charcoal in sRGB', () => {
    expect(fieldStrength(0, DEFAULT_DESIGN_TOKENS)).toBeCloseTo(0.02, 10);
    expect(fieldStrength(0.5, DEFAULT_DESIGN_TOKENS)).toBeCloseTo(0.16, 10);
    expect(fieldStrength(1, DEFAULT_DESIGN_TOKENS)).toBeCloseTo(0.30, 10);
    expect(canvasFieldColor(DEFAULT_DESIGN_TOKENS, 0, 1)).toEqual([24, 22, 33]);
    expect(canvasFieldColor(DEFAULT_DESIGN_TOKENS, 1, 0)).toEqual([74, 33, 68]);
  });

  it('samples vertical and horizontal line colors from opposite directions of the same field', () => {
    const { canvas } = DEFAULT_DESIGN_TOKENS;
    expect(verticalGridColor(DEFAULT_DESIGN_TOKENS, 0, 1)).toEqual(hexChannels(canvas.vertical));
    expect(horizontalGridColor(DEFAULT_DESIGN_TOKENS, 0, 1)).toEqual(hexChannels(canvas.horizontal));
    expect(verticalGridColor(DEFAULT_DESIGN_TOKENS, 1, 0))
      .toEqual(hexChannels(interpolateOKLab(canvas.vertical, canvas.horizontal, 0.2)));
    expect(horizontalGridColor(DEFAULT_DESIGN_TOKENS, 1, 0))
      .toEqual(hexChannels(interpolateOKLab(canvas.horizontal, canvas.vertical, 0.2)));
  });
});
