// Entity: Trading
// Relationship: Presents selectable chart readings, Market Memory and optional observed strike concentrations in the Inspector.
import { useEffect, useMemo, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import { macdCrossovers, type ForecastBar, type Forecast } from './KronosForecastPanel';
import type { ChartContext, MarketEvidence, PriceIndicatorPoint } from './ChartIndicators';

type Place = 'off'|'price'|'volume';
export type ChartType = 'standard'|'hollow'|'heikin'|'bars'|'line';
type Choice = {id:string; label:string; length?:number; multiplier?:number; volume?:boolean;
  field?:keyof PriceIndicatorPoint; unit?:Place; place?:Place; color?:string; colors?:Record<string,string>; width?:1|2|3};
type Values = (number|null)[];
type Result = { points:PriceIndicatorPoint[]; displayCandles?:ForecastBar[];
  projected?:({timestamp:string}&Record<'upper'|'middle'|'lower'|'rsi',number[]>)[];
  lines:{id:string;name:string;source?:string;values:Values}[] };
export type ChartColumn = { times:string[]; values:Values; pane:1|0; scale:string; color:string; width:1|2|3; projected?:boolean };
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
  {id:'trendRange',label:'MACD / VWAP range',field:'bollingerMacdMeanPrice',unit:'price',color:'#9fb7c9',width:1},
];
// The original price study used these six rails fields together. The oscillator
// drives the event badges and never goes on the dollar scale.
const rangeFields=[
  ['ema9','EMA 9','#e6c568',2],['bollingerMacdMeanPrice','Bollinger / MACD','#9fb7c9',1],
  ['vwap','Anchored VWAP','#54e1ca',3],['bollingerUpper','Upper band','#8db5d0',1],
  ['bollingerMiddle','Middle band','#7199b6',1],['bollingerLower','Lower band','#8db5d0',1],
] as const;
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
    case 'trendRange': case 'bollingerWidthChange': case 'bollingerMacdMeanPrice': return 'Uses the original price study.';
    default: return 'Requires price highs, lows and closes.';
  }
}
const number = new Intl.NumberFormat('en-US',{ maximumFractionDigits:4 });
const date = new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',year:'numeric',month:'short',day:'numeric',
  hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const palette = ['#e6c568','#c19aed','#efac63','#65b9e8','#54e1ca','#ef9950'];
const colorFor = (c:Choice) => c.color || palette[defaults.findIndex(x=>x.id===c.id)%palette.length];
function lineColors(c:Choice):[string,string][] {
  if(c.id==='trendRange')return rangeFields.map(([field,name,tint])=>[name,
    field==='bollingerMacdMeanPrice'?colorFor(c):tint]);
  if(c.id==='macd'||c.id==='macdSignals')return [['MACD',c.id==='macdSignals'?'#efac63':colorFor(c)],['Signal','#65b9e8']];
  if(c.id==='bands'||c.id==='donchian')return [['High',colorFor(c)],['Low',colorFor(c)]];
  if(c.id==='stoch')return [['%K',colorFor(c)],['%D',colorFor(c)]];
  return [['Color',colorFor(c)]];
}

// Keep native and share-volume readings separate. Switching an already-loaded
// segment needs no network request or signal-generation step.
function useReadings(scope:string, history:ForecastBar[], choices:Choice[], volume:boolean, heikinAshi:boolean,paths?:Forecast['samplePaths']) {
  const [response,setResponse]=useState<{key:string;data?:Result;error?:string}>();
  const key=useMemo(()=>history.length ? JSON.stringify({...Object.fromEntries(new URLSearchParams(scope)),
    heikinAshi,history,paths:choices.some(c=>c.place==='price'&&['bands','rsi'].includes(c.id))?paths:undefined,lines:choices.filter(c=>volume ? c.volume : !c.field)
      .map(c=>({id:c.id,length:c.length,multiplier:c.multiplier,source:volume?'volume':'price'}))})
    : '',[scope,history,choices,volume,heikinAshi,paths]);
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

export function useIndicatorSheet(scope:string, bars:ForecastBar[], enabled:boolean, open:boolean,forecast?:Forecast,
  strategy?:Record<string,unknown>, engine?:string) {
  const [preferences,setChoices]=useState<Choice[]>(()=>new URLSearchParams(window.location.search).get('optionsDemo')==='reversion'?
    defaults.map(c=>['bands','rsi'].includes(c.id)?{...c,place:'price'}:c):defaults);
  const choices=useMemo(()=>{
    if(!strategy&&!engine)return preferences;
    const payload=strategy??{};
    const settings=(payload.settings??payload) as Record<string,unknown>;
    const ruleSet=settings.strategy as {entry?:{rules?:{indicator:string;length?:number;level?:number}[]};
      exit?:{rules?:{indicator:string;length?:number;level?:number}[]};indicators?:{indicator:string;length?:number;level?:number}[]}|undefined;
    const rules=[...ruleSet?.entry?.rules??[],...ruleSet?.exit?.rules??[],...ruleSet?.indicators??[]];
    const aliases:Record<string,string>={bollinger_middle:'bands',bollinger_width:'bands',anchored_vwap:'vwap',
      macd_histogram:'macd',atr_stop:'atr'};
    const name=String(payload.engine??payload.bot??engine??'').split('/')[0];
    return preferences.map(choice=>{
      const rule=rules.find(item=>(aliases[item.indicator]??item.indicator)===choice.id);
      const nativeLength=choice.id==='donchian'&&['frogtrader','channel_20_10'].includes(name)?settings.donchianEntryLength:
        choice.id==='supertrend'&&name==='supertrend_long'?settings.trendLength:undefined;
      if(!rule&&typeof nativeLength!=='number')return {...choice,place:'off' as const};
      return {...choice,place:choice.place??'price',length:rule?.length??(typeof nativeLength==='number'?nativeLength:choice.length),
        multiplier:choice.id==='bands'?rule?.level??choice.multiplier:
          choice.id==='supertrend'&&typeof settings.trendMultiplier==='number'?settings.trendMultiplier:choice.multiplier};
    });
  },[preferences,strategy,engine]);
  const [selected,setSelected]=useState('ema');
  const [inspect,setInspect]=useState(false);
  const [style,setStyle]=useState<ChartType>('standard');
  const active = enabled && (open || style==='heikin' || choices.some(c=>c.place && c.place!=='off'));
  const history=useMemo(()=>active ? bars.slice(-2000).map(({timestamp,availableAfter,open,high,low,close,volume})=>
    ({timestamp,availableAfter,open,high,low,close,volume})) : [],[active,bars]);
  const first=forecast?.samplePaths?.[0]?.points[0]?.timestamp;
  const causal=useMemo(()=>first?history.filter(b=>Date.parse(b.timestamp)<Date.parse(first)):history,[history,first]);
  const placedPrice=useMemo(()=>open?choices:choices.filter(c=>c.place==='price'),[choices,open]);
  const placedVolume=useMemo(()=>choices.filter(c=>c.volume&&c.place==='volume'),[choices]);
  const price=useReadings(scope,placedPrice.length||style==='heikin'?causal:[],placedPrice,false,style==='heikin',forecast?.samplePaths);
  const volume=useReadings(scope,placedVolume.length?history:[],placedVolume,true,false);
  const columns=useMemo(()=>choices.flatMap(c=>{
    const fromVolume=c.volume && c.place==='volume';
    const data=fromVolume ? volume.data : price.data;
    if(!data)return [];
    if(c.id==='trendRange')return rangeFields.map(([field,label],index)=>({
      choice:c,label,index,values:data.points.map(p=>p[field]??null)}));
    const series=(c.id==='macd'||c.id==='macdSignals') && !fromVolume ? [data.points.map(p=>p.macd),data.points.map(p=>p.macdSignal)] :
      c.field && !fromVolume ? [data.points.map(p=>p[c.field!] as number|null)] :
      data.lines.filter(line=>line.id===c.id).map(line=>line.values);
    return series.map((values,i)=>({choice:c,values,index:i,label:c.label+
      (series.length>1 ? (c.id==='macd'||c.id==='macdSignals'?['',' signal']:c.id==='stoch' ? [' %K',' %D'] : [' high',' low'])[i] : '')+
      (c.length?' '+c.length:'')+(fromVolume?' · Vol':'')}));
  }),[choices,price.data,volume.data]);
  const plots=useMemo(()=>{
    const times=history.map(b=>b.timestamp);
    const lines:ChartColumn[]=[];
    for(const {choice:c,values,index} of columns){
      if(!c.place || c.place==='off' || !values.some(x=>x!=null))continue;
      const pane=c.place==='volume'?1:0;
      const scale=c.unit ? (pane?'left':'right') : c.id==='macdSignals'?'study-macd':'study-'+c.id;
      const part=c.id==='trendRange'?rangeFields[index]:undefined;
      if((part||c.id==='macdSignals')&&lines.some(line=>line.pane===pane&&line.scale===scale&&line.values.length===values.length&&
        values.every((v,i)=>v===line.values[i])))continue;
      const fixed=part&&part[0]!=='bollingerMacdMeanPrice'?part:undefined;
      const [name,tint]=lineColors(c)[index]??['Color',colorFor(c)];
      if(c.id==='bands'&&index===0&&pane===0&&values.length>=(c.length??20)){
        const lower=columns.find(item=>item.choice===c&&item.index===1)?.values;
        if(lower)lines.push({times,pane,scale,color:'#86bdab',width:1,
          values:values.map((v,i)=>v==null||lower[i]==null?null:(v+lower[i]!)/2)});
      }
      lines.push({times,values,pane,scale,color:c.colors?.[name]??tint,
        width:fixed?.[3]??c.width??2});
      const projected=price.data?.projected;
      if(projected?.length&&pane===0&&(c.id==='bands'||c.id==='rsi')){
        const fields=c.id==='rsi'?['rsi'] as const:index===0?['upper','middle'] as const:['lower'] as const;
        for(const field of fields)for(const q of [0,1,2]){
          const color=c.colors?.[name]??tint;
          lines.push({times:projected.map(p=>p.timestamp),values:projected.map(p=>p[field][q]),pane,scale,
            color:/^#[0-9a-f]{6}$/i.test(color)?color+(q===1?'bb':'44'):color,width:1,projected:true});
        }
      }
    }
    return lines;
  },[columns,history,price.data]);
  const signalChoice=choices.find(c=>c.id==='macdSignals')!;
  const combined=choices.find(c=>c.id==='trendRange'&&c.place==='price');
  const macdSignals=useMemo(()=>(signalChoice.place==='price'||combined) && price.data
    ? {points:price.data.points,color:signalChoice.place==='price'?colorFor(signalChoice):combined?.colors?.Markers} : undefined,[signalChoice,combined,price.data]);
  const events=useMemo(()=>new Map(macdCrossovers(price.data?.points??[],
    new Map(history.map(b=>[Date.parse(b.timestamp)/1000,b]))).map(s=>[Number(s.time),s.text])),[history,price.data]);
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
  return {history,columns,plots,macdSignals,events,style,setStyle,display:price.data?.displayCandles,error:price.error||volume.error,
    retry:()=>{if(price.error)price.retry();if(volume.error)volume.retry();},
    open:(id:string)=>{setSelected(id);setInspect(true);},inspect,setInspect,choice,choices,select,ready,update};
}
type Sheet = ReturnType<typeof useIndicatorSheet>;

export function IndicatorSheet({sheet,marketMemory}:{sheet:Sheet;
  marketMemory?:{enabled:boolean;setEnabled:(value:boolean)=>void;
    memory?:NonNullable<ChartContext['liquidity']>['marketMemory']}}) {
  const {history,columns,error}=sheet;
  const [filter,setFilter]=useState('');
  const [expanded,setExpanded]=useState('');
  const [limit,setLimit]=useState(60);
  const [sort,setSort]=useState<{key:'name'|'parameters'|'display';asc:boolean}>();
  const last=[...sheet.events].at(-1);
  const lastSignal=last?last[1]+' · '+date.format(new Date(last[0]*1000)):'No crossover in loaded history';
  const parameters=(c:Choice)=>c.id==='trendRange'?'EMA 9 · Bollinger 20 × 2 · MACD 12 / 26 / 9':
    c.id==='macd'||c.id==='macdSignals'?'12 / 26 / 9':c.id==='vwap'?'Confirmed swing':
    c.id==='bollingerMacdMeanPrice'?'20 × 2 · 12 / 26 / 9':[c.length,c.multiplier?'× '+c.multiplier:''].filter(Boolean).join(' ');
  const matches=sheet.choices.filter(c=>(c.label+' '+c.id).toLowerCase().includes(filter.toLowerCase().trim()));
  if(sort){
    const value=(c:Choice)=>sort.key==='name'?c.label:sort.key==='parameters'?parameters(c):c.place??'off';
    matches.sort((a,b)=>value(a).localeCompare(value(b),'en',{numeric:true})*(sort.asc?1:-1)||a.label.localeCompare(b.label));
  }
  return <>
    <header><input type="search" aria-label="Search indicators" placeholder="Search indicators"
      value={filter} onChange={event=>setFilter(event.target.value)}/></header>
    <div className="wb-model-sort" role="group" aria-label="Sort indicators">
      {([['name','Indicator'],['parameters','Parameters'],['display','Display']] as const).map(([key,label])=>
        <button key={key} type="button" aria-pressed={sort?.key===key}
          onClick={()=>setSort({key,asc:sort?.key===key?!sort.asc:key!=='display'})}>
          {label}{sort?.key===key?(sort.asc?' ▴':' ▾'):''}</button>)}
    </div>
    {marketMemory&&<div className="wb-result" role="group" aria-label="Market Memory">
      <div className="wb-model-row wb-indicator-row wb-market-memory-row">
        <strong className="wb-model-name">Market Memory<small>
          {marketMemory.memory?.higher?.timeframe?`Higher ${marketMemory.memory.higher.timeframe} · Lower ${marketMemory.memory.lower?.timeframe??'—'}`:'No saved market memory for this view'}
        </small></strong>
        <div className="wb-destination" role="group" aria-label="Market Memory display">
          <button type="button" aria-pressed={marketMemory.enabled}
            onClick={()=>marketMemory.setEnabled(!marketMemory.enabled)}>{marketMemory.enabled?'On':'Off'}</button>
        </div>
      </div>
    </div>}
    {error ? <p role="alert">{error} <button type="button" onClick={sheet.retry}>Retry</button></p>
      : !history.length ? <p role="status">Waiting for market candles…</p>
      : !columns.length ? <p role="status">Reading indicators…</p> : null}
    {!matches.length && <p role="status">No matching indicators</p>}
    {matches.map(c=>{
      const readings=columns.filter(col=>col.choice.id===c.id);
      const available=readings.some(col=>col.values.some(v=>v!=null));
      const detail=expanded===c.id;
      const signals=c.id==='macdSignals'||c.id==='trendRange';
      const summary=[parameters(c),signals&&available?lastSignal:'',
        columns.length&&!available?'Insufficient history':''].filter(Boolean).join(' · ');
      return <div key={c.id} className="wb-result" role="group" aria-label={c.label}>
        <div className="wb-model-row wb-indicator-row">
          <button type="button" className="wb-icon wb-model-color" title="Edit colors" aria-label={'Colors for '+c.label}
            onClick={()=>sheet.open(c.id)}><span style={{background:colorFor(c)}}/></button>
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
            <thead><tr><th scope="col">Time · ET</th>{signals&&<th scope="col">Signal</th>}{readings.map(col=><th key={col.label} scope="col">{col.label}</th>)}</tr></thead>
            <tbody>{history.slice(-limit).reverse().map((bar,n)=>{
              const i=history.length-1-n;
              return <tr key={bar.timestamp}><th scope="row" title={bar.timestamp}>{date.format(new Date(bar.timestamp))}</th>
                {signals&&<td>{sheet.events.get(Date.parse(bar.timestamp)/1000)??'—'}</td>}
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

export function IndicatorInspector({sheet,memory,gamma,embedded=false}:{sheet:Sheet;memory?:NonNullable<ChartContext['liquidity']>['marketMemory'];
  gamma?:{enabled:boolean;toggle:(value:boolean)=>void;options?:MarketEvidence['options']};embedded?:boolean}) {
  const {choice:c,update}=sheet;
  const body=<>
    <div className="knowledge-authority-controls" style={{display:'grid',gap:10,padding:12,fontSize:12}}>
      {gamma&&<section>
        <label><input type="checkbox" checked={gamma.enabled} onChange={e=>gamma.toggle(e.target.checked)}/> Gross gamma levels</label>
        {gamma.enabled&&<>
          <p>{gamma.options?.gammaMethod??gamma.options?.reason??'Waiting for current options evidence.'}</p>
          {gamma.options&&!gamma.options.gammaLevels?.length&&<p>No usable gamma observations.</p>}
          {gamma.options?.gammaLevels?.map(level=><details key={level.label+level.price}>
            <summary>{level.label} · {level.price} · ${Math.round(level.grossGammaUsdPer1pct!).toLocaleString()}/1%</summary>
            <p>{level.gammaCoverage} of {level.contributors?.length} contracts · {level.openInterest?.toLocaleString()} open</p>
            {level.contributors?.map(c=><p key={c.contract}>{c.expires} · Δ {c.delta?.toFixed(3)??'—'} · Γ {c.gamma?.toFixed(4)??'—'}
              {' '}· IV {c.impliedVolatility==null?'—':(100*c.impliedVolatility).toFixed(1)+'%'} · OI {c.openInterest} on {c.observedOn}</p>)}
          </details>)}
        </>}
      </section>}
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
      {lineColors(c).map(([name,tint],i)=>{
        const primary=c.id==='trendRange'?name==='Bollinger / MACD':c.id!=='macdSignals'&&i===0;
        return <label key={name}>{name}<input type="color" aria-label={name==='Color'?name:name+' color'}
          value={c.colors?.[name]??tint} onChange={e=>update(primary?{color:e.target.value}:{colors:{...c.colors,[name]:e.target.value}})}/></label>;
      })}
      {(c.id==='macdSignals'||c.id==='trendRange')&&<label>Buy/Sell<input type="color" aria-label="Buy/Sell color"
        value={c.id==='macdSignals'?colorFor(c):c.colors?.Markers??'#ff4bcd'} onChange={e=>update(c.id==='macdSignals'
          ?{color:e.target.value}:{colors:{...c.colors,Markers:e.target.value}})}/></label>}
      <label>{c.id==='trendRange'?'Average width':'Line width'} <select aria-label="Line width" value={c.width??2} onChange={e=>update({width:Number(e.target.value) as 1|2|3})}>
        {[1,2,3].map(w=><option key={w} value={w}>{w} px</option>)}</select></label>
      {c.id==='trendRange'&&<p>EMA 9, swing-anchored VWAP, three Bollinger lines and the Bollinger/MACD average. Buy and Sell mark confirmed MACD crosses.</p>}
      {(c.id==='trendRange'||c.id==='bollingerMacdMeanPrice')&&<p>The study averages the close’s distance from the 20-bar mean and the MACD histogram. Each is scaled by two standard deviations and limited to −1 through 1 before averaging and converting back to price.</p>}
      {sheet.error && <span role="alert">{sheet.error} <button type="button" onClick={sheet.retry}>Retry</button></span>}
    </div>
  </>;
  if(embedded)return body;
  return <RightGlassDrawer isOpen={sheet.inspect} title="Inspector" compact storageKey="quant.inspector" defaultWidth={282} minWidth={250}
    maxWidth={400} top={8} bottom={8} collapsedLabel={null} openAriaLabel="Open Inspector"
    onOpen={()=>sheet.setInspect(true)} onClose={()=>sheet.setInspect(false)}>{body}</RightGlassDrawer>;
}
