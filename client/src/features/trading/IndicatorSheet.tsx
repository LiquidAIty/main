// Entity: Trading
// Relationship: Uses Workbench selection rows, optional timestamped readings and the right Inspector for chart-only studies.
import { useEffect, useMemo, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import type { ForecastBar } from './KronosForecastPanel';
import type { PriceIndicatorPoint } from './ChartIndicators';

type Place = 'off'|'price'|'volume';
export type ChartType = 'standard'|'hollow'|'heikin'|'bars'|'line';
type Choice = {id:string; label:string; length?:number; multiplier?:number; volume?:boolean; preferred?:'price'|'volume';
  field?:keyof PriceIndicatorPoint; unit?:'price'|'volume'; source?:'price'|'volume'; place?:Place; color?:string; width?:1|2|3};
type Values = (number|null)[];
type Result = { points:PriceIndicatorPoint[]; displayCandles?:ForecastBar[];
  lines:{id:string;name:string;values:Values}[] };
export type ChartColumn = { times:string[]; values:Values; pane:1|0; scale:string; color:string; width:1|2|3 };
const defaults:Choice[] = [
  {id:'ema',label:'EMA',length:9,volume:true,unit:'price'},
  {id:'rsi',label:'RSI',length:14,volume:true},
  {id:'macd',label:'MACD',field:'macd'},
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
  {id:'roc',label:'Rate of change',length:10,volume:true}, {id:'obv',label:'OBV',length:20},
  {id:'adx',label:'ADX',length:14}, {id:'cci',label:'CCI',length:20},
  {id:'mfi',label:'Money flow index',length:14}, {id:'willr',label:'Williams %R',length:14},
  ...['wma','vwma','hma','dema','tema'].map(id=>({id,label:id.toUpperCase(),length:20,volume:id!=='vwma',unit:'price' as const})),
];
const number = new Intl.NumberFormat('en-US',{ maximumFractionDigits:4 });
const date = new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',year:'numeric',month:'short',day:'numeric',
  hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const palette = ['#e6c568','#c19aed','#efac63','#65b9e8','#54e1ca','#ef9950'];
const colorFor = (c:Choice) => c.color || palette[defaults.findIndex(x=>x.id===c.id)%palette.length];

export function useIndicatorSheet(scope:string, bars:ForecastBar[], enabled:boolean, open:boolean) {
  const [choices,setChoices]=useState(defaults);
  const [selected,setSelected]=useState('ema');
  const [inspect,setInspect]=useState(false);
  const [style,setStyle]=useState<ChartType>('standard');
  const [response,setResponse]=useState<{key:string;data?:Result;error?:string}>();
  const active = enabled && (open || style==='heikin' || choices.some(c=>c.place && c.place!=='off'));
  const history=useMemo(()=>active ? bars.slice(-2000).map(({timestamp,availableAfter,open,high,low,close,volume})=>
    ({timestamp,availableAfter,open,high,low,close,volume})) : [],[active,bars]);
  const key=useMemo(()=>history.length ? JSON.stringify({...Object.fromEntries(new URLSearchParams(scope)),
    heikinAshi:style==='heikin',history,lines:choices.filter(c=>!c.field).map(({id,length,multiplier,source})=>
      ({id,length,multiplier,source}))}) : '',[scope,history,choices,style]);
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
          || data.lines.some(line=>line.values.length && line.values.length!==history.length)
          || data.displayCandles?.some((bar,i)=>bar.timestamp!==history[i]?.timestamp))
          throw Error('Readings do not match these candles.');
        if(!controller.signal.aborted)setResponse({key,data});
      }).catch(error=>{if(!controller.signal.aborted)setResponse({key,error:error.message});});
    },150);
    return ()=>{window.clearTimeout(timer);controller.abort();};
  },[key,current,history]);
  const data=current?.data;
  const columns=useMemo(()=>choices.flatMap(c=>{
    if(!data)return [];
    const series=c.id==='macd' ? [data.points.map(p=>p.macd),data.points.map(p=>p.macdSignal)] :
      c.field ? [data.points.map(p=>p[c.field!] as number|null)] :
      data.lines.filter(line=>line.id===c.id).map(line=>line.values);
    return series.map((values,i)=>({choice:c,values,label:c.label+
      (series.length>1 ? (c.id==='macd'?['',' signal']:c.id==='stoch' ? [' %K',' %D'] : [' high',' low'])[i] : '')+
      (c.length?' '+c.length:'')+(c.source==='volume'?' · Vol':'')}));
  }),[choices,data]);
  const plots=useMemo(()=>{
    const times=history.map(b=>b.timestamp);
    return columns.flatMap<ChartColumn>(({choice:c,values,label})=>{
      if(!c.place || c.place==='off' || !values.some(x=>x!=null))return [];
      const pane=c.place==='volume'?1:0;
      const unit=c.source==='volume' && c.unit==='price' ? 'volume' : c.unit;
      const scale=unit===c.place ? (pane?'left':'right') : 'study-'+c.id;
      return [{times,values,pane,scale,color:label==='MACD signal'?'#65b9e8':colorFor(c),width:c.width??2}];
    });
  },[columns,history]);
  const choice=choices.find(c=>c.id===selected)!;
  function update(delta:Partial<Choice>, id=selected) {
    setChoices(prev=>prev.map(c=>c.id===id?{...c,...delta}:c));
  }
  function toggle(c:Choice) {
    const preferred=c.source==='volume' || c.unit!=='price' ? 'volume':'price';
    update({place:c.place && c.place!=='off'?'off':c.preferred??preferred},c.id);
  }
  return {history,columns,plots,style,setStyle,display:data?.displayCandles,error:current?.error,
    retry:()=>setResponse(undefined),open:(id:string)=>{setSelected(id);setInspect(true);},
    inspect,setInspect,choice,choices,toggle,update};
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
      const shown=!!c.place && c.place!=='off';
      const available=readings.some(col=>col.values.some(v=>v!=null));
      const detail=expanded===c.id;
      const summary=[c.id==='macd'?'12 / 26 / 9':c.id==='vwap'?'Confirmed swing':c.length,
        c.multiplier?'× '+c.multiplier:'', c.source==='volume'?'Volume input':'',
        shown?(c.place==='price'?'Price':'Volume'):'',columns.length&&!available?'Insufficient history':''].filter(Boolean).join(' · ');
      return <div key={c.id} className="wb-result" role="group" aria-label={c.label}>
        <div className="wb-model-row" style={{gridTemplateColumns:'24px 24px minmax(0,1fr) 24px 24px'}}>
          <label className="wb-icon wb-selected">
            <input type="checkbox" aria-label={'Show '+c.label} checked={shown}
              disabled={!shown && !!columns.length && !available} onChange={()=>sheet.toggle(c)}/>
          </label>
          <span className="wb-icon wb-model-color" aria-hidden="true"><span style={{background:colorFor(c)}}/></span>
          <strong className="wb-model-name" title={c.label+' '+summary}>{c.label}<small>{summary}</small></strong>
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

export function IndicatorInspector({sheet}:{sheet:Sheet}) {
  const {choice:c,update}=sheet;
  return <RightGlassDrawer isOpen={sheet.inspect} title="Chart settings" compact movable defaultWidth={282} minWidth={250}
    maxWidth={400} top={8} bottom={8} collapsedLabel={null} openAriaLabel="Chart settings"
    onOpen={()=>sheet.setInspect(true)} onClose={()=>sheet.setInspect(false)}>
    {sheet.inspect && <div className="knowledge-authority-controls" style={{display:'grid',gap:10,padding:12,fontSize:12}}>
      <label>Chart type <select aria-label="Chart type" value={sheet.style} onChange={e=>sheet.setStyle(e.target.value as ChartType)}>
        <option value="standard">Standard candles</option><option value="hollow">Hollow candles</option>
        <option value="heikin">Heikin Ashi · averaged</option><option value="bars">OHLC bars</option><option value="line">Line</option>
      </select></label>
      <label>Indicator <select aria-label="Indicator" value={c.id} onChange={e=>sheet.open(e.target.value)}>
        {defaults.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label>Show on <select aria-label="Show on" value={c.place||'off'} onChange={e=>{
        const place=e.target.value as Place;
        update(place==='off'?{place}:{place,preferred:place});
      }}>
        <option value="off">Off</option><option value="price">Price</option><option value="volume">Volume</option>
      </select></label>
      {c.volume && <label>Input <select aria-label="Indicator input" value={c.source||'price'}
        onChange={e=>update({source:e.target.value as 'price'|'volume'})}>
        <option value="price">Price</option><option value="volume">Volume</option></select></label>}
      {c.length && <label>Period <input type="number" min={2} max={120} key={c.id+c.length}
        defaultValue={c.length} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur();}}
        onBlur={e=>{if(e.target.value && e.target.validity.valid)update({length:e.target.valueAsNumber});else e.target.value=String(c.length);}}/></label>}
      {c.multiplier && <label>Multiplier <input type="number" min={.1} max={10} step={.1} key={c.id+'factor'+c.multiplier}
        defaultValue={c.multiplier} onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur();}}
        onBlur={e=>{if(e.target.value && e.target.validity.valid)update({multiplier:e.target.valueAsNumber});else e.target.value=String(c.multiplier);}}/></label>}
      <label>Color <input type="color" value={colorFor(c)} onChange={e=>update({color:e.target.value})}/></label>
      <label>Line width <select aria-label="Line width" value={c.width??2} onChange={e=>update({width:Number(e.target.value) as 1|2|3})}>
        {[1,2,3].map(w=><option key={w} value={w}>{w} px</option>)}</select></label>
      {sheet.error && <span role="alert">{sheet.error} <button type="button" onClick={sheet.retry}>Retry</button></span>}
    </div>}
  </RightGlassDrawer>;
}
