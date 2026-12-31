/**
 * Entity: Trading
 * Relationship: Reads scoped Quant accounts and projects recorded sessions, transactions and cumulative balances on the shared study clock.
 */
import {useEffect, useMemo, useState} from 'react';
import {applicationFetch} from '../../lib/applicationApi';
import type {Point} from './QuantResultsSheet';

type Scope={projectId:string;deckId:string;cardId:string};
type Evolution={generations:number;validationStart?:string; baseBots:string[]; allocations?:number[];
  stopMultiples?:number[];entryLengths?:number[];exitLengths?:number[];entrySources?:string[];exitSources?:string[]};
type Study={id:string;status:string;definition:{ticker:string;name:string;first:string;last:string;periodMode:string;
  screenBots?:string[];timeframe?:string;strategyCategory?:string;budget:number;bot:string;evolution?:Evolution;countWindow?:unknown;volatilityArms?:unknown[]}};
export type Realization={session:string;capital:number;profit:number;trades:number};
export type Timeline=Record<string,Realization[]>;
type Checkpoint=[session:string,peak:number,fees:number,realized:number,grossLosses:number,trades:number,purchases?:number];
export type Accounts=Record<string,Checkpoint[]>;
type MarketResult={rows:Point[];timeline:Timeline;accounts:Accounts};
type RecordRow={id:string;phase?:string;status:string;family?:string;genes?:Record<string,string|number|null>;
  parameters?:Record<string,number|null>|null;
  strategyCategory?:string;timeframe?:string;metrics?:Record<string,number|null>};
type Bundle={id:string;name:string;studies:Study[];matrix:boolean;sessionData?:boolean};
export const nativeNames:Record<string,string>={
  invested_days:'Total time invested (days)',pnl_per_1000:'Net P&L per $1,000 ($)',
  avg_active_capital:'Average capital while invested ($)',
  cumulative_capital:'Cumulative capital invested ($)',
  pnl:'Net P&L ($)',gross_wins:'Gross profits ($)',gross_losses:'Gross realized losses ($)',
  peak_commitment:'Maximum capital committed ($)',avg_commitment:'Study average capital ($)',
  drawdown:'Maximum drawdown (%)',dollar_drawdown:'Maximum drawdown ($)',worst_loss:'Worst loss ($)',
  capital_return:'Return on capital (%)',peak_efficiency:'Capital efficiency (%)',trades:'Closed trades',
  profit_factor:'Profit factor',peak_funding:'Peak funding ($)',minimum_cash:'Minimum cash ($)',
  exposure:'Peak closing exposure ($)',fees:'Execution fees ($)',
  median_trade:'Median trade ($)',mean_trade:'Average trade ($)',median_holding_sessions:'Median holding time (sessions)',
  loss_adjusted_efficiency:'Loss-adjusted efficiency',invested_dollar_days:'Invested dollar-days',
  median_minutes:'Median holding time (minutes)',same_bar_trades:'Same-bar trades',
  positive_months:'Profitable months (%)',net_return:'Net account return (%)',
  commitment_return:'Return on average commitment (%)',turnover:'Turnover (%)',pyramid_fills:'Pyramid fills',
  realized_pnl:'Realized profit ($)',unrealized_pnl:'Unrealized profit ($)',win_rate:'Win rate (%)',
  sharpe:'Sharpe ratio',sortino:'Sortino ratio',compute_seconds:'Evaluation time (s)'};
export const studyTitle=(name:string)=>name.replace(/\bnative\s+(?=bot|strategy|strategies)/gi,'').replace(/\bnative\b/gi,'Baseline');
const excluded=new Set(['count_exits','count_improvement','original_pnl']);
const parameterKeys=['entryLength','exitLength','allocation','stopMultiple'];

export function nativeCatalog(studies:Study[]):Bundle[]{
  const native=studies.filter(s=>s.definition.periodMode==='bot_only'&&!s.definition.countWindow&&
    !s.definition.volatilityArms?.length&&['completed','running','paused','stopping'].includes(s.status));
  const savedCount=studies.filter(s=>s.definition.periodMode==='saved_count'&&
    ['completed','running','paused','stopping'].includes(s.status));
  const years=new Map<string,Study[]>();
  for(const s of native){
    const d=s.definition, e=d.evolution;
    if(s.status!=='completed'||d.timeframe!=='1Day'||!e?.baseBots||e.generations!==1||e.validationStart||d.budget<4||
        d.budget!==e.baseBots.length+1||Date.parse(d.last)-Date.parse(d.first)<350*86400000||
        [e.allocations,e.stopMultiples,e.entryLengths,e.exitLengths,e.entrySources,e.exitSources].some(a=>a?.length))continue;
    const k=d.first+' – '+d.last;
    const group=years.get(k)??[];
    group.push(s);
    years.set(k,group);
  }
  const sessions=new Map<string,Study[]>();
  for(const s of native){
    const d=s.definition;
    if(d.timeframe!=='5Min'||d.evolution||d.budget!==1+(d.screenBots?.length??0))continue;
    const period=d.first+' – '+d.last;
    sessions.set(period,[...(sessions.get(period)??[]),s]);
  }
  const combined:Bundle[]=[];
  for(const [period,group] of [...years].sort(([a],[b])=>b.localeCompare(a))){
    const id='annual-'+group[0].definition.first+'-'+group[0].definition.last;
    combined.push({id,name:'Run All · Swing · '+period,studies:group,matrix:true});
  }
  for(const [period,group] of sessions)
    combined.push({id:'sessions-'+period,name:'Day trading & scalping · '+period,studies:group,matrix:true,sessionData:true});
  for(const [period,group] of years){
    const intraday=sessions.get(period);
    if(!intraday?.length||[...group,...intraday].some(s=>s.status!=='completed'))continue;
    const tickers=new Set(group.map(s=>s.definition.ticker));
    if(!intraday.some(s=>tickers.has(s.definition.ticker)))continue;
    combined.push({id:'compare-'+period,name:'Compare Swing and Day Trading · '+period,matrix:true,
      studies:[...group,...intraday],sessionData:true});
  }
  const savedBundles=[
    ...native.map(s=>({id:s.id,name:studyTitle(s.definition.name)+(s.definition.evolution?.validationStart?' · development':'')+
      (s.status==='completed'?'':' · '+s.status),studies:[s],matrix:false})),
    ...savedCount.map(s=>({id:s.id,name:studyTitle(s.definition.name)+(s.status==='completed'?'':' · '+s.status),
      studies:[s],matrix:false}))];
  return [...combined,...savedBundles,{id:'all-saved',name:'All saved studies',studies:[...native,...savedCount],matrix:false}];
}

async function read<T>(scope:Scope,body:object,signal:AbortSignal):Promise<T>{
  const res=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({...scope,...body}),signal});
  if(!res.ok)throw new Error('Quant could not read saved trials ('+res.status+').');
  return res.json();
}

export function nativeRows(studies:(Study&{candidates:RecordRow[]})[],bundle:Bundle,timeline:Timeline={},accounts:Accounts={}){
  const ids=new Set(bundle.studies.map(s=>s.id));
  const rows:Point[]=[];
  const seen=new Set<string>();
  for(const s of studies){
    if(!ids.has(s.id)||!['bot_only','saved_count'].includes(s.definition.periodMode))continue;
    const ticker=s.definition.ticker;
    const savedCount=s.definition.periodMode==='saved_count';
    for(const trial of s.candidates??[]){
      if(trial.status!=='completed'||!trial.metrics||trial.phase==='validation'||(trial.family&&
        trial.family!=='original'&&(bundle.matrix||trial.family!=='composed')))continue;
      const bot=trial.genes?.baseBot??s.definition.bot;
      if(typeof bot!=='string')continue;
      const key=bundle.matrix?s.definition.timeframe+'/'+ticker+'/'+bot:trial.id;
      if(seen.has(key))continue;
      seen.add(key);
      const m=trial.metrics;
      const history:unknown=m.account_history;
      const purchases:unknown=m.purchase_history;
      if(Array.isArray(history)&&Array.isArray(purchases)&&history.length===purchases.length){
        const events:Checkpoint[]=[];
        for(const [i,c] of history.entries()){
          if(!Array.isArray(c)||c.length!==6||typeof c[0]!=='string'||!c.slice(1).every(Number.isFinite)||
             !Number.isFinite(purchases[i])||purchases[i]<0||i>0&&(c[0]<=events[i-1][0]||purchases[i]<purchases[i-1]))
            throw new Error('Invalid account history for '+ticker+' '+bot);
          events.push([c[0],c[1],c[2],c[3],c[4],c[5],purchases[i]]);
        }
        accounts[trial.id]=events;
      }
      const series:unknown=m.realized_sessions;
      if(['1Day','5Min'].includes(s.definition.timeframe??'')&&Array.isArray(series))
        timeline[trial.id]=series.filter(e=>e&&typeof e.session==='string'&&e.session>=s.definition.first&&
          e.session<=s.definition.last&&Number.isFinite(e.capital)&&Number.isFinite(e.profit));
      const frame=trial.timeframe??s.definition.timeframe;
      const category=trial.strategyCategory??trial.genes?.strategyCategory??s.definition.strategyCategory??
        (frame==='1Day'||frame==='1Week'?'Swing':null);
      const point:Point={id:trial.id,studyId:s.id,bot:bot+'/long',botLabel:studyTitle(bot.replaceAll('_',' ')),ticker,
        timeframe:frame??null,category:typeof category==='string'?category:null,
        mode:savedCount?studyTitle(s.definition.name):trial.family==='composed'?'Configuration':'Original rules',
        original:savedCount?false:trial.family==='original',
        ...(savedCount?{strategyFamily:'Count-enhanced bot'}:trial.family&&trial.family!=='original'
          ?{strategyFamily:'Evolved original'}:{})};
      if(Array.isArray(purchases)&&Array.isArray(history)&&purchases.length===history.length){
        const total=purchases.length?purchases[purchases.length-1]:0;
        if(Number.isFinite(total))point.cumulative_capital=total;
      }
      for(const [k,v] of Object.entries(m)){
        if(!excluded.has(k)&&!(k in point)&&!k.startsWith('param:')&&Number.isFinite(v))point[k]=v;
      }
      if(timeline[trial.id]&&Number.isFinite(m.pnl)){
        const realized=timeline[trial.id].reduce((total,e)=>total+e.profit,0);
        if(m.gross_wins!=null&&m.gross_losses!=null&&Math.abs(realized-(m.gross_wins-m.gross_losses))>.005)
          throw new Error('Session result mismatch for '+ticker+' '+bot);
        point.realized_pnl=realized;
        point.unrealized_pnl=m.pnl!-realized;
      }
      point.profit_factor=m.gross_losses===0?null:m.profit_factor??
        (m.gross_wins!=null&&m.gross_losses!=null&&m.gross_losses>0?m.gross_wins/m.gross_losses:null);
      for(const [key,value] of Object.entries(trial.genes??{})){
        if(typeof value==='number'&&Number.isFinite(value))
          point[key.startsWith('param:')?key:'param:'+key]=value;
      }
      for(const [key,value] of Object.entries(trial.parameters??{})){
        if(typeof value==='number'&&Number.isFinite(value))point['param:'+key]=value;
      }
      rows.push(point);
    }
  }
  return rows;
}

export function throughDate(rows:Point[],accounts:Accounts,through:string):Point[]{
  if(!through)return rows;
  return rows.map(row=>{
    const events=accounts[row.id];
    let last:Checkpoint|undefined;
    if(events)for(const event of events){if(event[0]>through)break;last=event;}
    const result:Point={id:row.id,bot:row.bot,mode:row.mode,ticker:row.ticker,botLabel:row.botLabel,
      category:row.category,timeframe:row.timeframe,studyId:row.studyId};
    if(!events)return result;
    const [,peak,fees,realized,losses,trades,purchases]=last??['',0,0,0,0,0,0];
    return {...result,cumulative_capital:purchases??null,peak_commitment:peak,fees,realized_pnl:realized,gross_losses:losses,trades,
      gross_wins:realized+losses,peak_efficiency:peak>0?realized/peak:null};
  });
}
export type Landscape='performance'|'historical'|'session';
export function usePlayback(study:string,calendar:string[],clearSelection:()=>void){
  const [view,setView]=useState<Landscape>('performance');
  const [cursor,seek]=useState({study,start:0,index:-1,playing:false});
  const last=calendar.length-1;
  const full=cursor.study!==study||cursor.index<0||last<0;
  const index=full?last:Math.min(last,cursor.index);
  const start=full?0:Math.min(cursor.start,index);
  const playing=!full&&cursor.playing&&index<last;
  useEffect(()=>{
    if(!playing)return;
    const timer=window.setTimeout(()=>seek(c=>({...c,index:Math.min(c.index+1,last),playing:c.index+1<last})),400);
    return ()=>window.clearTimeout(timer);
  },[index,last,playing,study]);
  function set(index:number,playing=false,left=start){
    clearSelection();
    const end=Math.min(index,last);
    seek({study,start:end<0?0:Math.max(0,Math.min(left,end)),index:end,playing});
  }
  function range(from:string,to:string){
    if(!from&&!to){set(-1);return;}
    const left=from?calendar.findIndex(d=>d>=from):0;
    const right=to?calendar.filter(d=>d<=to).length-1:last;
    const first=left===-1?last:left;
    set(Math.max(first,right),false,first);
  }
  return {view,setView,full,start,index,playing,calendar,through:full?'':calendar[index],from:full?'':calendar[start],set,range};
}
export type Playback=ReturnType<typeof usePlayback>;

export function useNativeTrials(scope:Scope,enabled:boolean){
  const {projectId,deckId,cardId}=scope;
  const [catalog,setCatalog]=useState<Bundle[]>([]);
  const [sessions,setSessions]=useState<Record<string,string[]>>({});
  const [parameterLabels,setParameterLabels]=useState<Record<string,string>>({});
  const [choice,setChoice]=useState(()=>new URLSearchParams(location.search).get('quantStudy')??'');
  const [parts,setParts]=useState<Record<string,MarketResult>>({});
  const [shownBundle,setShownBundle]=useState<Bundle>();
  const [error,setError]=useState('');
  const [pending,setPending]=useState(false);
  const [revision,reload]=useState(0);
  const requestedBundle=catalog.find(b=>b.id===choice);
  const bundle=shownBundle??requestedBundle;
  const expected=useMemo(()=>{
    if(!bundle)return 0;
    if(bundle.matrix){
      return new Set(bundle.studies.flatMap(({definition:d})=>
        [d.bot,...(d.evolution?.baseBots??d.screenBots??[])].map(bot=>d.timeframe+'/'+d.ticker+'/'+bot))).size;
    }
    const {definition:d}=bundle.studies[0];
    const originalCount=new Set([d.bot,...(d.evolution?.baseBots??[])]).size;
    return d.evolution?.validationStart?Math.max(originalCount,d.budget-2):d.budget;
  },[bundle]);
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    setError('');
    read<{studies:Study[];botSessions?:Record<string,string[]>;parameterContracts?:Record<string,{
      fields:{key:string;label:string}[]}>}>({projectId,deckId,cardId},{action:'catalog'},controller.signal).then(data=>{
      if(controller.signal.aborted)return;
      const available=nativeCatalog(data.studies);
      setSessions(data.botSessions??{});
      setParameterLabels(Object.fromEntries(Object.values(data.parameterContracts??{}).flatMap(
        contract=>contract.fields.map(field=>[field.key,field.label]))));
      if(!available.length)setError('No saved bot studies for this Quant card.');
      setChoice(prev=>prev&&(!available.length||available.some(b=>b.id===prev)||revision>0)?prev:available[0]?.id??'');
      setCatalog(previous=>{
        const pinned=previous.find(b=>b.id===choice);
        return pinned&&!available.some(b=>b.id===pinned.id)?[...available,pinned]:available;
      });
    }).catch(e=>{if(!controller.signal.aborted)setError(e.message);});
    return ()=>controller.abort();
  },[enabled,projectId,deckId,cardId,revision]);
  useEffect(()=>{
    if(!enabled||!requestedBundle)return;
    const controller=new AbortController(),signal=controller.signal;
    let timer:number|undefined;
    setPending(true);
    const markets=Array.from(new Set(requestedBundle.studies.map(s=>s.definition.ticker))).sort();
    let received=false;
    async function loadMarket(){
      while(!signal.aborted&&markets.length){
        const ticker=markets.shift()!;
        try{
          const ids=requestedBundle!.studies.filter(study=>study.definition.ticker===ticker).map(study=>study.id);
          const studies:(Study&{candidates:RecordRow[]})[]=[];
          for(let offset=0;offset<ids.length;offset+=250){
            const response=await read<{studies:typeof studies}>({projectId,deckId,cardId},
              {action:'ticker_results',ticker,studyIds:ids.slice(offset,offset+250)},signal);
            studies.push(...response.studies);
          }
          const timeline:Timeline={},accounts:Accounts={};
          const rows=nativeRows(studies,requestedBundle!,timeline,accounts);
          if(signal.aborted)return;
          const first=!received;
          received=true;
          setParts(old=>({...(!first||shownBundle?.id===requestedBundle!.id?old:{}),[ticker]:{rows,timeline,accounts}}));
          setShownBundle(requestedBundle);
        }catch(e){
          if(!signal.aborted)setError('Could not read '+ticker+'. Refresh to retry.');
        }
      }
    }
    void Promise.all(Array.from({length:Math.min(3,markets.length)},loadMarket)).then(()=>{
      if(signal.aborted)return;
      setPending(false);
      if(requestedBundle.studies.some(s=>['running','stopping'].includes(s.status)))timer=window.setTimeout(()=>reload(n=>n+1),1500);
    });
    return ()=>{controller.abort();window.clearTimeout(timer);};
  },[requestedBundle,enabled,projectId,deckId,cardId]);
  const {data,timeline,accounts}=useMemo(()=>{
    const timeline:Timeline={},accounts:Accounts={};
    const data=Object.keys(parts).sort().flatMap(ticker=>{
      Object.assign(timeline,parts[ticker].timeline);
      Object.assign(accounts,parts[ticker].accounts);
      return parts[ticker].rows;
    });
    return {data,timeline,accounts};
  },[parts]);
  function choose(id:string){
    if(id===choice)return;
    setChoice(id);
    const url=new URL(window.location.href);
    if(id===catalog[0]?.id)url.searchParams.delete('quantStudy');
    else url.searchParams.set('quantStudy',id);
    window.history.replaceState(window.history.state,'',url);
  }
  const calendar=useMemo(()=>{
    if(!bundle||!Object.keys(accounts).length)return [];
    const {first,last,evolution}=bundle.studies[0].definition;
    const eligible=(day:string)=>day>=first&&day<=last&&(!evolution?.validationStart||day<evolution.validationStart);
    const stored=bundle.studies.flatMap(s=>sessions[s.definition.ticker]??[]).filter(eligible);
    const observed=Object.values(accounts).flatMap(history=>history.map(([day])=>day));
    const exits=Object.values(timeline).flatMap(events=>events.map(event=>event.session));
    return [...new Set([first,...(evolution?.validationStart?[]:[last]),...stored,...observed,...exits].filter(eligible))].sort();
  },[bundle,timeline,accounts,sessions]);
  const dimensions=useMemo(()=>{
    const metrics={...nativeNames};
    const parameters=new Set(parameterKeys.map(k=>'param:'+k));
    for(const row of data)for(const [k,v] of Object.entries(row)){
      if(k.startsWith('param:'))parameters.add(k);
      else if(typeof v==='number'&&!metrics[k])metrics[k]=k.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
    }
    return {metrics,parameters:[...parameters]};
  },[data]);
  return {catalog,bundle,choice,data,timeline,accounts,calendar,expected,pending,error,choose,refresh:()=>reload(n=>n+1),
    parameterLabels,...dimensions};
}
