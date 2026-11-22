/**
 * Entity: Trading
 * Relationship: Renders volume rows, reference zones, profile-derived price levels and Supertrend badges on the shared chart scale.
 */
import type { IPrimitivePaneRenderer, ISeriesPrimitive, Logical, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';

export const OBSERVED_CANDLE_COLORS = { up: '#26a65b', down: '#ef5350' };
export const INDICATOR_COLORS = { up: '#6ec5cc', down: '#e5ad36' };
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
  profile: { status: string; reason?: string; maximum?: number; totalVolume?: number; sourceTotalVolume?: number;
    allocationDifference?: number; allocationMethod?: string; deltaMethod?: string; referenceBars?: number; pocIndex?: number; maximumAbsoluteDelta?: number;
    bins?: { low: number; high: number; volume: number; upVolume: number; downVolume: number; estimatedDelta?: number }[];
    levels?: { label: string; price: number }[];
    source?: { timeframe?: string; chartTimeframe?: string; feed?: string; barCount?: number;
      start?: string; end?: string; firstTimestamp?: string; lastAvailableAfter?: string; excludedBoundaryBars?: number;
      fetchedAt?: string; priceGrid?: string; session?: string } };
};
export type IndicatorOptions = { profile: boolean; zones: boolean; poc?: boolean; valueArea?: boolean; priceEvidence?: boolean };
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
  constructor(private data: ChartContext | null, private options: IndicatorOptions) {}
  attached(owner: SeriesAttachedParameter) { this.owner = owner; owner.requestUpdate(); }
  detached() { this.owner = undefined; }
  setOptions(options: IndicatorOptions) { this.options = options; this.owner?.requestUpdate(); }
  setData(data: ChartContext | null) { this.data = data; this.owner?.requestUpdate(); }
  setTrendSignals(signals: TrendSignal[]) { this.signals = signals; this.owner?.requestUpdate(); }
  paneViews() { return [
    { zOrder: () => 'bottom' as const, renderer: () => ({ draw: (target: Parameters<IPrimitivePaneRenderer['draw']>[0]) => this.drawZones(target) }) },
    { zOrder: () => 'top' as const, renderer: () => ({ draw: (target: Parameters<IPrimitivePaneRenderer['draw']>[0]) => { this.drawSignals(target); this.draw(target); } }) },
  ]; }
  autoscaleInfo(_start: Logical, _end: Logical) {
    const prices: number[] = [];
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
      const bands = (this.options.zones ? timeframeZones(this.data) : []).flatMap(zone => {
        const top = series.priceToCoordinate(zone.high), bottom = series.priceToCoordinate(zone.low);
        if (top == null || bottom == null) return [];
        const collapsed = zone.high === zone.low;
        // A coincident pair stays at its exact price; only its screen marker has thickness.
        return [{ top: collapsed ? top - 1.5 : Math.min(top, bottom),
          bottom: collapsed ? top + 1.5 : Math.max(top, bottom), color: zone.color, alpha: collapsed ? .45 : .12 }];
      });
      bands.forEach((band, index) => {
        // The lower zone owns shared pixels. Paint them once instead of blending a third band.
        // This is occlusion only: the reference prices and hover ranges remain unchanged.
        const covering = bands[index + 1];
        const bottom = covering && covering.top < band.bottom && covering.bottom > band.top
          ? Math.max(band.top, covering.top) : band.bottom;
        if (bottom <= band.top) return;
        ctx.globalAlpha = band.alpha;
        ctx.fillStyle = band.color;
        ctx.fillRect(0, band.top, right, bottom - band.top);
      });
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
  private drawSignals(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    if (!this.owner || !this.signals.length) return;
    const { chart, series } = this.owner;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.options.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, right, mediaSize.height); ctx.clip();
      ctx.font = '600 12px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (const signal of this.signals) {
        const x = chart.timeScale().timeToCoordinate(signal.time), y = series.priceToCoordinate(signal.price);
        if (x == null || y == null || x < 0 || x >= right || y < 0 || y > mediaSize.height) continue;
        const width = ctx.measureText(signal.text).width + 12, height = 22;
        const top = signal.direction === 'up' ? y + 5 : y - height - 5;
        ctx.globalAlpha = signal.projected ? .65 : 1;
        ctx.fillStyle = SUPERTREND_COLORS[signal.direction];
        ctx.beginPath(); ctx.roundRect(x - width / 2, top, width, height, 3); ctx.fill();
        const base = signal.direction === 'up' ? top : top + height;
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - 4, base); ctx.lineTo(x + 4, base); ctx.closePath(); ctx.fill();
        ctx.fillStyle = '#ffffff'; ctx.fillText(signal.text, x, top + height / 2);
      }
      ctx.restore();
    });
  }
}
