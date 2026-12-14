/**
 * Entity: Trading
 * Relationship: Verifies pressure volume labels, observed cutoff, reference zones and independent volume geometry.
 */
import { expect, it, vi } from 'vitest';
import { ChartIndicators, compactDollars, OBSERVED_CANDLE_COLORS, SUPERTREND_COLORS, timeframeZones, type ChartContext, type TrendSignal } from './ChartIndicators';

it('formats estimated dollars once at the right magnitude', () => {
  expect(compactDollars(1_250_000)).toBe('$1.3M');
  expect(compactDollars(192_522_500_000)).toBe('$192.5B');
});

it('limits the original pressure film to observed slots and keeps its labels outside the candles', () => {
  const ctx = { save: vi.fn(), restore: vi.fn(), rect: vi.fn(), clip: vi.fn(), beginPath: vi.fn(),
    setLineDash: vi.fn(), fillRect: vi.fn(), createLinearGradient: () => ({addColorStop:vi.fn()}),
    moveTo:vi.fn(), lineTo:vi.fn(), stroke:vi.fn(), fillText:vi.fn() };
  const zone = { id:'upper-liquidity',high:100,low:96,upVolume:300,downVolume:100,volume:400,intensity:1,occupiedIntervals:2 };
  const labels = { hidden:false,children:[{style:{}},{style:{}},{style:{}}] } as unknown as HTMLElement;
  const indicator = new ChartIndicators({liquidity:{zones:[zone]},referenceClose:90} as unknown as ChartContext,
    {liquidity:true,profile:false,zones:false},labels);
  indicator.attached({requestUpdate:vi.fn(),chart:{timeScale:()=>({timeToCoordinate:()=>300,options:()=>({barSpacing:12})})},
    series:{priceToCoordinate:(value:number)=>200-value,priceFormatter:()=>({format:String})}} as any);
  indicator.setInstruments({kronos:[],lastObserved:'2026-01-01T10:00:00Z'});
  indicator.paneViews()[0].renderer().draw({useMediaCoordinateSpace:(draw:any)=>draw({context:ctx,mediaSize:{width:650,height:300}})} as any);
  expect(ctx.rect).toHaveBeenCalledWith(0,0,306,300);
  expect(ctx.clip).toHaveBeenCalledOnce();
  expect(ctx.fillRect.mock.calls.every(([x,,width])=>x+width<=306)).toBe(true);
  expect(ctx.fillText).not.toHaveBeenCalled();
  expect((labels.children[0] as HTMLElement).hidden).toBe(true);
  const bins = [
    {...zone,low:98,high:99,volume:10000,upVolume:6000,downVolume:4000},
    {...zone,low:99,high:100,volume:100,upVolume:60,downVolume:40},
  ];
  indicator.setData({referenceClose:90, liquidity:{zones:[zone,{...zone,id:'lower-liquidity',low:80,high:84}],
    liquidityWave:{status:'available',bins}}} as unknown as ChartContext);
  indicator.paneViews()[0].renderer().draw({useMediaCoordinateSpace:(draw:any)=>draw({context:ctx,mediaSize:{width:650,height:300}})} as any);
  expect(labels.children[0].textContent).toBe('$985K\n60%');
  const prices = indicator.priceAxisViews();
  expect(prices).toHaveLength(1);
  expect(prices[0].text()).toBe('98.5');
  expect(prices[0].coordinate()).toBe(101.5);
  expect((labels.children[0] as HTMLElement).style.top).toBe('89.5px');
  expect((labels.children[1] as HTMLElement).hidden).toBe(true);
  expect((labels.children[2] as HTMLElement).hidden).toBe(true);
  expect(ctx.fillText).not.toHaveBeenCalled();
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
