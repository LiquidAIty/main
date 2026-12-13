/**
 * Entity: Trading
 * Relationship: Verifies drawing order, colors, and bounds for observed zones, trend markers, and liquidity pressure films.
 */
import { expect, it, vi } from 'vitest';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, SUPERTREND_COLORS, timeframeZones, type ChartContext, type TrendSignal } from './ChartIndicators';

it('paints only narrow liquidity films with the current dominant pressure on their inner edges', () => {
  const metrics = { volume: 100, upVolume: 20, downVolume: 80, intensity: 50, occupiedIntervals: 2 };
  const context: ChartContext = {
    current: { status: 'available', timeframe: '1Day' }, higher: { status: 'unavailable', timeframe: '1Week' },
    profile: { status: 'unavailable' }, liquidity: { zones: [
      { id: 'upper-liquidity', low: 105, high: 107, warningPrice: 105, ...metrics },
      { id: 'lower-liquidity', low: 90, high: 92, warningPrice: 92, ...metrics, upVolume: 80, downVolume: 20 },
      { id: 'trade-zone', low: 92, high: 105, ...metrics },
    ] },
  };
  const rectangles: { x: number; y: number; width: number; height: number; color: string; alpha: number }[] = [];
  const strokes: { x: number; y: number; color: string }[] = [];
  let endpoint = { x: 0, y: 0 };
  const canvas = {
    globalAlpha: 1, fillStyle: '' as string | { color: string }, strokeStyle: '', lineWidth: 1,
    save() {}, restore() {}, beginPath() {}, moveTo() {},
    createLinearGradient() {
      return { color: '', addColorStop(_offset: number, color: string) { this.color = color; } };
    },
    fillRect(x: number, y: number, width: number, height: number) {
      const color = typeof this.fillStyle === 'string' ? this.fillStyle : this.fillStyle.color;
      rectangles.push({ x, y, width, height, color, alpha: this.globalAlpha });
    },
    lineTo(x: number, y: number) { endpoint = { x, y }; },
    stroke() { strokes.push({ ...endpoint, color: this.strokeStyle }); },
  };
  const indicator = new ChartIndicators(context, { liquidity: true, profile: false, zones: false });
  indicator.attached({ requestUpdate: vi.fn(), series: { priceToCoordinate: (price: number) => 200 - price } } as unknown as Parameters<ChartIndicators['attached']>[0]);
  const renderer = indicator.paneViews()[0].renderer();
  renderer.draw({ useMediaCoordinateSpace(draw: (scope: { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }) => void) {
    draw({ context: canvas as unknown as CanvasRenderingContext2D, mediaSize: { width: 600, height: 300 } });
  } } as Parameters<typeof renderer.draw>[0]);
  expect(rectangles.map(r => r.color)).toEqual([
    '#79b6d4', '#a9cde6', '#677e9a', '#ef766c', '#79b6d4', '#a9cde6', '#677e9a', '#49c899',
  ]);
  expect(rectangles.every(r => r.height === 2 && r.alpha < .35)).toBe(true);
  expect(rectangles[1].x + rectangles[1].width).toBeCloseTo(rectangles[2].x);
  expect(rectangles[2].x + rectangles[2].width).toBeCloseTo(rectangles[3].x);
  expect(rectangles[3].x + rectangles[3].width).toBeCloseTo(600);
  expect(strokes).toEqual([{ x: 600, y: 95, color: '#ef766c' }, { x: 600, y: 108, color: '#49c899' }]);
});

it.each([true, false])('does not blend overlapping reference zones into a third band (profile=%s)', profile => {
  const data: ChartContext = { referenceClose: 7.05,
    current: { status: 'available', timeframe: '1Hour', high: 7.23, low: 7.02 },
    higher: { status: 'available', timeframe: '1Day', high: 8.04, low: 7.46 },
    profile: { status: 'unavailable' } };
  const original = structuredClone(data);
  const rectangles: { y: number; height: number; width: number; color: string; alpha: number }[] = [];
  const canvas = { globalAlpha: 1, fillStyle: '', save() {}, restore() {},
    fillRect(_x: number, y: number, width: number, height: number) {
      rectangles.push({ y, width, height, color: this.fillStyle, alpha: this.globalAlpha });
    } };
  const indicator = new ChartIndicators(data, { profile, zones: true });
  indicator.attached({ requestUpdate: vi.fn(), series: { priceToCoordinate: (price: number) => (10 - price) * 100 } } as unknown as Parameters<ChartIndicators['attached']>[0]);
  const renderer = indicator.paneViews()[0].renderer();
  renderer.draw({ useMediaCoordinateSpace(draw: (scope: { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }) => void) {
    draw({ context: canvas as unknown as CanvasRenderingContext2D, mediaSize: { width: 700, height: 400 } });
  } } as Parameters<typeof renderer.draw>[0]);
  expect(rectangles).toHaveLength(2);
  expect(rectangles.map(row => row.color)).toEqual([OBSERVED_CANDLE_COLORS.down, OBSERVED_CANDLE_COLORS.up]);
  expect(rectangles.every(row => row.width === (profile ? 540 : 700) && row.alpha === .12)).toBe(true);
  expect(rectangles[0].y + rectangles[0].height).toBeCloseTo(rectangles[1].y);
  expect(rectangles[0].y).toBeCloseTo(196);
  expect(rectangles[1].y + rectangles[1].height).toBeCloseTo(298);
  expect(timeframeZones(data)).toMatchObject([{ low: 7.23, high: 8.04 }, { low: 7.02, high: 7.46 }]);
  expect(data).toEqual(original);
});

it('paints white Buy/Sell badge text on the conventional green/red backgrounds at the actual flip price', () => {
  const text: { value: string; color: string; x: number; y: number }[] = [];
  const boxes: { y: number; color: string; alpha: number }[] = [];
  const canvas = { globalAlpha: 1, fillStyle: '', font: '', textAlign: '', textBaseline: '',
    save() {}, restore() {}, beginPath() {}, rect: vi.fn(), clip() {}, fill() {}, closePath() {}, moveTo() {}, lineTo() {},
    measureText(value: string) { return { width: value.length * 7 }; },
    roundRect(_x: number, y: number) { boxes.push({ y, color: this.fillStyle, alpha: this.globalAlpha }); },
    fillText(value: string, x: number, y: number) { text.push({ value, color: this.fillStyle, x, y }); } };
  const indicator = new ChartIndicators(null, { profile: true, zones: true });
  indicator.attached({ requestUpdate: vi.fn(), series: { priceToCoordinate: (price: number) => 200 - price },
    chart: { timeScale: () => ({ timeToCoordinate: (time: number) => time }) } } as unknown as Parameters<ChartIndicators['attached']>[0]);
  indicator.setTrendSignals([{ time: 50, price: 100, direction: 'up', text: 'Buy' },
    { time: 100, price: 120, direction: 'down', text: 'Sell' },
    { time: 150, price: 100, direction: 'up', text: 'Buy', projected: true }] as TrendSignal[]);
  const renderer = indicator.paneViews()[1].renderer();
  renderer.draw({ useMediaCoordinateSpace(draw: (scope: { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }) => void) {
    draw({ context: canvas as unknown as CanvasRenderingContext2D, mediaSize: { width: 700, height: 300 } });
  } } as Parameters<typeof renderer.draw>[0]);
  expect(boxes).toEqual([{ y: 105, color: SUPERTREND_COLORS.up, alpha: 1 },
    { y: 53, color: SUPERTREND_COLORS.down, alpha: 1 }, { y: 105, color: SUPERTREND_COLORS.up, alpha: .65 }]);
  expect(text).toEqual([{ value: 'Buy', color: '#ffffff', x: 50, y: 116 },
    { value: 'Sell', color: '#ffffff', x: 100, y: 64 }, { value: 'Buy', color: '#ffffff', x: 150, y: 116 }]);
  expect(canvas.rect).toHaveBeenCalledWith(0, 0, 540, 300);
});
