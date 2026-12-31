/**
 * Entity: Trading
 * Relationship: Shares the sortable Bots spreadsheet between Trader assignments and Quant research and supplies saved backtests and CountTrader replays.
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { TradingState } from './tradingState';
import type { ForecastBar } from './KronosForecastPanel';
import type { Bot } from './TradingBotPanel';
import { CandidateTools, QuantResultsSheet, useCandidates, type Point } from './QuantResultsSheet';
import { heatTone } from './portfolioHeat';

type Equity = TradingState['portfolio']['equityCurve'];
type Fill = {id:number;session:string;side:string;quantity:number;price:number;tradeCost?:number|null;
  countExit?:{count:number|null;threshold:number|null;status?:string|null}};
type CountStep = {session:string;count?:number|null;sizingCount?:number|null;exitThreshold?:number|null;pyramidThreshold?:number|null;action?:string|null};
type Evidence = {equity:Equity;fills:Fill[];countHistory:CountStep[];realized?:number|null;open?:number|null;
  entryImpact?:number|null;lossAvoided?:number|null;missedGain?:number|null;pyramidRealized?:number|null;pyramidOpen?:number|null;
  exitBenefit?:number|null;drawdownImprovement?:number|null;improvedExits?:number;worsenedExits?:number;
  unmatchedExits?:number;reentryCount?:number;reentryFees?:number|null};
type Run = {id:string;title:string;status:string;createdAt?:string;start?:string;end?:string;endExclusive?:string;
  sessions?:string[];rangeStart?:string;rangeEnd?:string;reportedAt?:string;
  scalpOptions?:{id:string;name:string;rules:string;source?:string;adaptation?:string}[];
  strategyLibrary?:{id:string;name:string;family:string;rules?:string;source?:string;status:string;timeframe:string;
    holdingDuration?:string;unavailableReason?:string;adaptation?:string}[]};
type Row = {id:string;runId?:string;instrument:string;bot:string;mode:string;modeKey?:string;status:string;reason?:string;
  forecastCoverage?:{complete:number;total:number};sessions?:string[];pareto?:boolean|null;
  parameters?:Record<string,unknown>; objectives?:{capitalDays?:number;profitPerCapitalDay?:number;profitPerInvestedDollar?:number;
    lossAdjustedPerCapitalDay?:number;grossProfits?:number;grossLosses?:number;averageHoldingHours?:number;peakCommitted?:number;
    holdingHours?:{samples:number;unresolved:number;minimum:number;median:number;maximum:number}|null};
  replayDate?:string|null;
  pnl?:number|null;returnRate?:number|null;drawdown?:number|null;costs?:number|null;exposure?:number|null;details?:Evidence;
  zeroTrades?:boolean;trades?:number|null;fillCount?:number;averageHolding?:number|null;capitalEfficiency?:number|null};
type BacktestsResponse = {runs:Run[];selected:(Run & {rows:Row[]})|null};
export type SavedReplaySelection = { resultId:string;receiptId?:string;runId?:string; symbol:string; sessions:string[]; date:string;
  timeframe?:'1Day'|'5Min';bot?:string; inspect?:boolean;parameters?:Record<string,unknown>;previewHistory?:ForecastBar[] };
export type AssignedBot = {id:string;instrument:string;bot:string;strategy:string;status:string;running:boolean;openQuantity:number;
  timeframe:'1Day'|'5Min';lastDecision?:string|null;error?:string|null;sleeve?:string;accountMode?:'paper'|'live';accountEnding?:string|null;
  direction?:'Long'|'Short'|null;allocationUsd?:number|null;averageEntryPrice?:number|null;realizedPnlUsd?:number|null};
export type AssignedBotReview = AssignedBot & {history:ForecastBar[];feed?:string|null;parameters:Record<string,unknown>;
  orders?:{orderId:string;symbol?:string;side?:string;status?:string;orderType?:string;quantity?:number;stopPrice?:number|string|null}[];
  fills:{orderId:string;timestamp:string;symbol:string;side:string;price:number;quantity:number;orderType?:string;action:'entry'|'exit'}[];
  signal?:{phase:string;triggered:boolean;cutoff:string}|null};
type AssignmentControls = {rows:AssignedBot[];loading:boolean;busy:boolean;activeId?:string;
  masterRunning:boolean;available?:boolean;open:(row:AssignedBot)=>void; change:(running:boolean,ids:string[])=>void;
  master:(running:boolean)=>void;refresh:()=>void;pnl:(row:AssignedBot)=>number|null;colorFor?:(symbol:string)=>string};

const usd = new Intl.NumberFormat(undefined,{style:'currency',currency:'USD'});
const pct = new Intl.NumberFormat(undefined,{style:'percent',maximumFractionDigits:2});
const count = new Intl.NumberFormat(undefined,{maximumFractionDigits:3});
const show = (value:number|null|undefined, format: Intl.NumberFormat) => value==null?'—':format.format(value);
const botName = (name:string) => name==='channel_20_10'?'Turtle':name.replaceAll('_',' ');
const statusName:Record<string,string>={completed:'Completed',running:'Running',pending:'Pending',failed:'Failed',partial:'Partial',
  incomplete:'Incomplete',unavailable:'Unavailable'};
const accountLabel=(row:AssignedBot)=>`${row.accountMode==='live'?'Live':'Paper'}${row.accountEnding?' · '+row.accountEnding:''}`;
const executionLabel=(row:AssignedBot,master:boolean)=>!row.running?'Stopped':
  !master?'Paused':row.status==='risk_blocked'?'Blocked':row.status==='waiting_for_entry'||row.status==='qualified'?'Watching entry':'Running';

type SheetResult = {id:string;instrument:string;bot:string;mode:string;status:string;runId?:string;
  replayDate?:string|null;sessions?:string[];pnl?:number|null;drawdown?:number|null;returnRate?:number|null;
  costs?:number|null;trades?:number|null;objectives?:Row['objectives']};

function BacktestSpreadsheet({scope,results,selectedReplayId,onOpen}:{
  scope:string;results:SheetResult[];selectedReplayId?:string;onOpen:(id:string)=>void;
}) {
  const sheet=useRef<HTMLDivElement|null>(null);
  const points=useMemo<Point[]>(()=>{
    const ordered=results.map(row=>row.pnl).filter((value):value is number=>typeof value==='number'&&Number.isFinite(value)).sort((a,b)=>a-b);
    const percentile=(pnl:number)=>ordered.length<=1?100:Math.round(100*ordered.indexOf(pnl)/(ordered.length-1));
    return results.map(row=>{
      const peak=row.objectives?.peakCommitted;
      const efficiency=peak&&peak>0&&Number.isFinite(row.pnl)?Number(row.pnl)/peak:null;
      return {id:row.id,ticker:row.instrument,bot:row.bot,mode:row.mode,
        pnl:row.pnl??null,profit_percentile:Number.isFinite(row.pnl)?percentile(Number(row.pnl)):null,
        drawdown:row.drawdown??null,peak_commitment:peak??null,peak_efficiency:efficiency,
        trades:row.trades??null,costs:row.costs??null,return_rate:row.returnRate??null};
    });
  },[results]);
  const candidates=useCandidates(scope,points,new Set(['drawdown','peak_efficiency','return_rate']));
  const metrics=['pnl','profit_percentile','drawdown','peak_commitment','peak_efficiency','trades','costs','return_rate'];
  return <div className="quant-optimization lab-native wb-candles-sheet">
    <CandidateTools state={candidates}><></></CandidateTools>
    <QuantResultsSheet sheet={sheet} rows={candidates.visible} candidates={candidates} metrics={metrics}
      metricName={key=>({pnl:'Net P&L ($)',profit_percentile:'Profit percentile',drawdown:'Max drawdown',
        peak_commitment:'Peak capital committed ($)',peak_efficiency:'Capital efficiency',trades:'Closed trades',
        costs:'Costs ($)',return_rate:'Return rate'} as Record<string,string>)[key]??key}
      displayValue={(key,value)=>value==null||value===''||!Number.isFinite(Number(value))?'—':['pnl','costs','peak_commitment'].includes(key)?
        usd.format(Number(value)):['drawdown','peak_efficiency','return_rate'].includes(key)?pct.format(Number(value)):
        key==='profit_percentile'?Number(value).toFixed(0):count.format(Number(value))}
      priority={row=>row.id===selectedReplayId?1:0} selectionFirst={false}
      onSort={()=>{}} onOpen={onOpen} onHighlight={onOpen}/>;
  </div>;
}

export function QuantBacktests({projectId,deckId,cardId,renderEquity,onReviewCandles,tableMode,selectedReplayId,selectedReplayRunId,activeSymbol,assignments,research}: {
  projectId:string;deckId:string;cardId:string;renderEquity?:(points:Equity)=>ReactNode;
  onReviewCandles?:(selection:SavedReplaySelection)=>void;
  tableMode?:'backtests'|'bots'|'count';activeSymbol?:string;
  selectedReplayId?:string;
  selectedReplayRunId?:string;
  assignments?:AssignmentControls;
  research?:{bots:Bot[];symbol:string;selected:string;loading:boolean;error?:string;revision?:string;open:(bot:Bot)=>void};
}) {
  const [runId,setRunId]=useState(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get('projectId') === projectId && tableMode === 'backtests' ? params.get('backtest') || '' : '';
  });
  const [instrument,setInstrument]=useState('');
  const [bot,setBot]=useState('');
  const [screenOriginals,setScreenOriginals]=useState(false);
  const [groupMarkets,setGroupMarkets]=useState<string[]>([]);
  const [groupBots,setGroupBots]=useState<string[]>([]);
  const [rowId,setRowId]=useState('');
  const [chartRows,setChartRows]=useState<string[]>([]);
  const [start,setStart]=useState('');
  const [end,setEnd]=useState('');
  const [refresh,setRefresh]=useState(0);
  const [data,setData]=useState<BacktestsResponse>();
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  type Column='instrument'|'bot'|'mode'|'pnl'|'drawdown'|'candles'|'running'|'openQuantity'|'account'|'direction'|'allocation';
  const [sort,setSort]=useState<{column:Column;asc:boolean}>();
  const [selection,setSelection]=useState<string[]>([]);
  const [account,setAccount]=useState('');
  const [sleeve,setSleeve]=useState('');
  const [widths,setWidths]=useState<Partial<Record<Column,number>>>({});
  const drag=useRef<{key:Column;start:number;x:number}|null>(null);
  const assigned=!!assignments;
  const registry=!!research;
  const countPreference = `quant-count-market-weighting:${projectId}:${deckId}:${cardId}`;
  const [boostMarket,setBoostMarket]=useState(false);
  const [openingWindow,setOpeningWindow]=useState(30);
  useEffect(()=>{
    try {
      setBoostMarket(localStorage.getItem(countPreference)==='true');
      setOpeningWindow(localStorage.getItem(countPreference+':window')==='70'?70:30);
    } catch {setBoostMarket(false);setOpeningWindow(30);}
  },[countPreference]);
  const requestedResults=[...new Set([...chartRows,rowId].filter(Boolean))].join(',');

  useEffect(()=>{
    if(assigned||registry&&!research?.symbol)return;
    const controller=new AbortController();
    const params=new URLSearchParams({projectId,deckId,cardId});
    if(tableMode==='bots')params.set('botsOnly','true');
    if(research?.symbol)params.set('marketSymbol',research.symbol);
    if(runId)params.set('runId',runId);
    if(start)params.set('start',start);
    if(end)params.set('end',end);
    if(requestedResults)params.set('results',requestedResults);
    setLoading(true);
    setError('');
    (async()=>{
      try {
        const response=await applicationFetch('/api/trading/forecast/backtests?'+params,{credentials:'include',signal:controller.signal});
        const value=await response.json();
        if(!response.ok)throw new Error(value.error||'Could not load saved backtests.');
        if(!controller.signal.aborted)setData(value as BacktestsResponse);
      } catch(cause){
        if(!controller.signal.aborted)setError(cause instanceof Error?cause.message:'Could not load saved backtests.');
      } finally {
        if(!controller.signal.aborted)setLoading(false);
      }
    })();
    return ()=>controller.abort();
  },[projectId,deckId,cardId,runId,refresh,start,end,requestedResults,assigned,tableMode,registry,research?.symbol,research?.revision]);

  const run=data?.selected;
  const rows=run?.rows??[];
  const availableMarkets=[...new Set(rows.map(row=>row.instrument))];
  const availableBots=[...new Set(rows.map(row=>row.bot))];
  const displayed=rows.filter(row=>screenOriginals
    ?row.modeKey==='base'&&(!groupMarkets.length||groupMarkets.includes(row.instrument))&&(!groupBots.length||groupBots.includes(row.bot))
    :(!instrument||row.instrument===instrument)&&(!bot||row.bot===bot));
  const passing=displayed.filter(row=>row.status==='completed'&&row.pnl!=null&&row.pnl>0).length;
  const selected=displayed.find(row=>row.id===rowId);
  const sessions=run?.sessions;
  const charted=displayed.filter(row=>chartRows.includes(row.id)&&row.details?.equity.length);
  const baselines=new Map(rows.filter(row=>row.modeKey==='base'&&row.status==='completed')
    .map(row=>[JSON.stringify([row.instrument,row.bot]), row]));
  const matching=(row:Row,key:string)=>key==='base'?baselines.get(JSON.stringify([row.instrument,row.bot]))
    :rows.find(item=>item.instrument===row.instrument&&item.bot===row.bot&&item.modeKey===key);
  const delta=(row:Row,key:string)=>{
    const reference=matching(row,key)?.pnl;
    return reference==null||row.pnl==null?null:row.pnl-reference;
  };
  const exitDelta=selected?.modeKey==='raw_adds_exits'?delta(selected,'raw_adds'):
    selected?.modeKey==='volatility_adds_exits'?delta(selected,'volatility_adds'):null;
  const volatilityDelta=selected?.modeKey==='volatility_adds'?delta(selected,'raw_adds'):
    selected?.modeKey==='volatility_adds_exits'?delta(selected,'raw_adds_exits'):null;
  const details=selected?.details;
  const showExitFills=details?.fills.some(fill=>!!fill.countExit);
  const completed=rows.filter(row=>row.status==='completed').length;
  const comparisons=run?.id==='active-study'||sessions ? rows.filter(row=>!row.id.endsWith('/base')) : null;
  const completedComparisons=comparisons?.filter(row=>row.status==='completed').length ?? 0;
  const completedBaselines=completed-completedComparisons;

  if(tableMode==='count' && onReviewCandles){
    const countReplay = rows.filter(row=>row.instrument===(activeSymbol||instrument) && row.bot==='CountTrader'
      && row.status==='completed' && row.parameters?.forecast_weighting==='saved-fitness-7'
      && row.parameters?.market_weighting_version==='recent-accuracy-plus-boost'
      && row.parameters?.opening_entry_deadline_minutes===openingWindow
      && row.parameters?.weighting===(boostMarket?'boost64':'accuracy64') && row.sessions?.length)
      .sort((a,b)=>(b.sessions?.length??0)-(a.sessions?.length??0))[0];
    if(error)return <p role="alert">{error}</p>;
    if(loading)return <p role="status">Reading saved CountTrader runs…</p>;
    return <div className="wb-view-row">
        <label>Opening window <select value={openingWindow} onChange={event=>{
          const minutes=Number(event.target.value);
          setOpeningWindow(minutes);
          try {localStorage.setItem(countPreference+':window',String(minutes));} catch {}
        }}><option value={30}>30 minutes</option><option value={70}>70 minutes · research</option></select></label>
        <label><input type="checkbox" checked={boostMarket} onChange={event=>{
          const enabled=event.target.checked;
          setBoostMarket(enabled);
          try {localStorage.setItem(countPreference,String(enabled));} catch {}
        }}/> Boost measured opening and indicator votes</label>
        <button type="button" disabled={!countReplay?.sessions?.length} onClick={()=>{
          if (!countReplay?.sessions?.length) return;
          onReviewCandles({resultId:countReplay.id,runId:run?.id,symbol:countReplay.instrument,
            sessions:countReplay.sessions,date:countReplay.replayDate??countReplay.sessions.at(-1)!});
        }}>Load CountTrader replay</button>
        <span>{countReplay ? 'Saved forecast Count' : 'No saved replay for this ticker and setting'}</span>
    </div>;
  }
  if(tableMode){
    if(!assignments&&tableMode==='backtests'){
      const results:SheetResult[]=[...rows];
      const open=(id:string)=>{
        const row=results.find(item=>item.id===id);
        if(!row)return;
        const rowSessions=row.sessions??sessions;
        const date=row.replayDate??rowSessions?.at(-1);
        if(row.status==='completed'&&rowSessions?.length&&date&&onReviewCandles)
          onReviewCandles({resultId:row.id,runId:row.runId??run?.id,symbol:row.instrument,sessions:rowSessions,
            date,bot:row.bot,inspect:true,parameters:(row as Row).parameters});
      };
      return <div className="wb-quant-sheet">
        {error&&<p role="alert">{error}</p>}
        {data?.runs.length?<div className="forecast-topbar quant-backtests-toolbar">
          <label>Saved backtest <select value={runId||run?.id||''} onChange={event=>setRunId(event.target.value)}>
            {data.runs.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
        </div>:null}
        <BacktestSpreadsheet scope={`${projectId}:${deckId}:${cardId}:${tableMode}`} results={results}
          selectedReplayId={selectedReplayId} onOpen={open}/>
      </div>;
    }
    const tested=research?rows.filter(row=>row.instrument===research.symbol&&row.runId&&row.replayDate):[];
    const matched=new Set(tested.map(row=>row.bot));
    const results: (Row|AssignedBot)[]=assignments?assignments.rows.filter(row=>(!account||accountLabel(row)===account)&&
      (!sleeve||row.sleeve===sleeve)):research?[...tested,...research.bots.filter(bot=>!matched.has(bot.id)).map(bot=>({id:bot.id,bot:bot.id,instrument:research.symbol,
        mode:'Available',status:'available'}))]:tableMode==='bots'?rows.filter(row=>row.modeKey==='base'):[...rows];
    const value=(row:Row|AssignedBot,key:Column)=>{
      if(key==='candles')return row.id===(assignments?.activeId??selectedReplayId)?2:
        Number('running' in row||!!(row.sessions??sessions)?.length&&row.status==='completed');
      if(key==='bot')return botName(row.bot);
      if('running' in row)return key==='running'?executionLabel(row,!!assignments?.masterRunning):key==='account'?accountLabel(row):
        key==='allocation'?row.allocationUsd:key==='pnl'?assignments?.pnl(row):
        key==='openQuantity'||key==='instrument'||key==='direction'?row[key]:null;
      return key==='running'||key==='openQuantity'||key==='account'||key==='direction'||key==='allocation'?null:row[key];
    };
    if(sort)results.sort((a,b)=>{
      const av=value(a,sort.column),bv=value(b,sort.column);
      if(av==null||bv==null)return av==null?(bv==null?0:1):-1;
      return (sort.asc?1:-1)*(typeof av==='number'&&typeof bv==='number'?av-bv:String(av).localeCompare(String(bv)));
    });
    if(assignments){
      const bots=results as AssignedBot[];
      const selectedBots=bots.filter(row=>selection.includes(row.id));
      const startIds=selectedBots.filter(row=>!row.running).map(row=>row.id);
      const stopIds=selectedBots.filter(row=>row.running).map(row=>row.id);
      const runningCount=assignments.rows.filter(row=>['Running','Watching entry'].includes(executionLabel(row,assignments.masterRunning))).length;
      const botColumns:[Column,string][]=[['instrument','Ticker'],['bot','Bot'],['account','Account'],['direction','Direction'],
        ['openQuantity','Position'],['allocation','Allocation'],['pnl','P&L'],['running','Execution']];
      const botWidths:Partial<Record<Column,number>>={instrument:92,bot:200,account:120,direction:86,openQuantity:88,allocation:116,pnl:116,running:132};
      const width=(key:Column)=>widths[key]??botWidths[key]??110;
      const textColumns=new Set<Column>(['instrument','bot','account','direction','running']);
      const pnlSize=Math.max(...bots.map(row=>Math.abs(assignments.pnl(row)??0)),0);
      const allocationSize=Math.max(...bots.map(row=>Math.abs(row.allocationUsd??0)),0);
      const quantitySize=Math.max(...bots.map(row=>Math.abs(row.openQuantity??0)),0);
      const bar=(amount:number|null|undefined,maximum:number,signed=false)=>
        amount!=null&&Number.isFinite(amount)&&amount!==0&&maximum>0?
          <i aria-hidden="true" className="lab-value-bar" data-tone={signed?(amount<0?'loss':'profit'):'risk'}
            style={{width:100*Math.abs(amount)/maximum+'%'}}/>:null;
      const movement=(value:number|null)=>value==null||value===0?'':value>0?'▲ ':'▼ ';
      const resize=(event:ReactPointerEvent<HTMLSpanElement>,key:Column,label:string)=>{
        event.preventDefault();
        drag.current={key,start:event.currentTarget.parentElement!.offsetWidth,x:event.clientX};
        event.currentTarget.setPointerCapture(event.pointerId);
      };
      return <div className="quant-optimization lab-native wb-candles-sheet trader-bots-view">
        <div className="forecast-topbar trader-bots-toolbar" role="group" aria-label="Bot automation controls">
          <span className="bot-state" data-active={!!runningCount}>{runningCount} running</span>
          <button type="button" disabled={assignments.busy||!assignments.available}
            onClick={()=>assignments.master(!assignments.masterRunning)}>{assignments.masterRunning?'Stop automation':'Start automation'}</button>
          <label>Account <select value={account} onChange={event=>{setAccount(event.target.value);setSelection([]);}}>
            <option value="">All accounts</option>{[...new Set(assignments.rows.map(accountLabel))].map(label=><option key={label}>{label}</option>)}
          </select></label>
          <label>Strategy type <select value={sleeve} onChange={event=>{setSleeve(event.target.value);setSelection([]);}}>
            <option value="">All</option>{[...new Set(assignments.rows.map(row=>row.sleeve).filter(Boolean))].map(value=><option key={value} value={value}>{value}</option>)}
          </select></label>
          {selectedBots.length>0&&<span>{selectedBots.length} selected</span>}
          <button type="button" disabled={assignments.busy||!startIds.length} onClick={()=>assignments.change(true,startIds)}>Start selected</button>
          <button type="button" disabled={assignments.busy||!stopIds.length} onClick={()=>assignments.change(false,stopIds)}>Stop selected</button>
          <button type="button" disabled={assignments.busy} onClick={assignments.refresh}>Refresh</button>
        </div>
        <div className="options-table-wrap lab-results trader-bots-results" role="region" aria-label="Assigned bots spreadsheet" tabIndex={0}>
          {assignments.loading&&<p role="status">Reading bot assignments…</p>}
          {!assignments.loading&&!bots.length&&<p>No bots assigned to open positions or waiting for entry.</p>}
          {!!bots.length&&<table className="options-table" aria-label="Assigned bots"
            style={{width:'100%',minWidth:34+botColumns.reduce((sum,[key])=>sum+width(key),0)+56}}>
            <colgroup><col style={{width:34}}/>
              {botColumns.map(([key])=><col key={key} data-column={key} style={{width:width(key)}}/>)}
              <col style={{width:56}}/>
            </colgroup>
            <thead><tr>
              <th scope="col" className="bot-selection-column"><input type="checkbox"
                aria-label="Select all bot assignments" checked={selectedBots.length>0&&selectedBots.length===bots.length}
                ref={input=>{if(input)input.indeterminate=selectedBots.length>0&&selectedBots.length<bots.length;}}
                onChange={event=>setSelection(event.target.checked?bots.map(row=>row.id):[])}/></th>
              {botColumns.map(([key,label])=><th scope="col" key={key} data-column={key}
                data-text={textColumns.has(key)||undefined}
                aria-sort={sort?.column===key?(sort.asc?'ascending':'descending'):'none'}>
                <button type="button" onClick={()=>setSort({column:key,asc:sort?.column===key?!sort.asc:key!=='pnl'})}>{label}</button>
                <span className="lab-column-edge" role="separator" tabIndex={0} aria-label={`Resize ${label}`}
                  aria-orientation="vertical" onPointerDown={event=>resize(event,key,label)}
                  onPointerMove={event=>{const origin=drag.current;if(origin?.key===key){
                    const next=Math.max(72,Math.min(520,origin.start+event.clientX-origin.x));
                    setWidths(previous=>({...previous,[key]:next}));}}}
                  onLostPointerCapture={()=>{drag.current=null;}} onKeyDown={event=>{
                    if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;event.preventDefault();
                    const next=Math.max(72,Math.min(520,event.currentTarget.parentElement!.offsetWidth+(event.key==='ArrowRight'?10:-10)));
                    setWidths(previous=>({...previous,[key]:next}));}}/>
              </th>)}
              <th scope="col" data-column="control">Control</th>
            </tr></thead>
            <tbody>{bots.map(row=>{
              const pnl=assignments.pnl(row);
              const name=botName(row.bot);
              const label=`${row.instrument} · ${name}`;
              const activeState=['Running','Watching entry'].includes(executionLabel(row,assignments.masterRunning));
              return <tr key={row.id} aria-selected={assignments.activeId===row.id||undefined} onClick={()=>assignments.open(row)}>
                <td onClick={event=>event.stopPropagation()}><input type="checkbox" aria-label={`Select ${label}`}
                  checked={selection.includes(row.id)} onChange={event=>setSelection(event.target.checked?
                    [...selection,row.id]:selection.filter(id=>id!==row.id))}/></td>
                <td data-text="true"><i className="bot-ticker-mark" aria-hidden="true"
                  style={{background:(assignments.colorFor??(()=>heatTone(null).background))(row.instrument)}}/>{row.instrument||'—'}</td>
                <td data-text="true"><button type="button" aria-label={`Open candles for ${label}`}
                  onClick={event=>{event.stopPropagation();assignments.open(row);}}>{name}</button></td>
                <td data-text="true">{accountLabel(row)}</td>
                <td data-text="true">{row.direction??'—'}</td>
                <td title={row.status.replaceAll('_',' ')}>{bar(row.openQuantity||null,quantitySize)}
                  <span>{row.openQuantity?count.format(row.openQuantity):'—'}</span></td>
                <td>{bar(row.allocationUsd??null,allocationSize)}<span>{show(row.allocationUsd,usd)}</span></td>
                <td>{bar(pnl,pnlSize,true)}<span>{movement(pnl)}{show(pnl,usd)}</span></td>
                <td data-text="true" title={row.error??row.lastDecision??undefined}><span className="bot-state" data-active={activeState}>
                  {executionLabel(row,assignments.masterRunning)}</span></td>
                <td onClick={event=>event.stopPropagation()}>
                  <button type="button" className="bot-row-control" disabled={assignments.busy||row.accountMode==='live'}
                    aria-label={`${row.running?'Stop':'Start'} ${label}`} title={row.running?'Stop assignment':'Start assignment'}
                    onClick={()=>assignments.change(!row.running,[row.id])}><span aria-hidden="true">{row.running?'□':'▷'}</span></button>
                </td>
              </tr>;
            })}</tbody>
          </table>}
        </div>
      </div>;
    }
    const columns:[Column,string][]=[['instrument','Ticker'],['bot','Bot']];
    if(tableMode==='backtests')columns.push(['mode','Configuration']);
    if(research)columns.push(['mode','Result'],['pnl','Net P&L']);
    else columns.push(['pnl','Net P&L'],['drawdown','Drawdown'],['candles','Candles']);
    const registrySelection=research?.selected;
    const registryNames=new Map(research?.bots.map(item=>[item.id,item.name] as const));
    const openRegistered=(id:string)=>{
      const registered=research?.bots.find(item=>item.id===id);
      return research&&registered?()=>research.open(registered):undefined;
    };
    return <div className="quant-optimization lab-native wb-candles-sheet">
      <div className="options-table-wrap lab-results" role="region" aria-label="Quant results" tabIndex={0}>
      {tableMode==='backtests'&&!!data?.runs.length&&<div className="forecast-topbar quant-backtests-toolbar">
        <label>Saved backtest <select value={runId||run?.id||''} onChange={event=>setRunId(event.target.value)}>
          {data.runs.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
      </div>}
      {error&&<p role="alert">{error}</p>}
      {research?.error&&<p role="alert">{research.error}</p>}
      {(research?research.loading:loading)&&<p className="quant-backtests-status" role="status">{research?'Reading bot catalog…':'Reading saved results…'}</p>}
      {!(research?research.loading:loading)&&!error&&!research?.error&&results.length===0&&<p>{research?'No bots available in this Project.':'No saved results for this Project.'}</p>}
      {(!!results.length||(research?research.loading:loading))&&<table className="options-table">
        <colgroup>{columns.map(([key])=><col key={key}
          data-column={key} style={widths[key]?{width:widths[key]}:undefined}/>)}</colgroup>
        <thead><tr>
          {columns.map(([key,label])=><th scope="col" key={key} data-column={key}
          aria-sort={sort?.column===key?(sort.asc?'ascending':'descending'):'none'}>
          <button type="button" onClick={()=>setSort({column:key,asc:sort?.column===key?!sort.asc:!['pnl','candles'].includes(key)})}>
            {label}<span aria-hidden="true">{sort?.column===key?(sort.asc?' ▴':' ▾'):' ↕'}</span></button>
          <span className="lab-column-edge" role="separator" tabIndex={0} aria-label={`Resize ${label}`}
            aria-orientation="vertical" onPointerDown={event=>{event.preventDefault();const handle=event.currentTarget;
              drag.current={key,start:handle.parentElement!.offsetWidth,x:event.clientX};handle.setPointerCapture(event.pointerId);}}
            onPointerMove={event=>{const origin=drag.current;if(origin?.key===key){
              const width=Math.max(72,Math.min(520,origin.start+event.clientX-origin.x));setWidths(previous=>({...previous,[key]:width}));}}}
            onLostPointerCapture={()=>{drag.current=null;}} onKeyDown={event=>{
              if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;event.preventDefault();
              const width=Math.max(72,Math.min(520,event.currentTarget.parentElement!.offsetWidth+(event.key==='ArrowRight'?10:-10)));
              setWidths(previous=>({...previous,[key]:width}));}}/></th>)}
          </tr></thead>
        <tbody>{results.map(row=>{
          const researchRow='running' in row?undefined:row;
          const rowSessions=researchRow?.sessions??sessions;
          const date=researchRow?.replayDate??rowSessions?.at(-1);
          const registered=registry&&!researchRow?.runId?openRegistered(row.id):undefined;
          const open=registered?registered:
            researchRow&&rowSessions?.length&&date&&onReviewCandles&&researchRow.status==='completed'
              ?()=>onReviewCandles({resultId:row.id,runId:researchRow.runId??run?.id,symbol:researchRow.instrument,sessions:rowSessions,date,
                bot:researchRow.bot,inspect:true,parameters:researchRow.parameters}):undefined;
          const name=registryNames.get(row.bot)??botName(row.bot);
          const label=`${row.instrument} · ${name}${researchRow?' · '+researchRow.mode:''}`;
          const exactReplay=selectedReplayId===row.id&&(!researchRow?.runId||researchRow.runId===selectedReplayRunId);
          const checked=exactReplay||(!selectedReplayId&&registrySelection===(researchRow?.bot??row.id));
          return <tr key={researchRow?.runId?`${researchRow.runId}:${row.id}`:row.id} aria-selected={checked||undefined} data-selected={checked||undefined} onClick={open}>
            <td>{row.instrument||'—'}</td><th scope="row">{open?<button type="button" aria-label={`${registry?'Inspect':'Open candles for'} ${label}`}
              onClick={event=>{event.stopPropagation();open();}}>{name}</button>:name}</th>
            {researchRow&&(tableMode==='backtests'||registry)&&<td title={researchRow.mode}>{researchRow.mode}</td>}
            {researchRow&&registry&&<td>{show(researchRow.pnl,usd)}</td>}
            {researchRow&&!registry&&<><td>{show(researchRow.pnl,usd)}</td><td>{show(researchRow.drawdown,pct)}</td></>}
            {!registry&&<td>{open?<input type="radio" name={`chart-replay:${projectId}:${deckId}:${cardId}`}
              aria-label={`Load ${label}`} checked={checked} onClick={event=>{event.stopPropagation();if(checked)open();}}
              onChange={open}/>: '—'}</td>}
          </tr>;
        })}</tbody>
      </table>}
      </div>
    </div>;
  }

  return <section className="quant-backtests" aria-label="Quant Backtests">
    <div className="forecast-topbar quant-backtests-toolbar">
      {!!data?.runs.length&&<label>Saved backtest <select value={runId||run?.id||''}
        onChange={e=>{setRunId(e.target.value);setInstrument('');setBot('');setGroupMarkets([]);setGroupBots([]);setRowId('');setChartRows([]);setStart('');setEnd('');}}>
        {data.runs.map(item=><option value={item.id} key={item.id}>{item.title}{item.createdAt?' · '+item.createdAt.slice(0,10):''}</option>)}
      </select></label>}
      {!screenOriginals&&availableMarkets.length>1&&<label>Instrument <select value={instrument} onChange={e=>{setInstrument(e.target.value);setRowId('');setChartRows([]);}}>
        <option value="">All instruments</option>{availableMarkets.map(item=><option key={item}>{item}</option>)}
      </select></label>}
      {!screenOriginals&&availableBots.length>1&&<label>Strategy <select value={bot} onChange={e=>{setBot(e.target.value);setRowId('');setChartRows([]);}}>
        <option value="">All strategies</option>{availableBots.map(item=><option key={item} value={item}>{botName(item)}</option>)}
      </select></label>}
      {rows.some(row=>row.modeKey==='base')&&<button type="button" aria-pressed={screenOriginals}
        onClick={()=>{setScreenOriginals(value=>!value);setRowId('');setChartRows([]);}}>Screen saved originals</button>}
      <button type="button" onClick={()=>setRefresh(n=>n+1)} disabled={loading}>Refresh</button>
    </div>
    {screenOriginals&&<details><summary>Screen group · {passing} of {displayed.length} positive after costs</summary>
      <div className="forecast-topbar quant-backtests-toolbar">
        <label>Instruments<select multiple value={groupMarkets} onChange={e=>setGroupMarkets(Array.from(e.currentTarget.selectedOptions,o=>o.value))}>
          {availableMarkets.map(item=><option key={item}>{item}</option>)}
        </select></label>
        <label>Strategies<select multiple value={groupBots} onChange={e=>setGroupBots(Array.from(e.currentTarget.selectedOptions,o=>o.value))}>
          {availableBots.map(item=><option key={item} value={item}>{botName(item)}</option>)}
        </select></label>
      </div>
      <p>An empty selection includes the full group. This screen uses the displayed saved period and its recorded account state.</p>
    </details>}
    {!!sessions?.length&&<div className="forecast-topbar quant-backtests-toolbar" aria-label="Performance date range">
      <button type="button" aria-pressed={!start&&!end} onClick={()=>{setStart('');setEnd('');}}>Full year</button>
      <button type="button" aria-pressed={start===sessions.at(-30)&&!end} onClick={()=>{setStart(sessions.at(-30)??sessions[0]);setEnd('');}}>Last 30 sessions</button>
      <label>Month <select value={start&&end&&start.slice(0,7)===end.slice(0,7)?start.slice(0,7):''} onChange={e=>{
        const month=sessions.filter(day=>day.startsWith(e.target.value));
        setStart(e.target.value?(month[0]??''):'');setEnd(e.target.value?(month.at(-1)??''):'');
      }}><option value="">Select month</option>{[...new Set(sessions.map(day=>day.slice(0,7)))].map(month=><option key={month}>{month}</option>)}</select></label>
      <label>From <select value={start||sessions[0]} onChange={e=>setStart(e.target.value)}>
        {sessions.filter(day=>!end||day<=end).map(day=><option key={day}>{day}</option>)}
      </select></label>
      <label>Through <select value={end||sessions.at(-1)} onChange={e=>setEnd(e.target.value)}>
        {sessions.filter(day=>!start||day>=start).map(day=><option key={day}>{day}</option>)}
      </select></label>
    </div>}
    {error&&<p className="forecast-error" role="alert">{error}</p>}
    {loading&&<p role="status">{run?'Refreshing saved backtests…':'Reading saved backtests…'}</p>}
    {!loading&&!error&&!run&&<p>No backtests have been saved by this Quant Card.</p>}
    {run&&<>
      <p className="quant-backtests-status" role="status">{comparisons
        ? `${completedComparisons} of ${comparisons.length} Count comparisons saved · ${completedBaselines} baseline${completedBaselines===1?'':'s'} saved`
        : `${statusName[run.status]??run.status} · ${completed} of ${rows.length} simulations saved`}
        {run.start&&run.end&&` · ${run.rangeStart??run.start} to ${run.rangeEnd??run.end}`}
        {run.start&&run.endExclusive&&` · ${run.start} to ${run.endExclusive} (end exclusive)`}</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr>{['Result','Net P&L',...(sessions?['Change vs original']:[]),
          'Drawdown','Peak closing exposure',...(sessions?['Equity']:[])].map(label=>
          <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{displayed.map(row=><tr key={row.id} data-selected={row.id===rowId}>
          <th scope="row">{row.details||sessions?<button type="button" onClick={()=>setRowId(row.id)} aria-pressed={row.id===rowId}>{row.instrument} · {botName(row.bot)}</button>:row.instrument+' · '+botName(row.bot)}
            <small className="backtest-row-context" title={row.reason}>{row.mode}{row.status!=='completed'||row.zeroTrades?' · '+(row.zeroTrades?'Zero trades':statusName[row.status]??row.status):''}
              {screenOriginals&&row.status==='completed'&&' · '+(row.pnl==null?'Profit unavailable':row.pnl>0?'Positive screen':'Screen failed')}</small>
          </th>
          <td><strong>{show(row.pnl,usd)}</strong></td>
          {sessions&&<td>{row.modeKey==='base'?'—':show(delta(row,'base'),usd)}</td>}
          <td>{show(row.drawdown,pct)}</td><td>{show(row.exposure,usd)}</td>
          {sessions&&<td><input type="checkbox" aria-label={`Compare equity for ${row.instrument} ${botName(row.bot)} ${row.mode}`}
            checked={chartRows.includes(row.id)} disabled={row.status!=='completed'||(!chartRows.includes(row.id)&&chartRows.length>=5)}
            onChange={event=>setChartRows(previous=>event.target.checked?[...previous,row.id]:previous.filter(id=>id!==row.id))}/></td>}
        </tr>)}</tbody>
      </table></div>
    </>}
    {selected&&sessions&&onReviewCandles&&<div className="forecast-topbar quant-backtests-toolbar">
      <button type="button" onClick={()=>onReviewCandles({resultId:selected.id,symbol:selected.instrument,sessions,
        date:selected.replayDate??run?.rangeEnd??sessions.at(-1)??''})}>Review saved candles · {selected.instrument} · {botName(selected.bot)} · {selected.mode}</button>
    </div>}
    {!!charted.length&&<section className="quant-backtest-evidence" aria-label="Compared equity curves">
      <h3>Simulated equity curves</h3>
      {charted.map(row=><section key={row.id} aria-label={`${row.instrument} ${botName(row.bot)} ${row.mode}`}>
        <h4>{row.instrument} · {botName(row.bot)} · {row.mode} · {show(row.pnl,usd)}</h4>
        {renderEquity?.(row.details!.equity)}
      </section>)}
    </section>}
    {selected&&details&&<section className="quant-backtest-evidence" aria-label="Selected result evidence">
      <h3>{selected.instrument} · {botName(selected.bot)} · {selected.mode}</h3>
      {!!details.equity.length&&!chartRows.includes(selected.id)&&renderEquity?.(details.equity)}
      <dl className="quant-backtest-metrics">
        {([
          ['Total P&L',selected.pnl],['Original bot P&L',matching(selected,'base')?.pnl],
          ['Count difference',selected.modeKey==='base'?null:delta(selected,'base')],
          ['Costs',selected.costs],['Peak closing exposure',selected.exposure],
          ['Adaptive exit difference',exitDelta],['Volatility sizing difference',volatilityDelta],
          ['Realized P&L',details.realized],['Open P&L',details.open],['Entry sizing impact',details.entryImpact],
          ['Losses avoided',details.lossAvoided],['Gains missed on exits',details.missedGain],
          ['Net exit benefit',details.exitBenefit],['Re-entry fees',details.reentryFees],
          ['Realized pyramid P&L',details.pyramidRealized],['Open pyramid P&L',details.pyramidOpen],
        ] as const).filter(([,value])=>value!=null).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{show(value,usd)}</dd></div>)}
        {selected.capitalEfficiency!=null&&<div><dt>Return on gross capital committed</dt><dd>{show(selected.capitalEfficiency,pct)}</dd></div>}
        {selected.returnRate!=null&&<div><dt>Account return</dt><dd>{show(selected.returnRate,pct)}</dd></div>}
        {selected.trades!=null&&<div><dt>Trades</dt><dd>{selected.trades}</dd></div>}
        {selected.averageHolding!=null&&<div><dt>Average holding period</dt><dd>{show(selected.averageHolding,count)} sessions</dd></div>}
        {selected.fillCount!=null&&<div><dt>Fills in range</dt><dd>{selected.fillCount}</dd></div>}
        {details.drawdownImprovement!=null&&<div><dt>Drawdown improvement</dt><dd>{show(details.drawdownImprovement,pct)}</dd></div>}
        {details.improvedExits!=null&&<div><dt>Matched Count exits</dt><dd>{details.improvedExits} improved · {details.worsenedExits} worsened</dd></div>}
        {!!details.unmatchedExits&&<div><dt>Unmatched Count exits</dt><dd>{details.unmatchedExits}</dd></div>}
        {details.reentryCount!=null&&<div><dt>Re-entries after Count exits</dt><dd>{details.reentryCount}</dd></div>}
      </dl>
      <h4>Simulated fills</h4>
      {details.fills.length?<div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Session</th><th>Side</th><th>Shares</th><th>Price</th><th>Cost</th>
          {showExitFills&&<><th>Exit Count</th><th>Threshold</th></>}</tr></thead>
        <tbody>{details.fills.map(fill=><tr key={fill.id}><td>{fill.session}</td><td>{fill.side}</td>
          <td>{fill.quantity}</td><td>{show(fill.price,usd)}</td><td>{show(fill.tradeCost,usd)}</td>
          {showExitFills&&<><td>{show(fill.countExit?.count,count)}</td><td>{show(fill.countExit?.threshold,count)}</td></>}</tr>)}</tbody>
      </table></div>:<p>No fills were recorded for this simulation.</p>}
      {!!details.countHistory.length&&<>
        <h4>Count and adaptive thresholds</h4>
        <div className="options-table-wrap"><table className="options-table">
          <thead><tr><th>Session</th><th>Position Count</th><th>Sizing Count</th><th>Exit threshold</th><th>Pyramid threshold</th><th>Action</th></tr></thead>
          <tbody>{details.countHistory.map(step=><tr key={step.session}>
            <td>{step.session}</td><td>{show(step.count,count)}</td><td>{show(step.sizingCount,count)}</td>
            <td>{show(step.exitThreshold,count)}</td><td>{show(step.pyramidThreshold,count)}</td><td>{step.action??'—'}</td>
          </tr>)}</tbody>
        </table></div>
      </>}
    </section>}
  </section>;
}
