/**
 * Entity: Trading
 * Relationship: Paints Python-computed per-step GARCH volatility on the existing shared price/time axes without deriving or accumulating model values.
 */
import type { IPrimitivePaneRenderer, ISeriesPrimitive, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';
import { profileStripGeometry } from './ChartIndicators';

export type ForecastBandPoint = { timestamp: string; low: number; high: number };
export type GarchShadowPoint = ForecastBandPoint & { center: number; volatilityPercentPerBar?: number };
export class ForecastBands implements ISeriesPrimitive {
  private owner?: SeriesAttachedParameter;
  constructor(private points: ForecastBandPoint[], private visible: boolean, private profile: boolean, private color: string, private outline?: string) {}
  attached(owner: SeriesAttachedParameter) { this.owner = owner; owner.requestUpdate(); }
  detached() { this.owner = undefined; }
  setData(points: ForecastBandPoint[]) { this.points = points; this.owner?.requestUpdate(); }
  setOptions(visible: boolean, profile: boolean, color = this.color, outline = this.outline) {
    this.visible = visible; this.profile = profile; this.color = color; this.outline = outline; this.owner?.requestUpdate();
  }
  autoscaleInfo() {
    return this.visible && this.points.length ? { priceRange: {
      minValue: Math.min(...this.points.flatMap(point => [point.low, point.high])),
      maxValue: Math.max(...this.points.flatMap(point => [point.low, point.high])),
    } } : null;
  }
  paneViews() { return [{ zOrder: () => 'bottom' as const,
    renderer: () => ({ draw: (target: Parameters<IPrimitivePaneRenderer['draw']>[0]) => this.draw(target) }) }]; }
  private draw(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    if (!this.owner || !this.visible || !this.points.length) return;
    const { chart, series } = this.owner;
    const points = this.points.map(point => ({
      x: chart.timeScale().timeToCoordinate(Date.parse(point.timestamp) / 1000 as UTCTimestamp),
      low: series.priceToCoordinate(point.low), high: series.priceToCoordinate(point.high),
    }));
    if (points.some(point => point.x == null || point.low == null || point.high == null)) return;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const right = this.profile ? profileStripGeometry(mediaSize.width)?.left ?? mediaSize.width : mediaSize.width;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, right, mediaSize.height); ctx.clip();
      ctx.fillStyle = this.color;
      // A separate quadrilateral per interval keeps crossing mean/median boundaries honest.
      // No minimum vertical width: equal values produce no amber area.
      for (let index = 1; index < points.length; index++) {
        const a = points[index - 1], b = points[index];
        ctx.beginPath(); ctx.moveTo(a.x!, a.low!); ctx.lineTo(b.x!, b.low!);
        ctx.lineTo(b.x!, b.high!); ctx.lineTo(a.x!, a.high!); ctx.closePath(); ctx.fill();
      }
      if (points.length === 1) {
        const p = points[0];
        ctx.fillRect(p.x! - 1, Math.min(p.low!, p.high!), 2, Math.abs(p.high! - p.low!));
      }
      if (this.outline) {
        ctx.strokeStyle = this.outline; ctx.lineWidth = 1;
        for (const edge of ['low', 'high'] as const) {
          ctx.beginPath();
          points.forEach((point, index) => { if (index) ctx.lineTo(point.x!, point[edge]!); else ctx.moveTo(point.x!, point[edge]!); });
          ctx.stroke();
        }
      }
      ctx.restore();
    });
  }
}
