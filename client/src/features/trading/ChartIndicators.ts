/**
 * Entity: Trading
 * Relationship: Draws Quant's observed pressure films up to the market cutoff, compact price references and forecast candles.
 */
import type { IPrimitivePaneRenderer, ISeriesPrimitive, Logical, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';

export const OBSERVED_CANDLE_COLORS = { up: '#26a65b', down: '#ef5350' };
export const INDICATOR_COLORS = { up: '#6ec5cc', down: '#e5ad36' };
export const QUANT_SEA_BLUE = '#67b9c7';
const LIQUIDITY_PRESSURE_COLORS = { down:'#ff416c', up:'#31e6a0', neutral:'#92b8ce' } as const;
export const QUANT_SUPERTREND_COLORS = { up: '#72bd9a', down: QUANT_SEA_BLUE };
export const SUPERTREND_COLORS = { up: '#4caf50', down: '#ff5252' };
export type TrendSignal = { time: UTCTimestamp; price: number; direction: 'up' | 'down'; text: string; projected?: boolean };
export type ObservedLevels = { status: string; timeframe: string; timestamp?: string; firstTimestamp?: string; requestedBars?: number; barsUsed?: number; availableAfter?: string;
  high?: number; low?: number; feed?: string; reason?: string };
type PriceLevel = {label:string;low:number;high:number;price:number;volume?:number;dependencyGroup:string;
  openInterest?:number; grossGammaUsdPer1pct?:number; gammaCoverage?:number;
  contributors?:{contract:string;expires:string;observedOn:string;openInterest:number;multiplier:number;
    impliedVolatility?:number;optionVolume?:number;optionVolumeBar?:string;latestQuoteAt?:string;
    gamma?:number;grossGammaUsdPer1pct?:number}[]};
export type MarketEvidence = {cutoff:string;
  options?:{status:string;reason?:string;method?:string;gammaMethod?:string;levels:PriceLevel[];fetchedAt?:string};
  tape?:{status:string;reason?:string;method?:string;start?:string;cutoff?:string;feed?:string;delta?:number|null;
    classifiedShare?:number;priceCount?:number;footprint?:{price:number;volume:number;buy:number;sell:number;unclassified:number}[]}};
export type PriceIndicatorPoint = {timestamp:string; projected:boolean; ema9:number|null; macd:number|null; macdSignal:number|null;
  macdHistogram?:number|null; bollingerMiddle?:number|null; bollingerUpper?:number|null; bollingerLower?:number|null;
  bollingerMacdMeanPrice?:number|null; vwapAnchorTimestamp?:string|null;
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
    candles?: LiquidityZone[]; zones?: LiquidityZone[]; sections?: LiquidityZone[];
    volumeMix?:VolumeMixRow[];
    threeZoneMeasurements?: {status:string; regions:LiquidityZone[]};
    liquidityWave?: {status:string; asOf?:string|null; bins:LiquidityWaveRow[];
      timeline?:LiquidityWaveFrame[]|null; timelineMethod?:string|null};
    waveStacks?: {status:string;components:Partial<Record<'volume'|'occupancy'|'intensity'|'macd'|'volatility',
      {positive:number;negative:number;regions?:number;referenceBars?:number}>>};
    waveTrendEvidence?: {status:string; macdHistogram?:number|null; macdHistogramPercentOfPrice?:number|null;
      vwapDistancePercent?:number|null; bollingerPosition?:number|null; bollingerWidthChange?:number|null} };
  profile: { status: string; reason?: string; maximum?: number; totalVolume?: number; sourceTotalVolume?: number;
    allocationDifference?: number; allocationMethod?: string; deltaMethod?: string; referenceBars?: number; pocIndex?: number; maximumAbsoluteDelta?: number;
    bins?: LiquidityRow[];
    levels?: { label: string; price: number }[];
    source?: { timeframe?: string; chartTimeframe?: string; feed?: string; barCount?: number;
      start?: string; end?: string; firstTimestamp?: string; lastAvailableAfter?: string; excludedBoundaryBars?: number;
      fetchedAt?: string; priceGrid?: string; session?: string } };
};
export type IndicatorOptions = { profile: boolean; zones: boolean; poc?: boolean; valueArea?: boolean; priceEvidence?: boolean; liquidity?: boolean };
type PriceRange = { low: number; high: number };
type LiquidityRow = PriceRange & { volume: number; upVolume: number; downVolume: number;
  estimatedDelta?: number; intensity?: number; occupiedIntervals?: number; upOccupiedIntervals?:number; downOccupiedIntervals?:number;
  upIntensity?:number|null; downIntensity?:number|null };
type LiquidityZone = LiquidityRow & { id: string; price?: number | null; timeframe?: string | null; measurementStatus?: string;
  researchCount?:number|null; researchVotes?:Record<string,number|null> };
type VolumeMixRow = {timestamp:string;upVolume:number;downVolume:number;upOccupiedIntervals:number;downOccupiedIntervals:number;
  upIntensity:number|null;downIntensity:number|null;volumeDifference:number;occupancyDifference:number;intensityDifference:number|null;
  volumeBalance?:number|null;occupancyBalance?:number|null;intensityBalance?:number|null};
type LiquidityWaveRow = LiquidityRow & {occupiedIntervals:number;
  wave?:{upVolumeEma:number;downVolumeEma:number;upOccupancyEma:number;downOccupancyEma:number;
    research?:{status:string;signedProduct?:number;majoritySignedProduct?:number;count?:number}}};
type LiquidityWaveCell = {index:number;net:number;depth:number;volumeDelta:number;occupancyDelta:number;
  intensityDelta:number|null;visits:number};
type LiquidityWaveFrame = {timestamp:string;availableAfter:string;volatility:string;cells:LiquidityWaveCell[];
  bollinger?:{upper:number;lower:number}|null};
type ModelMark = { component: string; name?: string; price: number; fitFactor?: number | null; vote?: number | null;
  weightedVote?: number | null; marketVote?:number|null; marketContribution?:number|null; error?: number | null; errorLabel?: string | null };
type VolatilityEvidence = { varianceRatio?: number };
export type SupercandleEvidence = { target: string; weightedMean: number; marks: ModelMark[];
  count: number | null; directionOnlyCount?: number | null; garch?: VolatilityEvidence | null; gjrGarch?: VolatilityEvidence | null };
export type KronosCandle = { timestamp: string; mean: number; close: number; open?: number; ohlc?: PriceRange; fitness?: number };
type CandleInstruments = { supercandle?: SupercandleEvidence | null; kronos: KronosCandle[];
  originTime?: string; originClose?: number; observedClose?: number; lastObserved?: string };
type ChartTarget = Parameters<IPrimitivePaneRenderer['draw']>[0];
const finite = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);
const liquidityStackWidth = (paneWidth: number) => Math.min(275, paneWidth * .44);
const compactUsd = new Intl.NumberFormat('en-US', { style:'currency', currency:'USD',
  notation:'compact', maximumFractionDigits:2, minimumFractionDigits:0 });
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
  const low = minimum;
  const high = maximum;
  const fitness = marks.reduce((sum, mark) => sum + Math.min(1, mark.weight), 0) / marks.length;
  return { timestamp: candle.target, open: originClose, close, range: { low: minimum, high: maximum }, count: candle.count,
    distribution: { low, median: quantile(.50), high, fitness, directionOnlyCount: candle.directionOnlyCount } };
}
const stroke = (ctx: CanvasRenderingContext2D, x: number, y: number, endX: number, endY: number) => {
  ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(endX,endY); ctx.stroke();
};
function measuredZones(data: ChartContext | null) {
  const liquidity = data?.liquidity;
  return (liquidity?.sections?.length ? liquidity.sections : liquidity?.zones ?? []).filter(row =>
    [row.low, row.high, row.volume, row.upVolume, row.downVolume, row.intensity, row.occupiedIntervals].every(finite)
    && row.low < row.high && row.upVolume >= 0 && row.downVolume >= 0
    && (row.measurementStatus === 'unmeasured' || row.volume > 0 || (row.intensity ?? 0) > 0 || (row.occupiedIntervals ?? 0) > 0));
}
function liquidityDisplayRange(zones: LiquidityZone[]) {
  const upper = zones.filter(zone => zone.id.startsWith('upper'));
  const lower = zones.filter(zone => zone.id.startsWith('lower'));
  if (!upper.length || !lower.length) return null;
  const upperInner = Math.min(...upper.map(zone => zone.low));
  const upperOuter = Math.max(...upper.map(zone => zone.high));
  const lowerInner = Math.max(...lower.map(zone => zone.high));
  const lowerOuter = Math.min(...lower.map(zone => zone.low));
  return {upperInner, upperOuter, lowerInner, lowerOuter,
    high: upperInner + 2.5 * (upperOuter - upperInner),
    low: Math.max(0, lowerInner - 2.5 * (lowerInner - lowerOuter))};
}
type GroupedPriceRow = LiquidityRow & {group:string; sourceBins:number; occupiedIntervals:number; intensity:number;
  downRelative:number;upRelative:number;occupancyRelative:number;intensityRelative:number;activityRelative:number;
  densityTotal:number;densityRelative:number;stackPeak:boolean;winnerSide:'down'|'up'|'neutral';winnerVolume:number;
  winnerPercent:number|null;estimatedDollarVolume:number;differencePercent:number|null};
function groupedPriceRows(data: ChartContext | null, zones: LiquidityZone[]): GroupedPriceRow[] {
  const display = liquidityDisplayRange(zones);
  const wave = data?.liquidity?.liquidityWave;
  if (!display || wave?.status !== 'available' || display.upperOuter <= display.lowerOuter) return [];
  const source = wave.bins.filter(bin => finite(bin.low) && finite(bin.high) && bin.low < bin.high
    && finite(bin.volume) && bin.volume > 0 && finite(bin.upVolume) && finite(bin.downVolume)
    && finite(bin.occupiedIntervals) && finite(bin.intensity));
  if (!source.length) return [];
  const reference = data?.referenceClose;
  if (!finite(reference)) return [];
  const halfSpan=Math.max(reference-display.lowerOuter,display.upperOuter-reference);
  if(!finite(halfSpan)||halfSpan<=0)return [];
  const bottom=reference-halfSpan, top=reference+halfSpan;
  const span = top - bottom, outerWidth = span * .20, middleWidth = span * .10, gap = span * .01;
  const groups: {name:string; low:number; high:number; rows:number}[] = [
    {name:'Lower',low:bottom,high:bottom+outerWidth,rows:4},
    {name:'Upper',low:top-outerWidth,high:top,rows:4},
  ];
  const middleLowLimit=bottom+outerWidth+gap, middleHighLimit=top-outerWidth-gap;
  if (reference>middleLowLimit && reference<middleHighLimit) {
    const half=Math.min(middleWidth/2,reference-middleLowLimit,middleHighLimit-reference);
    if(half>0)groups.push({name:'Middle',low:reference-half,high:reference+half,rows:3});
  }
  const rows = groups.flatMap(group => Array.from({length:group.rows}, (_, index) => {
    const size = group.high - group.low;
    const low = group.low + size * index / group.rows, high = group.low + size * (index + 1) / group.rows;
    let volume = 0, upVolume = 0, downVolume = 0, visits = 0, intensity = 0, overlapTotal = 0, sourceBins = 0;
    for (const bin of source) {
      const overlap = Math.max(0, Math.min(high, bin.high) - Math.max(low, bin.low));
      if (!overlap) continue;
      const fraction = overlap / (bin.high - bin.low);
      volume += bin.volume * fraction;
      upVolume += bin.upVolume * fraction;
      downVolume += bin.downVolume * fraction;
      visits += bin.occupiedIntervals * overlap;
      intensity += (bin.intensity ?? 0) * overlap;
      overlapTotal += overlap;
      sourceBins++;
    }
    return {group:group.name, low, high, volume, upVolume, downVolume,
      occupiedIntervals:overlapTotal ? visits / overlapTotal : 0,
      intensity:overlapTotal ? intensity / overlapTotal : 0, sourceBins};
  }));
  const measured = rows.filter(row => row.sourceBins > 0);
  const maxima = {
    volume: Math.max(0, ...measured.map(row => row.volume)),
    occupancy: Math.max(0, ...measured.map(row => row.occupiedIntervals)),
    intensity: Math.max(0, ...measured.map(row => row.intensity)),
  };
  const ratio = (value:number, maximum:number) => maximum > 0 ? value / maximum : 0;
  const normalized = rows.map(row => ({...row,
    downRelative:ratio(row.downVolume,maxima.volume), upRelative:ratio(row.upVolume,maxima.volume),
    occupancyRelative:ratio(row.occupiedIntervals,maxima.occupancy), intensityRelative:ratio(row.intensity,maxima.intensity)}));
  const smoothed = normalized.map((row,index) => {
    if (!row.sourceBins) return {...row,activityRelative:0,densityTotal:0,densityRelative:0,stackPeak:false,
      winnerSide:'neutral' as const,winnerVolume:0,winnerPercent:null,estimatedDollarVolume:0,differencePercent:null};
    const neighbors = [-1,0,1].map(offset => ({row:normalized[index+offset],weight:offset===0?2:1}))
      .filter(item => item.row?.group===row.group && item.row.sourceBins>0);
    const average = (key:'downRelative'|'upRelative'|'occupancyRelative'|'intensityRelative') => {
      const total=neighbors.reduce((sum,item)=>sum+item.weight,0);
      return total ? neighbors.reduce((sum,item)=>sum+item.row[key]*item.weight,0)/total : row[key];
    };
    const downRelative=average('downRelative'), upRelative=average('upRelative');
    const occupancyRelative=average('occupancyRelative'), intensityRelative=average('intensityRelative');
    const winnerSide:GroupedPriceRow['winnerSide']=downRelative>upRelative?'down':upRelative>downRelative?'up':'neutral';
    const winnerVolume=winnerSide==='down'?row.downVolume:winnerSide==='up'?row.upVolume:0;
    return {...row,downRelative,upRelative,occupancyRelative,intensityRelative,
      activityRelative:(downRelative+upRelative+occupancyRelative+intensityRelative)/4,
      winnerSide,winnerVolume,
      winnerPercent:row.volume>0?100*winnerVolume/row.volume:null,
      estimatedDollarVolume:row.volume*(row.low+row.high)/2,
      differencePercent:row.volume>0?100*(row.upVolume-row.downVolume)/row.volume:null,
      densityTotal:0,densityRelative:0,stackPeak:false};
  });
  const summaries=groups.map(group=>{
    const members=smoothed.filter(row=>row.group===group.name&&row.sourceBins>0);
    const densityTotal=members.reduce((sum,row)=>sum+row.occupancyRelative*row.intensityRelative,0);
    const peak=members.reduce<GroupedPriceRow|undefined>((best,row)=>
      !best||row.volume>best.volume?row:best,undefined);
    return {name:group.name,densityTotal,peakLow:peak?.low};
  });
  const maxDensity=Math.max(0,...summaries.map(group=>group.densityTotal));
  return smoothed.map(row=>{
    const group=summaries.find(item=>item.name===row.group);
    return {...row,densityTotal:group?.densityTotal??0,
      densityRelative:maxDensity>0?(group?.densityTotal??0)/maxDensity:0,
      stackPeak:group?.peakLow===row.low};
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
  private signals: TrendSignal[] = [];
  private anchor?: {time:string; price:number; color:string};
  setAnchor(bar: {timestamp:string; high:number|null} | undefined, color:string) {
    this.anchor = bar && finite(bar.high) ? {time:bar.timestamp,price:bar.high,color} : undefined;
    this.owner?.requestUpdate();
  }
  private instruments: CandleInstruments | null = null;
  constructor(private data: ChartContext | null, private options: IndicatorOptions) {}
  attached(owner: SeriesAttachedParameter) { this.owner = owner; owner.requestUpdate(); }
  detached() { this.owner = undefined; }
  setOptions(options: IndicatorOptions) { this.options = options; this.owner?.requestUpdate(); }
  setData(data: ChartContext | null) { this.data = data; this.owner?.requestUpdate(); }
  setTrendSignals(signals: TrendSignal[]) { this.signals = signals; this.owner?.requestUpdate(); }
  setInstruments(instruments: CandleInstruments | null) {
    this.instruments = instruments;
    this.owner?.requestUpdate();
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
      const levels = this.data?.liquidity?.current ?? this.data?.current;
      if (levels?.status === 'available' && finite(levels.low) && finite(levels.high)) prices.push(levels.low, levels.high);
      const zones = measuredZones(this.data);
      for (const zone of zones) prices.push(zone.low, zone.high);
      const display = liquidityDisplayRange(zones);
      if (display) prices.push(display.low, display.high);
    }
    for (const bar of this.forecastBars()) {
      const x = this.owner?.chart.timeScale().timeToIndex(Date.parse(bar.timestamp) / 1000 as UTCTimestamp);
      if (x == null || x < _start || x > _end) continue;
      prices.push(bar.close);
      if (finite(bar.open)) prices.push(bar.open);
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
    if (!this.owner || (!this.options.zones && !this.options.priceEvidence)) return;
    const series = this.owner.series;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.options.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      ctx.save();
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
  private liquidityEdge(width: number) {
    const stamp = this.instruments?.lastObserved ?? this.instruments?.originTime;
    if (!stamp || !this.owner) return width;
    const x = this.timeX(stamp);
    return x == null ? 0 : Math.max(0, Math.min(width, x + this.owner.chart.timeScale().options().barSpacing / 2));
  }
  private drawLiquidity(target: ChartTarget) {
    if (!this.owner || !this.options.liquidity) return;
    const { series } = this.owner;
    const zones = measuredZones(this.data);
    if (!zones.length && !this.data?.liquidity?.liquidityWave?.timeline?.length) return;
    const wave = this.data?.liquidity?.liquidityWave;
    const upper = zones.filter(zone => zone.id.startsWith('upper'));
    const lower = zones.filter(zone => zone.id.startsWith('lower'));
    const display = liquidityDisplayRange(zones);
    const rangeHigh = display?.high ?? null;
    const rangeLow = display?.low ?? null;
    const groupedRows = groupedPriceRows(this.data, zones);
    const profileBins = groupedRows.filter(bin => bin.volume > 0);
    const maxDensity = Math.max(0, ...zones.map(zone => Math.abs(zone.upVolume - zone.downVolume) / (zone.high - zone.low)));
    const maxIntensity = Math.max(0, ...zones.map(zone => zone.intensity ?? 0));
    const maxTpo = Math.max(0, ...zones.map(zone => zone.occupiedIntervals ?? 0));
    const observed = this.instruments?.observedClose ?? this.data?.referenceClose;
    const prices = [...this.forecastBars().map(bar => bar.range ?? { low: bar.close, high: bar.close }),
      ...(finite(observed) ? [{ low: observed, high: observed }] : [])];
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.liquidityEdge(mediaSize.width), budget = liquidityStackWidth(right);
      if (right < 1) return;
      ctx.save();
      ctx.beginPath(); ctx.rect(0, 0, right, mediaSize.height); ctx.clip();
      if (display) {
        ctx.globalAlpha = .055;
        ctx.fillStyle = '#438ba5';
        for (const [low, high] of [[display.upperOuter, display.high], [display.low, display.lowerOuter]]) {
          const top = series.priceToCoordinate(high), bottom = series.priceToCoordinate(low);
          if (top != null && bottom != null && bottom > top) ctx.fillRect(0, top, right, bottom - top);
        }
      }
      if (wave?.timeline?.length) {
        const scale = this.owner!.chart.timeScale();
        const width = Math.max(1, scale.options().barSpacing);
        for (const frame of wave.timeline) {
          const time = Date.parse(frame.timestamp) / 1000;
          const x = finite(time) ? scale.timeToCoordinate(time as UTCTimestamp) : null;
          if (x == null || x + width / 2 < 0 || x - width / 2 > right) continue;
          const volatility = frame.volatility === 'expanding' ? 1.15 : frame.volatility === 'contracting' ? .85 : 1;
          for (const cell of frame.cells) {
            const bin = wave.bins[cell.index];
            if (!bin || !finite(cell.depth)) continue;
            const top = series.priceToCoordinate(bin.high), bottom = series.priceToCoordinate(bin.low);
            if (top == null || bottom == null || bottom <= top) continue;
            const imbalance = finite(cell.net) ? Math.abs(cell.net) * Math.min(1, cell.visits / 7) : 0;
            const depth = Math.sqrt(Math.max(0, Math.min(1, Math.max(cell.depth, imbalance))));
            ctx.fillStyle = `rgb(${Math.round(95 - 60 * depth)}, ${Math.round(170 - 80 * depth)}, ${Math.round(235 - 45 * depth)})`;
            ctx.globalAlpha = (.02 + .12 * depth) * volatility;
            ctx.fillRect(x - width / 2, top, width, bottom - top);
          }
          if (frame.bollinger) {
            ctx.globalAlpha = .32;
            ctx.strokeStyle = '#93dce2';
            ctx.lineWidth = 1;
            for (const price of [frame.bollinger.upper, frame.bollinger.lower]) {
              const y = finite(price) ? series.priceToCoordinate(price) : null;
              if (y != null) stroke(ctx, x - width / 2, y, x + width / 2, y);
            }
          }
        }
      }
      for (const zone of zones) {
        const top = series.priceToCoordinate(zone.high), bottom = series.priceToCoordinate(zone.low);
        if (top == null || bottom == null || bottom <= top) continue;
        const approach = (zone.high - zone.low) * .12;
        const nearby = prices.some(price => price.low <= zone.high + approach && price.high >= zone.low - approach);
        const harvest = zone.id.endsWith('-harvest');
        const liquidity = zone.id.endsWith('-liquidity');
        const tint = harvest ? '#75a8bc' : liquidity ? '#438ba5' : '#3a5889';
        const shade = ctx.createLinearGradient(0, 0, right, 0);
        shade.addColorStop(0, tint + '44');
        shade.addColorStop(1, tint);
        ctx.fillStyle = shade;
        ctx.globalAlpha = harvest ? .073 : liquidity ? .10 : .064;
        ctx.fillRect(0, top, right, bottom - top);
        const pressure = zone.upVolume - zone.downVolume;
        if (groupedRows.length) {
          if (pressure !== 0) {
            ctx.globalAlpha = .65;
            ctx.strokeStyle = '#67b9dc';
            ctx.lineWidth = 1;
            const warning = zone.id.startsWith('upper') ? bottom - (bottom - top) * .1 : top + (bottom - top) * .1;
            stroke(ctx, 0, warning, right, warning);
          }
          continue;
        }
        const priceWidth = zone.high - zone.low;
        const densityUnit = maxDensity > 0 ? budget * .6 / maxDensity / priceWidth : 0;
        const volumeWidth = Math.abs(pressure) * densityUnit;
        const intensityWidth = maxIntensity > 0 ? budget * .2 * (zone.intensity ?? 0) / maxIntensity : 0;
        const occupancyWidth = maxTpo > 0 ? budget * .2 * (zone.occupiedIntervals ?? 0) / maxTpo : 0;
        const volatility = this.data?.liquidity?.waveStacks?.components.volatility;
        const expansion = finite(volatility?.positive) ? volatility.positive : 0;
        const contraction = finite(volatility?.negative) ? volatility.negative : 0;
        const volatilityWidth = budget * .15 * Math.min(1, Math.max(expansion, contraction));
        const width = volumeWidth + intensityWidth + occupancyWidth + volatilityWidth;
        if (width <= 0) continue;
        const left = right - width;
        const fadeEnd = left + Math.min(18, width * .30);
        let edge = right;
        ctx.globalAlpha = nearby ? .38 : .30;
        for (const [color, size] of [
          ['#4b9ddd', volumeWidth],
          ['#548fdf', occupancyWidth], ['#c6e8ff', intensityWidth],
          ['#7bafe4', volatilityWidth],
        ] as const) {
          edge -= size;
          if (size <= 0) continue;
          ctx.fillStyle = color;
          if (edge < fadeEnd) {
            const fade = ctx.createLinearGradient(left, 0, fadeEnd, 0);
            fade.addColorStop(0, color + '00');
            fade.addColorStop(1, color);
            ctx.fillStyle = fade;
          }
          ctx.fillRect(edge, top, size, bottom - top);
        }
        if (pressure !== 0) {
          ctx.globalAlpha = .65;
          ctx.strokeStyle = pressure > 0 ? LIQUIDITY_PRESSURE_COLORS.up : LIQUIDITY_PRESSURE_COLORS.down;
          ctx.lineWidth = 1;
          const warning = zone.id.startsWith('upper') ? bottom - (bottom - top) * .1 : top + (bottom - top) * .1;
          stroke(ctx, 0, warning, right, warning);
        }
      }
      if (profileBins.length && finite(rangeLow) && finite(rangeHigh)) {
        for (const bin of profileBins) {
          const top = series.priceToCoordinate(Math.min(bin.high, rangeHigh));
          const bottom = series.priceToCoordinate(Math.max(bin.low, rangeLow));
          if (top == null || bottom == null || bottom <= top) continue;
          const stackScale = budget * .62;
          const downWidth = stackScale * bin.downRelative;
          const upWidth = stackScale * bin.upRelative;
          let edge = right;
          for (const [side, size] of [['down', downWidth], ['up', upWidth]] as const) {
            if (size <= 0) continue;
            edge -= size;
            ctx.globalAlpha = .34;
            ctx.fillStyle = bin.winnerSide === side ? LIQUIDITY_PRESSURE_COLORS[side] : '#a6b0b8';
            ctx.fillRect(edge, top, size, Math.max(1, bottom - top));
          }
          if (bin.stackPeak && bin.densityRelative > 0) {
            const size = budget * .22 * bin.densityRelative;
            edge -= size;
            ctx.globalAlpha = .27;
            ctx.fillStyle = '#79b9eb';
            ctx.fillRect(edge, top, size, Math.max(1, bottom - top));
          }
          if (bin.stackPeak) {
            const percent = bin.winnerPercent == null ? '—' : `${Math.round(bin.winnerPercent)}%`;
            const text = `~${compactDollars(bin.estimatedDollarVolume)} · ${percent}`;
            ctx.font = '600 10px sans-serif';
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            const textWidth = ctx.measureText(text).width;
            const labelRight = edge - 4;
            ctx.globalAlpha = .82;
            ctx.fillStyle = 'rgba(8, 22, 30, .88)';
            ctx.fillRect(labelRight - textWidth - 6, (top + bottom) / 2 - 7, textWidth + 6, 14);
            ctx.globalAlpha = .96;
            ctx.fillStyle = '#dceef4';
            ctx.fillText(text, labelRight - 3, (top + bottom) / 2);
          }
        }
      }
      // Show only structural levels actually supplied by the data source.
      ctx.globalAlpha = .55;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 4]);
      ctx.font = '10px sans-serif';
      const labels: number[] = [];
      const structuralPressureColor = (side:'upper'|'lower') => {
        const relevant=zones.filter(zone=>zone.id.startsWith(side));
        const up=relevant.reduce((sum,zone)=>sum+zone.upVolume,0);
        const down=relevant.reduce((sum,zone)=>sum+zone.downVolume,0);
        return up===down?LIQUIDITY_PRESSURE_COLORS.neutral:up>down?LIQUIDITY_PRESSURE_COLORS.up:LIQUIDITY_PRESSURE_COLORS.down;
      };
      for (const level of [this.data?.liquidity?.higher, this.data?.liquidity?.current, this.data?.liquidity?.lower]) {
        if (level?.status !== 'available') continue;
        for (const [kind, value] of [['H', level.high], ['L', level.low]] as const) {
          if (!finite(value)) continue;
          const y = series.priceToCoordinate(value);
          if (y == null || y < 0 || y > mediaSize.height) continue;
          ctx.strokeStyle = structuralPressureColor(kind==='H'?'upper':'lower');
          stroke(ctx, 0, y, right, y);
          if (!labels.some(previous => Math.abs(previous - y) < 12)) {
            labels.push(y);
            ctx.fillStyle = ctx.strokeStyle;
        const displacement = finite(observed) && observed !== 0 ? ((value - observed) / observed) * 100 : null;
        const percentLabel = finite(displacement) ? ` ${displacement > 0 ? '+' : ''}${displacement.toFixed(1)}%` : '';
        ctx.fillText(`${level.timeframe} ${kind}${percentLabel}`, 5, y - 3);
          }
        }
      }
      ctx.setLineDash([]);
      ctx.font = '600 10px sans-serif';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      for (const [label, price] of [
        ['Upper', upper.length ? Math.min(...upper.map(zone => zone.low)) : null],
        ['Lower', lower.length ? Math.max(...lower.map(zone => zone.high)) : null],
      ] as const) {
        if (!finite(price)) continue;
        const y = series.priceToCoordinate(price);
        if (y == null || y < 7 || y > mediaSize.height - 7) continue;
        const displacement = finite(observed) && observed !== 0 ? ((price - observed) / observed) * 100 : null;
        const percentLabel = finite(displacement) ? ` (${displacement > 0 ? '+' : ''}${displacement.toFixed(1)}%)` : '';
        const text = `${label} ${series.priceFormatter().format(price)}${percentLabel}`;
        const width = ctx.measureText(text).width + 10;
        ctx.globalAlpha = .9;
        ctx.fillStyle = structuralPressureColor(label==='Upper'?'upper':'lower');
        ctx.fillRect(right - width, y - 7, width, 14);
        ctx.fillStyle = '#f0faff';
        ctx.fillText(text, right - 5, y);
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
    const { series, chart } = this.owner;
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
    const chartWidth = this.liquidityEdge(chart.timeScale().width());
    const overLiquidityStack = x <= chartWidth && x >= chartWidth - liquidityStackWidth(chartWidth);
    if (overLiquidityStack && finite(price)) {
      const levels = this.data?.liquidity;
      const observed = this.instruments?.observedClose ?? this.data?.referenceClose;
      for (const level of [levels?.higher, levels?.current, levels?.lower]) {
        if (level?.status !== 'available') continue;
        for (const [name,value] of [['high', level.high],['low', level.low]] as const) {
          if (!finite(value)) continue;
          const at = series.priceToCoordinate(value);
          if (at != null && Math.abs(at-y) < 3) return level.timeframe + ' ' + name + ' ' + format(value)
            + (observed ? ' · ' + ((value/observed-1)*100).toFixed(2) + '%' : '');
        }
      }
    }
    if (finite(price) && overLiquidityStack) {
      const zones = measuredZones(this.data);
      const bin = groupedPriceRows(this.data, zones).find(item => price >= item.low && price < item.high);
      if (bin && !bin.sourceBins) return bin.group + ' price row · no observed activity';
      if (bin && finite(bin.upVolume) && finite(bin.downVolume) && finite(bin.occupiedIntervals) && finite(bin.intensity)) {
        const num = (value: number) => Math.round(value).toLocaleString();
        const winnerName=bin.winnerSide==='up'?'up-volume':bin.winnerSide==='down'?'down-volume':'balanced';
        return bin.group + ' price-band activity · ' + format(bin.low) + '–' + format(bin.high)
          + (bin.stackPeak ? ' · volume Point of Control' : '')
          + ' · estimated up-volume ' + num(bin.upVolume) + ' / down-volume ' + num(bin.downVolume)
          + (bin.winnerSide==='neutral'?' · pressure balanced':` · winning ${winnerName} ${num(bin.winnerVolume)} (${bin.winnerPercent?.toFixed(1) ?? '—'}% of total)`)
          + ' · estimated dollar volume $' + bin.estimatedDollarVolume.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})
          + (finite(bin.differencePercent)?` · signed difference ${bin.differencePercent.toFixed(1)}%`:'')
          + ' · occupancy ' + bin.occupiedIntervals.toFixed(1) + ' · intensity ' + num(bin.intensity)
          + (bin.stackPeak ? ` · zone sum of normalized occupancy × intensity ${bin.densityTotal.toFixed(2)} (${bin.densityRelative.toFixed(2)} relative)` : '')
          + ' · resampled price bins; directional volume estimated from candle direction';
      }
      const zone = zones.find(item => price >= item.low && price < item.high)
        ?? this.data?.liquidity?.threeZoneMeasurements?.regions.find(item => item.id === 'trade-area' && price >= item.low && price < item.high);
      if (zone) {
        const upper = zone.id.startsWith('upper');
        const label = zone.id === 'trade-area' ? 'Trade area' : [zone.timeframe, upper ? 'Upper' : 'Lower', 'Liquidity'].filter(Boolean).join(' ');
        if (zone.measurementStatus === 'unmeasured') return label + ' · no activity measured in the reference window';
        const num = (value: number) => Math.round(value).toLocaleString();
        const priceWidth = zone.high - zone.low;
        const research = this.data?.liquidity?.threeZoneMeasurements?.regions.find(item => item.id === zone.id);
        const volatility = this.data?.liquidity?.waveStacks?.components.volatility;
        const volatilityValue = finite(volatility?.positive) && volatility.positive > 0
          ? 'expanding ' + volatility.positive.toFixed(2)
          : finite(volatility?.negative) && volatility.negative > 0
            ? 'contracting ' + volatility.negative.toFixed(2) : '';
        return label + ' · ' + format(zone.low) + '–' + format(zone.high)
          + ' · volume ' + num(zone.volume) + ' · est. up ' + num(zone.upVolume) + ' / down ' + num(zone.downVolume)
          + ' · volume per $1: est. up ' + num(zone.upVolume / priceWidth) + ' / down ' + num(zone.downVolume / priceWidth)
          + ' · est. delta ' + num(zone.upVolume - zone.downVolume) + ' · TPO ' + zone.occupiedIntervals
          + ' · intensity ' + num(zone.intensity ?? 0)
          + (finite(zone.upOccupiedIntervals) && finite(zone.downOccupiedIntervals)
            ? ' · visits up ' + zone.upOccupiedIntervals + ' / down ' + zone.downOccupiedIntervals : '')
          + (finite(zone.upIntensity) && finite(zone.downIntensity)
            ? ' · intensity up ' + num(zone.upIntensity) + ' / down ' + num(zone.downIntensity) : '')
          + (finite(research?.researchCount) ? ' · activity research count ' + research.researchCount : '')
          + (volatilityValue ? ' · shared five-minute Bollinger volatility ' + volatilityValue : '')
          + (finite(zone.price) ? ' · liquidity ' + format(zone.price) : '')
          + ' · completed five-minute reference-window data';
      }
    }
    const liquidity = this.data?.liquidity;
    if (finite(price) && finite(time)) {
      const wave = liquidity?.liquidityWave;
      const frame = wave?.timeline?.find(item => Date.parse(item.timestamp) / 1000 === time);
      const cell = frame?.cells.find(item => {
        const bin = wave?.bins[item.index];
        return bin && price >= bin.low && price < bin.high;
      });
      if (frame && cell) {
        const bin = wave!.bins[cell.index];
        return `Five-minute estimated activity · ${format(bin.low)}–${format(bin.high)} · ${cell.visits} recent visits`
          + ` · volume difference ${cell.volumeDelta.toFixed(2)} · occupancy difference ${cell.occupancyDelta.toFixed(2)}`
          + (finite(cell.intensityDelta) ? ` · intensity difference ${cell.intensityDelta.toFixed(2)}` : ' · intensity difference unavailable')
          + ` · relative activity ${cell.depth.toFixed(2)} · net ${cell.net.toFixed(2)} · Bollinger ${frame.volatility}`
          + (frame.bollinger ? ` (${format(frame.bollinger.lower)}–${format(frame.bollinger.upper)})` : '')
          + ' · seven completed bars · directional volume estimated from candle direction';
      }
    }
    if (overLiquidityStack && !liquidity?.zones?.length) {
      const reason = liquidity?.zoneReason ?? liquidity?.reason;
      if (reason) return reason;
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
        const color = distribution ? QUANT_SEA_BLUE
          : direction > 0 ? QUANT_SEA_BLUE : direction < 0 ? '#e08c50' : '#a1aeb9';
        const fitness = distribution?.fitness ?? bar.fitness;
        ctx.globalAlpha = finite(fitness) ? .4 + .6 * Math.max(0, Math.min(1, fitness)) : 1;
        ctx.fillStyle = ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        if (!distribution && open != null && high != null && low != null) stroke(ctx, x, high, x, low);
        const top = distribution ? series.priceToCoordinate(distribution.high) : open == null ? close : Math.min(open, close);
        const bottom = distribution ? series.priceToCoordinate(distribution.low) : open == null ? close : Math.max(open, close);
        if (top == null || bottom == null) { ctx.globalAlpha = 1; continue; }
        const bodyHalf = half;
        if (top === bottom) stroke(ctx, x - bodyHalf, top, x + bodyHalf, top);
        else ctx.fillRect(x - bodyHalf, top, bodyHalf * 2, bottom - top);
        ctx.globalAlpha = 1;
        if (distribution) {
          ctx.strokeStyle = '#e5eef0';
          ctx.lineWidth = 1.3;
          for (const mark of this.instruments?.supercandle?.marks ?? []) {
            if (!finite(mark.price) || !finite(mark.fitFactor) || mark.fitFactor < 0) continue;
            const y = series.priceToCoordinate(mark.price);
            if (y == null) continue;
            ctx.globalAlpha = finite(mark.fitFactor) ? Math.max(.12, Math.min(.65, mark.fitFactor)) : .12;
            stroke(ctx, x - bodyHalf + 1, y, x + bodyHalf - 1, y);
          }
          ctx.globalAlpha = 1;
          if (open != null && open !== close) {
            const upwards = close < open;
            const tip = upwards ? top : bottom;
            const length = Math.min(8, Math.abs(bottom - top));
            const tail = (upwards ? 1 : -1) * Math.min(4, length);
            const wing = Math.min(3, bodyHalf);
            stroke(ctx, x, tip + (upwards ? length : -length), x, tip);
            stroke(ctx, x, tip, x - wing, tip + tail);
            stroke(ctx, x, tip, x + wing, tip + tail);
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
    if (!this.owner || (!this.signals.length && !this.anchor)) return;
    const { chart, series } = this.owner;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.options.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      const compact = !this.options.profile;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, right, mediaSize.height); ctx.clip();
      ctx.font = compact ? '600 10px sans-serif' : '600 12px sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      if (this.anchor) {
        const x = this.timeX(this.anchor.time), y = series.priceToCoordinate(this.anchor.price);
        if (x != null && x > 0 && x < right && y != null) {
          ctx.fillStyle = this.anchor.color;
          ctx.beginPath(); ctx.arc(x, y-5, 2.6, 0, 2*Math.PI); ctx.fill();
          ctx.fillText('AVWAP',Math.max(22,Math.min(x,right-22)),Math.max(8,y-15));
        }
      }
      for (const signal of this.signals) {
        const x = chart.timeScale().timeToCoordinate(signal.time), y = series.priceToCoordinate(signal.price);
        if (x == null || y == null || x < 0 || x >= right || y < 0 || y > mediaSize.height) continue;
        if (compact) {
          const sign = signal.direction === 'up' ? 1 : -1;
          ctx.globalAlpha = signal.projected ? .65 : 1;
          ctx.fillStyle = '#ff4bcd';
          ctx.beginPath(); ctx.moveTo(x,y+sign*3); ctx.lineTo(x-4,y+sign*10); ctx.lineTo(x+4,y+sign*10);
          ctx.closePath(); ctx.fill();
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
