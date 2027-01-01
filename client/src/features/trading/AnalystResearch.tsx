/**
 * Entity: Trading
 * Relationship: Displays Analyst’s observed markets and sourced Project research in the shared Trading analysis layout.
 */
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { readCanonicalEntityProviderPointers, type CanonicalEntityDirectory } from '../../components/knowledge/canonicalEntityDirectory';
import type { GraphProjectionV1 } from '../../components/knowledge/knowledgeGraphProjection';
import { graphEntryTime } from '../../components/knowledge/knowledgeGraphDates';
import { DEFAULT_SOLARPUNK_COLORS } from '../../components/knowledge/knowledgeGraphProjection';
import { HedgerScreener, type BookSelection } from './AnalystPicks';
import { defaultComparisonSettings, ResearchLines, SecurityComparison, SecurityComparisonControls, TradingAnalysis,
  type AnalysisColumn, type AnalysisRow, type ChartQuote, type Line, type Point, type SecurityRow } from './TradingAnalysis';
import './analystResearch.css';

const tabs = ['Markets', 'News', 'Research', 'Screener'] as const;
const topics = ['Federal Reserve rate', 'Crude oil', 'Gold'] as const;
type Tab = typeof tabs[number];
type Entity = CanonicalEntityDirectory['entities'][number];
type Authority = 'thinkgraph' | 'knowgraph';
type SourceStatus = { status?: string; provider?: string };
type Market = {
  marketSlug: string; eventSlug?: string; question: string; marketUrl: string; resolutionRules?: string; status: string;
  eventDeadline?: string; expectedResolutionAt?: string; observedAt?: string; quoteTimestamp?: string;
  volume?: number; liquidity?: number; outcomes?: {outcome: string; indicativePrice?: number | null}[];
  priceHistory?: {status: string; series: {outcome: string; points: Point[]}[]};
};
type EventResult = SourceStatus & { markets: Market[] };
type Activity = { sessionVolume?: number | null; atr14?: number | null; atrPercent?: number | null; through?: string };
type Bars = SourceStatus & Activity & { symbol: string; feed?: string; bars: {timestamp: string;close: number;volume: number}[] };
type Instrument = { symbol: string; subject: string; cik?: string; sector?: string };
type Article = {url: string; title: string; domain?: string; seendate?: string};
type News = SourceStatus & { articles?: Article[]; series?: Line[]; sources?: Record<string,string> };
type Filing = { formType: string; filedAt: string; filingUrl: string; primaryDocumentUrl?: string; ticker?: string };
type Finding = { id: string; label: string; body: string; authority: Authority; entity: Entity; date?: string; publishedAt?: string; source?: string };
type DocumentMatch = { chunk_id: string; text: string; document_id: string; page_number?: number; similarity?: number;
  document?: { source_name?: string; source_url?: string; publication_date?: string | null } };
type DocumentSearch = { matches?: DocumentMatch[] };
type EvidenceRow = AnalysisRow & { kind: 'Think' | 'Know' | 'SEC filing' | 'Document'; source?: string; url?: string;
  body?: string; date?: string; entity?: Entity; authority?: Authority; evidenceId?: string; page?: number };
type MarketRow = Market & {id: string;label: string; last?: Point; movement?: number; resolution?: string};
type MarketActivity = SourceStatus & {
  marketSlug?: string; quote?: (ChartQuote & { outcome?: string; source:string }) | null;
  trades?: {points:Point[];tradeCount:number;partial:boolean;firstTradeAt?:string;source:string} | null;
};

const money = (n?: number) => Number.isFinite(n) ? Intl.NumberFormat(undefined,{style:'currency',currency:'USD',notation:'compact'}).format(n!) : '—';
const decimal = (n?: number | null) => Number.isFinite(n) ? n!.toFixed(2) : '—';
const pct = (n?: number | null) => Number.isFinite(n) ? (n!*100).toFixed(1)+'%' : '—';
function dateLabel(text?: string) {
  if (!text || !Number.isFinite(Date.parse(text))) return 'Undated';
  return new Date(text).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
}
function sourceLink(raw: string) {
  try { const url=new URL(raw); return ['http:','https:'].includes(url.protocol) ? url.href : undefined; } catch { return undefined; }
}
function sourceDomain(raw?: string) {
  if (!raw) return '';
  try { return new URL(raw).hostname.replace(/^www\./,''); } catch { return raw; }
}

function rememberAnalystContext(subject: string, topic = '') {
  const params=new URLSearchParams(window.location.search);
  if (params.get('workspace')!=='analyst') return;
  params.delete('analystSubject');
  params.delete('analystTopic');
  if(subject)params.set('analystSubject',subject);
  else if(topic)params.set('analystTopic',topic);
  window.history.replaceState(window.history.state,'',window.location.pathname+'?'+params);
}

type ResearchCacheEntry={data:unknown;at:number};
const researchCache=new Map<string,ResearchCacheEntry>();
const researchRequests=new Map<string,Promise<unknown>>();
const researchStorage='liquidaity.analyst.research.cache.v2';
function rememberResearch(url:string,data:unknown){
  const entry={data,at:Date.now()};
  if(researchCache.size>=48)researchCache.delete(researchCache.keys().next().value!);
  researchCache.set(url,entry);
  try{localStorage.setItem(researchStorage,JSON.stringify(Object.fromEntries([...researchCache].slice(-24))))}catch{/* Storage is optional. */}
}
try{
  const stored=JSON.parse(localStorage.getItem(researchStorage)??'{}') as Record<string,ResearchCacheEntry>;
  for(const [url,entry] of Object.entries(stored))if(entry&&typeof entry.at==='number'&&entry.data!==undefined)researchCache.set(url,entry);
}catch{/* Start with the in-memory cache. */}
function useResearch<T>(url: string) {
  const [state,setState]=useState<{url:string;data?:T;error?:boolean}>({url:''});
  useEffect(()=>{
    if (!url) return;
    const exact=researchCache.get(url) as {data:T;at:number}|undefined;
    const fallback=exact?.data;
    if(fallback!==undefined)setState(current=>current.url===url&&current.data===fallback?current:{url,data:fallback});
    if (exact && Date.now()-exact.at<120000) return;
    let disposed=false;
    let pending=researchRequests.get(url) as Promise<T>|undefined;
    if(!pending){
      pending=applicationFetch(url).then(async response=>{if(!response.ok)throw Error();return await response.json() as T;});
      researchRequests.set(url,pending);
      void pending.finally(()=>researchRequests.delete(url)).catch(()=>{});
    }
    void pending.then(data=>{
      if(disposed)return;
      rememberResearch(url,data);
      setState({url,data});
    }).catch(()=>{if(!disposed)setState(current=>current.url===url?{...current,error:true}:{url,data:fallback,error:true});});
    return ()=>{disposed=true;};
  },[url]);
  const exact=state.url===url?state.data:undefined;
  const data=exact??(url?(researchCache.get(url)?.data as T|undefined):undefined);
  return {data,error:state.url===url&&state.error,loading:Boolean(url&&data===undefined)};
}

function eventRows(markets: Market[]): MarketRow[] {
  return markets.map(market=>{
    const series=market.priceHistory?.series[0]?.points ?? [];
    const last=series.at(-1);
    return {...market,id:market.marketSlug,label:market.question,last,
      movement:last && series.length>1 ? (last.value-series[0].value)*100 : undefined,
      resolution:market.expectedResolutionAt || market.eventDeadline};
  });
}

const eventColumns: AnalysisColumn<MarketRow>[] = [
  {label:'Event',value:row=>row.question},
  {label:'Last observed',value:row=>row.last?.value,format:row=>pct(row.last?.value)},
  {label:'Change',value:row=>row.movement,format:row=>row.movement==null?'—':(row.movement>=0?'+':'')+row.movement.toFixed(1)+' pp'},
  {label:'Volume',value:row=>row.volume,format:row=>money(row.volume)},
  {label:'Liquidity',value:row=>row.liquidity,format:row=>money(row.liquidity)},
  {label:'Resolution',value:row=>row.resolution,format:row=>dateLabel(row.resolution)},
  {label:'State',value:row=>row.status},
];

function EventChart({rows,selected,select,activityUrl}: {
  rows:MarketRow[];selected:MarketRow;select:(id:string)=>void;activityUrl:string;
}) {
  const [compare,setCompare]=useState(false);
  const activity=useResearch<MarketActivity>(selected.status==='active' ? activityUrl : '');
  const live=activity.data?.marketSlug===selected.marketSlug ? activity.data : undefined;
  const related=rows.filter(row=>row.eventSlug && row.eventSlug===selected.eventSlug &&
    row.priceHistory?.series.some(series=>series.outcome==='Yes' && series.points.length));
  const comparing=compare&&related.length>1;
  const lines=comparing ? related.flatMap(row=>(row.priceHistory?.series ?? []).filter(series=>series.outcome==='Yes')
    .map(series=>({label:row.question,points:series.points}))) :
    (selected.priceHistory?.series ?? []).map(row=>({label:row.outcome,points:row.points}));
  return <><div className="research-plot research-primary-plot">
    <div className="research-heading"><h3>{comparing?'Related outcomes · Yes':selected.label}</h3>
      {related.length>1&&<button className="research-chip" aria-pressed={comparing} onClick={()=>setCompare(!compare)}>
        {comparing?'Single market':'Compare related'}
      </button>}
      <a href={sourceLink(selected.marketUrl)} target="_blank" rel="noreferrer">Polymarket ↗</a></div>
    {lines.some(line=>line.points.length) ? <ResearchLines label="Polymarket outcome price history" lines={lines} probability
      quote={comparing?undefined:live?.quote ?? undefined} volume={comparing?[]:live?.trades?.points ?? []} />
      : <p className="research-status">{selected.priceHistory?.status==='no_history'?'No historical prices returned.':'Outcome price history is unavailable.'}</p>}
    {!comparing&&live?.quote && <p className="research-kicker">{live.quote.outcome} book · Bid {pct(live.quote.bid ?? undefined)} · Ask {pct(live.quote.ask ?? undefined)}
      {' · '}{new Date(live.quote.timestamp).toLocaleString()}</p>}
    {!comparing&&Boolean(live?.trades?.tradeCount) &&
      <p className="research-kicker">{live!.trades!.tradeCount} recent trades returned · {live!.trades!.partial?'Partial feed window':'Returned feed window'} · hourly notional in USDC</p>}
    {!activity.loading&&selected.status==='active'&&!live?.quote&&!live?.trades?.tradeCount &&
      <p className="research-kicker">Order-book or trade observations unavailable.</p>}
  </div><div className="research-event-grid">
    {rows.filter(row=>row.priceHistory?.series.some(series=>series.points.length)).map(row=><button key={row.id} type="button" className="research-event" aria-pressed={row.id===selected.id} onClick={()=>select(row.id)}>
      <span className="research-event-top"><span className="research-state">{row.status}</span><time>{dateLabel(row.resolution)}</time></span>
      <strong>{row.label}</strong>
      <span className="research-price">{pct(row.last?.value)}
        <small>{row.last ? 'Last observed '+dateLabel(row.last.timestamp) : 'History unavailable'}</small></span>
      <ResearchLines lines={(row.priceHistory?.series ?? []).map(s=>({label:s.outcome,points:s.points}))}
        label={row.label+' probability sparkline'} probability compact />
    </button>)}
  </div>{rows.some(row=>!row.priceHistory?.series.some(series=>series.points.length)) &&
    <p className="research-status">Some records have no returned history. Their status and details are in the grid.</p>}</>;
}

function marketDetails(row: MarketRow) {
  const first=row.outcomes?.[0];
  return <details className="research-inspector" open>
    <summary>Market details</summary>
    <dl><div><dt>Expected resolution</dt><dd>{dateLabel(row.resolution)}</dd></div>
      <div><dt>History through</dt><dd>{row.last ? new Date(row.last.timestamp).toLocaleString() : '—'}</dd></div>
      <div><dt>{row.quoteTimestamp?'Provider quote':'Indicative quote · timestamp unavailable'}</dt><dd>{first?.outcome} {pct(first?.indicativePrice ?? undefined)}</dd></div>
      <div><dt>Total volume</dt><dd>{money(row.volume)}</dd></div><div><dt>Liquidity</dt><dd>{money(row.liquidity)}</dd></div></dl>
    {row.resolutionRules && <p>{row.resolutionRules}</p>}
  </details>;
}

type Security = SecurityRow & Activity & { bars: Bars['bars']; feed?: string };
function returnOver(bars: Bars['bars'], days: number) {
  if (bars.length < 2) return null;
  const start = bars[Math.max(0, bars.length - 1 - days)]?.close;
  const end = bars[bars.length - 1]?.close;
  return typeof start === 'number' && start > 0 && typeof end === 'number' ? (end / start - 1) * 100 : null;
}
function securityRows(prices: Bars[]): Security[] {
  return prices.flatMap(market=>{
    const bars=market.bars.filter(bar=>Number.isFinite(bar.close) && bar.close>0);
    if (bars.length<2) return [];
    const returns=bars.slice(1).map((bar,index)=>bar.close/bars[index].close-1);
    const mean=returns.reduce((a,b)=>a+b,0)/returns.length;
    const vol=Math.sqrt(returns.reduce((sum,value)=>sum+(value-mean)**2,0)/returns.length)*100;
    const price=bars[bars.length-1].close;
    const averageVolume=bars.reduce((sum,bar)=>sum+(Number.isFinite(bar.volume)?bar.volume:0),0)/bars.length;
    const sessionVolume=market.sessionVolume ?? bars[bars.length-1]?.volume ?? null;
    return [{id:market.symbol,label:market.symbol,symbol:market.symbol,bars,feed:market.feed,price,realizedVol:vol,
      sessionVolume,atr14:market.atr14??null,atrPercent:market.atrPercent??null,through:market.through,
      volume:averageVolume,volumeRatio:sessionVolume!=null&&averageVolume>0?sessionVolume/averageVolume:null,
      momentum:returnOver(bars,20),relativeStrength:0,
      returnPct:(price/bars[0].close-1)*100}];
  });
}
function withRelativeStrength(rows: Security[], benchmark: string): Security[] {
  const base=rows.find(row=>row.symbol===benchmark)?.momentum;
  return rows.map(row=>({...row,relativeStrength:row.momentum!=null&&base!=null?row.momentum-base:0}));
}

const securityColumns: AnalysisColumn<Security>[] = [
  {label:'Symbol',value:row=>row.symbol},
  {label:'Sector',value:row=>row.sector,format:row=>row.sector??'—'},
  {label:'Session volume',descendingFirst:true,value:row=>row.sessionVolume,format:row=>row.sessionVolume?.toLocaleString()??'—'},
  {label:'Volume / avg',descendingFirst:true,value:row=>row.volumeRatio,format:row=>row.volumeRatio==null?'—':row.volumeRatio.toFixed(2)+'×'},
  {label:'Momentum 20D',descendingFirst:true,value:row=>row.momentum,format:row=>row.momentum==null?'—':decimal(row.momentum)+'%'},
  {label:'Relative strength',descendingFirst:true,value:row=>row.relativeStrength,format:row=>row.relativeStrength==null?'—':decimal(row.relativeStrength)+' pp'},
  {label:'ATR (14)',descendingFirst:true,value:row=>row.atr14,format:row=>decimal(row.atr14??undefined)},
  {label:'ATR %',descendingFirst:true,value:row=>row.atrPercent,format:row=>row.atrPercent==null?'—':decimal(row.atrPercent)+'%'},
  {label:'Close',value:row=>row.price,format:row=>decimal(row.price)},
  {label:'Period return',value:row=>row.returnPct,format:row=>decimal(row.returnPct)+'%'},
  {label:'Daily volatility',value:row=>row.realizedVol,format:row=>decimal(row.realizedVol)+'%'},
  {label:'Avg. daily volume',descendingFirst:true,value:row=>row.volume,format:row=>Math.round(row.volume??0).toLocaleString()},
  {label:'Through',value:row=>row.bars.at(-1)?.timestamp,format:row=>dateLabel(row.bars.at(-1)?.timestamp)},
];

function findingRows(entities: Entity[], projections: Record<Authority,GraphProjectionV1>): Finding[] {
  return entities.flatMap(entity=>(readCanonicalEntityProviderPointers(entity) ?? []).flatMap(member=>{
    const node=projections[member.authority].nodes.find(row=>row.id===member.entityId);
    const items=Array.isArray(node?.properties?.evidence)?node.properties.evidence:[];
    return items.flatMap(item=>{
      if (!item || typeof item!=='object' || typeof item.id!=='string') return [];
      const storedBody=[item.observation,item.summary,item.content].find(value=>typeof value==='string' && value.trim());
      const withoutRefs=(text:string)=>text.replace(/\bmem_[A-Z0-9]+\b|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b/gi,'').replace(/ {2,}/g,' ').trim();
      const body=storedBody&&withoutRefs(storedBody);
      if (!body) return [];
      const title=typeof item.title==='string' ? withoutRefs(item.title) : '';
      const first=body.split(/(?<=[.!?])\s/)[0];
      const label=title&&title!=='Know' ? title : first.slice(0,128);
      const publishedAt=graphEntryTime(item.citation?.publishedAt)?.dateTime;
      const acquiredAt=graphEntryTime(item.ingestedAt ?? item.createdAt)?.dateTime;
      const excerpt=body.startsWith(label) ? body.slice(label.length).replace(/^[\s.:…–—-]+/,'') : body;
      return [{id:item.id,label,body:first.length>128&&first.startsWith(label) ? body.slice(first.length).trim() : excerpt,
        authority:member.authority,entity,
        date:publishedAt ?? acquiredAt,publishedAt,source:item.citation?.url}];
    });
  })).sort((a,b)=>(b.date ?? '').localeCompare(a.date ?? ''));
}

function nearbyEntities(entity: Entity | undefined, all: Entity[], projections: Record<Authority,GraphProjectionV1>) {
  if (!entity) return [];
  const ids=new Set<string>();
  for (const {authority,entityId} of readCanonicalEntityProviderPointers(entity) ?? []) {
    for (const edge of projections[authority].edges) {
      if (edge.source===entityId) ids.add(authority+':'+edge.target);
      if (edge.target===entityId) ids.add(authority+':'+edge.source);
    }
  }
  return all.filter(row=>row!==entity && readCanonicalEntityProviderPointers(row)?.some(ref=>ids.has(ref.authority+':'+ref.entityId)));
}

function EvidenceTimeline({rows,selected,select,label}: {
  rows:(AnalysisRow & {date?:string; authority?:Authority})[];selected:string;select:(id:string)=>void;label:string;
}) {
  const dated=rows.flatMap(row=>{
    const time=Date.parse(row.date ?? '');
    return Number.isFinite(time)&&time>0 ? [{...row,time}] : [];
  });
  if (!dated.length) return <p className="research-status">No dated records to plot.</p>;
  const min=Math.min(...dated.map(row=>row.time)),max=Math.max(...dated.map(row=>row.time));
  return <svg viewBox="0 0 580 85" role="group" aria-label={label}>
    <path className="research-gridline" d="M24 42H556" />
    {dated.map((row,index)=><circle key={row.id} cx={24+532*(max===min ? .5 : (row.time-min)/(max-min))}
      cy={42+(index%3-1)*9} r={row.id===selected?6:4}
      fill={row.authority==='thinkgraph'?DEFAULT_SOLARPUNK_COLORS.think:row.authority==='knowgraph'?DEFAULT_SOLARPUNK_COLORS.know:'#58bdc7'}
      stroke={row.id===selected?'#fff':'transparent'} tabIndex={0} role="button" aria-label={row.label}
      aria-pressed={row.id===selected} onClick={()=>select(row.id)}
      onKeyDown={event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();select(row.id);}}}>
      <title>{row.label}</title>
    </circle>)}
    <text x="24" y="76">{dateLabel(new Date(min).toISOString())}</text>
    {max!==min&&<text x="556" y="76" textAnchor="end">{dateLabel(new Date(max).toISOString())}</text>}
  </svg>;
}

function NewsAnalysis({news,filings,findings,security}: {news?:News;filings: Filing[];findings: Finding[];security?:Security}) {
  const events=[
    ...filings.map(f=>({id:f.filingUrl,label:(f.ticker ?? 'SEC filing')+' · '+f.formType,date:f.filedAt,
      exactTime:/T.*(?:Z|[+-]\d{2}:?\d{2})$/.test(f.filedAt),source:sourceDomain(f.primaryDocumentUrl ?? f.filingUrl)||'sec.gov',url:f.primaryDocumentUrl ?? f.filingUrl})),
    ...(news?.articles ?? []).flatMap(row=>{
      const date=row.seendate?.replace(/^(\d{4})(\d{2})(\d{2})T(\d\d)(\d\d)(\d\d)Z$/,'$1-$2-$3T$4:$5:$6Z');
      return date && Number.isFinite(Date.parse(date))?[{id:row.url,label:row.title,date,exactTime:false,source:sourceDomain(row.domain ?? row.url)||'GDELT',url:row.url}]:[];
    }),
    ...findings.flatMap(row=>{
      const url=row.source && sourceLink(row.source);
      return url && row.publishedAt && Number.isFinite(Date.parse(row.publishedAt)) ?
        [{id:url,label:row.label,date:row.publishedAt,exactTime:/T.*(?:Z|[+-]\d{2}:?\d{2})$/.test(row.publishedAt),source:sourceDomain(url),url}] : [];
    }).slice(0,8),
  ].filter(row=>row.id && Number.isFinite(Date.parse(row.date))).sort((a,b)=>b.date.localeCompare(a.date));
  if (!events.length) return <p className="research-status">{news?.status==='available'?'No dated source matched.':'Publisher coverage is currently unavailable.'}</p>;
  return <>{news?.status && news.status!=='available' && <p className="research-status">GDELT · {news.status.replaceAll('_',' ')}</p>}
    <TradingAnalysis rows={[...new Map(events.map(row=>[row.id,row])).values()]} label="Dated catalysts" columns={[
    {label:'Observation',value:row=>row.label},{label:'Source',value:row=>row.source},
    {label:'Date',value:row=>row.date,format:row=>dateLabel(row.date)},
  ]} chart={(rows,selected,select)=>{
    const markers=rows.filter(row=>row.exactTime).map(row=>({id:row.id,label:row.label,timestamp:row.date}));
    return <div className="research-plot">
      {security&&markers.length>0 && <><h3>{security.symbol} daily closes and dated releases</h3>
        <ResearchLines label={security.symbol+' closes and publication markers'} lines={[{label:security.symbol,
          points:security.bars.map(bar=>({timestamp:bar.timestamp,value:bar.close}))}]} markers={markers} activeMarker={selected.id} onMarker={select}/>
        <p className="research-kicker">Markers show publication availability within the observed price period. They do not establish market impact.</p></>}
      <h3>Publication timeline</h3>
      <EvidenceTimeline rows={rows} selected={selected.id} select={select} label="Dated source timeline"/>
    </div>;
  }} details={row=><div className="research-inspector"><a href={sourceLink(row.url)} target="_blank" rel="noreferrer">Open original at {row.source} ↗</a></div>} /></>;
}

export function AnalystResearch({ projectId, deckId, cardId, directory, projections, onEntity, visit, onReturn, onPlace, tradingCardId }: {
  projectId:string;deckId:string;cardId:string;directory?:CanonicalEntityDirectory;
  projections:Record<Authority,GraphProjectionV1>;
  onEntity:(entity:Entity,evidence?:{authority:Authority;id:string})=>void;
  visit?: BookSelection; onReturn?:()=>void; onPlace?:(target:BookSelection, latest:boolean)=>void;
  tradingCardId?: string;
}) {
  const [tab,setTab]=useState<Tab>(()=>visit?'Screener':(()=>{
    try{const saved=localStorage.getItem('liquidaity.analyst.tab');return tabs.includes(saved as Tab)?saved as Tab:'Markets';}catch{return 'Markets';}
  })());
  useEffect(()=>{try{localStorage.setItem('liquidaity.analyst.tab',tab);}catch{/* Local storage is optional. */}},[tab]);
  useEffect(()=>{if(visit)setTab('Screener');},[visit]);
  const tradingScope=tradingCardId ? new URLSearchParams({projectId,deckId,cardId:tradingCardId,timeframe:'1Day'}).toString() : '';
  const [traded,setTraded]=useState<{scope:string;symbols:string[]}>({scope:'',symbols:[]});
  useEffect(()=>{
    if(!tradingScope)return undefined;
    const controller=new AbortController();
    void applicationFetch('/api/trading/state?'+tradingScope,{credentials:'include',signal:controller.signal}).then(async response=>{
      if(!response.ok)return null;
      const state=await response.json() as {positions?:{symbol?:string}[];jobs?:{symbol?:string}[]};
      const symbols=[...(state.positions??[]),...(state.jobs??[])].map(row=>row.symbol).filter((symbol):symbol is string=>!!symbol);
      if(!controller.signal.aborted)setTraded({scope:tradingScope,symbols});
      return null;
    }).catch(()=>{/* The Project instrument list remains available independently. */});
    return ()=>controller.abort();
  },[tradingScope]);
  const [subject,setSubject]=useState(()=>new URLSearchParams(window.location.search).get('analystSubject')?.trim().slice(0,150)||'');
  const [filter,setFilter]=useState('');
  const [picker,setPicker]=useState(false);
  const [topic,setTopic]=useState<string>(()=>new URLSearchParams(window.location.search).get('analystTopic')?.trim().slice(0,150)||topics[0]);
  const [general,setGeneral]=useState(()=>new URLSearchParams(window.location.search).has('analystTopic'));
  const [historical,setHistorical]=useState(false);
  const [eventQuery,setEventQuery]=useState('');
  const [eventFilter,setEventFilter]=useState(false);
  const openSubject=(next:string,showGeneral=false)=>{
    setSubject(next);setGeneral(showGeneral);setHistorical(false);
    setFilter('');setPicker(false);setEventFilter(false);setEventQuery('');
    rememberAnalystContext(next,showGeneral?topic:'');
  };
  useEffect(()=>{
    const value=eventQuery.trim();
    if (!general || !eventFilter || value.length<3 || value===topic) return;
    const timer=window.setTimeout(()=>{setTopic(value);rememberAnalystContext('',value);},700);
    return ()=>window.clearTimeout(timer);
  },[eventFilter,eventQuery,topic,general]);
  const [compare,setCompare]=useState(true);
  const [comparisonSettings,setComparisonSettings]=useState(defaultComparisonSettings);
  const [documentQuery,setDocumentQuery]=useState('');
  const [prices,setPrices]=useState<{key:string;subjectScope:string;rows:Bars[];unavailable:boolean}>({
    key:'',subjectScope:'',rows:[],unavailable:false,
  });
  const all=directory?.entities ?? [];
  const entity=all.find(row=>row.canonicalName===subject);
  const related=useMemo(()=>nearbyEntities(entity,all,projections),[entity,all,projections]);
  const companyNames=entity ? [entity,...related].slice(0,8).map(row=>row.canonicalName).join('\n').slice(0,256) : '';
  const scope=new URLSearchParams({projectId,deckId,cardId}).toString();
  const url=(section:string,query:string)=>'/api/trading/analyst-evidence?'+scope+'&'+new URLSearchParams({section,query});
  const catalog=useResearch<{status:string;instruments:Instrument[]}>(directory ? url('instruments','*') : '');
  const confirmed = useMemo(()=>new Set([
    'SPY','GLD','USO', ...(catalog.data?.instruments ?? []).map(row=>row.subject),
  ]),[catalog.data]);
  const investmentSubjects=useMemo(()=>all.filter(row=>confirmed.has(row.canonicalName) || (
    row.graphitiEntityId && projections.knowgraph.nodes.find(node=>node.id===row.graphitiEntityId)?.properties?.evidence
    && nearbyEntities(row,all,projections).filter(peer=>confirmed.has(peer.canonicalName)).length>=2
  )),[all,confirmed,projections]);
  const instruments=useResearch<{status:string;instruments:Instrument[]}>(companyNames ? url('instruments',companyNames) : '');
  const actual=instruments.data?.instruments ?? [];
  const selectedInstrument=actual.find(row=>row.subject===subject);
  const tradedSymbols=traded.scope===tradingScope ? traded.symbols : [];
  const defaultSymbols=[...new Set([...tradedSymbols,...(catalog.data?.instruments ?? []).map(item=>item.symbol)])];
  const symbolKey=entity ? (['SPY','GLD','USO'].includes(subject) ? subject :
    [...new Set(actual.map(row=>row.symbol))].join(',')) : subject ? '' : defaultSymbols.join(',');
  const subjectScope=JSON.stringify([scope,subject]);
  const priceKey=JSON.stringify([subjectScope,symbolKey]);
  useEffect(()=>{
    if (!symbolKey) {setPrices({key:priceKey,subjectScope,rows:[],unavailable:false});return;}
    const controller=new AbortController();
    const requests=symbolKey.split(',').map(async symbol=>{
      const response=await applicationFetch('/api/trading/analyst-evidence?'+scope+'&'+new URLSearchParams({section:'market',query:symbol}),{signal:controller.signal});
      if (!response.ok) throw Error();
      return await response.json() as Bars;
    });
    void Promise.allSettled(requests).then(results=>{
      if (!controller.signal.aborted) setPrices({key:priceKey,subjectScope,
        rows:results.flatMap(result=>result.status==='fulfilled'?[result.value]:[]),
        unavailable:results.some(result=>result.status==='rejected'||!result.value.bars?.length)});
    });
    return ()=>controller.abort();
  },[scope,symbolKey,priceKey,subjectScope]);
  const eventQueryText=subject|| (general ? topic : '');
  const marketTopic=subject||(general?topic:'');
  const marketScope=historical&&tab==='Markets'?'historical':'active';
  const markets=useResearch<EventResult>(tab==='Markets'&&marketTopic ?
    url('prediction',marketTopic)+'&'+new URLSearchParams({marketScope,...(subject?{subject}:{})}) : '');
  const news=useResearch<News>(tab==='News'&&eventQueryText ?url('news',eventQueryText):'');
  const filings=useResearch<{envelopes?:{filing?:Filing}[]}>(selectedInstrument && (tab==='News'||tab==='Research')?url('filings',selectedInstrument.symbol):'');
  const documentQueryText=documentQuery.trim()||entity?.canonicalName||'';
  const documents=useResearch<DocumentSearch>(tab==='Research'&&documentQueryText?url('documents',documentQueryText):'');
  const attached=useMemo(()=>findingRows(entity?[entity,...related.filter(row=>investmentSubjects.includes(row)).slice(0,8)]:
    investmentSubjects,projections),[investmentSubjects,entity,related,projections]);
  const marketList=eventRows(markets.data?.markets ?? []);
  const observedSecurities=prices.subjectScope===subjectScope ? securityRows(prices.rows) : [];
  const benchmarkSymbols=observedSecurities.map(row=>row.symbol);
  const activeComparisonSettings=benchmarkSymbols.includes(comparisonSettings.benchmark) ? comparisonSettings :
    {...comparisonSettings,benchmark:benchmarkSymbols[0]??''};
  const securities=withRelativeStrength(observedSecurities,activeComparisonSettings.benchmark).map(row=>{
    const match=actual.find(item=>item.symbol===row.symbol)??catalog.data?.instruments.find(item=>item.symbol===row.symbol);
    return {...row,sector:match?.sector??row.sector};
  });
  const summaryLine=(row:Security):Line=>({label:row.symbol,points:row.bars.map(bar=>({timestamp:bar.timestamp,value:bar.close}))});
  const realFilings=(filings.data?.envelopes ?? []).flatMap(row=>row.filing?[{...row.filing,ticker:selectedInstrument?.symbol}]:[]);
  const predictions=marketList.length ? <section className="research-predictions" aria-label="Prediction markets">
    <div className="research-heading"><h3>Prediction markets</h3><span className="research-kicker">Polymarket event contracts</span></div>
    <TradingAnalysis key={marketTopic+marketScope} rows={marketList} columns={eventColumns} label="Prediction markets"
      chart={(rows,selected,select)=><EventChart rows={rows} selected={selected} select={select}
        activityUrl={url('market-activity','')+'&'+new URLSearchParams({marketSlug:selected.marketSlug})} />} details={marketDetails}/>
  </section>
    : marketTopic ? <p className="research-status">{markets.loading?'Loading prediction markets…':markets.error||markets.data?.status==='provider_unavailable'?
      'Polymarket is temporarily unavailable.':`No ${marketScope} prediction markets matched ${marketTopic}.`}</p> : null;
  const priceCharts=securities.length ? <TradingAnalysis key={subjectScope} rows={securities} columns={securityColumns}
    label="Observed securities" pinChartSelection
    chart={(rows,selected,select)=><div className="research-plot">
      {rows.length>1&&<div className="research-heading"><h3>{compare?'Security comparison':selected.symbol+' · Daily closes'}</h3>
        <button type="button" className="research-chip" aria-pressed={compare} onClick={()=>setCompare(!compare)}>{compare?'Show price history':'Compare securities'}</button></div>}
      {compare&&rows.length>1 ? <SecurityComparison rows={rows} selected={selected} select={select} settings={activeComparisonSettings}/>
        : <ResearchLines label={selected.symbol+' daily closes'} lines={[summaryLine(selected)]}/>}
    </div>} details={row=>{
      const name=actual.find(item=>item.symbol===row.symbol)?.subject ??
        catalog.data?.instruments.find(item=>item.symbol===row.symbol)?.subject ?? row.symbol;
      const target=investmentSubjects.find(item=>item.canonicalName===name);
      return <div className="research-inspector">
        {target&&<button className="research-link" onClick={()=>onEntity(target)}>{name} · Open Entity and Works ↗</button>}
        <p>Alpaca {row.feed?.toUpperCase()} · daily closes · {row.bars.length} observed sessions</p>
        {compare&&securities.length>1&&<SecurityComparisonControls settings={activeComparisonSettings} onChange={setComparisonSettings} benchmarks={benchmarkSymbols}/>}
      </div>;
    }} />
    : <p className="research-status">{instruments.loading||(!subject&&catalog.loading&&!catalog.error)||prices.key!==priceKey?'Reading matched instruments…':entity&&!actual.length?
      'No uniquely matched listed security for this subject or its connected Entities.':'No price history returned.'}</p>;
  const evidenceRows:EvidenceRow[]=[
    ...attached.map(row=>({id:row.authority+':'+row.id,label:row.label,
      kind:row.authority==='knowgraph'?'Know' as const:'Think' as const,date:row.date,source:row.source,
      body:row.body,entity:row.entity,authority:row.authority,evidenceId:row.id})),
    ...realFilings.map(row=>({id:row.filingUrl,label:`${row.ticker??'SEC'} ${row.formType}`,kind:'SEC filing' as const,
      date:row.filedAt,source:sourceDomain(row.primaryDocumentUrl??row.filingUrl)||'sec.gov',url:row.primaryDocumentUrl??row.filingUrl})),
    ...(documents.data?.matches??[]).map(row=>({id:'document:'+row.chunk_id,
      label:`${row.document?.source_name??row.document_id} · page ${row.page_number??'—'}`,kind:'Document' as const,
      date:row.document?.publication_date??undefined,source:sourceDomain(row.document?.source_url)||'document',url:row.document?.source_url,
      body:row.text,page:row.page_number})),
  ];
  let body:ReactNode;
  if(tab==='Markets') body=<>
    {priceCharts}
    {predictions}
  </>;
  else if(tab==='Screener') body=<HedgerScreener projectId={projectId} deckId={deckId} cardId={cardId}
    visit={visit} onReturn={onReturn} onPlace={onPlace}/>;
  else if(tab==='News') body=<>{news.loading||filings.loading?<p className="research-status">Reading dated sources…</p>:null}
    <NewsAnalysis news={news.data} filings={realFilings} findings={attached} security={securities.find(row=>row.symbol===selectedInstrument?.symbol)}/></>;
  else body=<>
    <div className="research-heading">
      <label className="research-evidence-search">Search documents<input aria-label="Search research documents"
        value={documentQuery} onChange={event=>setDocumentQuery(event.target.value)} placeholder={entity?.canonicalName??'Search a research topic'}/></label>
    </div>
    {documents.loading&&<p className="research-status">Reading indexed research passages…</p>}
    {evidenceRows.length ? <TradingAnalysis key="research-evidence" rows={evidenceRows} label="Research evidence" columns={[
      {label:'Evidence',value:row=>row.label},{label:'Type',value:row=>row.kind,format:row=>
        row.authority?<span style={{color:row.authority==='thinkgraph'?DEFAULT_SOLARPUNK_COLORS.think:DEFAULT_SOLARPUNK_COLORS.know}}>{row.kind}</span>:row.kind},
      {label:'Source',value:row=>row.source??'—'},{label:'Date',value:row=>row.date,format:row=>dateLabel(row.date)},
    ]} chart={(rows,selected,select)=><div className="research-plot">
      <EvidenceTimeline rows={rows} selected={selected.id} select={select} label="Research evidence timeline"/>
    </div>} details={row=><div className="research-inspector">
      {row.body&&<p>{row.body}</p>}
      {row.page&&<p>Page {row.page}</p>}
      {row.url&&<a href={sourceLink(row.url)} target="_blank" rel="noreferrer">Open original source ↗</a>}
      {row.entity&&row.evidenceId&&<button type="button" className="research-link" onClick={()=>onEntity(row.entity!,{authority:row.authority!,id:row.evidenceId!})}>
        Open {row.entity.canonicalName} evidence ↗
      </button>}
    </div>}/> : <p className="research-status">{documents.loading?'Reading evidence…':'No readable evidence matched this Entity or document search.'}</p>}
  </>;
  return <section className="analyst-research trading-workspace" aria-label="Analyst workspace">
    <header className="research-header"><div><h2>Analyst</h2><p>{entity?.canonicalName ?? (general?'General market intelligence':'Project research')}</p></div>
      <div className="research-subject"><button className="research-chip" aria-expanded={picker} onClick={()=>setPicker(!picker)}>{subject||'Filter by Project Entity'} ▾</button>
        {picker&&<div className="research-picker"><label>Find a Project Entity <input autoFocus value={filter} onChange={e=>setFilter(e.target.value)} /></label>
          {subject||general?<button onClick={()=>openSubject('')}>Project overview</button>:null}
          <button onClick={()=>openSubject('',true)}>General market intelligence</button>
          {investmentSubjects.filter(row=>row.canonicalName.toLowerCase().includes(filter.toLowerCase())).slice(0,7).map(row=><button key={row.canonicalName}
            onClick={()=>openSubject(row.canonicalName)}>{row.canonicalName}</button>)}
          {!directory&&<p className="research-status">Project directory is unavailable.</p>}</div>}</div>
    </header>
    <nav aria-label="Analyst views" className="research-tabs">{tabs.map(item=><button key={item} aria-current={tab===item?'page':undefined}
      onClick={()=>setTab(item)}>{item}</button>)}</nav>
    {tab==='Markets'&&general&&<div className="research-heading research-topics"><div>
      {general&&topics.map(item=><button className="research-chip" key={item} aria-pressed={topic===item}
        onClick={()=>{setTopic(item);setEventQuery('');setEventFilter(false);rememberAnalystContext('',item);}}>{item}</button>)}
      <button className="research-chip" aria-pressed={historical} onClick={()=>setHistorical(!historical)}>Historical</button>
      {general&&<button className="research-chip" aria-expanded={eventFilter} onClick={()=>setEventFilter(!eventFilter)}>Find event</button>}
      {general&&eventFilter&&<input autoFocus aria-label="Prediction market question" placeholder="Search event questions"
        value={eventQuery} onChange={e=>setEventQuery(e.target.value)} maxLength={150}
        onKeyDown={e=>{if(e.key==='Escape')setEventFilter(false);}}/>}
    </div></div>}
    <div className="research-workspace">{body}</div>
    {prices.key===priceKey&&prices.unavailable&&securities.length>0&&tab==='Markets'&&<p className="research-status">Some requested security histories did not return.</p>}
  </section>;
}
