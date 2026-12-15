/**
 * Entity: Trading
 * Relationship: Shares one study-scoped receipt selection between ticker, bot and individual spreadsheet controls and the Parametric landscape.
 */
import {useEffect, useMemo, useRef, useState, type ReactNode, type RefObject} from 'react';
import type {Playback,Timeline} from './useNativeTrials';

export type Point = { id:string; bot:string; mode:string } & Record<string,string|number|boolean|null>;
const labels:Record<string,string>={ticker:'Ticker',bot:'Strategy',mode:'Configuration'};
const widths:Record<string,number>={ticker:78,bot:192,mode:160,pnl:122,drawdown:144,dollar_drawdown:142,peak_commitment:198,trades:100};
const bars=['pnl','drawdown','dollar_drawdown'];
const text=(r:Point,k:string)=>k==='bot'?String(r.botLabel??r.bot.replace('/long','').replaceAll('_',' ')):
  k==='mode'?(r.strategyFamily&&r.strategyFamily!==r.policyLabel?r.strategyFamily+' · ':'')+String(r.policyLabel??r.mode.replaceAll('_',' ')):String(r.ticker??'');

type Ranges=Record<string,{min:string;max:string}>;
function savedCandidates(key:string):Set<string>|undefined{
  try{
    const saved=localStorage.getItem(key);
    if(saved==null)return undefined;
    const ids=JSON.parse(saved);
    if(Array.isArray(ids))return new Set(ids.filter(id=>typeof id==='string'));
  }catch{/* An unavailable browser store leaves the study at its default. */}
  return undefined;
}

const emptyDates={from:'',to:''};
export const periodLabels:Record<string,string>={period_net:'Period net P&L ($)',profit_percentile:'Profit percentile'};
export function periodRanks(rows:Point[],timeline:Timeline,dates:typeof emptyDates){
  const byBot=new Set(rows.map(r=>r.bot)).size>1;
  const group=(row:Point)=>byBot?row.bot:String(row.ticker);
  const totals=new Map<string,number>();
  const net=rows.map(row=>{
    const exits=timeline[row.id]?.filter(e=>(!dates.from||e.session>=dates.from)&&(!dates.to||e.session<=dates.to));
    if(!exits?.length)return null;
    const amount=exits.reduce((sum,e)=>sum+e.profit,0);
    totals.set(group(row),(totals.get(group(row))??0)+amount);
    return amount;
  });
  const ordered=[...totals.values()].sort((a,b)=>a-b);
  const rank=new Map(ordered.map((n,i)=>[n,ordered.length===1?100:100*i/(ordered.length-1)]));
  return rows.map((row,i)=>({...row,period_net:net[i],
    profit_percentile:net[i]==null?null:rank.get(totals.get(group(row))!)??null}));
}

type GroupKey='ticker'|'bot';
type SelectionTab=GroupKey|'backtests';

export function useCandidates(scope:string,rows:Point[],percentages:Set<string>,timeline?:Timeline,playback?:Playback,population:Point[]=rows){
  const [drafts,setDrafts]=useState<Record<string,Set<string>>>({});
  const [limits,setLimits]=useState<Ranges>({});
  const [only,setOnly]=useState(false);
  const [notice,setNotice]=useState('');
  const [localDates,setLocalDates]=useState(emptyDates);
  const [tab,setTab]=useState<SelectionTab>('backtests');
  const [search,setSearch]=useState('');
  function switchTab(next:SelectionTab){
    setTab(next);setSearch('');setOnly(false);
  }
  const through=playback?.through??'';
  const useClock=!!playback?.calendar.length;
  const dates=useMemo(()=>useClock?{from:playback!.from,to:through}:localDates,[useClock,playback?.from,through,localDates]);
  function setDates(next:typeof emptyDates){
    if(useClock)playback!.range(next.from,next.to);
    else setLocalDates(next);
  }
  const hasDates=!!timeline&&Object.keys(timeline).length>0;
  const interval=useMemo(()=>through?{from:dates.from,to:!dates.to||through<dates.to?through:dates.to}:dates,[through,dates]);
  const id=scope+'-candidates';
  // No saved group means the whole study. An explicitly empty group stays empty.
  const saved=useMemo(()=>savedCandidates(id),[id]);
  const all=useMemo(()=>new Set(population.map(row=>row.id)),[population]);
  const selected=drafts[id]??saved??all;
  const included=useMemo(()=>population.filter(row=>selected.has(row.id)),[population,selected]);
  useEffect(()=>{setLimits({});setLocalDates(emptyDates);switchTab('backtests');setNotice('');},[id]);
  // Narrow one dimension against the other, using only enabled receipt IDs.
  // Filtering and sorting never write the selection. An empty group can start
  // again from any available ticker, bot or individual receipt.
  const scopeRows=useMemo(()=>{
    const other=tab==='bot'?'ticker':'bot';
    const peers=tab==='backtests'?null:new Set(included.map(row=>row[other]));
    const needle=search.trim().toLowerCase();
    return rows.filter(row=>{
      if(peers?.size&&!peers.has(row[other]))return false;
      if(!needle)return true;
      const label=tab==='backtests'?text(row,'ticker')+' '+text(row,'bot'):text(row,tab);
      return label.toLowerCase().includes(needle);
    });
  },[tab,included,rows,search]);
  const ranked=useMemo<Point[]>(()=>hasDates?periodRanks(scopeRows,timeline!,interval):scopeRows,
    [hasDates,scopeRows,timeline,interval]);
  const matching=useMemo(()=>{
    const rules=Object.entries(limits).filter(([key,v])=>(v.min!==''||v.max!=='')&&
      (!through||['period_net','profit_percentile','realized_pnl','gross_wins','gross_losses','cumulative_capital','peak_commitment','fees','trades','peak_efficiency'].includes(key)));
    const subset=hasDates&&!useClock&&(dates.from||dates.to)?ranked.filter(row=>row.period_net!=null):ranked;
    if(!rules.length)return subset;
    return subset.filter(row=>rules.every(([metric,bounds])=>{
      const v=row[metric];
      if(typeof v!=='number'||!Number.isFinite(v))return false;
      const factor=percentages.has(metric)?100:1;
      return (bounds.min===''||v>=Number(bounds.min)/factor)&&(bounds.max===''||v<=Number(bounds.max)/factor);
    }));
  },[through,useClock,ranked,limits,percentages,dates,hasDates]);
  const visible=useMemo(()=>only?matching.filter(row=>selected.has(row.id)):matching,[only,matching,selected]);
  function update(ids:Iterable<string>,checked:boolean){
    const keys=Array.from(ids);
    setDrafts(prev=>{
      const next=new Set(prev[id]??selected);
      for(const key of keys)if(checked)next.add(key);else next.delete(key);
      return {...prev,[id]:next};
    });
    setNotice('');
  }
  function replace(ids:Iterable<string>){
    const next=new Set(ids);
    setDrafts(prev=>({...prev,[id]:next}));setNotice('');
  }
  function save(){
    try{
      localStorage.setItem(id,JSON.stringify([...selected]));
      setNotice('Saved in this browser');
    }catch{setNotice('Selection could not be saved');}
  }
  return {tab,switchTab,search,setSearch,hasDates,dates,setDates,limits,setLimits,only,setOnly,matching,visible,selected,included,all,update,replace,save,notice};
}
type Candidates=ReturnType<typeof useCandidates>;

function receiptGroups(rows:Point[],key:GroupKey){
  const groups=new Map<string,{value:string;name:string;ids:string[]}>();
  for(const row of rows){
    const value=String(row[key]);
    let group=groups.get(value);
    if(!group){
      group={value,name:text(row,key),ids:[]};
      groups.set(value,group);
    }
    group.ids.push(row.id);
  }
  return [...groups.values()].sort((a,b)=>a.name.localeCompare(b.name));
}

function SelectionBox({state,ids,label}:{state:Candidates;ids:string[];label:string}){
  const all=ids.length>0&&ids.every(id=>state.selected.has(id));
  const some=!all&&ids.some(id=>state.selected.has(id));
  return <input type="checkbox" aria-label={label} checked={all} disabled={!ids.length}
    ref={el=>{if(el)el.indeterminate=some;}}
    onChange={e=>state.update(ids,e.currentTarget.checked)}/>;
}

export function CandidateTools({state,metrics,label,clearHighlight,children}:{
  state:Candidates;metrics:string[];label:(key:string)=>string;clearHighlight:()=>void;children:ReactNode;
}){
  const {limits,setLimits,matching,only,tab}=state;
  const active=Object.values(limits).filter(b=>b.min!==''||b.max!=='').length;
  const selected=state.included.length;
  return <>
    <div className="receipt-tabs" role="tablist" aria-label="Select backtests by">
      {(['ticker','bot','backtests'] as const).map(key=>
        <button key={key} type="button" role="tab" aria-selected={tab===key}
          onClick={()=>state.switchTab(key)}>{key==='ticker'?'Tickers':key==='bot'?'Bots':'Backtests'}</button>)}
    </div>
    <input type="search" className="receipt-search" aria-label="Search results" value={state.search}
      placeholder={tab==='ticker'?'Find ticker':tab==='bot'?'Find bot':'Ticker or bot'}
      onChange={e=>state.setSearch(e.target.value)}/>
    {children}
    <details className="lab-criteria">
      <summary>Criteria{active?' ('+active+')':''}</summary>
      <div>
        <button type="button" onClick={()=>{clearHighlight();setLimits({});state.setDates(emptyDates);}}>Clear criteria</button>
        {state.hasDates&&<div className="criterion-dates">
          {(['from','to'] as const).map(k=><label key={k}>{k==='from'?'From':'Through'}
            <input type="date" aria-label={'Profit period '+k} value={state.dates[k]} onChange={event=>{
              clearHighlight();state.setDates({...state.dates,[k]:event.target.value});
            }}/></label>)}
          <small>Percentile ranks bots by realized net P&amp;L across filtered tickers. With one bot, it ranks tickers.</small>
        </div>}
        <div className="criterion"><strong>Metric</strong><span>Min</span><span>Max</span></div>
        {metrics.map(k=>{
          const b=limits[k]??{min:'',max:''};
          return <div className="criterion" key={k}><span>{label(k)}</span>
            {(['min','max'] as const).map(end=><input key={end} type="number" step="any" aria-label={label(k)+' '+end}
              value={b[end]} onChange={e=>{clearHighlight();setLimits({...limits,[k]:{...b,[end]:e.target.value}});}}/>)}
          </div>;
        })}
      </div>
    </details>
    {matching.length>0&&matching.length<state.all.size&&
      <button type="button" title="Use only the matching backtests" onClick={()=>state.replace(matching.map(row=>row.id))}>Select all matching</button>}
    <button type="button" disabled={!state.all.size} onClick={()=>state.replace(selected?[]:state.all)}>
      {selected?'Deselect all':'Select all'}
    </button>
    <button type="button" aria-pressed={only} title={only?'Show all rows':'Show only the backtests on the graph'}
      onClick={()=>state.setOnly(!only)}>{selected.toLocaleString('en-US')} on graph</button>
    <button type="button" title="Save research candidates in this browser" onClick={state.save}>Save selection</button>
    {state.notice&&<small role="status">{state.notice}</small>}
  </>;
}

function GroupSheet({state,by}:{state:Candidates;by:GroupKey}){
  const groups=receiptGroups(state.matching,by);
  const title=by==='ticker'?'Ticker':'Bot';
  return <table className="options-table group-sheet" aria-label={title+' selection'}>
    <thead><tr>
      <th scope="col"><SelectionBox state={state} ids={state.matching.map(r=>r.id)} label={'Toggle matching '+title.toLowerCase()+'s'}/>{title}</th>
      <th scope="col">Selected</th>
      <th scope="col" aria-label="Isolate group"/>
    </tr></thead>
    <tbody>{groups.map(({value,name,ids})=>{
      const enabled=ids.filter(id=>state.selected.has(id)).length;
      if(state.only&&!enabled)return null;
      return <tr key={value}>
        <td><label><SelectionBox state={state} ids={ids} label={'Select '+title.toLowerCase()+' '+name}/>{name}</label></td>
        <td>{enabled} / {ids.length}</td>
        <td><button type="button" aria-label={'Only '+name} title={'Show only '+name}
          onClick={()=>state.replace(ids)}>Only</button></td>
      </tr>;
    })}</tbody>
  </table>;
}

export function QuantResultsSheet({sheet,rows,metrics,metricName,displayValue,priority,selectionFirst,onSort,onOpen,onHighlight,candidates}:{
  sheet:RefObject<HTMLDivElement|null>;rows:Point[];metrics:string[];
  candidates?:Candidates;
  metricName:(key:string)=>string;displayValue:(key:string,value:unknown)=>string;
  priority:(row:Point)=>number;selectionFirst:boolean;onSort:(key:string,ascending:boolean)=>void;onOpen:(id:string)=>void;onHighlight:(id:string)=>void;
}){
  const [sort,setSort]=useState({key:'pnl',ascending:false});
  const [sizes,resize]=useState<Record<string,number>>({});
  const drag=useRef<{key:string;x:number;start:number}|null>(null);
  const size=(key:string)=>sizes[key]??(key==='ticker'&&candidates?102:widths[key]??148);
  useEffect(()=>{
    if(candidates?.hasDates)setSort({key:'period_net',ascending:false});
  },[candidates?.hasDates,candidates?.dates]);
  const priorityColumns=candidates?.hasDates?['period_net','profit_percentile',...bars]:bars;
  const columns=['ticker','bot',...priorityColumns.filter(k=>metrics.includes(k)),'mode',...metrics.filter(k=>!priorityColumns.includes(k))];
  const maximum=Object.fromEntries(bars.map(key=>[key,rows.reduce((v,r)=>Math.max(v,Number.isFinite(r[key])?Math.abs(Number(r[key])):0),0)]));
  const ordered=[...rows].sort((a,b)=>{
    if(selectionFirst&&priority(a)!==priority(b))return priority(b)-priority(a);
    const {key,ascending}=sort;
    const direction=ascending?1:-1;
    if(labels[key])return direction*text(a,key).localeCompare(text(b,key),undefined,{numeric:true})||a.id.localeCompare(b.id);
    const l=a[key],r=b[key];
    if(Number.isFinite(l)&&Number.isFinite(r))return direction*(Number(l)-Number(r))||a.id.localeCompare(b.id);
    return Number(Number.isFinite(r))-Number(Number.isFinite(l))||a.id.localeCompare(b.id);
  });
  // Bound the rendered table work while keeping the entire studied population sortable.
  const [windowTop,setWindowTop]=useState(0);
  const count=candidates?90:ordered.length;
  const first=Math.min(windowTop,Math.max(ordered.length-count,0));
  const spacer=(n:number)=>n>0?<tr aria-hidden="true"><td className="sheet-space" colSpan={columns.length} style={{height:34*n}}/></tr>:null;
  function changeWidth(key:string,value:number){
    resize(prev=>({...prev,[key]:Math.max(64,Math.min(520,Math.round(value)))}));
  }
  useEffect(()=>{
    setWindowTop(0);
    if(sheet.current)sheet.current.scrollTop=0;
  },[sheet,candidates?.tab,candidates?.search]);
  if(candidates&&candidates.tab!=='backtests')return <div ref={sheet} className="options-table-wrap lab-results" tabIndex={0} role="region" aria-label="Scrollable results">
    <GroupSheet state={candidates} by={candidates.tab}/>
  </div>;
  return <div ref={sheet} onScroll={e=>setWindowTop(Math.max(0,Math.floor(e.currentTarget.scrollTop/34)-12))} tabIndex={0} role="region" aria-label="Scrollable results" className="options-table-wrap lab-results">
    <table aria-rowcount={ordered.length+1} className="options-table" aria-label="Configurations" style={{width:columns.reduce((sum,k)=>sum+size(k),0)}}>
      <colgroup>{columns.map(k=><col key={k} style={{width:size(k)}}/>)}</colgroup>
      <thead><tr>{columns.map(key=>{
        const label=labels[key]??metricName(key);
        return <th key={key} scope="col" style={key==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[key]} aria-sort={sort.key===key?(sort.ascending?'ascending':'descending'):'none'}>
          {key==='ticker'&&candidates&&<SelectionBox state={candidates} ids={rows.map(r=>r.id)} label="Select visible rows"/>}
          <button type="button" title={label} onClick={()=>{
            const ascending=sort.key===key?!sort.ascending:!!labels[key];
            onSort(key,ascending);
            setSort({key,ascending});
            if(sheet.current)sheet.current.scrollTop=0;
          }}>{label}</button>
          <span className="lab-column-edge" role="separator" tabIndex={0} aria-label={'Resize '+label} aria-orientation="vertical"
            aria-valuenow={size(key)} aria-valuemin={64} aria-valuemax={520}
            onPointerDown={e=>{e.preventDefault();drag.current={key,x:e.clientX,start:size(key)};e.currentTarget.setPointerCapture(e.pointerId);}}
            onPointerMove={e=>{const d=drag.current;if(d?.key===key)changeWidth(key,d.start+e.clientX-d.x);}}
            onLostPointerCapture={()=>{drag.current=null;}}
            onDoubleClick={()=>changeWidth(key,widths[key]??148)}
            onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();changeWidth(key,size(key)+(e.key==='ArrowRight'?10:-10));}}}/>
        </th>;
      })}</tr></thead>
      <tbody>{spacer(first)}{ordered.slice(first,first+count).map((r,i)=><tr aria-rowindex={first+i+2} key={r.id} data-receipt={r.id} aria-selected={priority(r)>0}
        onClick={e=>{const s=window.getSelection();if(!s||s.isCollapsed||!e.currentTarget.contains(s.anchorNode))onOpen(r.id);}}>
        {columns.map(k=>{
          const value=labels[k]?text(r,k):displayValue(k,r[k]);
          const amount=Number(r[k]);
          return <td key={k} title={value} style={k==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[k]}>
            {maximum[k]>0&&Number.isFinite(amount)&&amount!==0&&<i aria-hidden="true" className="lab-value-bar"
              data-tone={k!=='pnl'?'risk':amount<0?'loss':'profit'} style={{width:100*Math.abs(amount)/maximum[k]+'%'}}/>}
            {k==='ticker'?<>{candidates&&<input type="checkbox" aria-label={'Select '+value+' '+text(r,'bot')+' '+r.id}
              checked={candidates.selected.has(r.id)} onClick={event=>event.stopPropagation()}
              onChange={event=>candidates.update([r.id],event.target.checked)}/>}<button type="button" title={'Highlight '+text(r,'bot')+' on chart'}
              aria-label={'Highlight '+value+' '+text(r,'bot')} aria-pressed={priority(r)>0}
              onClick={event=>{event.stopPropagation();onHighlight(r.id);}}>{value}</button></>
              :k==='bot'?<button type="button">{value}</button>:<span>{value}</span>}
          </td>;
        })}
      </tr>)}{spacer(ordered.length-first-count)}</tbody>
    </table>
  </div>;
}
