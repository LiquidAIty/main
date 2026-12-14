// Entity: Trading
// Relationship: Binds each indicator to its readings and chart scale and presents its settings and Market Memory evidence in the Inspector.
import { useEffect, useMemo, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import type { ForecastBar } from './KronosForecastPanel';
import type { ChartContext, PriceIndicatorPoint } from './ChartIndicators';

type Place = 'off'|'price'|'volume';
export type ChartType = 'standard'|'hollow'|'heikin'|'bars'|'line';
type Choice = {id:string; label:string; length?:number; multiplier?:number; volume?:boolean;
  field?:keyof PriceIndicatorPoint; unit?:Place; place?:Place; color?:string; width?:1|2|3};
type Values = (number|null)[];
type Result = { points:PriceIndicatorPoint[]; displayCandles?:ForecastBar[];
  lines:{id:string;name:string;source?:string;values:Values}[] };
export type ChartColumn = { times:string[]; values:Values; pane:1|0; scale:string; color:string; width:1|2|3 };
const defaults:Choice[] = [
  {id:'ema',label:'EMA',length:9,volume:true,unit:'price'},
  {id:'rsi',label:'RSI',length:14,volume:true},
  {id:'macd',label:'MACD',field:'macd',volume:true},
  {id:'vwap',label:'Anchored VWAP',field:'vwap',unit:'price'},
  {id:'volume',label:'Volume SMA',length:20,unit:'volume'},
  {id:'sma',label:'SMA',length:20,volume:true,unit:'price'},
  {id:'rma',label:'Wilder MA',length:14,volume:true,unit:'price'},
  {id:'bands',label:'Bollinger',length:20,multiplier:2,volume:true,unit:'price'},
  {id:'stoch',label:'Stochastic',length:14}, {id:'atr',label:'ATR',length:14},
  {id:'donchian',label:'Donchian',length:20,unit:'price'}, {id:'mom',label:'Momentum',length:10,volume:true},
  {id:'stdev',label:'Volatility',length:20,volume:true},
  {id:'bollingerWidthChange',label:'Band width change',field:'bollingerWidthChange'},
  {id:'bollingerMacdMeanPrice',label:'Bollinger / MACD',field:'bollingerMacdMeanPrice',unit:'price'},
  {id:'supertrend',label:'Supertrend',length:10,multiplier:3,unit:'price'},
  {id:'roc',label:'Rate of change',length:10,volume:true}, {id:'obv',label:'OBV'},
  {id:'adx',label:'ADX',length:14}, {id:'cci',label:'CCI',length:20},
  {id:'mfi',label:'Money flow index',length:14}, {id:'willr',label:'Williams %R',length:14},
  ...['wma','vwma','hma','dema','tema'].map(id=>({id,label:id.toUpperCase(),length:20,volume:id!=='vwma',unit:'price' as const})),
  {id:'macdSignals',label:'MACD Buy/Sell',field:'macd',color:'#ff4bcd'},
];
function compatible(c:Choice, place:Place) {
  return place==='off' || !!c.volume || (c.id==='volume' || c.id==='obv' ? place==='volume' : place==='price');
}
function restriction(c:Choice) {
  if (c.volume) return '';
  switch (c.id) {
    case 'macdSignals': return 'Signals mark actual candle highs and lows.';
    case 'volume': return 'Averages traded shares.';
    case 'obv': return 'Volume signed by price direction.';
    case 'vwap': case 'vwma': return 'Requires prices weighted by traded volume.';
    case 'mfi': return 'Requires price range and volume.';
    case 'bollingerWidthChange': case 'bollingerMacdMeanPrice': return 'Uses the original price study.';
    default: return 'Requires price highs, lows and closes.';
  }
}
const number = new Intl.NumberFormat('en-US',{ maximumFractionDigits:4 });
const date = new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',year:'numeric',month:'short',day:'numeric',
  hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const palette = ['#e6c568','#c19aed','#efac63','#65b9e8','#54e1ca','#ef9950'];
const colorFor = (c:Choice) => c.color || palette[defaults.findIndex(x=>x.id===c.id)%palette.length];

// Keep native and share-volume readings separate. Switching an already-loaded
// segment needs no network request or signal-generation step.
function useReadings(scope:string, history:ForecastBar[], choices:Choice[], volume:boolean, heikinAshi:boolean) {
  const [response,setResponse]=useState<{key:string;data?:Result;error?:string}>();
  const key=useMemo(()=>history.length ? JSON.stringify({...Object.fromEntries(new URLSearchParams(scope)),
    heikinAshi,history,lines:choices.filter(c=>volume ? c.volume : !c.field)
      .map(c=>({id:c.id,length:c.length,multiplier:c.multiplier,source:volume?'volume':'price'}))})
    : '',[scope,history,choices,volume,heikinAshi]);
  const current=response?.key===key ? response : undefined;
  useEffect(()=>{
    if (!key || current) return;
    const controller=new AbortController();
    const timer=window.setTimeout(()=>{
      void applicationFetch('/api/trading/forecast/indicators',{method:'POST',signal:controller.signal,
        headers:{'Content-Type':'application/json'},body:key}).then(async res=>{
        if(!res.ok) throw Error('Readings unavailable ('+res.status+').');
        const data:Result=await res.json();
        if(data.points.length!==history.length || data.points.some((p,i)=>p.projected || p.timestamp!==history[i].timestamp)
          || (volume && data.lines.some(line=>line.source!=='volume'))
          || data.lines.some(line=>line.values.length && line.values.length!==history.length)
          || data.displayCandles?.some((bar,i)=>bar.timestamp!==history[i]?.timestamp))
          throw Error('Readings do not match these candles.');
        if(!controller.signal.aborted)setResponse({key,data});
      }).catch(error=>{if(!controller.signal.aborted)setResponse({key,error:error.message});});
    },150);
    return ()=>{window.clearTimeout(timer);controller.abort();};
  },[key,current,history]);
  return {data:current?.data,error:current?.error,retry:()=>setResponse(undefined)};
}

export function useIndicatorSheet(scope:string, bars:ForecastBar[], enabled:boolean, open:boolean) {
  const [choices,setChoices]=useState(defaults);
  const [selected,setSelected]=useState('ema');
  const [inspect,setInspect]=useState(false);
  const [style,setStyle]=useState<ChartType>('standard');
  const active = enabled && (open || style==='heikin' || choices.some(c=>c.place && c.place!=='off'));
  const history=useMemo(()=>active ? bars.slice(-2000).map(({timestamp,availableAfter,open,high,low,close,volume})=>
    ({timestamp,availableAfter,open,high,low,close,volume})) : [],[active,bars]);
  const price=useReadings(scope,history,choices,false,style==='heikin');
  const volume=useReadings(scope,history,choices,true,false);
  const columns=useMemo(()=>choices.flatMap(c=>{
    const fromVolume=c.volume && c.place==='volume';
    const data=fromVolume ? volume.data : price.data;
    if(!data)return [];
    const series=(c.id==='macd'||c.id==='macdSignals') && !fromVolume ? [data.points.map(p=>p.macd),data.points.map(p=>p.macdSignal)] :
      c.field && !fromVolume ? [data.points.map(p=>p[c.field!] as number|null)] :
      data.lines.filter(line=>line.id===c.id).map(line=>line.values);
    return series.map((values,i)=>({choice:c,values,label:c.label+
      (series.length>1 ? (c.id==='macd'||c.id==='macdSignals'?['',' signal']:c.id==='stoch' ? [' %K',' %D'] : [' high',' low'])[i] : '')+
      (c.length?' '+c.length:'')+(fromVolume?' · Vol':'')}));
  }),[choices,price.data,volume.data]);
  const plots=useMemo(()=>{
    const times=history.map(b=>b.timestamp);
    return columns.flatMap<ChartColumn>(({choice:c,values,label})=>{
      if(c.id==='macdSignals' || !c.place || c.place==='off' || !values.some(x=>x!=null))return [];
      const pane=c.place==='volume'?1:0;
      const scale=c.unit ? (pane?'left':'right') : 'study-'+c.id;
      return [{times,values,pane,scale,color:label.startsWith('MACD signal')?'#65b9e8':colorFor(c),width:c.width??2}];
    });
  },[columns,history]);
  const signalChoice=choices.find(c=>c.id==='macdSignals')!;
  const macdSignals=useMemo(()=>signalChoice.place==='price' && price.data
    ? {points:price.data.points,color:colorFor(signalChoice)} : undefined,[signalChoice,price.data]);
  const choice=choices.find(c=>c.id===selected)!;
  function update(delta:Partial<Choice>, id=selected) {
    setChoices(prev=>prev.map(c=>c.id===id?{...c,...delta}:c));
  }
  function select(c:Choice,place:Place) {
    if (compatible(c,place)) update({place},c.id);
  }
  function ready(c:Choice,place:Place) {
    if (place==='off') return true;
    const data=place==='volume' && c.volume ? volume.data : price.data;
    if (!data) return false;
    if (c.id==='macdSignals') return data.points.some((p,i)=>i>0 && p.macd!=null && p.macdSignal!=null &&
      data.points[i-1].macd!=null && data.points[i-1].macdSignal!=null);
    if (c.field && place==='price') return data.points.some(p=>p[c.field!]!=null);
    return data.lines.some(line=>line.id===c.id && line.values.some(v=>v!=null));
  }
  return {history,columns,plots,macdSignals,style,setStyle,display:price.data?.displayCandles,error:price.error||volume.error,
    retry:()=>{if(price.error)price.retry();if(volume.error)volume.retry();},
    open:(id:string)=>{setSelected(id);setInspect(true);},inspect,setInspect,choice,choices,select,ready,update};
}
type Sheet = ReturnType<typeof useIndicatorSheet>;

export function IndicatorSheet({sheet}:{sheet:Sheet}) {
  const {history,columns,error}=sheet;
  const [filter,setFilter]=useState('');
  const [expanded,setExpanded]=useState('');
  const [limit,setLimit]=useState(60);
  const matches=sheet.choices.filter(c=>(c.label+' '+c.id).toLowerCase().includes(filter.toLowerCase().trim()));
  return <>
    <header><input type="search" aria-label="Search indicators" placeholder="Search indicators"
      value={filter} onChange={event=>setFilter(event.target.value)}/></header>
    {error ? <p role="alert">{error} <button type="button" onClick={sheet.retry}>Retry</button></p>
      : !history.length ? <p role="status">Waiting for market candles…</p>
      : !columns.length ? <p role="status">Reading indicators…</p> : null}
    {!matches.length && <p role="status">No matching indicators</p>}
    {matches.map(c=>{
      const readings=columns.filter(col=>col.choice.id===c.id);
      const available=readings.some(col=>col.values.some(v=>v!=null));
      const detail=expanded===c.id;
      const summary=[c.id==='macd'||c.id==='macdSignals'?'12 / 26 / 9':c.id==='vwap'?'Confirmed swing':c.length,
        c.multiplier?'× '+c.multiplier:'',
        columns.length&&!available?'Insufficient history':''].filter(Boolean).join(' · ');
      return <div key={c.id} className="wb-result" role="group" aria-label={c.label}>
        <div className="wb-model-row wb-indicator-row">
          <span className="wb-icon wb-model-color" aria-hidden="true"><span style={{background:colorFor(c)}}/></span>
          <strong className="wb-model-name" title={c.label+' '+summary}>{c.label}<small>{summary}</small></strong>
          <div className="wb-destination" role="group" aria-label={c.label+' display'}>
            {(['off','price','volume'] as const).map(place=>{
              const allowed=compatible(c,place);
              const disabled=!allowed || !sheet.ready(c,place);
              return <button type="button" key={place} disabled={disabled} aria-pressed={(c.place??'off')===place}
                title={!allowed?restriction(c):disabled?'Waiting for sufficient candle history':undefined}
                onClick={()=>sheet.select(c,place)}>{place==='off'?'Off':place==='price'?'Price':'Volume'}</button>;
            })}
          </div>
          <button type="button" className="wb-icon" title="Indicator settings" aria-label={'Settings for '+c.label}
            onClick={()=>sheet.open(c.id)}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4h12M2 8h12M2 12h12"/>
              <path className="wb-slider-knobs" d="M5 2v4m5 0v4m-4 0v4"/></svg>
          </button>
          <button type="button" className="wb-icon" aria-expanded={detail} title="Timestamped readings"
            aria-label={'Readings for '+c.label} onClick={()=>{setLimit(60);setExpanded(detail?'':c.id);}}>
            <svg viewBox="0 0 16 16" aria-hidden="true" className={detail?'wb-chevron-open':''}><path d="m6 4 4 4-4 4"/></svg>
          </button>
        </div>
        {detail && <div className="options-table-wrap" style={{height:'auto',maxHeight:230}}>
          <table className="options-table" aria-label={c.label+' readings'}>
            <thead><tr><th scope="col">Time · ET</th>{readings.map(col=><th key={col.label} scope="col">{col.label}</th>)}</tr></thead>
            <tbody>{history.slice(-limit).reverse().map((bar,n)=>{
              const i=history.length-1-n;
              return <tr key={bar.timestamp}><th scope="row" title={bar.timestamp}>{date.format(new Date(bar.timestamp))}</th>
                {readings.map(({label,values})=><td key={label} title={values[i]==null?'No reading':String(values[i])}>
                  {values[i]==null?'—':number.format(values[i]!)}</td>)}</tr>;
            })}</tbody>
          </table>
          {limit<history.length && <button type="button" onClick={()=>setLimit(n=>n+60)}>Earlier candles</button>}
        </div>}
      </div>;
    })}
  </>;
}

export function IndicatorInspector({sheet,memory}:{sheet:Sheet;memory?:NonNullable<ChartContext['liquidity']>['marketMemory']}) {
  const {choice:c,update}=sheet;
  return <RightGlassDrawer isOpen={sheet.inspect} title="Chart settings" compact movable defaultWidth={282} minWidth={250}
    maxWidth={400} top={8} bottom={8} collapsedLabel={null} openAriaLabel="Chart settings"
    onOpen={()=>sheet.setInspect(true)} onClose={()=>sheet.setInspect(false)}>
    {sheet.inspect && <div className="knowledge-authority-controls" style={{display:'grid',gap:10,padding:12,fontSize:12}}>
      {memory&&<details><summary>Market Memory</summary>
        {memory.status!=='available'?<p>{memory.reason??'Insufficient observations'}</p>:<>
          <p>Liquidity follows the strongest measured volume per dollar. The inward buffer starts at the Harvest signal, one quarter of Wilder ATR10 from liquidity.</p>
          <p>Blue film marks the historical window. Its lighter extension shows the cutoff levels. The profile uses observed activity only.</p>
          <p>{[memory.current,memory.higher,memory.lower].map(r=>r?.barsUsed+' × '+r?.timeframe).join(' · ')}</p>
          <p>{memory.measurementBars} completed {memory.sourceTimeframe} bars<br/>{memory.firstObservation} → {memory.lastObservation}</p>
          <p>Previous session {memory.yesterdaySession} · high {memory.yesterdayHigh} · low {memory.yesterdayLow}</p>
          {(['upper','lower'] as const).map(side=>{
            const w=memory.memoryWindows?.[side];
            const z=memory.zones?.[side], discovery=memory.discovery?.[side];
            const core=memory.regions.find(r=>r.side===side&&r.regionType==='liquidity');
            const value=(v?:number|null)=>v==null?'unavailable':v.toLocaleString('en-US',{maximumFractionDigits:4});
            const swing=side==='upper'?memory.confirmedSwingHigh:memory.confirmedSwingLow;
            if(!w)return null;
            return <div key={side}><strong>{side==='upper'?'Upper':'Lower'} memory</strong>
              <p>{w.start} → {w.end}</p>
              <p>Confirmed swing {swing?.price??'unavailable'} {swing?.pivotTimestamp}</p>
              <p>Wilder ATR{w.atr.period} · {memory.atr?.toFixed(4)} · {w.atr.bars} {w.atr.timeframe} bars · {w.atr.ready?'ready':'warming up'}</p>
              {discovery&&<p>Search {discovery.searchRange.map(n=>value(n)).join('–')} · {discovery.completeBins} full bins of {value(discovery.binWidth)}</p>}
              {z&&core?<><p>Liquidity {value(core.low)}–{value(core.high)} · Peak {value(z.peakPrice)}<br/>
                Buffer depth {value(memory.harvestDepth)} · Harvest entry {value(z.harvestEntry)}<br/>
                Breakout {side==='upper'?'above':'below'} {value(z.breakoutBeyond)}</p>
                {z.historicalExtreme!=null&&<p>Beyond the observed {side==='upper'?'high':'low'} of {value(z.historicalExtreme)}, liquidity is unknown.</p>}
                <details><summary>Activity at the cutoff</summary>
                  <p>Volume {value(core.volume)} · Density {value(core.volumePerDollar)} per dollar<br/>
                    Occupancy {value(core.occupiedIntervals)} intervals · Intensity {value(core.intensity)} per interval per dollar</p>
                  <p>Up and down estimates use five-minute candle direction. Each change compares the same price range before and after the last interval.</p>
                  {([
                    ['Volume',core.upVolume,core.downVolume,core.volumeDifference,core.volumeDifferenceChange,core.volumeDelta,core.volumeDeltaChange],
                    ['Occupancy',core.upOccupiedIntervals,core.downOccupiedIntervals,core.occupancyDifference,core.occupancyDifferenceChange,core.occupancyDelta,core.occupancyDeltaChange],
                    ['Intensity',core.upIntensity,core.downIntensity,core.intensityDifference,core.intensityDifferenceChange,core.intensityDelta,core.intensityDeltaChange],
                  ] as const).map(([name,up,down,difference,change,normalized,delta])=><p key={name}><strong>{name}</strong><br/>
                    Up {value(up)} · Down {value(down)}<br/>Difference {value(difference)} · Change {value(change)}<br/>
                    Normalized {value(normalized)} · Change {value(delta)}</p>)}
                  <p>Last visit σ {value(core.volatility)} · MACD histogram {value(memory.momentum?.macdHistogram)}</p>
                </details>
              </>:discovery?.reason&&<p>{discovery.reason.replaceAll('-',' ')}</p>}
            </div>;
          })}
        </>}
      </details>}
      <label>Chart type <select aria-label="Chart type" value={sheet.style} onChange={e=>sheet.setStyle(e.target.value as ChartType)}>
        <option value="standard">Standard candles</option><option value="hollow">Hollow candles</option>
        <option value="heikin">Heikin Ashi · averaged</option><option value="bars">OHLC bars</option><option value="line">Line</option>
      </select></label>
      <label>Indicator <select aria-label="Indicator" value={c.id} onChange={e=>sheet.open(e.target.value)}>
        {defaults.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      {c.length && <label>Period <input type="number" min={2} max={120} key={c.id+c.length}
        defaultValue={c.length} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur();}}
        onBlur={e=>{if(e.target.value && e.target.validity.valid)update({length:e.target.valueAsNumber});else e.target.value=String(c.length);}}/></label>}
      {c.multiplier && <label>Multiplier <input type="number" min={.1} max={10} step={.1} key={c.id+'factor'+c.multiplier}
        defaultValue={c.multiplier} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur();}}
        onBlur={e=>{if(e.target.value && e.target.validity.valid)update({multiplier:e.target.valueAsNumber});else e.target.value=String(c.multiplier);}}/></label>}
      <label>Color <input type="color" value={colorFor(c)} onChange={e=>update({color:e.target.value})}/></label>
      {c.id!=='macdSignals' && <label>Line width <select aria-label="Line width" value={c.width??2} onChange={e=>update({width:Number(e.target.value) as 1|2|3})}>
        {[1,2,3].map(w=><option key={w} value={w}>{w} px</option>)}</select></label>}
      {sheet.error && <span role="alert">{sheet.error} <button type="button" onClick={sheet.retry}>Retry</button></span>}
    </div>}
  </RightGlassDrawer>;
}
