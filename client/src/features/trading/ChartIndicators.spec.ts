/**
 * Entity: Trading
 * Relationship: Verifies that overlapping observed reference zones paint only two colors without changing prices or the independent volume profile.
 */
import { expect, it, vi } from 'vitest';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, SUPERTREND_COLORS, timeframeZones, type ChartContext, type TrendSignal } from './ChartIndicators';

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
