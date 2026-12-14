/**
 * Entity: Trading
 * Relationship: Verifies shared price and memory bounds, separate forecast guides, directional hover evidence and Supercandle drawing.
 */
import { expect, it, vi } from 'vitest';
import { ChartIndicators, compactDollars, OBSERVED_CANDLE_COLORS, SUPERTREND_COLORS, timeframeZones, type ChartContext, type TrendSignal } from './ChartIndicators';

it('formats estimated dollars once at the right magnitude', () => {
  expect(compactDollars(1_250_000)).toBe('$1.3M');
  expect(compactDollars(192_522_500_000)).toBe('$192.5B');
});

it('anchors both films to the supplied lookback and projects only lighter guides and the forecast-side profile',()=>{
  const regions=['upper','lower'].flatMap((side,index)=>['breakout','liquidity','harvest'].map((regionType,j)=>{
    const low=index?80+j*2:98-j*2;
    return {id:side+'-'+regionType,side,regionType,low,high:low+2,
      harvestEntryBoundary:regionType==='harvest'?(index?low+2:low):null,
      upVolume:12,downVolume:8,directionalDelta:4,normalizedDirectionalPressure:.2,volume:20,volumePerDollar:10,
      occupiedIntervals:2,intensity:5,price:low+1,densityRelative:j===2?.95:index?.8:.3,measurementStatus:'available'};
  }));
  const at=(n:number)=>new Date(n*1000).toISOString();
  const memoryWindows={upper:{start:at(1),lastBar:at(2),end:at(2)},lower:{start:at(0),lastBar:at(2),end:at(2)}};
  let shift=0,spacing=10;
  const data={referenceClose:90,current:{status:'available',low:1,high:2000},
    priceIndicators:[1,2,3].map(n=>({timestamp:at(n),projected:n===3,bollingerUpper:90+n*n,bollingerLower:90-n*n})),
    liquidity:{marketMemory:{status:'available',regions,cutoff:at(2),memoryWindows,
      concentration:{upper:{peakPrice:97,strongest:['liquidity'],collapsed:[]}}}}};
  const axis=vi.fn();
  const indicator=new ChartIndicators(data as unknown as ChartContext,{liquidity:true,profile:false,zones:false},axis);
  indicator.attached({requestUpdate:vi.fn(),series:{priceToCoordinate:(p:number)=>(110-p)*10,
    coordinateToPrice:(y:number)=>110-y/10,priceFormatter:()=>({format:String})},
    chart:{timeScale:()=>({width:()=>650,timeToCoordinate:(n:number)=>n*spacing+shift,timeToIndex:(n:number)=>n,options:()=>({barSpacing:spacing})})}} as any);
  indicator.setInstruments({lastObserved:at(2),kronos:[{timestamp:at(3),mean:103,open:101,close:104,ohlc:{low:99,high:108}}]});
  const bounds=(start:number,end:number)=>indicator.autoscaleInfo(start as any,end as any)?.priceRange;
  expect(bounds(1,2)).toEqual({minValue:80,maxValue:100});
  expect(bounds(1,3)).toEqual({minValue:80,maxValue:108});
  expect(bounds(3,3)).toEqual({minValue:80,maxValue:108});
  const pieces:{color:string;alpha:number;rect:number[]}[]=[];
  const ctx={save:vi.fn(),restore:vi.fn(),beginPath:vi.fn(),rect:vi.fn(),clip:vi.fn(),stroke:vi.fn(),
    measureText:()=>({width:50}),fillText:vi.fn(),setLineDash:vi.fn(),moveTo:vi.fn(),lineTo:vi.fn(),globalAlpha:1,fillStyle:'',
    fillRect(...rect:number[]){pieces.push({color:this.fillStyle,alpha:this.globalAlpha,rect});}};
  indicator.paneViews()[0].renderer().draw({useMediaCoordinateSpace:(fn:any)=>fn({context:ctx,mediaSize:{width:650,height:350}})} as any);
  expect(pieces.map(r=>r.rect)).toEqual([[5,120,20,20],[25,120,10,20],[5,140,20,20],[25,140,10,20],
    [0,260,25,20],[25,260,10,20],[0,240,25,20],[25,240,10,20]]);
  expect(axis).toHaveBeenLastCalledWith([expect.objectContaining({text:'Liquidity',y:130}),expect.objectContaining({text:'Liquidity',y:270})]);
  expect(pieces.every(r=>r.color==='#438ba8' && r.alpha>0 && r.alpha<=.2)).toBe(true);
  for(const start of [0,4]){
    expect(pieces[start+2].alpha).toBe(pieces[start].alpha/2);
    expect(pieces[start+3].alpha).toBe(pieces[start+1].alpha/2);
    expect(pieces[start+1].alpha).toBe(pieces[start].alpha/2);
  }
  expect(pieces[1].alpha).toBeLessThan(pieces[0].alpha);
  expect(pieces[2].alpha).toBeLessThan(pieces[0].alpha);
  expect(pieces[6].alpha).toBeLessThan(pieces[4].alpha);
  expect(pieces[4].alpha).toBeGreaterThan(pieces[0].alpha);
  expect(indicator.inspect(0,1,130)).toBe('');
  expect(ctx.fillText.mock.calls.every(([name])=>!/[\$%]/.test(name))).toBe(true);
  for(const r of regions)expect(indicator.inspect(1,20,(110-r.price)*10)).toContain(r.side+' '+(r.regionType==='harvest'?'buffer':r.regionType));
  const detail=indicator.inspect(3,600,130);
  for(const value of ['est. up 12 / down 8','Δ 4','pressure 0.2','occupancy 2','intensity 5',at(2)])expect(detail).toContain(value);
  expect(indicator.inspect(1,20,200)).toBe('');
  expect(indicator.priceAxisViews()[0].text()).toBe('97');
  const profile={id:'upper-liquidity',low:96,high:97,upRelative:.7,downRelative:.3,occupancyRelative:1,intensityRelative:.5};
  indicator.setData({...data,liquidity:{marketMemory:{...data.liquidity.marketMemory,priceProfile:[profile]}}} as unknown as ChartContext);
  pieces.length=0;
  const draw=()=>indicator.paneViews()[0].renderer().draw({useMediaCoordinateSpace:(fn:any)=>fn({context:ctx,mediaSize:{width:650,height:350}})} as any);
  draw();
  const painted=pieces.filter(p=>p.color!=='#438ba8');
  expect(painted.map(p=>p.color)).toEqual(['#31e6a0','#ff416c','#3981ce','#a2dbff']);
  expect(painted.every(p=>p.rect[0]>=25 && p.rect[0]+p.rect[2]<=35)).toBe(true);
  shift=70;spacing=20;pieces.length=0;draw();
  expect(axis).toHaveBeenLastCalledWith([expect.objectContaining({text:'Liquidity',y:130}),expect.objectContaining({text:'Liquidity',y:270})]);
  expect(pieces[0].rect).toEqual([80,120,40,20]);
  expect(pieces[1].rect).toEqual([120,120,20,20]);
  expect(pieces[4].rect).toEqual([60,260,60,20]);
  expect(pieces.filter(p=>p.color!=='#438ba8').every(p=>p.rect[0]>=120)).toBe(true);
  const curves=vi.fn(),fills=vi.fn();
  Object.assign(ctx,{bezierCurveTo:curves,closePath:vi.fn(),fill:fills});
  const priceProfile=[profile,{...profile,low:97,high:98,upRelative:.4,downRelative:.5},
    {...profile,id:'lower-liquidity',low:82,high:83},{...profile,id:'lower-liquidity',low:83.2,high:84}];
  indicator.setData({...data,liquidity:{marketMemory:{...data.liquidity.marketMemory,priceProfile}}} as unknown as ChartContext);
  pieces.length=0;
  draw();
  expect(fills).toHaveBeenCalledTimes(4);
  expect(curves).toHaveBeenCalledTimes(8);
  for(const [x1,y1,x2,y2,x3,y3] of curves.mock.calls){
    expect([x1,x2,x3].every(x=>x>=120&&x<=140)).toBe(true);
    expect([y1,y2,y3].every(y=>y>=120&&y<=140)).toBe(true);
  }
  expect(pieces.filter(p=>p.color!=='#438ba8')).toHaveLength(8);
  expect(curves.mock.calls[1][0]).toBeCloseTo(140-20*.7*.58);
  expect(curves.mock.calls[1][2]).toBeCloseTo(140-20*.4*.58);
  indicator.setInstruments({lastObserved:at(2),kronos:[]});
  pieces.length=0;
  draw();
  expect(pieces.every(p=>p.color==='#438ba8')).toBe(true);
  expect(fills).toHaveBeenCalledTimes(4);
  indicator.setOptions({liquidity:false,profile:false,zones:false});
  draw();
  expect(axis).toHaveBeenLastCalledWith([]);
  expect(bounds(1,2)).toBeUndefined();
});

it('keeps short labels clear of neighboring guides and exposes coincident levels and breakout on hover',()=>{
  const memory={status:'available',current:{status:'available',timeframe:'1Day',barsUsed:30,high:110,low:90},
    higher:{status:'available',timeframe:'1Week',barsUsed:8,high:111,low:90},
    lower:{status:'available',timeframe:'1Hour',barsUsed:30,high:107.6,low:90},
    yesterdayHigh:107.6,yesterdayLow:95,confirmedSwingLow:{price:90},confirmedSwingHigh:{price:105},
    regions:[{side:'upper',regionType:'liquidity',low:107,high:109},
      {side:'upper',regionType:'harvest',low:106.5,high:107,harvestEntryBoundary:106.5}]};
  const axis=vi.fn();
  const indicator=new ChartIndicators({liquidity:{marketMemory:memory}} as unknown as ChartContext,
    {liquidity:true,profile:false,zones:false},axis);
  indicator.attached({requestUpdate:vi.fn(),series:{priceToCoordinate:(p:number)=>(115-p)*10,
    coordinateToPrice:(y:number)=>115-y/10,priceFormatter:()=>({format:String})},
    chart:{timeScale:()=>({options:()=>({barSpacing:10})})}} as any);
  const ctx={save:vi.fn(),restore:vi.fn(),beginPath:vi.fn(),stroke:vi.fn(),fillText:vi.fn(),setLineDash:vi.fn(),
    measureText:()=>({width:50}),moveTo:vi.fn(),lineTo:vi.fn()};
  for(const view of indicator.paneViews())view.renderer().draw({useMediaCoordinateSpace:(fn:any)=>fn({context:ctx,mediaSize:{width:650,height:350}})} as any);
  expect(ctx.fillText).not.toHaveBeenCalled();
  const labels=axis.mock.calls[0][0] as {text:string;y:number}[];
  expect(labels.map(l=>l.text)).toEqual(['30D High','30D Low','8W High','30H High','Swing High','Prev Low']);
  expect(indicator.inspect(1,500,80)).toContain('Liquidity · 107');
  expect(ctx.setLineDash).toHaveBeenCalledWith([1,3]);
  expect(indicator.inspect(1,500,85)).toContain('Buffer · Harvest entry · 106.5');
  const verifyClearance=()=>{
    expect(ctx.fillText).not.toHaveBeenCalled();
    for(const l of labels)for(const other of labels)if(l!==other)expect(Math.abs(l.y-other.y)).toBeGreaterThanOrEqual(12);
    ctx.moveTo.mock.calls.forEach(([start,line],index)=>{
      expect(start).toBe(0);
      expect(ctx.lineTo.mock.calls[index]).toEqual([650,line]);
    });
  };
  verifyClearance();
  expect(indicator.inspect(1,500,250)).toContain('30 × 1Day Low · 8 × 1Week Low · 30 × 1Hour Low · Confirmed Swing Low');
  expect(indicator.inspect(1,500,60)).toContain('Breakout above · 109');
  indicator.setInstruments({kronos:[],observed:[{timestamp:new Date(1000).toISOString(),high:108,low:106}]});
  indicator.attached({requestUpdate:vi.fn(),series:{priceToCoordinate:(p:number)=>(115-p)*10},
    chart:{timeScale:()=>({options:()=>({barSpacing:20}),timeToCoordinate:()=>20})}} as any);
  ctx.fillText.mockClear();
  ctx.moveTo.mockClear();
  ctx.lineTo.mockClear();
  for(const view of indicator.paneViews())view.renderer().draw({useMediaCoordinateSpace:(fn:any)=>fn({context:ctx,mediaSize:{width:650,height:350}})} as any);
  expect(axis).toHaveBeenLastCalledWith(labels);
  expect(labels.find(l=>l.text==='30H High')?.y).toBeCloseTo(74);
  verifyClearance();
});

it.each([2,-2,0,null])('draws the original sea-green body, weighted median and only a Count arrow for %s',count=>{
  const indicator=new ChartIndicators(null,{profile:false,zones:false});
  const target=new Date(1000).toISOString();
  const marks=[80,94,97,106,120].map(price=>({component:'model',price,fitFactor:1}));
  indicator.attached({requestUpdate:vi.fn(),series:{priceToCoordinate:(p:number)=>(130-p)*4},
    chart:{timeScale:()=>({timeToCoordinate:()=>50,timeToIndex:()=>1,options:()=>({barSpacing:30})})}} as any);
  indicator.setInstruments({originClose:90,kronos:[],supercandle:{target,weightedMean:99.4,count,marks}});
  expect(indicator.autoscaleInfo(1 as any,1 as any)?.priceRange).toEqual({minValue:80,maxValue:120});
  const ctx={save:vi.fn(),restore:vi.fn(),beginPath:vi.fn(),moveTo:vi.fn(),lineTo:vi.fn(),stroke:vi.fn(),fillRect:vi.fn(),fillStyle:'',closePath:vi.fn(),fill:vi.fn()};
  indicator.paneViews()[1].renderer().draw({useMediaCoordinateSpace:(fn:any)=>fn({context:ctx,mediaSize:{width:200,height:230}})} as any);
  expect(ctx.fillStyle).toBe('#42c6a2');
  expect(ctx.fillRect.mock.calls).toEqual([[38,96,24,48]]);
  expect(ctx.moveTo.mock.calls[0]).toEqual([50,40]);
  expect(ctx.lineTo.mock.calls[0]).toEqual([50,200]);
  expect(ctx.stroke).toHaveBeenCalledTimes(2);
  expect(ctx.fill).toHaveBeenCalledTimes(count?1:0);
  expect(ctx.moveTo.mock.calls[1]).toEqual([38,132]); // median 97, mean 99.4
  expect(ctx.lineTo.mock.calls[1]).toEqual([62,132]);
  if (count) {
    expect(Math.sign(ctx.lineTo.mock.calls[2][1]-ctx.moveTo.mock.calls[2][1])).toBe(Math.sign(count));
    expect(Math.max(...[...ctx.moveTo.mock.calls.slice(2),...ctx.lineTo.mock.calls.slice(2)].map(([,y])=>y))).toBe(40);
  }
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
