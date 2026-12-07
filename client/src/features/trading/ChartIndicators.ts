/**
 * Entity: Trading
 * Relationship: Draws Quant Liquidity Candles, forecast candles, and price indicators on the shared scale.
 */
import type { IPrimitivePaneRenderer, ISeriesPrimitive, Logical, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';

export const OBSERVED_CANDLE_COLORS = { up: '#26a65b', down: '#ef5350' };
export const INDICATOR_COLORS = { up: '#6ec5cc', down: '#e5ad36' };
export const QUANT_SEA_BLUE = '#67b9c7';
export const QUANT_SUPERTREND_COLORS = { up: '#72bd9a', down: QUANT_SEA_BLUE };
export const SUPERTREND_COLORS = { up: '#4caf50', down: '#ff5252' };
export type TrendSignal = { time: UTCTimestamp; price: number; direction: 'up' | 'down'; text: 'Buy' | 'Sell'; projected?: boolean };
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
export type ChartContext = {
  referenceClose?: number;
  marketEvidence?: MarketEvidence;
  priceEvidence?: { status: string; reason?: string; method?: string; quality?: string;
    levels: PriceLevel[] };
  supertrend?: { status: string; direction?: string; points: { timestamp: string; value: number; direction: string }[];
    projection?: { timestamp: string; value: number; direction: string }[]; projectionReason?: string | null };
  current: ObservedLevels; higher: ObservedLevels;
  liquidity?: { current?: ObservedLevels; higher?: ObservedLevels; lower?: ObservedLevels; reason?: string; zoneReason?: string;
    candles?: LiquidityZone[]; zones?: LiquidityZone[] };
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
  estimatedDelta?: number; intensity?: number; occupiedIntervals?: number };
type LiquidityZone = LiquidityRow & { id: string; price?: number | null; timeframe?: string | null };
type ModelMark = { component: string; name?: string; price: number; fitFactor?: number | null; vote?: number | null;
  weightedVote?: number | null; error?: number | null; errorLabel?: string | null };
type VolatilityEvidence = { varianceRatio?: number };
export type SupercandleEvidence = { target: string; weightedMean: number; marks: ModelMark[];
  count: number | null; directionOnlyCount?: number | null; garch?: VolatilityEvidence | null; gjrGarch?: VolatilityEvidence | null };
export type KronosCandle = { timestamp: string; mean: number; close: number; open?: number; ohlc?: PriceRange; fitness?: number };
type CandleInstruments = { supercandle?: SupercandleEvidence | null; kronos: KronosCandle[];
  originTime?: string; originClose?: number; observedClose?: number };
type ChartTarget = Parameters<IPrimitivePaneRenderer['draw']>[0];
const finite = (n: unknown): n is number => typeof n === 'number' && Number.isFinite(n);
const liquidityStackWidth = (paneWidth: number) => Math.min(275, paneWidth * .44);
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
  const low = marks.length >= 3 ? marks[1].price : close;
  const high = marks.length >= 3 ? marks[marks.length - 2].price : close;
  const fitness = marks.reduce((sum, mark) => sum + Math.min(1, mark.weight), 0) / marks.length;
  return { timestamp: candle.target, open: originClose, close, range: { low: minimum, high: maximum }, count: candle.count,
    distribution: { low, median: quantile(.50), high, fitness, directionOnlyCount: candle.directionOnlyCount } };
}
const stroke = (ctx: CanvasRenderingContext2D, x: number, y: number, endX: number, endY: number) => {
  ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(endX,endY); ctx.stroke();
};
function measuredZones(data: ChartContext | null) {
  const liquidity = data?.liquidity;
  return (liquidity?.zones ?? []).filter(row =>
    [row.low, row.high, row.volume, row.upVolume, row.downVolume, row.intensity, row.occupiedIntervals].every(finite)
    && row.low < row.high && row.upVolume >= 0 && row.downVolume >= 0
    && (row.volume > 0 || (row.intensity ?? 0) > 0 || (row.occupiedIntervals ?? 0) > 0));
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
      for (const zone of measuredZones(this.data)) prices.push(zone.low, zone.high);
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
  private drawLiquidity(target: ChartTarget) {
    if (!this.owner || !this.options.liquidity) return;
    const { series } = this.owner;
    const zones = measuredZones(this.data);
    if (!zones.length) return;
    const maxDensity = Math.max(...zones.map(zone => zone.volume / (zone.high - zone.low)));
    const maxIntensity = Math.max(...zones.map(zone => zone.intensity ?? 0));
    const maxTpo = Math.max(...zones.map(zone => zone.occupiedIntervals ?? 0));
    const observed = this.instruments?.observedClose ?? this.data?.referenceClose;
    const prices = [...this.forecastBars().map(bar => bar.range ?? { low: bar.close, high: bar.close }),
      ...(finite(observed) ? [{ low: observed, high: observed }] : [])];
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = mediaSize.width, budget = liquidityStackWidth(right);
      ctx.save();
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
        const priceWidth = zone.high - zone.low;
        const densityUnit = maxDensity > 0 ? budget * .6 / maxDensity / priceWidth : 0;
        const upWidth = zone.upVolume * densityUnit;
        const downWidth = zone.downVolume * densityUnit;
        const intensityWidth = maxIntensity > 0 ? budget * .2 * (zone.intensity ?? 0) / maxIntensity : 0;
        const occupancyWidth = maxTpo > 0 ? budget * .2 * (zone.occupiedIntervals ?? 0) / maxTpo : 0;
        const width = upWidth + downWidth + intensityWidth + occupancyWidth;
        if (width <= 0) continue;
        const left = right - width;
        const fadeEnd = left + Math.min(18, width * .30);
        let edge = right;
        ctx.globalAlpha = nearby ? .58 : .44;
        for (const [color, size] of [
          ['#49c899', upWidth], ['#e16b61', downWidth], ['#548fdf', intensityWidth], ['#c6e8ff', occupancyWidth],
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
      }
      const current = this.data?.liquidity?.current;
      if (current?.status === 'available') {
        ctx.globalAlpha = .52;
        ctx.strokeStyle = '#83a8b8';
        ctx.lineWidth = 1;
        for (const price of [current.high, current.low]) {
          if (!finite(price)) continue;
          const y = series.priceToCoordinate(price);
          if (y != null) stroke(ctx, 0, y, right, y);
        }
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
            + ' · weighted median ' + format(bar.distribution.median) + ' · body range ' + format(bar.distribution.low)
            + '–' + format(bar.distribution.high) + ' · model-close wick ' + format(low) + '–' + format(high)
            + (finite(bar.distribution.directionOnlyCount) ? ' · direction-only consensus ' + bar.distribution.directionOnlyCount.toFixed(2) : ''),
          ...marks.map(mark => (mark.name ?? mark.component) + ' ' + format(mark.price)
            + ' (fit ' + mark.fitFactor?.toFixed(2) + (finite(mark.error) ? ', ' + (mark.errorLabel ?? 'historical error')
            + ' ' + mark.error.toFixed(3) : '') + ')')].join(' · ');
        }
        return finite(bar.open) ? 'Kronos forecast · O ' + format(bar.open) + ' · C ' + format(bar.close)
          + ' · predicted L ' + format(low) + ' · H ' + format(high) : 'Kronos forecast close · ' + format(bar.close);
      }
    }
    const chartWidth = chart.timeScale().width();
    const overLiquidityStack = x >= chartWidth - liquidityStackWidth(chartWidth);
    if (finite(price) && overLiquidityStack) {
      const zone = measuredZones(this.data).find(item => price >= item.low && price < item.high);
      if (zone) {
        const upper = zone.id.startsWith('upper');
        const kind = zone.id.endsWith('-harvest') ? 'Harvest' : zone.id.endsWith('-liquidity') ? 'Liquidity' : 'Breakout';
        const label = [zone.timeframe, upper ? 'Upper' : 'Lower', kind].filter(Boolean).join(' ');
        const num = (value: number) => Math.round(value).toLocaleString();
        const priceWidth = zone.high - zone.low;
        return label + ' · ' + format(zone.low) + '–' + format(zone.high)
          + ' · volume ' + num(zone.volume) + ' · est. up ' + num(zone.upVolume) + ' / down ' + num(zone.downVolume)
          + ' · volume per $1: est. up ' + num(zone.upVolume / priceWidth) + ' / down ' + num(zone.downVolume / priceWidth)
          + ' · est. delta ' + num(zone.upVolume - zone.downVolume) + ' · TPO ' + zone.occupiedIntervals
          + ' · intensity ' + num(zone.intensity ?? 0) + (finite(zone.price) ? ' · liquidity ' + format(zone.price) : '')
          + ' · completed five-minute data available';
      }
    }
    const liquidity = this.data?.liquidity;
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
    if (!this.owner) return;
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
        const color = direction > 0 ? (distribution ? '#4eb68c' : QUANT_SEA_BLUE)
          : direction < 0 ? (distribution ? '#d95f52' : '#e08c50') : '#a1aeb9';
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
          ctx.strokeStyle = '#e5eef0';
          ctx.lineWidth = 1.3;
          stroke(ctx, x - half, close, x + half, close);
        }
        if (finite(bar.count)) {
          const above = bar.count >= 0;
          const text = (bar.count > 0 ? '+' : '') + bar.count.toFixed(2);
          ctx.font = '600 10px sans-serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = above ? 'bottom' : 'top';
          ctx.fillStyle = '#d7e4e8';
          ctx.fillText(text, x, above ? (high ?? top) - 4 : (low ?? bottom) + 4);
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
