/**
 * Entity: Trading
 * Relationship: Draws native forecasts, simulated strategy events, and recorded broker fills and signals on the shared market chart.
 */
import { CandlestickSeries, LineSeries, LineStyle, createSeriesMarkers, type IChartApi, type ISeriesApi, type UTCTimestamp, type SeriesMarker } from 'lightweight-charts';
import { ForecastBands, type ForecastBandPoint } from './ForecastBands';
import { forecastCandleData, type ForecastBar } from './KronosForecastPanel';
import type { AssignedBotReview } from './QuantBacktests';
import type { ComponentResult } from './ForecastWorkbench';
import type { BotDisplay, BotLayer, Simulation } from './TradingBotPanel';

const time = (stamp: string) => Date.parse(stamp) / 1000 as UTCTimestamp;
export const forecastPalette = [
  ['Aqua', '#79cbd1'], ['Amber', '#e9b55e'], ['Violet', '#b49edb'],
  ['Blue', '#87b4df'], ['Rose', '#eb9db0'], ['Mint', '#99c2ab'], ['White', '#f2f4f4'],
] as const;
export function layerColor(id: string, colors?: Record<string, string>) {
  if (colors && Object.hasOwn(colors, id)) return colors[id];
  if (id.startsWith('kronos-')) return '#79cbd1';
  if (id === 'garch.variance') return '#b49edb';
  const hash = Array.from(id).reduce((total, char) => total + char.charCodeAt(0), 0);
  return forecastPalette[hash % (forecastPalette.length - 1)][1];
}
export type ForecastDetailLayer = 'candles' | 'mean' | 'path' | 'uncertainty' | 'samples';
export type ForecastDisplay = Record<string, Partial<Record<ForecastDetailLayer, boolean>>>;
export function detailLayerShown(task: string, key: ForecastDetailLayer, options?: ForecastDisplay[string]) {
  return options?.[key] ?? (key === 'candles' || key === 'path' || (key === 'uncertainty' && task === 'variance'));
}

export function attachBotLayers(api: IChartApi, observed: ISeriesApi<'Candlestick'|'Bar'|'Line'>,
  simulation: Simulation|undefined, symbol: string, includeIndicators = true, assignment?: AssignedBotReview,
  history: ForecastBar[] = []) {
  const sessions = new Map((simulation?.actual??[]).map(bar => [bar.timestamp.slice(0, 10), time(bar.timestamp)]));
  const decisions = simulation?.baseline.decisions || [];
  const actions = new Map(decisions.filter(row => row.orderId).map(row => [row.orderId, row.action]));
  const countReductions=new Map((simulation?.baseline.harvests??[]).map(row=>[row.orderId,row]));
  const markers: { layer: BotLayer; value: SeriesMarker<UTCTimestamp> }[] = [];
  let held = 0;
  const fills = [...(simulation?.baseline.fills || [])].sort((a,b) => Date.parse(a.timestamp) - Date.parse(b.timestamp) || a.id - b.id);
  for (const fill of fills) {
    const at = sessions.get(fill.session);
    if (at === undefined || fill.symbol.toUpperCase() !== symbol) continue;
    const side = fill.side.toLowerCase();
    if (!['buy','sell','sell_short','buy_to_cover','sell_to_close','buy_to_close','buy_to_open','sell_to_open'].includes(side)) continue;
    const buy = side.startsWith('buy');
    const action = actions.get(fill.orderId);
    const reduction=countReductions.get(fill.orderId);
    if(reduction){
      const full=Math.abs(reduction.remainingPosition-reduction.protectedOpening)<1e-8;
      const label=full?(reduction.incrementalNet>0?'Full harvest':'Count risk reset'):'Count reduction';
      markers.push({layer:'harvests',value:{time:at,position:buy?'belowBar':'aboveBar',
        color:reduction.incrementalNet>0?'#e3ae81':'#d88d99',shape:'square',size:.65,text:`${label} ${fill.price.toFixed(2)}`}});
      held+=buy?fill.quantity:-fill.quantity;
      continue;
    }
    const add = action === 'ADD' || action === 'ADD_SHORT';
    const entering = action === 'ENTER' || action === 'SHORT' || side === 'sell_short' || side === 'buy';
    const layer = add?'adds':entering?'entries':'exits';
    const color = add?'#b49edb':entering?'#79cbd1':'#e9b55e';
    const label = add?'Add':entering?(buy?'Entry':'Short'):fill.orderType?.includes('stop')?'Stop exit':buy?'Cover':'Exit';
    markers.push({ layer, value: { time:at, position:buy?'belowBar':'aboveBar', color, shape:buy?'arrowUp':'arrowDown',
      size:0.65, text:`${label} ${fill.price.toFixed(2)}` } });
    const previous = Math.sign(held);
    held += buy?fill.quantity:-fill.quantity;
    if (previous !== Math.sign(held)) markers.push({ layer:'position', value:{ time:at, position:'belowBar', color:'#99c2ab',
      shape:'square', size:0.45, text:held>0?'Long':held<0?'Short':'Flat' } });
  }
  const stops = new Map<UTCTimestamp,number>();
  for (const decision of decisions) {
    const at = sessions.get(decision.session);
    if (at === undefined) continue;
    if (typeof decision.stop === 'number' && Number.isFinite(decision.stop) && decision.stop>0) stops.set(at, decision.stop);
    if (['ENTER','ADD','EXIT','SHORT','COVER','ADD_SHORT'].includes(decision.action)) markers.push({ layer:'signals', value:{ time:at, position:'aboveBar',
      color:'#87b4df', shape:'circle', size:0.45, text:`Signal ${decision.action.toLowerCase()}` } });
  }
  if (assignment) {
    const bars=forecastCandleData(history);
    const intraday=assignment.timeframe==='5Min';
    const day=new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'});
    const daily=new Map(bars.map(bar=>[day.format(bar.time*1000),bar.time]));
    const markerTime=(stamp:string)=>{
      const at=time(stamp);
      if(!Number.isFinite(at))return undefined;
      return intraday?bars.find(bar=>bar.time<=at&&at<bar.time+300)?.time:daily.get(day.format(at*1000));
    };
    for (const fill of assignment.fills) {
      const at=markerTime(fill.timestamp);
      if(at===undefined)continue;
      const buy=fill.side.startsWith('buy');
      const entry=fill.action==='entry';
      markers.push({layer:entry?'entries':'exits',value:{time:at,position:buy?'belowBar':'aboveBar',
        color:entry?'#79cbd1':'#e9b55e',shape:buy?'arrowUp':'arrowDown',size:.65,
        text:`${fill.side} ${fill.quantity} @ ${fill.price.toFixed(2)}`}});
    }
    const signal=assignment.signal;
    const at=signal?.triggered?markerTime(signal.cutoff):undefined;
    if(at!==undefined&&signal)markers.push({layer:'signals',value:{time:at,position:'aboveBar',color:'#87b4df',
      shape:'circle',size:.45,text:`${signal.phase} signal`}});
  }
  markers.sort((a,b) => a.value.time - b.value.time);
  const plugin = createSeriesMarkers(observed, []);
  const stopSeries: ISeriesApi<'Line'>[] = [];
  let segment: {time:UTCTimestamp; value:number}[] = [];
  const addSegment = () => {
    if (!segment.length) return;
    const series = api.addSeries(LineSeries, { color:'#e9b55e', lineWidth:1, lineStyle:LineStyle.Dashed, visible:false,
      priceLineVisible:false, lastValueVisible:false, pointMarkersVisible:segment.length===1, pointMarkersRadius:2 });
    series.setData(segment); stopSeries.push(series); segment=[];
  };
  for (const at of sessions.values()) {
    const value = stops.get(at);
    if (value === undefined) addSegment();
    else segment.push({time:at,value});
  }
  addSegment();
  const availableTimes = new Set([...sessions.values(), ...(simulation?.origin ? [time(simulation.origin.timestamp)] : [])]);
  const indicatorValues = new Map<string,Map<UTCTimestamp,number>>();
  for (const decision of includeIndicators ? decisions : []) {
    if (!decision.indicatorTimestamp) continue;
    const at=time(decision.indicatorTimestamp);
    if (!availableTimes.has(at)) continue;
    for (const [label,reading] of Object.entries(decision.indicators||{})) {
      if (!reading.onPrice || !Number.isFinite(reading.value)) continue;
      const points=indicatorValues.get(label)||new Map<UTCTimestamp,number>();
      points.set(at,reading.value);
      indicatorValues.set(label,points);
    }
  }
  const indicatorSeries = [...indicatorValues].map(([label,points])=>{
    const series=api.addSeries(LineSeries,{color:'#8bb6ac',lineWidth:1,visible:false,
      priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,pointMarkersVisible:points.size===1});
    series.setData([...points].sort(([a],[b])=>a-b).map(([time,value])=>({time,value})));
    return {label,series};
  });
  return {
    update: (display: BotDisplay) => {
      plugin.setMarkers(markers.filter(marker=>display[marker.layer]).map(marker=>marker.value));
      stopSeries.forEach(series=>series.applyOptions({visible:display.stops}));
      indicatorSeries.forEach(({label,series})=>series.applyOptions({visible:display.indicators?.[label]!==false}));
    },
    detach: () => { plugin.detach(); [...stopSeries,...indicatorSeries.map(item=>item.series)].forEach(series=>api.removeSeries(series)); },
  };
}

export function attachComponentLayers(api: IChartApi, observed: ISeriesApi<'Candlestick'|'Bar'|'Line'>, results: ComponentResult[], profile=true) {
  const dispose: (() => void)[] = [];
  const updates: ((shown: Set<string>, colors?: Record<string, string>, display?: ForecastDisplay) => void)[] = [];
  const markers: { id: string; value: SeriesMarker<UTCTimestamp> }[] = [];
  for (const row of results) {
    const native = row.native;
    if (!native || !row.origin) continue;
    const color = layerColor(row.component);
    const enabled = (shown: Set<string>, display?: ForecastDisplay, layer?: ForecastDetailLayer) =>
      shown.has(row.component) && (!layer || detailLayerShown(row.task, layer, display?.[row.component]));
    function line(values: {timestamp:string;value:number}[], dashed=false, layer?: ForecastDetailLayer, alpha = '') {
      if (!values.length) return;
      const series = api.addSeries(LineSeries, {visible:false,color:color+alpha,lineWidth:dashed ? 1 : 2,
        lineStyle:dashed ? LineStyle.Dashed : LineStyle.Solid,pointMarkersVisible:values.length===1,pointMarkersRadius:4,
        priceLineVisible:false,lastValueVisible:false});
      series.setData(values.map(p => ({time:time(p.timestamp), value:p.value})));
      updates.push((shown, colors, display) => series.applyOptions({
        visible:enabled(shown,display,layer), color:layerColor(row.component,colors)+alpha,
      }));
      dispose.push(() => api.removeSeries(series));
    }
    function interval(points: ForecastBandPoint[]) {
      if (!points.length) return;
      const band = new ForecastBands(points,false,profile,color+'22',color);
      observed.attachPrimitive(band); dispose.push(()=>observed.detachPrimitive(band));
      updates.push((shown, colors, display) => {
        const tint = layerColor(row.component,colors);
        band.setOptions(enabled(shown,display,'uncertainty'),profile,tint+'22',tint);
      });
    }
    native.lines.forEach(points => line(points,false,'path'));
    for (const price of native.levels) {
      const dates = ['return','quantiles','mfe','mae'].includes(row.task) ? row.targets.slice(-1) : [row.origin.timestamp,...row.targets];
      line(dates.map(timestamp => ({timestamp,value:price})),true);
    }
    native.bands.forEach(interval);
    const projection = native.candles?.chart;
    if (projection?.status === 'available') {
      const c=api.addSeries(CandlestickSeries,{visible:false,priceLineVisible:false,lastValueVisible:false});
      c.setData(forecastCandleData(projection.candles || [])); dispose.push(()=>api.removeSeries(c));
      updates.push((shown, colors, display)=>{
        const tint = layerColor(row.component,colors);
        c.applyOptions({visible:enabled(shown,display,'candles'),
          upColor:tint+'88',downColor:tint+'20',borderUpColor:tint+'d0',borderDownColor:tint+'d0',
          wickUpColor:tint+'d0',wickDownColor:tint+'d0'});
      });
      for(const sample of projection.trajectories || []) {
        line(sample.points.map(pt=>({timestamp:pt.timestamp,value:pt.close})),true,'samples',
          sample.terminalDirection==='down'?'50':'75');
      }
      line(projection.steps.map(pt=>({timestamp:pt.timestamp,value:pt.mean})),false,'mean');
      if (projection.steps.every(pt=>Number.isFinite(pt.p10)&&Number.isFinite(pt.p90)&&pt.p10<=pt.p90)) {
        interval(projection.steps.map(pt=>({timestamp:pt.timestamp,low:pt.p10,high:pt.p90})));
      }
    }
    if ((!native.candles && !native.lines.length && !native.bands.length && !native.levels.length) || row.task==='barrier') {
      const direction = row.task === 'direction' ? row.normalized?.direction : undefined;
      const shape = direction === 'BUY' ? 'arrowUp' : direction === 'SELL' ? 'arrowDown' : direction === 'NO_TRADE' ? 'square' : 'circle';
      markers.push({id:row.component,value:{time:time(row.origin.timestamp),position:direction==='BUY'?'belowBar':'aboveBar',color,shape,size:.5,
        text:row.family+' · '+(direction?.replace('_',' ') || native.label)}});
    }
  }
  if (markers.length) {
    const plugin = createSeriesMarkers(observed, []);
    updates.push((shown, colors) => plugin.setMarkers(markers.filter(marker=>shown.has(marker.id))
      .map(marker=>({...marker.value,color:layerColor(marker.id, colors)}))));
    dispose.push(()=>plugin.detach());
  }
  return {
    update: (shown: Set<string>, colors?: Record<string, string>, display?: ForecastDisplay) => updates.forEach(apply=>apply(shown,colors,display)),
    detach: () => dispose.forEach(remove=>remove()),
  };
}
