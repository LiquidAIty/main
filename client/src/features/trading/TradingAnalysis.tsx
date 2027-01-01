/**
 * Entity: Trading
 * Relationship: Coordinates selectable analytical charts, sortable evidence rows and the detail for the same record.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import { TradingWorkspaceSplit } from './TradingPullTab';

export type AnalysisRow = { id: string; label: string };
export type AnalysisColumn<Row> = { label: string; descendingFirst?: boolean; value: (row: Row) => string | number | null | undefined; format?: (row: Row) => ReactNode };
export type Point = { timestamp: string; value: number };
export type Line = { label: string; points: Point[] };
export type ChartMarker = { id: string; label: string; timestamp: string };
export type ChartQuote = { timestamp: string; bid?: number | null; ask?: number | null };
const colors = ['#58bdc7', '#e8ad58', '#a3bd88', '#ae9ade', '#d0838c', '#83a8e0'];
const isoDay = (time: number) => new Date(time).toISOString().slice(5, 10);
const valid = (points: Point[]) => points.map(point => ({ ...point, time: Date.parse(point.timestamp) }))
  .filter(point => Number.isFinite(point.value) && Number.isFinite(point.time)).sort((a,b) => a.time-b.time);

function useChartSize(fallbackWidth: number, fallbackHeight: number) {
  const ref = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ width: fallbackWidth, height: fallbackHeight });
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const measure = () => {
      const rect = element.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) return;
      const width = Math.round(rect.width), height = Math.round(rect.height);
      setSize(current => current.width === width && current.height === height ? current : { width, height });
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [fallbackWidth, fallbackHeight]);
  return [ref, size] as const;
}

export function ResearchLines({ lines, label, probability = false, compact = false, volume = [], quote, markers = [], activeMarker, onMarker }: {
  lines: Line[]; label: string; probability?: boolean; compact?: boolean; volume?: Point[]; quote?: ChartQuote;
  markers?: ChartMarker[]; activeMarker?: string; onMarker?: (id: string) => void;
}) {
  const series = lines.map(line => ({...line, points:valid(line.points)})).filter(line=>line.points.length);
  const points = series.flatMap(line=>line.points);
  const allVolume=valid(volume);
  const [svg,size]=useChartSize(compact?220:580,compact?56:allVolume.some(point=>point.value>0)?254:190);
  if (!points.length) return null;
  const first = Math.min(...points.map(point=>point.time)), priceEnd = Math.max(...points.map(point=>point.time));
  const low = probability ? 0 : Math.min(...points.map(point=>point.value));
  const high = probability ? 1 : Math.max(...points.map(point=>point.value));
  const observedVolume=allVolume.filter(point=>point.time>=first);
  const quoteTime=Date.parse(quote?.timestamp ?? '');
  const last=Math.max(priceEnd, observedVolume.at(-1)?.time ?? priceEnd,
    Number.isFinite(quoteTime)&&quoteTime>=first ? quoteTime : priceEnd);
  const maxVolume=Math.max(0,...observedVolume.map(point=>point.value));
  const hasVolume=maxVolume>0;
  const chartHeight = compact ? 56 : size.height;
  const width = compact ? 220 : size.width;
  const left = compact ? 2 : 48, right = width - (compact ? 2 : 13);
  const top=8, bottom=compact ? 53 : hasVolume ? chartHeight - 89 : chartHeight - 25;
  const volumeBottom=chartHeight - 30;
  const x = (t: number) => first === last ? (left+right)/2 : left+(right-left)*(t-first)/(last-first);
  const y = (value: number) => high === low ? (top+bottom)/2 : bottom-(bottom-top)*(value-low)/(high-low);
  const format = (value:number) => probability ? `${Math.round(value*100)}%` : value.toLocaleString(undefined,{maximumFractionDigits:2});
  const quoteInRange=quoteTime>=first&&quoteTime<=last;
  const availableMarkers=markers.flatMap(marker=>{
    const time=Date.parse(marker.timestamp);
    return time>=first&&time<=last?[{...marker,time}]:[];
  });
  return <figure className={compact ? 'research-line compact' : 'research-line'} aria-label={label}>
    <svg ref={svg} viewBox={`0 0 ${width} ${chartHeight}`} preserveAspectRatio="none" role="img" aria-label={`${label}, ${points.length} recorded observations`}>
      {[0,.25,.5,.75,1].map(level=>{
        const position = top+(bottom-top)*level;
        return <g key={level}><path className="research-gridline" d={`M${left},${position} H${right}`} />
          {!compact && (low !== high || level === .5) && <text x={left-6} y={position+3} textAnchor="end">{format(high-(high-low)*level)}</text>}</g>;
      })}
      {series.map((line,index)=>{
        const color=colors[index%colors.length];
        const tail=line.points[line.points.length-1];
        return <g key={line.label}><polyline points={line.points.map(point=>`${x(point.time)},${y(point.value)}`).join(' ')}
          fill="none" stroke={color} vectorEffect="non-scaling-stroke" strokeWidth={compact ? 1.6 : 2} />
          <circle cx={x(tail.time)} cy={y(tail.value)} r={compact ? 2 : 3.4} fill={color}>
            <title>{line.label} · {format(tail.value)} · {tail.timestamp}</title></circle></g>;
      })}
      {quoteInRange && quote?.bid!=null && quote.ask!=null && quote.ask>=quote.bid && <>
        <rect x={x(quoteTime)-2} y={y(quote.ask)} width="4" height={Math.max(1,y(quote.bid)-y(quote.ask))} fill="#58bdc7" opacity=".28">
          <title>One observed bid and ask snapshot · {quote.timestamp}</title>
        </rect>
        {[quote.bid,quote.ask].map((price,index)=><circle key={index} cx={x(quoteTime)} cy={y(price)} r="2.5" fill="#b2e6ea"/>)}
      </>}
      {availableMarkers.map(marker=><g key={marker.id} role="button" tabIndex={0} aria-label={marker.label}
        aria-pressed={activeMarker===marker.id} onClick={()=>onMarker?.(marker.id)}
        onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();onMarker?.(marker.id);}}}>
        <path d={`M${x(marker.time)},${top+5} V${bottom}`} stroke="#e8ad58" opacity={activeMarker===marker.id ? .85 : .4}/>
        <circle cx={x(marker.time)} cy={top+5} r={activeMarker===marker.id?5:3} fill="#e8ad58"><title>{marker.label}</title></circle>
      </g>)}
      {hasVolume&&<><path className="research-gridline" d={`M${left},${volumeBottom} H${right}`}/>
        <text x={left} y={chartHeight-66}>Recent matched trades · USDC</text>
        <text x={left-5} y={chartHeight-52} textAnchor="end">{Intl.NumberFormat(undefined,{notation:'compact'}).format(maxVolume)}</text>
        <text x={left-5} y={volumeBottom} textAnchor="end">0</text>
        {observedVolume.map(point=>{
          const height=26*point.value/maxVolume;
          return <rect key={point.timestamp} x={x(point.time)-1.5} y={volumeBottom-height} width="3" height={height} fill="#58bdc7" opacity=".58">
            <title>{point.timestamp} · {point.value.toLocaleString()} USDC in returned trades</title></rect>;
        })}</>}
      {!compact && <><text x={left} y={chartHeight-5}>{isoDay(first)}</text><text x={right} y={chartHeight-5} textAnchor="end">{isoDay(last)}</text></>}
    </svg>
    {!compact && <figcaption>{series.map((line,index)=><span key={line.label} style={{color:colors[index%colors.length]}}>{line.label}</span>)}</figcaption>}
  </figure>;
}

export function TradingAnalysis<Row extends AnalysisRow>({ rows, columns, chart, details, label, pinChartSelection = false }: {
  rows: Row[]; columns: AnalysisColumn<Row>[];
  chart: (rows: Row[], selected: Row, select: (id: string) => void) => ReactNode;
  details?: (row: Row) => ReactNode; label: string; pinChartSelection?: boolean;
}) {
  const [selection,setSelection]=useState('');
  const [pinned,setPinned]=useState('');
  const [filter,setFilter]=useState('');
  const [sort,setSort]=useState<{index:number;desc:boolean} | null>(null);
  const [inspect,setInspect]=useState(false);
  const visible=rows.filter(row=>row.label.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()));
  if (sort) visible.sort((a,b)=>{
    const x=columns[sort.index].value(a), y=columns[sort.index].value(b);
    if (x == null || y == null) return x == null ? y == null ? 0 : 1 : -1;
    const order=typeof x==='number' && typeof y==='number' ? x-y : String(x).localeCompare(String(y));
    return sort.desc ? -order : order;
  });
  const selected=visible.find(row=>row.id===selection) ?? visible[0];
  const tableRows=pinChartSelection && selected && pinned===selected.id ?
    [selected,...visible.filter(row=>row.id!==pinned)] : visible;
  const selectChart=(id:string)=>{setSelection(id);if(pinChartSelection)setPinned(id);};
  const selectRow=(id:string)=>{setSelection(id);setPinned('');};
  return <section className="research-analysis" aria-label={label}>
    <TradingWorkspaceSplit label="Resize research chart and spreadsheet" storageKey="liquidaity.analyst.split.v3" defaultShare={.62}
      chart={selected ? chart(visible,selected,selectChart) : <p className="research-status">No matching records.</p>}
      sheet={<>
    <div className="research-table-heading"><label>Filter rows <input value={filter} onChange={event=>setFilter(event.target.value)} /></label><span>{visible.length} {visible.length===1?'record':'records'}</span></div>
    {selected ? <table className="options-table research-table" aria-label={label}><thead><tr>{columns.map((column,index)=><th key={column.label}
        aria-sort={sort?.index===index ? sort.desc ? 'descending' : 'ascending' : 'none'}>
        <button type="button" onClick={()=>{if(column.descendingFirst)setPinned('');setSort({index,desc:sort?.index===index ? !sort.desc : !!column.descendingFirst});}}>{column.label}</button></th>)}</tr></thead>
        <tbody>{tableRows.map(row=><tr key={row.id} aria-selected={row.id===selected.id} onClick={()=>selectRow(row.id)}>
          {columns.map((column,index)=><td key={column.label}>{index===0 ? <button type="button" onClick={()=>selectRow(row.id)}>
            {column.format?.(row) ?? column.value(row)}</button> : column.format?.(row) ?? column.value(row) ?? '—'}</td>)}</tr>)}</tbody>
      </table> : null}
    </>} />
    {details && selected && <RightGlassDrawer isOpen={inspect} title={selected.label}
      onClose={()=>setInspect(false)} onOpen={()=>setInspect(true)} openAriaLabel="Open research Inspector"
      storageKey="liquidaity.analyst.inspector" collapsedLabel={null} compact defaultWidth={340} minWidth={250}
      top={6} right={5} bottom={5} dataTestId="research-context-inspector">
      {inspect && details(selected)}
    </RightGlassDrawer>}
  </section>;
}

const measures = {
  returnPct:'Period return (%)', momentum:'Momentum 20D (%)', relativeStrength:'Relative strength (pp)',
  realizedVol:'Daily volatility (%)', atr14:'ATR (14)', atrPercent:'ATR %', volumeRatio:'Volume / average',
  sessionVolume:'Session volume', volume:'Average daily volume', price:'Latest close',
} as const;
type Measure = keyof typeof measures;
export type SecurityRow = AnalysisRow & { [K in Measure]?: number | null } & { symbol: string; sector?: string };
type ComparisonSettings = {xKey:Measure; yKey:Measure; area:Measure|''; color:Measure|'symbol'|'sector'; benchmark:string};
export const defaultComparisonSettings: ComparisonSettings = {xKey:'realizedVol',yKey:'returnPct',area:'volume',color:'symbol',benchmark:'SPY'};

export function SecurityComparisonControls({settings,onChange,benchmarks=['SPY']}: {
  settings:ComparisonSettings; onChange:(next:ComparisonSettings)=>void; benchmarks?:string[];
}) {
  const options=Object.entries(measures).map(([key,label])=><option key={key} value={key}>{label}</option>);
  return <div className="research-axes" role="group" aria-label="Chart metrics">
    <label>X <select aria-label="X metric" value={settings.xKey} onChange={e=>onChange({...settings,xKey:e.target.value as Measure})}>{options}</select></label>
    <label>Y <select aria-label="Y metric" value={settings.yKey} onChange={e=>onChange({...settings,yKey:e.target.value as Measure})}>{options}</select></label>
    <label>Color <select aria-label="Color metric" value={settings.color} onChange={e=>onChange({...settings,color:e.target.value as ComparisonSettings['color']})}>
      <option value="symbol">Symbol</option><option value="sector">Sector</option>{options}</select></label>
    <label>Area <select aria-label="Area metric" value={settings.area} onChange={e=>onChange({...settings,area:e.target.value as ComparisonSettings['area']})}>
      <option value="">Equal size</option>{options}</select></label>
    <label>Benchmark <select aria-label="Benchmark" value={settings.benchmark} onChange={e=>onChange({...settings,benchmark:e.target.value})}>
      {benchmarks.map(symbol=><option key={symbol}>{symbol}</option>)}</select></label>
  </div>;
}

export function SecurityComparison({ rows, selected, select, settings }: {
  rows: SecurityRow[]; selected: SecurityRow; select: (id:string)=>void; settings:ComparisonSettings;
}) {
  const {xKey,yKey,area,color}=settings;
  const [svg,size]=useChartSize(580,210);
  const width=size.width, height=size.height;
  const left=55, right=width-46, top=22, bottom=height-34;
  const xSpan=right-left, ySpan=bottom-top;
  const domain=(key:Measure)=>{
    const values=rows.map(row=>row[key]).filter((value): value is number=>typeof value==='number' && Number.isFinite(value));
    if(!values.length)return [0,1] as const;
    return [Math.min(...values),Math.max(...values)] as const;
  };
  const scale=(key:Measure,value:number|null|undefined)=>{
    const [lo,hi]=domain(key);
    return value==null || !Number.isFinite(value) || lo===hi ? .5 : (value-lo)/(hi-lo);
  };
  const [xMin,xMax]=domain(xKey), [yMin,yMax]=domain(yKey);
  const sectorNames=[...new Set(rows.map(row=>row.sector ?? 'Unclassified'))];
  const fillFor=(row:SecurityRow,index:number)=>{
    if(color==='symbol') return colors[index%colors.length];
    if(color==='sector') return colors[sectorNames.indexOf(row.sector ?? 'Unclassified')%colors.length];
    return `hsl(${30+155*scale(color,row[color])} 53% 61%)`;
  };
  const format=(value:number)=>new Intl.NumberFormat(undefined,{notation:Math.abs(value)>9999?'compact':'standard',
    maximumFractionDigits:2}).format(value);
  return <figure className="research-comparison">
    <svg ref={svg} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="group" aria-label="Security comparison">
      <path className="research-gridline" d={`M${left} ${top}V${bottom} H${right} M${left} ${(top+bottom)/2}H${right} M${left+xSpan/2} ${top}V${bottom}`} />
      {[0,.5,1].map(fraction=><g key={fraction}>
        {(xMin!==xMax||fraction===.5)&&<text x={left+xSpan*fraction} y={bottom+15} textAnchor="middle">{format(xMin+(xMax-xMin)*fraction)}</text>}
        {(yMin!==yMax||fraction===.5)&&<text x={left-6} y={bottom-ySpan*fraction+4} textAnchor="end">{format(yMin+(yMax-yMin)*fraction)}</text>}
      </g>)}
      {rows.map((row,index)=>{
        const x=left+xSpan*scale(xKey,row[xKey]), y=bottom-ySpan*scale(yKey,row[yKey]);
        const radius=area ? Math.sqrt(25+171*scale(area,row[area])) : 7;
        const fill=fillFor(row,index);
        const xValue=row[xKey], yValue=row[yKey];
        return <g key={row.id} tabIndex={0} role="button" aria-label={`Select ${row.symbol}`} aria-pressed={row.id===selected.id}
          onClick={()=>select(row.id)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(row.id);}}}>
          <circle cx={x} cy={y} r={radius} fill={fill} stroke={row.id===selected.id?'#fff':'transparent'} strokeWidth="2">
            <title>{row.symbol} · {measures[xKey]} {xValue==null?'—':format(xValue)} · {measures[yKey]} {yValue==null?'—':format(yValue)}{row.sector?' · '+row.sector:''}</title>
          </circle>
          <text x={x>right-58?x-radius-5:x+radius+5} y={y+4} textAnchor={x>right-58?'end':'start'}>{row.symbol}</text></g>;
      })}
      <text x={left+xSpan/2} y={height-3} textAnchor="middle">{measures[xKey]}</text>
      <text x="13" y={top+ySpan/2} transform={`rotate(-90 13 ${top+ySpan/2})`} textAnchor="middle">{measures[yKey]}</text>
    </svg>
  </figure>;
}
