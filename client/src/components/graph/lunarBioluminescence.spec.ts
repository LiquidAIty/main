// Entity: Application Shell
// Relationship: Proves the pure Lunar Bioluminescence coordinate, OKLab, illumination, daylight and perimeter mathematics shared by both hosts.
import { describe, expect, it } from 'vitest';
import {
  BASE_CHARCOAL, LUNAR_HARMONIES, MATERIAL_DEFAULTS, MEAN_LUNATION_DAYS, PERMANENT_COLORS, WHEEL_SECTIONS,
  daylightBlend, deriveAtmosphere, deriveMaterialTokens, deriveOpticalTokens, derivePerimeterState,
  derivePerimeterLights, gridOpacityAt, paperOpacityAt, perimeterBloomAt, perimeterOpacityAt, perimeterWidthAt, spatialWeight,
  illuminationFromPhase, interpolateOKLab, lunarDirection, normalizePhase, phaseFromElongation,
  sampleHarmony, sampleWheelSection, wheelSectionAt, wheelSectionCenter,
} from './lunarBioluminescence';

const channels = (hex: string) => [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16));

describe('Lunar Bioluminescence engine', () => {
  it('reproduces all nine canonical anchors exactly', () => {
    expect(LUNAR_HARMONIES.map(({ name, atmosphere, film, illumination }) => [name, atmosphere, film, illumination])).toEqual([
      ['Morpho', '#5367b8', '#74417e', '#6986de'],
      ['Ultraviolet', '#392469', '#8057ca', '#c6adfa'],
      ['Orchid', '#49306f', '#b64bc9', '#f0b0e3'],
      ['Magenta Fire', '#64245c', '#d64b98', '#ffb6a1'],
      ['Coral Eclipse', '#532d63', '#db716e', '#f6c0a4'],
      ['Solar Opal', '#44417d', '#dca384', '#f9e0b2'],
      ['Periwinkle', '#414d91', '#8f9de8', '#e8c6e7'],
      ['Electric Indigo', '#302675', '#6554dc', '#b0a2f7'],
      ['Sapphire Dream', '#223e75', '#497bc4', '#c2a6e8'],
    ]);
    for (let index = 0; index < 9; index++) {
      const sample = sampleHarmony(index / 9);
      const anchor = LUNAR_HARMONIES[index];
      expect([sample.atmosphere, sample.film, sample.illumination])
        .toEqual([anchor.atmosphere, anchor.film, anchor.illumination]);
    }
    expect(MEAN_LUNATION_DAYS).toBe(29.53059);
  });

  it('exposes exactly 29 selectable sections with continuous OKLab colours', () => {
    expect(WHEEL_SECTIONS).toBe(29);
    const sections = Array.from({ length: WHEEL_SECTIONS }, (_, index) => sampleWheelSection(index));
    expect(new Set(sections.map(section => section.displaySection)).size).toBe(29);
    for (const section of sections) {
      expect(section.position).toBeCloseTo((section.section + 0.5) / 29, 12);
      expect(wheelSectionAt(section.position)).toBe(section.section);
      expect(section.atmosphere).toMatch(/^#[\da-f]{6}$/);
    }
    const center = sampleHarmony(0.5 / 9);
    expect(center.atmosphere).toBe(interpolateOKLab(LUNAR_HARMONIES[0].atmosphere, LUNAR_HARMONIES[1].atmosphere, 0.5));
    const last = sampleHarmony(8.5 / 9);
    expect(last.film).toBe(interpolateOKLab(LUNAR_HARMONIES[8].film, LUNAR_HARMONIES[0].film, 0.5));
    expect(wheelSectionCenter(28)).toBeCloseTo(28.5 / 29, 12);
  });

  it('normalizes phases and wraps continuously from one to zero', () => {
    expect(normalizePhase(-0.25)).toBe(0.75);
    expect(normalizePhase(1.25)).toBeCloseTo(0.25, 12);
    expect(normalizePhase(29.53059 * 7)).toBeLessThan(1);
    expect(phaseFromElongation(-90)).toBe(0.75);
    expect(() => normalizePhase(Number.NaN)).toThrow();
    expect(sampleHarmony(1)).toEqual(sampleHarmony(0));
    const end = channels(sampleHarmony(1 - 1e-10).film);
    const start = channels(sampleHarmony(0).film);
    expect(Math.max(...end.map((value, index) => Math.abs(value - start[index])))).toBeLessThanOrEqual(2);
    expect(sampleHarmony(1 / 9 - 1e-10).film).toBe(sampleHarmony(1 / 9).film);
    expect(sampleHarmony((8.5) / 9).name).toBe('Sapphire Dream');
    expect(sampleHarmony((8.5) / 9).nextName).toBe('Morpho');
  });

  it('uses illumination for light only and never for waxing/waning direction', () => {
    for (const phase of [0, 0.25, 0.5, 0.75]) expect(illuminationFromPhase(phase)).toBeCloseTo((1 - Math.cos(2 * Math.PI * phase)) / 2, 12);
    expect(lunarDirection(0)).toBe('new');
    expect(lunarDirection(0.25)).toBe('waxing');
    expect(lunarDirection(0.5)).toBe('full');
    expect(lunarDirection(0.75)).toBe('waning');
    expect(illuminationFromPhase(0.25)).toBeCloseTo(illuminationFromPhase(0.75), 12);
    expect(sampleHarmony(0.25).atmosphere).not.toBe(sampleHarmony(0.75).atmosphere);
  });

  it('keeps lunar coordinates separate from daylight and smooths the existing transition once', () => {
    expect(daylightBlend({ day: true })).toBe(1);
    expect(daylightBlend({ day: false })).toBe(0);
    expect(daylightBlend({ day: false, eclipse: { progress: 0, sunrise: true } })).toBe(0);
    expect(daylightBlend({ day: true, eclipse: { progress: 0.5, sunrise: true } })).toBe(0.5);
    expect(daylightBlend({ day: true, eclipse: { progress: 1, sunrise: true } })).toBe(1);
    expect(daylightBlend({ day: true, eclipse: { progress: 1, sunrise: false } })).toBe(0);
    const first = daylightBlend({ day: false, eclipse: { progress: 0.4, sunrise: true } });
    const next = daylightBlend({ day: false, eclipse: { progress: 0.401, sunrise: true } });
    expect(Math.abs(first - next)).toBeLessThan(0.01);
  });

  it('derives the specified material strengths from daylight and illumination independently', () => {
    const day = deriveOpticalTokens(0, 1, 0);
    expect(day.atmosphereStrength).toBeCloseTo(0.18, 12);
    expect(day.filmTintStrength).toBeCloseTo(0.08, 12);
    expect(day.illuminationOpacity).toBeCloseTo(0.12, 12);
    expect(day.frostOpacity).toBeCloseTo(0.015, 12);
    expect(day.reflectionStrength).toBeCloseTo(0.12, 12);
    const night = deriveOpticalTokens(0, 0, 1);
    expect(night.atmosphereStrength).toBeCloseTo(0.32, 12);
    expect(night.filmTintStrength).toBeCloseTo(0.20, 12);
    expect(night.illuminationOpacity).toBeCloseTo(0.34, 12);
    expect(night.frostOpacity).toBeCloseTo(0.05, 12);
    expect(night.reflectionStrength).toBeCloseTo(0.32, 12);
    expect(MATERIAL_DEFAULTS.atmosphere.base).toBe(0.18);
    expect(deriveAtmosphere(0, 1, 0).color).toBe(interpolateOKLab(BASE_CHARCOAL, LUNAR_HARMONIES[0].atmosphere, 0.18));
    expect(deriveMaterialTokens(0, 1, 0, '#17171f').surface).toBe(interpolateOKLab('#17171f', LUNAR_HARMONIES[0].film, 0.08));
  });

  it('moves at uniform distance around the viewport perimeter in the specified clock orientation', () => {
    const top = derivePerimeterState(0.5, 1000, 600, 0);
    const right = derivePerimeterState(0.75, 1000, 600, 0);
    const bottom = derivePerimeterState(0, 1000, 600, 0);
    const left = derivePerimeterState(0.25, 1000, 600, 0);
    expect(top).toMatchObject({ x: 500, y: 0, perimeter: 3200 });
    expect(right).toMatchObject({ x: 1000, y: 300 });
    expect(bottom).toMatchObject({ x: 500, y: 600 });
    expect(left).toMatchObject({ x: 0, y: 300 });
    expect(right.distance - top.distance).toBeCloseTo(800, 9);
    expect(derivePerimeterState(1, 1000, 600, 0).distance).toBeCloseTo(bottom.distance, 9);
    expect(derivePerimeterState(0.999999999, 1000, 600, 0).distance).toBeCloseTo(bottom.distance, 3);
    const rounded = derivePerimeterState(0.5, 1000, 600, 40);
    expect(rounded.perimeter).toBeCloseTo(2 * (1000 + 600) - 8 * 40 + 2 * Math.PI * 40, 9);
    expect(rounded.x).toBeCloseTo(500, 9);
    expect(rounded.y).toBeCloseTo(0, 9);
    expect(derivePerimeterState(0.5, 0, 0, 0).perimeter).toBe(0);
  });

  it('keeps permanent identity colours outside the rotating palette', () => {
    expect(PERMANENT_COLORS).toEqual({ seaBlue: '#4fa2ad', amberOrange: '#dda77d', plantGreen: '#60d995', silverGray: '#a7b0ba' });
    const palette = JSON.stringify(LUNAR_HARMONIES);
    for (const colour of Object.values(PERMANENT_COLORS)) expect(palette).not.toContain(colour);
  });

  it('tapers the right-weighted paper, two grid channels and optical contour continuously to zero at chat', () => {
    expect(spatialWeight(0)).toBe(0);
    expect(spatialWeight(0.5)).toBe(0.5);
    expect(spatialWeight(1)).toBe(1);
    expect(paperOpacityAt(0)).toBeCloseTo(0.02, 12);
    expect(paperOpacityAt(1)).toBeCloseTo(0.10, 12);
    expect(gridOpacityAt(0)).toBeCloseTo(0.12, 12);
    expect(gridOpacityAt(1)).toBeCloseTo(0.28, 12);
    expect(perimeterWidthAt(0)).toBe(0);
    expect(perimeterWidthAt(1)).toBe(3);
    expect(perimeterOpacityAt(1)).toBeCloseTo(0.65, 12);
    expect(perimeterBloomAt(1)).toBe(12);
    const dawn = derivePerimeterLights(0.25, 1000, 600);
    expect([dawn.a.x, dawn.a.y, dawn.b.x, dawn.b.y]).toEqual([0, 0, 0, 600]);
    const dusk = derivePerimeterLights(0.75, 1000, 600);
    expect([dusk.a.x, dusk.a.y, dusk.b.x, dusk.b.y]).toEqual([1000, 300, 1000, 300]);
  });
});
