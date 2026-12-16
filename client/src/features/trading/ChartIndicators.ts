/**
 * Entity: Trading
 * Relationship: Projects Market Memory, optional gross gamma strikes, forward price guides, forecast profiles, Supercandles and selected signals.
 */
import type { IPrimitivePaneRenderer, ISeriesPrimitive, Logical, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';

export const OBSERVED_CANDLE_COLORS = { up: '#26a65b', down: '#ef5350' };
export const INDICATOR_COLORS = { up: '#6ec5cc', down: '#e5ad36' };
export const QUANT_SEA_BLUE = '#67b9c7';
export const QUANT_SUPERTREND_COLORS = { up: '#72bd9a', down: QUANT_SEA_BLUE };
export const SUPERTREND_COLORS = { up: '#4caf50', down: '#ff5252' };
export type TrendSignal = { time: UTCTimestamp; price: number; direction: 'up' | 'down'; text: string; projected?: boolean; color?:string };
export type ObservedLevels = { status: string; timeframe: string; timestamp?: string; firstTimestamp?: string; requestedBars?: number; barsUsed?: number; availableAfter?: string;
  high?: number; low?: number; feed?: string; reason?: string };
type PriceLevel = {label:string;low:number;high:number;price:number;volume?:number;dependencyGroup:string;
  openInterest?:number; grossGammaUsdPer1pct?:number; gammaCoverage?:number;
  contributors?:{contract:string;expires:string;observedOn:string;openInterest:number;multiplier:number;
    impliedVolatility?:number;optionVolume?:number;optionVolumeBar?:string;latestQuoteAt?:string;
    delta?:number;gamma?:number;grossGammaUsdPer1pct?:number}[]};
export type MarketEvidence = {cutoff:string;
  options?:{status:string;reason?:string;method?:string;gammaMethod?:string;levels:PriceLevel[];gammaLevels?:PriceLevel[];fetchedAt?:string};
  tape?:{status:string;reason?:string;method?:string;start?:string;cutoff?:string;feed?:string;delta?:number|null;
    classifiedShare?:number;priceCount?:number;footprint?:{price:number;volume:number;buy:number;sell:number;unclassified:number}[]}};
export type PriceIndicatorPoint = {timestamp:string; projected:boolean; ema9:number|null; macd:number|null; macdSignal:number|null;
  macdHistogram?:number|null; bollingerMiddle?:number|null; bollingerUpper?:number|null; bollingerLower?:number|null;
  bollingerMacdMeanPrice?:number|null;
  bollingerMacdMean?:number|null; bollingerWidthPercent?:number|null; bollingerWidthChange?:number|null; vwap:number|null};
export type ChartContext = {
  priceIndicators?:PriceIndicatorPoint[];
  referenceClose?: number;
  marketEvidence?: MarketEvidence;
  priceEvidence?: { status: string; reason?: string; method?: string; quality?: string;
    levels: PriceLevel[] };
  supertrend?: { status: string; direction?: string; points: { timestamp: string; value: number; direction: string }[];
    projection?: { timestamp: string; value: number; direction: string }[]; projectionReason?: string | null };
  current: ObservedLevels; higher: ObservedLevels;
  liquidity?: { current?: ObservedLevels; higher?: ObservedLevels; lower?: ObservedLevels; reason?: string; zoneReason?: string;
    marketMemory?:{status:string;cutoff?:string;timeframe?:string;measurementStatus?:string;atr?:number;
      memoryWindows?:Partial<Record<'upper'|'lower',MemoryWindow>>;firstObservation?:string;lastObservation?:string;
      zones?:Partial<Record<'upper'|'lower',{peakPrice?:number|null;harvestEntry:number;breakoutBeyond:number;historicalExtreme?:number}>>;
      harvestDepth?:number;
      discovery?:Partial<Record<'upper'|'lower',{reason?:string;searchRange:number[];binWidth?:number;completeBins:number}>>;
      measurementBars?:number;sourceTimeframe?:string;reason?:string;
      priceProfile?:(PressureReading & {id:string;upRelative:number;downRelative:number;occupancyRelative:number;intensityRelative:number})[];
      momentum?:{macdHistogram?:number|null;macdHistogramChange?:number|null};
      yesterdayHigh?:number;yesterdayLow?:number;yesterdaySession?:string;
      confirmedSwingHigh?:{price:number;pivotTimestamp?:string}|null;confirmedSwingLow?:{price:number;pivotTimestamp?:string}|null;
      current?:ObservedLevels;higher?:ObservedLevels;lower?:ObservedLevels;
      regions:MemoryRegion[]; concentration?:Partial<Record<'upper'|'lower',
      {strongest:string[];outsideLiquidity:boolean|null;collapsed:string[];peakPrice?:number|null}>>};
    volumeMix?:VolumeMixRow[] };
  profile: { status: string; reason?: string; maximum?: number; totalVolume?: number; sourceTotalVolume?: number;
    allocationDifference?: number; allocationMethod?: string; deltaMethod?: string; referenceBars?: number; pocIndex?: number; maximumAbsoluteDelta?: number;
    bins?: LiquidityRow[];
    levels?: { label: string; price: number }[];
    source?: { timeframe?: string; chartTimeframe?: string; feed?: string; barCount?: number;
      start?: string; end?: string; firstTimestamp?: string; lastAvailableAfter?: string; excludedBoundaryBars?: number;
      fetchedAt?: string; priceGrid?: string; session?: string } };
};
export type IndicatorOptions = { profile: boolean; zones: boolean; poc?: boolean; valueArea?: boolean; priceEvidence?: boolean; liquidity?: boolean; gamma?: boolean };
type PriceRange = { low: number; high: number };
type MemoryWindow = {start:string;end:string;lastBar:string;sources:Record<string,string>;
  atr:{timeframe:string;period:number;bars:number;ready:boolean;seedCompleted:string}};
type LiquidityRow = PriceRange & { volume: number; upVolume: number; downVolume: number;
  estimatedDelta?: number; intensity?: number; occupiedIntervals?: number; upOccupiedIntervals?:number; downOccupiedIntervals?:number;
  upIntensity?:number|null; downIntensity?:number|null };
type PressureReading = PriceRange & Partial<LiquidityRow> & {
  volumeDifference?:number|null;occupancyDifference?:number|null;intensityDifference?:number|null;
  volumeDifferenceChange?:number|null;occupancyDifferenceChange?:number|null;intensityDifferenceChange?:number|null;
  volumePerDollar?:number|null;directionalDelta?:number|null;volumeDelta?:number|null;occupancyDelta?:number|null;intensityDelta?:number|null;
  volumeDeltaChange?:number|null;occupancyDeltaChange?:number|null;intensityDeltaChange?:number|null;
};
type MemoryRegion = PressureReading & {
  id:string; side:'upper'|'lower'; regionType:'harvest'|'liquidity'|'breakout';
  harvestEntryBoundary?:number|null; price?:number|null; measurementStatus:string;
  volumePerDollar:number|null; volatility?:number|null; concentration:boolean;
  directionalDelta?:number|null;normalizedDirectionalPressure?:number|null;densityRelative:number;
};
type VolumeMixRow = {timestamp:string;upVolume:number;downVolume:number;upOccupiedIntervals:number;downOccupiedIntervals:number;
  upIntensity:number|null;downIntensity:number|null;volumeDifference:number;occupancyDifference:number;intensityDifference:number|null;
  volumeBalance?:number|null;occupancyBalance?:number|null;intensityBalance?:number|null};
type ModelMark = { component: string; name?: string; price: number; fitFactor?: number | null; vote?: number | null;
  weightedVote?: number | null; marketVote?:number|null; marketContribution?:number|null; error?: number | null; errorLabel?: string | null };
type VolatilityEvidence = { varianceRatio?: number };
export type SupercandleEvidence = { target: string; weightedMean: number; marks: ModelMark[];
  count: number | null; directionOnlyCount?: number | null; garch?: VolatilityEvidence | null; gjrGarch?: VolatilityEvidence | null };
export type KronosCandle = { timestamp: string; mean: number; close: number; open?: number; ohlc?: PriceRange; fitness?: number };
type CandleInstruments = { supercandle?: SupercandleEvidence | null; kronos: KronosCandle[];
  observed?:{timestamp:string;availableAfter?:string;high?:number|null;low?:number|null}[];targets?:string[];
  originTime?: string; originClose?: number; observedClose?: number; lastObserved?: string };
type ChartTarget = Parameters<IPrimitivePaneRenderer['draw']>[0];
const finite = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);
const compactUsd = new Intl.NumberFormat('en-US', { style:'currency', currency:'USD',
  notation:'compact', maximumFractionDigits:1, minimumFractionDigits:0 });
export const compactDollars = (value: number) => compactUsd.format(value);
const forecastHalfWidth = (spacing: number) => {
  const normalWidth = spacing >= 2.5 && spacing <= 4 ? 3
    : Math.floor(spacing * (1 - .2 * Math.atan(Math.max(0, spacing - 4)) / (Math.PI / 2)));
  return Math.max(1, Math.min(spacing, normalWidth)) / 2;
};
type ForecastGeometry = { timestamp: string; close: number; open?: number; range?: PriceRange; count?: number | null; fitness?: number;
  distribution?: PriceRange & { median: number; fitness: number; directionOnlyCount?: number | null } };
function consensusCandle(candle?: SupercandleEvidence | null, originClose?: number): ForecastGeometry | null {
  if (!candle || !finite(originClose)) return null;
  const marks = candle.marks.flatMap(({ price, fitFactor }) =>
    finite(price) && finite(fitFactor) && fitFactor >= 0 ? [{ price, weight: fitFactor }] : [])
    .sort((a, b) => a.price - b.price);
  const weight = marks.reduce((sum, mark) => sum + mark.weight, 0);
  if (!weight) return null;
  const close = marks.reduce((sum, mark) => sum + mark.price * mark.weight, 0) / weight;
  const minimum = marks[0].price, maximum = marks[marks.length - 1].price;
  // Inverse weighted empirical CDF: the first retained price reaching the requested cumulative weight.
  const quantile = (fraction: number) => {
    let cumulative = 0;
    for (const mark of marks) {
      cumulative += mark.weight;
      if (cumulative >= weight * fraction) return mark.price;
    }
    return maximum;
  };
  // The outer forecasts set the wick. The next two prices bound the compact body.
  const low = marks.length >= 3 ? marks[1].price : close;
  const high = marks.length >= 3 ? marks[marks.length - 2].price : close;
  const fitness = marks.reduce((sum, mark) => sum + Math.min(1, mark.weight), 0) / marks.length;
  return { timestamp: candle.target, open: originClose, close, range: { low: minimum, high: maximum }, count: candle.count,
    distribution: { low, median: quantile(.50), high, fitness, directionOnlyCount: candle.directionOnlyCount } };
}
const stroke = (ctx: CanvasRenderingContext2D, x: number, y: number, endX: number, endY: number) => {
  ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(endX,endY); ctx.stroke();
};
function measuredZones(data:ChartContext|null) {
  return data?.liquidity?.marketMemory?.regions.filter(row=>finite(row.low)&&finite(row.high)&&row.low<row.high)??[];
}

type ProfileSlice={top:number;bottom:number;edges:number[]};
// Each measured bin keeps its exact widths at its midpoint. Adjacent layers share
// the same contour in reverse, so no pressure is drawn twice or across a gap.
function drawPressure(ctx:CanvasRenderingContext2D, slices:ProfileSlice[]){
  if(!slices.length)return;
  const colors=['#31e6a0','#ff416c','#3981ce','#a2dbff'];
  const first=slices[0],last=slices[slices.length-1];
  function edge(column:number,step:1|-1){
    for(let i=step===1?0:slices.length-1;i>=0&&i<slices.length;i+=step){
      const row=slices[i],prev=slices[i-step],y=(row.top+row.bottom)/2;
      if(!prev)ctx.lineTo(row.edges[column],y);
      else{
        const join=step===1?row.top:row.bottom;
        ctx.bezierCurveTo(prev.edges[column],join,row.edges[column],join,row.edges[column],y);
      }
    }
  }
  colors.forEach((color,i)=>{
    if(!slices.some(row=>row.edges[i]>row.edges[i+1]))return;
    ctx.fillStyle=color;
    ctx.globalAlpha=[.19,.19,.2,.18][i];
    if(slices.length===1){
      ctx.fillRect(first.edges[i+1],first.top,first.edges[i]-first.edges[i+1],first.bottom-first.top);
      return;
    }
    ctx.beginPath();
    ctx.moveTo(first.edges[i],first.top);
    edge(i,1);
    ctx.lineTo(last.edges[i],last.bottom);
    ctx.lineTo(last.edges[i+1],last.bottom);
    edge(i+1,-1);
    ctx.lineTo(first.edges[i+1],first.top);
    ctx.closePath();
    ctx.fill();
  });
}

export function timeframeZones(data: ChartContext | null) {
  const current = data?.current, higher = data?.higher;
  if (current?.status !== 'available' || higher?.status !== 'available'
    || ![current.high, current.low, higher.high, higher.low].every(value => value != null && Number.isFinite(value))) return [];
  return [
    { kind: 'high' as const, label: data?.referenceClose != null && Math.min(current.high!, higher.high!) >= data.referenceClose ? 'Resistance zone' : 'Reference high zone',
      low: Math.min(current.high!, higher.high!), high: Math.max(current.high!, higher.high!), color: OBSERVED_CANDLE_COLORS.down },
    { kind: 'low' as const, label: data?.referenceClose != null && Math.max(current.low!, higher.low!) <= data.referenceClose ? 'Support zone' : 'Reference low zone',
      low: Math.min(current.low!, higher.low!), high: Math.max(current.low!, higher.low!), color: OBSERVED_CANDLE_COLORS.up },
  ];
}
export function profileStripGeometry(paneWidth: number, width = 160) {
  if (![paneWidth, width].every(Number.isFinite) || paneWidth <= 0 || width <= 0) return null;
  const resolvedWidth = Math.min(width, Math.max(48, paneWidth - 120), paneWidth * .6);
  return { left: paneWidth - resolvedWidth, width: resolvedWidth, right: paneWidth };
}
export class ChartIndicators implements ISeriesPrimitive {
  private owner?: SeriesAttachedParameter;
  private guides: {price:number;y:number;names:string[]}[]=[];
  private signals: TrendSignal[] = [];
  private instruments: CandleInstruments | null = null;
  constructor(private data: ChartContext | null, private options: IndicatorOptions,
    private positionLabels?:(labels:{text:string;y:number;detail:string}[])=>void) {}
  attached(owner: SeriesAttachedParameter) { this.owner = owner; owner.requestUpdate(); }
  detached() { this.owner = undefined; }
  setOptions(options: IndicatorOptions) { this.options = options; this.owner?.requestUpdate(); }
  setData(data: ChartContext | null) { this.data = data; this.owner?.requestUpdate(); }
  setTrendSignals(signals: TrendSignal[]) { this.signals = signals; this.owner?.requestUpdate(); }
  setInstruments(instruments: CandleInstruments | null) {
    this.instruments = instruments;
    this.owner?.requestUpdate();
  }
  private peakPrices() {
    return Object.values(this.data?.liquidity?.marketMemory?.concentration??{}).map(c=>c?.peakPrice).filter(finite);
  }
  priceTicks(prices:number[]) {
    const series=this.owner?.series;
    const markers=[...this.peakPrices(),this.instruments?.observedClose].filter(finite)
      .map(price=>series?.priceToCoordinate(price)).filter(y=>y!=null);
    return prices.map(price=>{
      const y=series?.priceToCoordinate(price);
      return y!=null && markers.some(marker=>Math.abs(marker-y)<16) ? '' : price.toFixed(2);
    });
  }
  priceAxisViews() {
    const series = this.owner?.series;
    if (!this.options.liquidity || !series) return [];
    return this.peakPrices().map(price => ({
      coordinate: () => series.priceToCoordinate(price) ?? -1000,
      text: () => series.priceFormatter().format(price),
      textColor: () => '#dceef4',
      backColor: () => '#071519',
      tickVisible: () => true,
    }));
  }
  paneViews() { return [
    { zOrder: () => 'bottom' as const, renderer: () => ({ draw: (target: ChartTarget) => {
      this.drawZones(target); this.drawLiquidity(target); this.drawConsensusDate(target);
    } }) },
    { zOrder: () => 'top' as const, renderer: () => ({ draw: (target: ChartTarget) => {
      this.drawSignals(target); this.draw(target); this.drawForecastCandles(target);
    } }) },
  ]; }
  autoscaleInfo(_start: Logical, _end: Logical) {
    const prices: number[] = [];
    if (this.options.liquidity) {
      for (const zone of measuredZones(this.data)) prices.push(zone.low,zone.high);
    }
    for (const bar of this.forecastBars()) {
      const x = this.owner?.chart.timeScale().timeToIndex(Date.parse(bar.timestamp) / 1000 as UTCTimestamp);
      if (x == null || x < _start || x > _end) continue;
      prices.push(bar.close);
      if (!bar.distribution && finite(bar.open)) prices.push(bar.open);
      if (bar.range) prices.push(bar.range.low, bar.range.high);
    }
    const profile = this.data?.profile;
    if (this.options.profile && profile?.status === 'available' && profile.bins?.length) {
      prices.push(profile.bins[0].low, profile.bins.at(-1)!.high);
    }
    for (const levels of [this.data?.current, this.data?.higher]) {
      if (this.options.zones && levels?.status === 'available' && levels.high != null && levels.low != null) prices.push(levels.high, levels.low);
    }
    return prices.length ? { priceRange: { minValue: Math.min(...prices), maxValue: Math.max(...prices) } } : null;
  }
  private drawZones(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    if (!this.owner || (!this.options.zones && !this.options.priceEvidence && !this.options.gamma)) return;
    const series = this.owner.series;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.options.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      ctx.save();
      if (this.options.zones) {
        const bands = timeframeZones(this.data).map(zone => {
          const a = series.priceToCoordinate(zone.high), b = series.priceToCoordinate(zone.low);
          if (a == null || b == null) return null;
          const marker = a === b;
          return {color:zone.color, marker, top:Math.min(a,b)-(marker?1.5:0), bottom:Math.max(a,b)+(marker?1.5:0)};
        });
        const [high, low] = bands;
        if (high && low && high.bottom > low.top) {
          high.bottom = low.top = (high.bottom + low.top) / 2;
        }
        for (const band of bands) {
          if (!band || band.bottom<=band.top) continue;
          ctx.fillStyle = band.color;
          ctx.globalAlpha = band.marker ? .45 : .12;
          ctx.fillRect(0,band.top,right,band.bottom-band.top);
        }
      }
      if (this.options.priceEvidence && this.data) {
        ctx.font = '11px sans-serif';
        const labeled: number[] = [];
        const levels = [...(this.data.priceEvidence?.levels || []), ...(this.data.marketEvidence?.options?.levels || [])];
        for (const level of levels) {
          const y = series.priceToCoordinate(level.price);
          if (y == null || y < 0 || y > mediaSize.height) continue;
          ctx.globalAlpha = .7;
          ctx.strokeStyle = level.label === 'POC' || level.openInterest!=null ? '#efb437' : '#80bdc8';
          ctx.setLineDash(level.label === 'POC' ? [] : [4, 4]);
          ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(right, y); ctx.stroke();
          if (labeled.some(previous => Math.abs(previous - y) < 14)) continue;
          labeled.push(y);
          ctx.fillStyle = ctx.strokeStyle;
          ctx.fillText(level.label, 10, y - 4);
        }
      }
      if(this.options.gamma){
        const seen=new Set<number>();
        ctx.strokeStyle='#d5acff';
        ctx.globalAlpha=.86;
        ctx.setLineDash([2,5]);
        for(const level of this.data?.marketEvidence?.options?.gammaLevels??[]){
          if(seen.has(level.price))continue;
          seen.add(level.price);
          const y=series.priceToCoordinate(level.price);
          if(y==null||y<0||y>mediaSize.height)continue;
          ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(right,y);ctx.stroke();
        }
      }
      ctx.restore();
    });
  }
  private draw(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    const profile = this.data?.profile;
    if (!this.owner || !this.options.profile || profile?.status !== 'available' || !profile.bins || !profile.maximum) return;
    const series = this.owner.series;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const strip = profileStripGeometry(mediaSize.width);
      if (!strip) return;
      ctx.save(); ctx.fillStyle = '#08161b'; ctx.fillRect(strip.left, 0, strip.width, mediaSize.height);
      ctx.strokeStyle = '#23383e'; ctx.beginPath(); ctx.moveTo(strip.left, 0); ctx.lineTo(strip.left, mediaSize.height); ctx.stroke();
      ctx.globalAlpha = .7;
      for (const bin of profile.bins!) {
        const top = series.priceToCoordinate(bin.high), bottom = series.priceToCoordinate(bin.low);
        if (top == null || bottom == null) continue;
        const height = Math.max(1, bottom - top - 1);
        const upWidth = strip.width * bin.upVolume / profile.maximum!;
        ctx.fillStyle = OBSERVED_CANDLE_COLORS.up;
        ctx.fillRect(strip.left, top, upWidth, height);
        ctx.fillStyle = OBSERVED_CANDLE_COLORS.down;
        ctx.fillRect(strip.left + upWidth, top, strip.width * bin.downVolume / profile.maximum!, height);
      }
      ctx.globalAlpha = 1;
      ctx.font = '10px sans-serif'; ctx.fillStyle = '#bdcbd0';
      ctx.fillText('Volume · Estimated Delta', strip.left + 5, 14);
      for (const level of profile.levels || []) {
        if (level.label === 'POC' ? this.options.poc === false : !this.options.valueArea) continue;
        const y = series.priceToCoordinate(level.price);
        if (y == null) continue;
        ctx.strokeStyle = '#efb437'; ctx.lineWidth = 1;
        ctx.setLineDash(level.label === 'POC' ? [] : [4, 4]);
        ctx.beginPath(); ctx.moveTo(strip.left, y); ctx.lineTo(strip.right, y); ctx.stroke();
        const label = `${level.label.replace(' 70%', '')} ${level.price.toFixed(2)}`;
        const labelWidth = ctx.measureText(label).width + 8;
        ctx.fillStyle = '#08161be8'; ctx.fillRect(strip.right - labelWidth, y - 13, labelWidth, 13);
        ctx.fillStyle = '#efb437'; ctx.fillText(label, strip.right - labelWidth + 4, y - 3);
      }
      ctx.restore();
    });
  }
  private drawLiquidity(target: ChartTarget) {
    this.guides=[];
    const memory=this.data?.liquidity?.marketMemory;
    if (!this.owner || !this.options.liquidity || memory?.status!=='available') {
      this.positionLabels?.([]);
      return;
    }
    const {series}=this.owner;
    const zones=measuredZones(this.data);
    target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
      ctx.save();
      // Resolve the indicator's timestamps against data slots, never against the visible range.
      const observed=this.instruments?.observed??[];
      const half=this.owner!.chart.timeScale().options().barSpacing/2;
      const bars=this.forecastBars(), profile=memory.priceProfile;
      const forecastEnd=this.instruments?.targets?.at(-1)??bars.at(-1)?.timestamp;
      const forward=forecastEnd?this.timeX(forecastEnd):null;
      const windows=new Map<string,{left:number;right:number;guideEnd:number}>();
      for(const side of ['upper','lower'] as const){
        const window=memory.memoryWindows?.[side];
        if(!window)continue;
        const start=Date.parse(window.start);
        const first=observed.find(b=>Date.parse(b.availableAfter??b.timestamp)>start||Date.parse(b.timestamp)>=start);
        const x=this.timeX(first?.timestamp??window.start);
        const last=this.timeX(window.lastBar);
        if(x==null||last==null||x>last)continue;
        const left=Math.max(0,x-half),right=Math.max(0,Math.min(mediaSize.width,last+half));
        const guideEnd=forward==null?right:Math.min(mediaSize.width,forward+half);
        windows.set(side,{left,right,guideEnd});
      }
      ctx.fillStyle='#438ba8';
      const centers:Partial<Record<'upper'|'lower',number>>={};
      for (const zone of zones) {
        if (zone.regionType==='breakout') continue;
        const window=windows.get(zone.side);
        if(!window)continue;
        const top=series.priceToCoordinate(zone.high), bottom=series.priceToCoordinate(zone.low);
        if (top==null || bottom==null || top>=bottom) continue;
        const core=zones.find(r=>r.side===zone.side&&r.regionType==='liquidity');
        if(!core||!finite(core.densityRelative))continue;
        const opacity=(.14+.06*core.densityRelative)*(zone.regionType==='harvest'?.5:1);
        if(zone.regionType==='liquidity'&&window.guideEnd>window.left&&top<mediaSize.height&&bottom>0){
          centers[zone.side]=(Math.max(0,top)+Math.min(mediaSize.height,bottom))/2;
        }
        ctx.globalAlpha=opacity;
        if(window.right>window.left)ctx.fillRect(window.left,top,window.right-window.left,bottom-top);
        if(window.guideEnd>window.right){
          ctx.globalAlpha=opacity*.5;
          ctx.fillRect(window.right,top,window.guideEnd-window.right,bottom-top);
        }
      }
      // Historical activity at price is displayed only in the projected slots.
      // Never stretch the profile over the last actual candle on pan, zoom or when no forecast exists.
      const stamp=this.instruments?.lastObserved;
      if (bars.length && profile?.length && stamp) {
        const last=this.timeX(stamp), first=this.timeX(bars[0].timestamp), end=this.timeX(bars[bars.length-1].timestamp);
        if (last!=null && first!=null && end!=null) {
          const left=Math.ceil(Math.max(0,last+half,first-half)), right=Math.min(end+half,mediaSize.width);
          let slices:ProfileSlice[]=[],side='';
          if (right>left) for (const bin of [...profile].sort((a,b)=>b.high-a.high)) {
            const top=series.priceToCoordinate(bin.high), bottom=series.priceToCoordinate(bin.low);
            if (top==null || bottom==null || top>=bottom) continue;
            const fractions=[bin.upRelative*.58,bin.downRelative*.58,bin.occupancyRelative*.15,bin.intensityRelative*.15];
            if(!fractions.every(f=>finite(f)&&f>=0))continue;
            const currentSide=bin.id.split('-')[0];
            if(slices.length&&(side!==currentSide||Math.abs(slices[slices.length-1].bottom-top)>1e-6)){
              drawPressure(ctx,slices);
              slices=[];
            }
            side=currentSide;
            const edges=[right];
            for(const fraction of fractions)edges.push(Math.max(left,edges[edges.length-1]-(right-left)*fraction));
            slices.push({top,bottom,edges});
          }
          drawPressure(ctx,slices);
        }
      }
      const refs=new Map<number,{label:string;names:string[]}>();
      const reference=(price:number|undefined|null,label:string,detail=label)=>{
        if (!finite(price)) return;
        const ref=refs.get(price)??{label,names:[] as string[]};
        if(!ref.label)ref.label=label;
        if(!ref.names.includes(detail))ref.names.push(detail);
        refs.set(price,ref);
      };
      for (const zone of zones) {
        const upper=zone.side==='upper';
        if (zone.regionType==='liquidity') {
          reference(upper?zone.low:zone.high,'','Liquidity');
          reference(upper?zone.high:zone.low,'',upper?'Breakout above':'Breakout below');
        }
        if (zone.regionType==='harvest') reference(zone.harvestEntryBoundary,'','Buffer · Harvest entry');
      }
      for (const level of [memory.current,memory.higher,memory.lower]) {
        if (level?.status!=='available') continue;
        const frame=level.timeframe.replace('Hour','H').replace('Day','D').replace('Week','W').replace('Min','m');
        const count=level.barsUsed??level.requestedBars;
        const source=count==null?frame:/^1[HDWm]$/.test(frame)?count+frame.slice(1):count+'×'+frame;
        const full=count==null?level.timeframe:count+' × '+level.timeframe;
        reference(level.high,source+' High',full+' High');
        reference(level.low,source+' Low',full+' Low');
      }
      reference(memory.confirmedSwingHigh?.price,'Swing High','Confirmed Swing High');
      reference(memory.confirmedSwingLow?.price,'Swing Low','Confirmed Swing Low');
      reference(memory.yesterdayHigh,'Prev High','Previous Session High');
      reference(memory.yesterdayLow,'Prev Low','Previous Session Low');
      // Reserve film centers first. Only short reference text shifts when prices crowd together.
      const labels:{text:string;y:number;detail:string}[]=[];
      function place(text:string,y:number,detail:string){
        const base=Math.max(6,Math.min(mediaSize.height-6,y));
        for(let d=0;d<=mediaSize.height;d++){
          for(const pos of [base-d,base+d]){
            if(pos<6||pos>mediaSize.height-6||labels.some(l=>Math.abs(l.y-pos)<12))continue;
            labels.push({text,y:pos,detail});
            return;
          }
        }
      }
      for(const y of Object.values(centers))place('Liquidity',y,'Measured volume concentration');
      ctx.lineWidth=1;
      for (const [price,{label,names}] of refs) {
        const y=series.priceToCoordinate(price);
        if (y==null || y<0 || y>mediaSize.height) continue;
        if(label)place(label,y,names.join(' · ')+' · '+price);
        this.guides.push({price,y,names});
      }
      this.positionLabels?.(labels);
      // Only the two measured transitions are solid. The outer edge is dotted.
      for(const {y,names} of this.guides){
        const inner=names.includes('Liquidity')||names.includes('Buffer · Harvest entry');
        const outer=names.includes('Breakout above')||names.includes('Breakout below');
        ctx.setLineDash(inner?[]:outer?[1,3]:[3,4]);
        ctx.globalAlpha=inner?.55:outer?.52:.31;
        ctx.strokeStyle=inner?'#4099b5':'#92b8ce';
        stroke(ctx,0,y,mediaSize.width,y);
      }
      ctx.restore();
    });
  }
  private forecastBars(): ForecastGeometry[] {
    if (!this.instruments) return [];
    const { supercandle, kronos, originClose } = this.instruments;
    const consensus = consensusCandle(supercandle, originClose);
    const native = kronos.map(bar => ({ ...bar, range: bar.ohlc }));
    if (!consensus) return native.slice(0, 7);
    const first = Date.parse(consensus.timestamp);
    return [consensus, ...native.filter(bar => Date.parse(bar.timestamp) > first).slice(0, 6)];
  }
  inspect(time: number, x: number, y: number) {
    if (!this.owner) return '';
    const {series}=this.owner;
    const format = (price: number) => series.priceFormatter().format(price);
    const price = series.coordinateToPrice(y);
    const bar = this.forecastBars().find(item => Date.parse(item.timestamp) / 1000 === time);
    if (bar && finite(price)) {
      const low = bar.range?.low ?? bar.close, high = bar.range?.high ?? bar.close;
      const pointY = series.priceToCoordinate(bar.close);
      if ((price >= low && price <= high) || (pointY != null && Math.abs(y - pointY) <= 6)) {
        const consensus = this.instruments?.supercandle;
        if (consensus && bar.distribution && finite(bar.open)) {
          const marks = consensus.marks.filter(mark => finite(mark.price) && finite(mark.fitFactor) && mark.fitFactor > 0);
          return ['Supercandle · origin close ' + format(bar.open) + ' · weighted mean ' + format(bar.close)
            + ' · weighted median ' + format(bar.distribution.median) + ' · model-close range ' + format(low) + '–' + format(high)
            + (finite(bar.distribution.directionOnlyCount) ? ' · direction-only consensus ' + bar.distribution.directionOnlyCount.toFixed(2) : ''),
          ...marks.map(mark => (mark.name ?? mark.component) + ' ' + format(mark.price)
            + ' (fit ' + mark.fitFactor?.toFixed(2) + (finite(mark.error) ? ', ' + (mark.errorLabel ?? 'historical error')
            + ' ' + mark.error.toFixed(3) : '') + ')')].join(' · ');
        }
        return finite(bar.open) ? 'Kronos forecast · O ' + format(bar.open) + ' · C ' + format(bar.close)
          + ' · predicted L ' + format(low) + ' · H ' + format(high) : 'Kronos forecast close · ' + format(bar.close);
      }
    }
    const memory=this.data?.liquidity?.marketMemory;
    if (finite(price) && this.options.liquidity && memory?.status==='available') {
      const guide=this.guides.filter(g=>Math.abs(y-g.y)<=3).sort((a,b)=>Math.abs(a.y-y)-Math.abs(b.y-y))[0];
      const details=guide?guide.names.join(' · ')+' · '+format(guide.price):'';
      const zones=measuredZones(this.data);
      const region=zones.find(r=>r.regionType==='liquidity' && price>=r.low && price<=r.high)
        ?? zones.find(r=>price>=r.low && price<=r.high);
      if (region) {
        const window=memory.memoryWindows?.[region.side];
        if(window&&time<Date.parse(window.start)/1000)return details;
        const bin=bar && memory.priceProfile?.find(b=>b.id===region.id && price>=b.low && price<b.high);
        const row=bin??region;
        const title=region.side+' '+(region.regionType==='harvest'?'buffer':region.regionType)+(bin?' bin':'')+' · '+format(row.low)+'–'+format(row.high);
        const num=(n?:number|null)=>finite(n)?n.toLocaleString('en-US',{maximumFractionDigits:4}):'—';
        if(details)return details;
        if(region.regionType==='breakout')return title;
        return title+' · as of '+memory.cutoff+' · '+(region.measurementStatus==='available'
            ? 'est. up '+num(row.upVolume)+' / down '+num(row.downVolume)
              +' · Δ '+num(row.directionalDelta)+' · pressure '+num(bin?bin.volumeDelta:region.normalizedDirectionalPressure)
              +' · occupancy '+num(row.occupiedIntervals)+' · intensity '+num(row.intensity)
            : region.measurementStatus);
      }
      if(details)return details;
    }
    const origin = this.instruments?.originTime;
    const close = this.instruments?.originClose;
    return origin && Date.parse(origin) / 1000 === time && finite(close) ? 'Forecast origin · observed close ' + format(close) : '';
  }
  private timeX(timestamp: string) {
    const time=Date.parse(timestamp)/1000;
    return finite(time) ? this.owner?.chart.timeScale().timeToCoordinate(time as UTCTimestamp) : null;
  }
  private drawForecastCandles(target: ChartTarget) {
    if (!this.owner || !this.instruments) return;
    const { chart, series } = this.owner;
    const half = forecastHalfWidth(chart.timeScale().options().barSpacing);
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      ctx.save();
      for (const bar of this.forecastBars()) {
        const x = this.timeX(bar.timestamp), close = series.priceToCoordinate(bar.close);
        if (x == null || close == null || x < -half || x > mediaSize.width + half) continue;
        const open = finite(bar.open) ? series.priceToCoordinate(bar.open) : null;
        const high = bar.range ? series.priceToCoordinate(bar.range.high) : null;
        const low = bar.range ? series.priceToCoordinate(bar.range.low) : null;
        const distribution = bar.distribution;
        const direction = distribution ? Math.sign(bar.count ?? 0) : finite(bar.open) ? Math.sign(bar.close - bar.open) : 0;
        const color = distribution ? '#42c6a2'
          : direction > 0 ? QUANT_SEA_BLUE : direction < 0 ? '#e08c50' : '#a1aeb9';
        const fitness = distribution?.fitness ?? bar.fitness;
        ctx.globalAlpha = finite(fitness) ? .4 + .6 * Math.max(0, Math.min(1, fitness)) : 1;
        ctx.fillStyle = ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        if (open != null && high != null && low != null) stroke(ctx, x, high, x, low);
        const top = distribution ? series.priceToCoordinate(distribution.high) : open == null ? close : Math.min(open, close);
        const bottom = distribution ? series.priceToCoordinate(distribution.low) : open == null ? close : Math.max(open, close);
        if (top == null || bottom == null) { ctx.globalAlpha = 1; continue; }
        if (top === bottom) stroke(ctx, x - half, top, x + half, top);
        else ctx.fillRect(x - half, top, half * 2, bottom - top);
        ctx.globalAlpha = 1;
        if (distribution) {
          const median = series.priceToCoordinate(distribution.median);
          if (median == null) continue;
          ctx.strokeStyle = '#effffb';
          ctx.lineWidth = 1.5;
          stroke(ctx, x - half, median, x + half, median);
          if (high != null && finite(bar.count) && direction !== 0) {
            const wing=Math.min(4,half);
            const tip=direction>0?high-wing*1.5:high;
            const base=direction>0?high:high-wing*1.5;
            ctx.fillStyle=color;
            ctx.beginPath(); ctx.moveTo(x,tip); ctx.lineTo(x-wing,base); ctx.lineTo(x+wing,base);
            ctx.closePath(); ctx.fill();
          }
        }
      }
      ctx.restore();
    });
  }
  private drawConsensusDate(target: ChartTarget) {
    const candle = this.instruments?.supercandle;
    if (!this.owner || !candle || !consensusCandle(candle, this.instruments?.originClose)) return;
    const x = this.timeX(candle.target);
    if (x == null) return;
    const halfSlot = this.owner.chart.timeScale().options().barSpacing / 2;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = '#6a9da5';
      ctx.globalAlpha = .52;
      ctx.setLineDash([4, 4]);
      stroke(ctx, x - halfSlot, 0, x - halfSlot, mediaSize.height);
      stroke(ctx, x + halfSlot, 0, x + halfSlot, mediaSize.height);
      ctx.restore();
    });
  }
  private drawSignals(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    if (!this.owner || !this.signals.length) return;
    const { chart, series } = this.owner;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.options.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      const compact = !this.options.profile;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, right, mediaSize.height); ctx.clip();
      ctx.font = compact ? '600 10px sans-serif' : '600 12px sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (const signal of this.signals) {
        const x = chart.timeScale().timeToCoordinate(signal.time), y = series.priceToCoordinate(signal.price);
        if (x == null || y == null || x < 0 || x >= right || y < 0 || y > mediaSize.height) continue;
        if (compact && signal.color) {
          const sign=signal.direction==='up'?1:-1;
          ctx.fillStyle=signal.color;
          ctx.beginPath(); ctx.moveTo(x,y+sign*3); ctx.lineTo(x-4,y+sign*10); ctx.lineTo(x+4,y+sign*10);
          ctx.closePath(); ctx.fill();
          ctx.fillText(signal.text,Math.max(30,Math.min(right-30,x)),Math.max(6,Math.min(mediaSize.height-6,y+sign*17)));
          continue;
        }
        const width = ctx.measureText(signal.text).width + (compact ? 8 : 12), height = compact ? 14 : 22;
        const gap = compact ? 3 : 5;
        const top = signal.direction === 'up' ? y + gap : y - height - gap;
        ctx.globalAlpha = signal.projected ? .65 : 1;
        const colors = compact ? QUANT_SUPERTREND_COLORS : SUPERTREND_COLORS;
        ctx.fillStyle = compact ? signal.direction === 'up' ? '#214d40' : '#254957' : colors[signal.direction];
        ctx.beginPath(); ctx.roundRect(x - width / 2, top, width, height, 3); ctx.fill();
        const base = signal.direction === 'up' ? top : top + height;
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - 4, base); ctx.lineTo(x + 4, base); ctx.closePath(); ctx.fill();
        ctx.fillStyle = compact ? colors[signal.direction] : '#ffffff';
        ctx.fillText(signal.text, x, top + height / 2);
      }
      ctx.restore();
    });
  }
}
