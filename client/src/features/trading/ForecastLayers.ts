/**
 * Entity: Trading
 * Relationship: Draws each selected model's native paths, price extents, event markers or variance bands on the existing market chart.
 */
import { CandlestickSeries, LineSeries, LineStyle, createSeriesMarkers, type IChartApi, type ISeriesApi, type UTCTimestamp, type SeriesMarker } from 'lightweight-charts';
import { ForecastBands } from './ForecastBands';
import { INDICATOR_COLORS } from './ChartIndicators';
import { candleColorOptions, forecastCandleData, type Forecast } from './KronosForecastPanel';
import type { ComponentResult } from './ForecastWorkbench';

const time = (stamp: string) => Date.parse(stamp) / 1000 as UTCTimestamp;
export const forecastPalette = [
  ['Aqua', '#79cbd1'], ['Amber', '#e9b55e'], ['Violet', '#b49edb'],
  ['Blue', '#87b4df'], ['Rose', '#eb9db0'], ['Mint', '#99c2ab'], ['White', '#f2f4f4'],
] as const;
export function layerColor(id: string, colors?: Record<string, string>) {
  if (colors && Object.hasOwn(colors, id)) return colors[id];
  if (id.startsWith('kronos-')) return '#f2f4f4';
  if (id === 'garch.variance') return '#b49edb';
  const hash = Array.from(id).reduce((total, char) => total + char.charCodeAt(0), 0);
  return forecastPalette[hash % (forecastPalette.length - 1)][1];
}
export function attachComponentLayers(api: IChartApi, observed: ISeriesApi<'Candlestick'>, results: ComponentResult[],
  primary?: Forecast | null, colors?: Record<string, string>) {
  const dispose: (() => void)[] = [];
  const markers: SeriesMarker<UTCTimestamp>[] = [];
  for (const row of results) {
    const native = row.native;
    if (!native || !row.origin) continue;
    const color = layerColor(row.component, colors);
    function line(values: {timestamp:string;value:number}[], dashed=false, paint=color) {
      const series = api.addSeries(LineSeries, {color:paint, lineWidth:dashed ? 1 : 2,
        lineStyle:dashed ? LineStyle.Dashed : LineStyle.Solid,pointMarkersVisible:values.length===1,pointMarkersRadius:4,
        priceLineVisible:false,lastValueVisible:false});
      series.setData(values.map(p => ({time:time(p.timestamp), value:p.value})));
      dispose.push(() => api.removeSeries(series));
    }
    native.lines.forEach(points => line(points));
    for (const price of native.levels) {
      const dates = ['return','quantiles'].includes(row.task) ? row.targets.slice(-1) : [row.origin.timestamp,...row.targets];
      line(dates.map(timestamp => ({timestamp,value:price})),true);
    }
    for (const points of native.bands) {
      const band = new ForecastBands(points,true,true,color+'22',color);
      observed.attachPrimitive(band); dispose.push(()=>observed.detachPrimitive(band));
    }
    if (native.candles && native.candles!==primary) {
      const c=api.addSeries(CandlestickSeries,{...candleColorOptions(INDICATOR_COLORS),priceLineVisible:false,lastValueVisible:false});
      c.setData(forecastCandleData(native.candles.chart?.candles || [])); dispose.push(()=>api.removeSeries(c));
      for(const p of native.candles.chart?.trajectories || []) line(p.points.map(pt=>({timestamp:pt.timestamp,value:pt.close})),true,
        p.terminalDirection==='down'?'#e5ad3644':'#6ec5cc44');
      line((native.candles.chart?.steps || []).map(pt=>({timestamp:pt.timestamp,value:pt.mean})));
    }
    if ((!native.candles && !native.lines.length && !native.bands.length && !native.levels.length) || row.task==='barrier') {
      const direction = row.task === 'direction' ? row.normalized?.direction : undefined;
      const shape = direction === 'BUY' ? 'arrowUp' : direction === 'SELL' ? 'arrowDown' : direction === 'NO_TRADE' ? 'square' : 'circle';
      markers.push({time:time(row.origin.timestamp),position:direction==='BUY'?'belowBar':'aboveBar',color,shape,size:.5,
        text:row.family+' · '+(direction?.replace('_',' ') || native.label)});
    }
  }
  if(markers.length) { const plugin=createSeriesMarkers(observed,markers); dispose.push(()=>plugin.detach()); }
  return () => dispose.forEach(remove=>remove());
}
