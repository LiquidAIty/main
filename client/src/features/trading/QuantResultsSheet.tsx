/**
 * Entity: Trading
 * Relationship: Shares study-scoped ticker, bot and receipt choices across expandable groups, the performance matrix and the Parametric landscape.
 */
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject} from 'react';
import type {Playback,Timeline} from './useNativeTrials';
import {palette,profitKeys,type useStudyPalette} from './QuantPalette';

export type Point = { id:string; bot:string; mode:string } & Record<string,string|number|boolean|null>;
const labels:Record<string,string>={ticker:'Ticker',bot:'Strategy',mode:'Configuration'};
const widths:Record<string,number>={ticker:76,bot:148,mode:112,pnl:98,drawdown:86,dollar_drawdown:92,
  peak_commitment:118,trades:74,period_net:112,profit_percentile:88,peak_efficiency:100};
const defaultWidth=100;
const bars=['pnl','drawdown','dollar_drawdown'];
const text=(r:Point,k:string)=>k==='bot'?String(r.botLabel??r.bot.replace('/long','').replaceAll('_',' ')):
  k==='mode'?(r.strategyFamily&&r.strategyFamily!==r.policyLabel?r.strategyFamily+' · ':'')+String(r.policyLabel??r.mode.replaceAll('_',' ')):String(r.ticker??'');

type Ranges=Record<string,{min:string;max:string}>;
type GroupKey='ticker'|'bot';
type SelectionTab=GroupKey|'backtests'|'matrix';
// A wildcard also covers results arriving after the user made a selection.
type Choice={all:boolean;ids:Set<string>};
type Selection=Record<GroupKey|'backtests',Choice>;
const choice=(ids:Iterable<string>=[],all=false):Choice=>({all,ids:new Set(ids)});
const everything=():Selection=>({ticker:choice([],true),bot:choice([],true),backtests:choice([],true)});
const matches=(set:Choice,value:string)=>set.all!==set.ids.has(value);
const eligible=(s:Selection,r:Point)=>matches(s.ticker,String(r.ticker))&&matches(s.bot,r.bot);
function toggle(set:Choice,ids:string[],enabled:boolean):Choice{
  const next=choice(set.ids,set.all);
  for(const id of ids)if(enabled===set.all)next.ids.delete(id);else next.ids.add(id);
  return next;
}

// Project an exact shortlist onto its two facets. Keep holes (including other
// configurations for the same pair) as receipt exceptions, never as extra rows.
function shortlist(ids:Set<string>,population:Point[]):Selection|null{
  if(!ids.size)return null;
  const hits=population.filter(r=>ids.has(r.id));
  const result:Selection={ticker:choice(hits.map(r=>String(r.ticker))),bot:choice(hits.map(r=>r.bot)),backtests:choice([],true)};
  for(const r of population)if(eligible(result,r)&&!ids.has(r.id))result.backtests.ids.add(r.id);
  return result;
}
function savedCandidates(key:string):Selection|Set<string>|null|undefined{
  try{
    const raw=localStorage.getItem(key);
    if(raw==null)return;
    const saved=JSON.parse(raw);
    if(Array.isArray(saved))return new Set(saved.filter(id=>typeof id==='string'));
    if(saved?.version!==2)return;
    if(saved.selection===null)return null;
    const result=everything();
    for(const field of ['ticker','bot','backtests'] as const){
      const entry=saved.selection[field];
      if(typeof entry?.all!=='boolean'||!Array.isArray(entry.ids)||!entry.ids.every((id:unknown)=>typeof id==='string'))return;
      result[field]=choice(entry.ids,entry.all);
    }
    return result;
  }catch{/* An unavailable browser store leaves the study at its default. */}
  return undefined;
}

const emptyDates={from:'',to:''};
export const periodLabels:Record<string,string>={period_net:'Period net P&L ($)',profit_percentile:'Profit percentile'};
export function periodRanks(rows:Point[],timeline:Timeline,dates:typeof emptyDates,include:(row:Point)=>boolean=()=>true){
  const byBot=new Set(rows.filter(include).map(r=>r.bot)).size>1;
  const group=(row:Point)=>byBot?row.bot:String(row.ticker);
  const totals=new Map<string,number>();
  const net=rows.map(row=>{
    const exits=timeline[row.id]?.filter(e=>(!dates.from||e.session>=dates.from)&&(!dates.to||e.session<=dates.to));
    if(!exits?.length)return null;
    const amount=exits.reduce((sum,e)=>sum+e.profit,0);
    if(include(row))totals.set(group(row),(totals.get(group(row))??0)+amount);
    return amount;
  });
  const ordered=[...totals.values()].sort((a,b)=>a-b);
  const rank=new Map(ordered.map((n,i)=>[n,ordered.length===1?100:100*i/(ordered.length-1)]));
  return rows.map((row,i)=>({...row,period_net:net[i],
    profit_percentile:!include(row)||net[i]==null?null:rank.get(totals.get(group(row))!)??null}));
}

export function useCandidates(scope:string,rows:Point[],percentages:Set<string>,timeline?:Timeline,playback?:Playback,population:Point[]=rows,single=false){
  const [drafts,setDrafts]=useState<Record<string,Selection|null>>({});
  const [limits,setLimits]=useState<Ranges>({});
  const [only,setOnly]=useState(false);
  const [notice,setNotice]=useState('');
  const [tab,setTab]=useState<SelectionTab>('backtests');
  const [search,setSearch]=useState('');
  function switchTab(next:SelectionTab){
    setTab(next);setSearch('');setOnly(false);
  }
  const through=playback?.through??'';
  const dates=useMemo(()=>playback?.calendar.length?{from:playback.from,to:through}:emptyDates,
    [playback?.calendar.length,playback?.from,through]);
  const hasDates=!!timeline&&Object.keys(timeline).length>0;
  const id=scope+'-candidates';
  const saved=useMemo(()=>savedCandidates(id),[id]);
  const initial=useMemo(()=>saved instanceof Set?shortlist(saved,population):
    saved===undefined?everything():saved,[saved,population]);
  // Explicitly clearing the whole study is distinct from an unconstrained facet.
  const selection=id in drafts?drafts[id]:initial;
  const included=useMemo(()=>selection?population.filter(r=>eligible(selection,r)&&matches(selection.backtests,r.id)):[],
    [population,selection]);
  const selected=useMemo(()=>new Set(included.map(r=>r.id)),[included]);
  useEffect(()=>{setLimits({});switchTab('backtests');setNotice('');},[id]);

  // Compute the same ranks before switching presentation or searching.
  const ranked=useMemo<Point[]>(()=>hasDates?periodRanks(rows,timeline!,dates,r=>!selection||eligible(selection,r)):rows,
    [hasDates,rows,timeline,dates,selection]);
  const pool=useMemo(()=>tab==='backtests'&&selection?ranked.filter(r=>eligible(selection,r)):ranked,[ranked,selection,tab]);
  const matching=useMemo(()=>{
    const needle=search.trim().toLowerCase();
    const rules=Object.entries(limits).filter(([key])=>
      !through||['period_net','profit_percentile','realized_pnl','gross_wins','gross_losses','cumulative_capital','peak_commitment','fees','trades','peak_efficiency'].includes(key));
    return pool.filter(row=>{
      if(needle){
        const label=tab==='ticker'||tab==='bot'?text(row,tab):text(row,'ticker')+' '+text(row,'bot');
        if(!label.toLowerCase().includes(needle))return false;
      }
      return rules.every(([metric,bounds])=>{
        const v=row[metric];
        if(typeof v!=='number'||!Number.isFinite(v))return false;
        const factor=percentages.has(metric)?100:1;
        return (bounds.min===''||v>=Number(bounds.min)/factor)&&(bounds.max===''||v<=Number(bounds.max)/factor);
      });
    });
  },[tab,through,pool,search,limits,percentages]);
  const visible=useMemo(()=>only?matching.filter(row=>selected.has(row.id)):matching,[only,matching,selected]);

  function change(edit:(current:Selection|null)=>Selection|null){
    setDrafts(prev=>({...prev,[id]:edit(id in prev?prev[id]:initial)}));
    setNotice('');
  }
  function update(ids:string[],checked:boolean){
    if(single){
      change(current=>({...(current??everything()),backtests:checked?choice(ids.slice(-1)):choice([])}));
      return;
    }
    change(current=>({...(current??everything()),backtests:toggle(current?.backtests??choice(),ids,checked)}));
  }
  function group(by:GroupKey,values:string[],checked:boolean,restore:string[]=[]){
    change(current=>{
      const s=current??everything();
      return {...s,[by]:toggle(current?.[by]??choice(),values,checked),
        backtests:checked&&restore.length?toggle(s.backtests,restore,true):s.backtests};
    });
  }
  function isolate(by:GroupKey,values:string[]){
    change(current=>({...(current??everything()),[by]:choice(values)}));
  }
  function selectMatching(){
    if(tab==='backtests'||tab==='matrix')change(()=>shortlist(new Set(matching.filter(r=>!selection||eligible(selection,r)).map(r=>r.id)),population));
    else isolate(tab,matching.map(r=>String(r[tab])));
  }
  function save(){
    try{
      const raw=JSON.stringify({version:2,selection},(_,v)=>v instanceof Set?[...v]:v);
      localStorage.setItem(id,raw);
      setNotice('Saved in this browser');
    }catch{setNotice('Selection could not be saved');}
  }
  function setLimit(key:string,bounds:Ranges[string]){
    setLimits(old=>{
      const next={...old};
      if(bounds.min===''&&bounds.max==='')delete next[key];else next[key]=bounds;
      return next;
    });
  }
  const filtered=matching.length<pool.length||rows.length<population.length;
  return {single,tab,switchTab,search,setSearch,hasDates,dates,limits,setLimit,clearLimits:()=>setLimits({}),
    only,setOnly,matching,ranked,visible,selected,included,selection,group,isolate,update,filtered,selectMatching,
    total:population.length,toggleAll:()=>change(()=>included.length?null:everything()),save,notice};
}
type Candidates=ReturnType<typeof useCandidates>;

function receiptGroups(rows:Point[],by:GroupKey,state:Candidates){
  const other=by==='ticker'?'bot':'ticker';
  const buckets=new Map<string,{value:string;name:string;items:Point[]}>();
  for(const row of rows){
    const value=String(row[by]);
    let group=buckets.get(value);
    if(!group){
      group={value,name:text(row,by),items:[]};
      buckets.set(value,group);
    }
    if(!state.selection||matches(state.selection[other],String(row[other])))group.items.push(row);
  }
  return [...buckets.values()].map(group=>{
    const ids=group.items.map(r=>r.id);
    const enabled=ids.filter(id=>state.selected.has(id)).length;
    const checked=!!state.selection&&matches(state.selection[by],group.value);
    return {...group,ids,enabled,checked,mixed:checked&&enabled<ids.length};
  });
}
type Group=ReturnType<typeof receiptGroups>[number];
function GroupBox({state,by,group}:{state:Candidates;by:GroupKey;group:Group}){
  return <SelectionBox label={'Select '+by+' '+group.name} checked={group.checked} mixed={group.mixed}
    change={on=>state.group(by,[group.value],on,group.mixed?group.ids:[])}/>;
}
function GroupMaster({state,by,groups}:{state:Candidates;by:GroupKey;groups:Group[]}){
  const all=groups.length>0&&groups.every(g=>g.checked&&!g.mixed);
  return <SelectionBox label={'Toggle matching '+by+'s'} checked={all} disabled={!groups.length}
    mixed={!all&&groups.some(g=>g.checked)} change={on=>state.group(by,groups.map(g=>g.value),on,
      groups.filter(g=>g.mixed).flatMap(g=>g.ids))}/>;
}

function SelectionBox({checked,mixed=false,disabled=false,label,change}:{
  checked:boolean;mixed?:boolean;disabled?:boolean;label:string;change:(on:boolean)=>void;
}){
  return <input type="checkbox" aria-label={label} checked={checked&&!mixed} disabled={disabled}
    ref={el=>{if(el)el.indeterminate=mixed;}} onChange={e=>change(e.currentTarget.checked)}/>;
}

export function CandidateTools({state,children}:{state:Candidates;children:ReactNode}){
  const {matching,only,tab}=state;
  const active=Object.keys(state.limits).length;
  const selected=state.included.length;
  return <>
    {!state.single&&<div className="receipt-tabs" role="tablist" aria-label="Select backtests by">
      {(['ticker','bot','backtests','matrix'] as const).map(key=>
        <button key={key} type="button" role="tab" aria-selected={tab===key}
          onClick={()=>state.switchTab(key)}>{key==='ticker'?'Tickers':key==='bot'?'Bots':key==='matrix'?'Matrix':'Backtests'}</button>)}
    </div>}
    <input type="search" className="receipt-search" aria-label="Search results" value={state.search}
      placeholder={tab==='ticker'?'Find ticker':tab==='bot'?'Find bot':'Ticker or bot'}
      onChange={e=>state.setSearch(e.target.value)}/>
    {children}
    {active>0&&<button type="button" onClick={state.clearLimits}>Clear filters ({active})</button>}
    {matching.length>0&&state.filtered&&
      <button type="button" title={'Use only matching '+(tab==='ticker'||tab==='bot'?tab+'s':'backtests')} onClick={state.selectMatching}>Select all matching</button>}
    <button type="button" disabled={!state.total} onClick={state.toggleAll}>
      {selected?'Deselect all':'Select all'}
    </button>
    <button type="button" aria-pressed={only} title={only?'Show all rows':'Show only the backtests on the graph'}
      onClick={()=>state.setOnly(!only)}>{selected.toLocaleString('en-US')} on graph</button>
    <button type="button" title="Save research candidates in this browser" onClick={state.save}>Save selection</button>
    {state.notice&&<small role="status">{state.notice}</small>}
  </>;
}

type SheetValues={
  metrics:string[];metricName:(key:string)=>string;displayValue:(key:string,value:unknown)=>string;
  paletteSettings?:ReturnType<typeof useStudyPalette>['settings'];
};
function MatrixSheet({state,metrics,metricName,displayValue,paletteSettings,filterButton}:SheetValues&{
  state:Candidates;filterButton:(metric:string)=>ReactNode;
}){
  const [chosen,choose]=useState('');
  const metric=metrics.includes(chosen)?chosen:metrics.includes('period_net')?'period_net':metrics.includes('pnl')?'pnl':metrics[0];
  const [sort,sortBy]=useState<{ticker:string;ascending:boolean}>();
  const {visible,selected,selection}=state;
  const byName=(a:Group,b:Group)=>a.name.localeCompare(b.name,undefined,{numeric:true});
  const tickers=receiptGroups(visible,'ticker',state).sort(byName);
  const bots=receiptGroups(visible,'bot',state).sort(byName);
  const cells=new Map<string,Map<string,Point[]>>();
  for(const row of visible){
    const column=String(row.ticker);
    let group=cells.get(row.bot);
    if(!group){group=new Map();cells.set(row.bot,group);}
    const cell=group.get(column);
    if(cell)cell.push(row);else group.set(column,[row]);
  }
  if(sort&&tickers.some(t=>t.value===sort.ticker)){
    const amount=(bot:string)=>{
      const cell=cells.get(bot)?.get(sort.ticker);
      return cell?.length===1?cell[0][metric]:undefined;
    };
    bots.sort((a,b)=>{
      const x=amount(a.value),y=amount(b.value);
      return Number.isFinite(x)&&Number.isFinite(y)?(Number(x)-Number(y))*(sort.ascending?1:-1):
        Number(Number.isFinite(y))-Number(Number.isFinite(x));
    });
  }
  const ink=useMemo(()=>{
    const values=state.ranked.map(r=>r[metric]).filter((v):v is number=>typeof v==='number'&&Number.isFinite(v));
    if(!values.length)return;
    const signed=profitKeys.has(metric)||metric==='period_net'||values.some(v=>v<0);
    const low=Math.min(...values,signed?0:Infinity),high=Math.max(...values,signed?0:-Infinity);
    const fraction=(v:number)=>high===low?.5:(v-low)/(high-low);
    const colors=palette({low,high,fraction,valueAt:t=>low+t*(high-low)},paletteSettings,signed);
    return (v:number)=>colors.css(fraction(v));
  },[state.ranked,metric,paletteSettings]);
  return <table className="options-table receipt-matrix" aria-label="Performance matrix"
      style={{width:224+tickers.length*116}}>
    <colgroup><col style={{width:224}}/>{tickers.map(t=><col key={t.value} style={{width:116}}/>)}</colgroup>
    <thead><tr><th scope="col">
      <select aria-label="Matrix metric" value={metric} onChange={e=>choose(e.target.value)}>
        {metrics.map(key=><option value={key} key={key}>{metricName(key)}</option>)}
      </select>
      {metric&&filterButton(metric)}
    </th>
    {tickers.map(t=><th key={t.value} scope="col" aria-sort={sort?.ticker===t.value?(sort.ascending?'ascending':'descending'):'none'}>
      <label><GroupBox state={state} by="ticker" group={t}/>{t.name}</label>
      <button type="button" aria-label={'Sort by '+t.name} title={'Sort by '+t.name+' · '+metricName(metric)}
        onClick={()=>sortBy({ticker:t.value,ascending:sort?.ticker===t.value&&!sort.ascending})}>{sort?.ticker!==t.value?'↕':sort.ascending?'↑':'↓'}</button>
    </th>)}</tr></thead>
    <tbody>{bots.map(bot=><tr key={bot.value}>
      <th scope="row"><label title={bot.name}><GroupBox state={state} by="bot" group={bot}/>{bot.name}</label></th>
      {tickers.map(t=>{
        const cell=cells.get(bot.value)?.get(t.value);
        return <td key={t.value}>{cell?cell.map((r,i)=>{
          const v=r[metric],measured=typeof v==='number'&&Number.isFinite(v);
          const amount=measured?displayValue(metric,v):'—';
          const enabled=!selection||eligible(selection,r);
          const caption=t.name+' · '+bot.name+' · '+text(r,'mode')+' · '+metricName(metric)+' '+amount;
          return <button type="button" key={r.id} data-receipt={r.id} aria-pressed={selected.has(r.id)}
            disabled={!enabled} title={caption+' · '+r.id+(enabled?'':' · Enable this ticker and bot first')}
            aria-label={'Select '+t.name+' '+bot.name+' '+r.id}
            style={{backgroundColor:measured?ink?.(v):undefined}}
            onClick={()=>state.update([r.id],!selected.has(r.id))}>
            {cell.length>1&&<small>#{i+1} </small>}{amount}
          </button>;
        }):<span aria-label="No matching backtest">—</span>}</td>;
      })}
    </tr>)}</tbody>
  </table>;
}

type OpenFilter={key:string;anchor:HTMLButtonElement};
function ColumnRange({state,filter,label,close}:{
  state:Candidates;filter:OpenFilter;label:string;close:()=>void;
}){
  const box=useRef<HTMLDivElement>(null);
  const {key,anchor}=filter;
  const bounds=state.limits[key]??{min:'',max:''};
  useLayoutEffect(()=>{
    const menu=box.current!,parent=menu.parentElement!;
    const place=()=>{
      const button=anchor.getBoundingClientRect(),pane=parent.getBoundingClientRect();
      const left=Math.max(0,Math.min(button.right-pane.left-menu.offsetWidth,pane.width-menu.offsetWidth));
      menu.style.left=left+'px';
      menu.style.top=(button.bottom+menu.offsetHeight+5>pane.bottom?
        button.top-pane.top-menu.offsetHeight-5:button.bottom-pane.top+5)+'px';
    };
    place();
    const outside=(e:Event)=>{
      if(!menu.contains(e.target as Node)&&!anchor.contains(e.target as Node))close();
    };
    const observer=typeof ResizeObserver==='function'?new ResizeObserver(place):null;
    observer?.observe(parent);
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('focusin',outside,true);
    window.addEventListener('scroll',place,true);
    return ()=>{
      observer?.disconnect();
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('focusin',outside,true);
      window.removeEventListener('scroll',place,true);
    };
  },[anchor,close]);
  const dismiss=()=>{close();anchor.focus({preventScroll:true});};
  return <div className="receipt-range" role="group" aria-label={'Filter '+label} ref={box}
    onKeyDown={e=>{if(e.key==='Escape'||e.key==='Enter'){e.preventDefault();dismiss();}}}>
    <strong>{label}</strong>
    <button type="button" onClick={()=>{state.setLimit(key,{min:'',max:''});dismiss();}}>Clear</button>
    {(['min','max'] as const).map(end=><label key={end}>{end==='min'?'Min':'Max'}
      <input autoFocus={end==='min'} type="number" step="any" aria-label={label+' '+end} value={bounds[end]}
        onChange={e=>state.setLimit(key,{...bounds,[end]:e.currentTarget.value})}/>
    </label>)}
  </div>;
}

export function QuantResultsSheet({sheet,rows,metrics,metricName,displayValue,paletteSettings,priority,selectionFirst,onSort,onOpen,onSelect,onHighlight,candidates}:SheetValues&{
  sheet:RefObject<HTMLDivElement|null>;rows:Point[];
  candidates?:Candidates;
  priority:(row:Point)=>number;selectionFirst:boolean;onSort:(key:string,ascending:boolean)=>void;onOpen:(id:string)=>void;
  onSelect?:(id:string)=>void;onHighlight:(id:string)=>void;
}){
  const [sort,setSort]=useState({key:'pnl',ascending:false});
  const [filter,openFilter]=useState<OpenFilter|null>(null);
  const closeFilter=useCallback(()=>openFilter(null),[]);
  useEffect(()=>closeFilter(),[candidates?.tab,closeFilter]);
  const visibleCount=candidates?rows.filter(row=>candidates.selected.has(row.id)).length:0;
  const [expanded,setExpanded]=useState(new Set<string>());
  const by=candidates?.tab==='ticker'||candidates?.tab==='bot'?candidates.tab:null;
  function filterButton(key:string){
    const label=metricName(key),bounds=candidates?.limits[key];
          return <button type="button" className="metric-filter" aria-label={'Filter '+label}
            aria-expanded={filter?.key===key} data-active={!!bounds}
            title={bounds?label+' · '+(bounds.min||'−∞')+' to '+(bounds.max||'∞'):'Filter '+label}
            onClick={e=>openFilter(filter?.key===key?null:{key,anchor:e.currentTarget})}>
            <svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M2 3h12L9.5 8v4l-3 1V8z" stroke="currentColor" strokeLinejoin="round" fill={bounds?'currentColor':'none'}/>
            </svg>
          </button>;
  }
  const [sizes,resize]=useState<Record<string,number>>({});
  const drag=useRef<{key:string;x:number;start:number}|null>(null);
  const size=(key:string)=>sizes[key]??(key==='ticker'&&candidates?82:widths[key]??defaultWidth);
  useEffect(()=>{
    if(candidates?.hasDates)setSort({key:'period_net',ascending:false});
  },[candidates?.hasDates]);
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
  const groups=by&&candidates?receiptGroups(ordered,by,candidates):[];
  type Entry={header:Group}|{row:Point};
  const entries:Entry[]=by?groups.flatMap<Entry>(g=>[
    {header:g},...(expanded.has(by+':'+g.value)?g.items.map(row=>({row})):[]),
  ]):ordered.map(row=>({row}));
  // Virtualize the grouped headers and their expanded receipt rows together.
  const [windowTop,setWindowTop]=useState(0);
  const count=candidates?90:ordered.length;
  const first=Math.min(windowTop,Math.max(entries.length-count,0));
  const spacer=(n:number)=>n>0?<tr aria-hidden="true"><td className="sheet-space" colSpan={columns.length} style={{height:34*n}}/></tr>:null;
  function changeWidth(key:string,value:number){
    resize(prev=>({...prev,[key]:Math.max(64,Math.min(520,Math.round(value)))}));
  }
  useEffect(()=>{
    setWindowTop(0);
    if(sheet.current)sheet.current.scrollTop=0;
  },[sheet,candidates?.tab,candidates?.search,candidates?.limits,candidates?.only]);
  useEffect(()=>{if(sheet.current)sheet.current.scrollLeft=0;},[sheet,candidates?.tab]);
  return <><div ref={sheet} onScroll={e=>setWindowTop(Math.max(0,Math.floor(e.currentTarget.scrollTop/34)-12))} tabIndex={0} role="region" aria-label="Scrollable results" className="options-table-wrap lab-results">
    {candidates?.tab==='matrix'?<MatrixSheet state={candidates} metrics={metrics} metricName={metricName}
      displayValue={displayValue} paletteSettings={paletteSettings} filterButton={filterButton}/>:
    <table aria-rowcount={entries.length+1} className="options-table" aria-label={by?(by==='ticker'?'Ticker selection':'Bot selection'):'Configurations'}
      style={{width:'100%',minWidth:columns.reduce((sum,k)=>sum+size(k),0)}}>
      <colgroup>{columns.map(k=><col key={k} style={{width:size(k)}}/>)}</colgroup>
      <thead><tr>{columns.map(key=>{
        const label=labels[key]??metricName(key);
        const numeric=!!candidates&&!labels[key];
        return <th key={key} scope="col" style={key==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[key]} aria-sort={sort.key===key?(sort.ascending?'ascending':'descending'):'none'}>
          {key==='ticker'&&candidates&&!candidates.single&&(by?<GroupMaster by={by} state={candidates} groups={groups}/>:<SelectionBox label="Select visible rows" disabled={!rows.length}
            checked={visibleCount===rows.length&&rows.length>0} mixed={visibleCount>0&&visibleCount<rows.length}
            change={on=>candidates.update(rows.map(r=>r.id),on)}/>)}
          <button type="button" className={numeric?'metric-sort':undefined} title={label} onClick={()=>{
            const ascending=sort.key===key?!sort.ascending:!!labels[key];
            onSort(key,ascending);
            setSort({key,ascending});
            if(sheet.current)sheet.current.scrollTop=0;
          }}>{label}</button>
          {numeric&&filterButton(key)}
          <span className="lab-column-edge" role="separator" tabIndex={0} aria-label={'Resize '+label} aria-orientation="vertical"
            aria-valuenow={size(key)} aria-valuemin={64} aria-valuemax={520}
            onPointerDown={e=>{e.preventDefault();drag.current={key,x:e.clientX,start:size(key)};e.currentTarget.setPointerCapture(e.pointerId);}}
            onPointerMove={e=>{const d=drag.current;if(d?.key===key)changeWidth(key,d.start+e.clientX-d.x);}}
            onLostPointerCapture={()=>{drag.current=null;}}
            onDoubleClick={()=>changeWidth(key,widths[key]??defaultWidth)}
            onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();changeWidth(key,size(key)+(e.key==='ArrowRight'?10:-10));}}}/>
        </th>;
      })}</tr></thead>
      <tbody>{spacer(first)}{entries.slice(first,first+count).map((entry,i)=>{
        if("header" in entry&&candidates&&by){
          const g=entry.header;
          const token=by+":"+g.value;
          const open=expanded.has(token);
          return <tr className="receipt-group" key={token}>
            <td colSpan={2}>
              <div><GroupBox state={candidates} group={g} by={by}/>
              <button type="button" aria-expanded={open} disabled={!g.items.length} title={g.name}
                aria-label={(open?"Collapse ":"Expand ")+g.name} onClick={()=>setExpanded(prev=>{
                  const next=new Set(prev);if(open)next.delete(token);else next.add(token);return next;
                })}>{open?"▾":"▸"} {g.name}</button>
              <small>{g.enabled} / {g.items.length}</small>
              <button type="button" aria-label={"Only "+g.name} title={"Use only "+g.name+" within the other selection"}
                onClick={()=>candidates.isolate(by,[g.value])}>Only</button></div>
            </td><td colSpan={columns.length-2}/>
          </tr>;
        }
        if(!("row" in entry))return null;
        const r=entry.row;
        return <tr aria-rowindex={first+i+2} key={r.id} data-receipt={r.id} aria-selected={priority(r)>0}
        onClick={e=>{const s=window.getSelection();if(!s||s.isCollapsed||!e.currentTarget.contains(s.anchorNode))(onSelect??onOpen)(r.id);}}
        onDoubleClick={onSelect?e=>{const s=window.getSelection();if(!s||s.isCollapsed||!e.currentTarget.contains(s.anchorNode))onOpen(r.id);}:undefined}>
        {columns.map(k=>{
          const value=labels[k]?text(r,k):displayValue(k,r[k]);
          const amount=Number(r[k]);
          return <td key={k} title={value} style={k==='bot'?{left:size('ticker')}:undefined} data-text={!!labels[k]}>
            {maximum[k]>0&&Number.isFinite(amount)&&amount!==0&&<i aria-hidden="true" className="lab-value-bar"
              data-tone={k!=='pnl'?'risk':amount<0?'loss':'profit'} style={{width:100*Math.abs(amount)/maximum[k]+'%'}}/>}
            {k==='ticker'?<>{candidates&&!candidates.single&&<input type="checkbox" aria-label={'Select '+value+' '+text(r,'bot')+' '+r.id}
              disabled={!!candidates.selection&&!eligible(candidates.selection,r)} checked={candidates.selected.has(r.id)} onClick={event=>event.stopPropagation()}
              onChange={event=>candidates.update([r.id],event.target.checked)}/>}<button type="button" title={'Highlight '+text(r,'bot')+' on chart'}
              aria-label={'Highlight '+value+' '+text(r,'bot')} aria-pressed={priority(r)>0}
              onClick={event=>{event.stopPropagation();onHighlight(r.id);}}>{value}</button></>
              :k==='bot'?<button type="button">{value}</button>:<span>{value}</span>}
          </td>;
        })}
      </tr>;})}{spacer(entries.length-first-count)}</tbody>
    </table>}
  </div>
  {candidates&&filter&&metrics.includes(filter.key)&&<ColumnRange key={filter.key} state={candidates}
    filter={filter} label={metricName(filter.key)} close={closeFilter}/>}
  </>;
}
