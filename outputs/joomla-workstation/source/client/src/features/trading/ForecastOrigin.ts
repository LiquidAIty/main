/**
 * Entity: Trading
 * Relationship: Marks the saved forecast origin between historical and future candles on the shared chart time scale.
 */
import type { IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesPrimitive, Logical, SeriesAttachedParameter, UTCTimestamp } from 'lightweight-charts';

export class ForecastOrigin implements ISeriesPrimitive {
  private owner?: SeriesAttachedParameter;
  private boundary: number | null = null;
  private label?: string;
  private views: IPrimitivePaneView[] = [{ zOrder: () => 'top', renderer: () => ({ draw: target => this.draw(target) }) }];
  constructor(private time: UTCTimestamp | null, private visible = true) {}
  attached(owner: SeriesAttachedParameter) { this.owner = owner; owner.requestUpdate(); }
  detached() { this.owner = undefined; }
  setVisible(visible: boolean) { this.visible = visible; this.owner?.requestUpdate(); }
  setData(time: UTCTimestamp | null,label?:string) { this.time = time; this.label = label; this.owner?.requestUpdate(); }
  paneViews() { return this.views; }
  updateAllViews() {
    if (!this.owner) return;
    const scale = this.owner.chart.timeScale();
    const index = this.time == null ? null : scale.timeToIndex(this.time);
    const left = index == null ? null : scale.logicalToCoordinate(index as unknown as Logical);
    const right = index == null ? null : scale.logicalToCoordinate((index + 1) as Logical);
    this.boundary = left == null || right == null ? null : (left + right) / 2;
  }
  private draw(target: Parameters<IPrimitivePaneRenderer['draw']>[0]) {
    if (!this.visible || this.boundary == null) return;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const x = this.boundary!;
      if (x < 0 || x > mediaSize.width) return;
      ctx.save(); ctx.lineWidth = 1; ctx.strokeStyle = 'rgba(167,184,190,.55)'; ctx.setLineDash([4, 5]);
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, mediaSize.height); ctx.stroke();
      if(this.label){
        ctx.font='10px sans-serif';
        ctx.fillStyle='#a7b8be';
        const width=ctx.measureText(this.label).width;
        ctx.fillText(this.label,Math.max(2,x-width-4),13);
      }
      ctx.restore();
    });
  }
}
