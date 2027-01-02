/**
 * Entity: Trading
 * Relationship: Displays Hedger's Jev screening workspace and preserves original Candidate Book evidence and authorship.
 * Entity: Creative Canvas
 * Relationship: Shares the saved Book reader and price chart and opens an exact candidate from its publication.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import RightGlassDrawer from '../../components/graph/RightGlassDrawer';
import { optionMoney } from './OptionPayoff';

export type CandidatePick = {
  symbol:string; status:string; reason?:string; cutoff:string; forecastId?:string;
  marketData?:{feed:string};
  normalized?:{outcome?:string; probabilities?:Record<string,number>};
  history?:{timestamp:string;close:number}[]; evidenceRefs?:string[];
  sector?:string; cik?:string; peerCount?:number;
  discovery?: { relative20:number; relative5:number; return1:number; relativeVolume:number; averageDollarVolume:number;
    breakoutDistance:number; realizedDailyVolatility:number; dailyVolatilityChange:number };
  native?:{verdict?:{probabilities?:Record<string,number>};attractiveness?:{score:number};
    sufficiency?:{choice:string};horizonDriver?:{choice:string}};
  swingMetadata?: {sector?:string|null;marketCapUsd?:number;marketCapSource?:string;cik?:string};
  swing?: {version:string;direction:'long'|'short';eligible:boolean;rejections:string[];
    score:number;directionScores?:Record<string,number>;factors?:Record<string,number|null>;
    weights?:Record<string,number>;rank?:number|null;combinedScore?:number|null;
    diversifiedOut?:boolean;options?:Record<string,unknown>};
};
export type Basket = {benchmark:string; timeframe:string;horizon:number;cutoff:string|null;candidates:CandidatePick[];
  objective?:string; candidateBookId?:string; shortlist?:string[]; asOf?:string; ranking?:string; status?:string;
  fundamentalCandidates?:string[];
  producer?:string; requestedCutoff?:string | null;
  methodology?:{name?:string;version?:string;timeframe?:string;direction?:string;
    weights?:Record<string,number>;combine?:string;ranked?:number;eligible?:number;measured?:number;rejected?:number};
  coverage?: { seeds:number; measured:number; universe:string; errors:string[]; barsFeed:string }};
type SavedScreen = {forecastId:string;savedAt?:string;candidateCount:number;producer?:string};
export type ScreenPage = {forecasts:SavedScreen[];nextOffset:number|null};

function savedScreenLabel(screen:SavedScreen) {
  const date = screen.savedAt && new Date(screen.savedAt).toLocaleString(undefined,
    { month:'short', day:'numeric', hour:'numeric', minute:'2-digit', second:'2-digit', timeZone:'America/New_York' });
  return `${screen.producer || 'Analyst'} · ${date || 'Just saved'} · ${screen.candidateCount} stocks`;
}

export async function readScreen<T>(query:string, signal?:AbortSignal):Promise<T> {
  const response=await applicationFetch('/api/trading/forecasts?'+query,{credentials:'include',signal});
  const data=await response.json();
  if (!response.ok) throw new Error(data.error||data.detail||'Saved screens unavailable.');
  return data;
}

export function PriceSparkline({ bars, expanded = false }: { expanded?: boolean; bars: {timestamp:string;close:number}[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const surface = canvas.current;
    const context = surface?.getContext('2d');
    if (!surface || !context || bars.length < 2) return;
    const low = Math.min(...bars.map(bar=>bar.close)), high = Math.max(...bars.map(bar=>bar.close));
    context.clearRect(0,0,surface.width,surface.height);
    context.strokeStyle = bars.at(-1)!.close >= bars[0].close ? '#79d0bd' : '#e3919a';
    context.lineWidth = expanded ? 5 : 2;
    context.beginPath();
    bars.forEach((bar,index) => {
      const x = 2 + index * (surface.width - 4) / (bars.length - 1);
      const y = high === low ? surface.height / 2 : 2 + (high - bar.close) * (surface.height - 4) / (high - low);
      if (index) context.lineTo(x,y);
      else context.moveTo(x,y);
    });
    context.stroke();
  },[bars, expanded]);
  return bars.length>=2?<canvas ref={canvas} width={expanded ? 1000 : 200} height={expanded ? 220 : 44} style={expanded ? {width:'100%',height:'100%'} : undefined} role="img" aria-label={bars.length+' observed closes'} />:
    <span>Price history unavailable</span>;
}

export type BookSelection = {bookId:string; symbol:string};

export function HedgerScreener({projectId,deckId,cardId,visit,onReturn,onPlace}: {
  projectId:string; deckId:string; cardId:string; visit?:BookSelection;
  onReturn?:()=>void; onPlace?:(target:BookSelection, latest:boolean)=>void;
}) {
  const [symbols,setSymbols]=useState('');
  const [benchmark,setBenchmark]=useState('SPY');
  const [screenEnd,setScreenEnd]=useState('');
  const [evidenceText,setEvidenceText]=useState('');
  const [methodology,setMethodology]=useState<'jev'|'swing'|'combined'>('jev');
  const [swingDirection,setSwingDirection]=useState<'both'|'long'|'short'>('both');
  const [swingMinDollar,setSwingMinDollar]=useState('5000000');
  const [swingMaxSpread,setSwingMaxSpread]=useState('60');
  const [swingMinRvol,setSwingMinRvol]=useState('');
  const [swingMinAtr,setSwingMinAtr]=useState('');
  const [swingMaxAtr,setSwingMaxAtr]=useState('');
  const [swingMinAdr,setSwingMinAdr]=useState('');
  const [swingMinCap,setSwingMinCap]=useState('');
  const [swingMaxCap,setSwingMaxCap]=useState('');
  const [swingSectors,setSwingSectors]=useState('');
  const [swingOptions,setSwingOptions]=useState(false);
  const basketKey='liquidaity.analyst.screener.basket.'+projectId+':'+deckId+':'+cardId;
  const rememberBasket=(value:Basket)=>{try{localStorage.setItem(basketKey,JSON.stringify(value));}catch{/* Storage is optional. */}};
  const [basket,setBasket]=useState<Basket|undefined>(()=>{try{const saved=localStorage.getItem(basketKey);return saved?JSON.parse(saved) as Basket:undefined}catch{return undefined}});
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [showInputs,setShowInputs]=useState(false);
  const [showBooks,setShowBooks]=useState(false);
  const [selected,setSelected]=useState<string>();
  const [screens,setScreens]=useState<ScreenPage>({forecasts:[],nextOffset:null});
  const [loading,setLoading]=useState(true);
  const scope=new URLSearchParams({projectId,deckId,cardId,kind:'analyst_fundamental_screen'}).toString();
  useEffect(()=>{
    const controller=new AbortController();
    void (async()=>{
      try {
        const page=await readScreen<ScreenPage>(scope+'&limit=8',controller.signal);
        if(controller.signal.aborted)return;
        setScreens(page);
        const last=(()=>{try{return localStorage.getItem('liquidaity.analyst.screener.last')||undefined}catch{return undefined}})();
        const requested = visit?.bookId ?? (page.forecasts.some(row=>row.forecastId===last)?last:undefined);
        if(requested) {
          const saved=await readScreen<Basket>(scope+'&forecastId='+encodeURIComponent(requested),controller.signal);
          if(controller.signal.aborted)return;
          if(visit && (saved.candidateBookId !== requested || !saved.candidates.some(c=>c.symbol===visit.symbol)))
            throw new Error('The original Book selection is unavailable.');
          setBasket(saved);
          setSelected(visit?.symbol);
        }
      }catch(failure){if(!controller.signal.aborted)setError(failure instanceof Error?failure.message:'Saved screens unavailable.');}
      finally{if(!controller.signal.aborted)setLoading(false);}
    })();
    return ()=>controller.abort();
  },[scope,visit]);
  const openSaved=async(forecastId:string)=>{
    setBusy(true);setError('');
    try {
      const saved=await readScreen<Basket>(scope+'&forecastId='+encodeURIComponent(forecastId));
      setBasket(saved);rememberBasket(saved);
      try{localStorage.setItem('liquidaity.analyst.screener.last',forecastId)}catch{/* Local storage is optional. */}
      setShowInputs(false);setShowBooks(false);setSelected(undefined);
    }catch(failure){setError(failure instanceof Error?failure.message:'Saved screen unavailable.');}
    finally{setBusy(false);}
  };
  const loadOlder=async()=>{
    if(screens.nextOffset==null)return;
    setBusy(true);setError('');
    try {
      const page=await readScreen<ScreenPage>(scope+'&limit=8&offset='+screens.nextOffset);
      setScreens(current=>({forecasts:[...current.forecasts,...page.forecasts],nextOffset:page.nextOffset}));
    }catch(failure){setError(failure instanceof Error?failure.message:'Saved screens unavailable.');}
    finally{setBusy(false);}
  };
  const candidates=symbols.split(/[\s,]+/).filter(Boolean).map(ticker=>ticker.toUpperCase());
  const swingRequest = () => {
    if (methodology === 'jev') return undefined;
    const optional = (value:string) => value.trim()===''?undefined:Math.max(0,Number(value));
    const filters:Record<string,unknown>={};
    const values:[string,string][] = [
      ['minAverageDollarVolume',swingMinDollar],['maxSpreadBps',swingMaxSpread],
      ['minRelativeVolume',swingMinRvol],['minAtrPercent',swingMinAtr],['maxAtrPercent',swingMaxAtr],
      ['minAverageDailyRangePercent',swingMinAdr],['minMarketCap',swingMinCap],['maxMarketCap',swingMaxCap],
    ];
    for(const [key,value] of values){
      const number=optional(value);
      if(number!==undefined&&Number.isFinite(number))
        filters[key]=(key==='minMarketCap'||key==='maxMarketCap')?number*1_000_000_000:number;
    }
    if(swingSectors.trim())filters.sectors=swingSectors.split(',').map(value=>value.trim()).filter(Boolean);
    return {timeframe:'1Day',direction:swingDirection,filters,
      options:{requireAvailable:swingOptions,minContracts:swingOptions?4:0,minOpenInterest:swingOptions?100:0}};
  };
  const scan=async(names?:string[])=>{
    if (!cardId || busy || loading) return;
    setBusy(true);setError('');
    try {
      const body:{projectId:string;deckId:string;cardId:string;benchmark:string;candidates?:string[];end?:string;
        evidenceRefs?:Record<string,string[]>;methodology:'jev'|'swing'|'combined';swing?:ReturnType<typeof swingRequest>}=
        {projectId,deckId,cardId,benchmark,candidates:names,methodology,swing:swingRequest()};
      if(names){
        if(screenEnd)body.end=new Date(screenEnd+'T23:59:59Z').toISOString();
        const evidenceRefs:Record<string,string[]>={};
        for(const line of evidenceText.split(/\n/)){
          const separator=line.indexOf(':');
          if(separator<1)continue;
          const symbol=line.slice(0,separator).trim().toUpperCase();
          const ids=line.slice(separator+1).split(/[,\s]+/).filter(Boolean);
          if(symbol&&ids.length)evidenceRefs[symbol]=ids;
        }
        if(Object.keys(evidenceRefs).length)body.evidenceRefs=evidenceRefs;
      }
      const response=await applicationFetch('/api/trading/stock-picker',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body)});
      const data=await response.json();
      if (!response.ok || !Array.isArray(data.candidates)) throw new Error(data.error||data.detail||'Scan unavailable.');
      setBasket(data);rememberBasket(data);
      if(data.candidateBookId){
        try{localStorage.setItem('liquidaity.analyst.screener.last',data.candidateBookId)}catch{/* Local storage is optional. */}
        const summary:SavedScreen={forecastId:data.candidateBookId,candidateCount:data.candidates.length};
        setScreens(current=>({forecasts:[summary,...current.forecasts],nextOffset:current.nextOffset==null?null:current.nextOffset+1}));
      }
      setShowInputs(false);
      setSelected(undefined);
    }catch(failure){setError(failure instanceof Error?failure.message:'Scan unavailable.');}
    finally {setBusy(false);}
  };
  const rank=new Map(basket?.shortlist?.map((symbol,index)=>[symbol,index+1]));
  const ranked=[...(basket?.candidates??[])].sort((left,right)=>(rank.get(left.symbol)??Infinity)-(rank.get(right.symbol)??Infinity));
  const discovered=basket?.coverage;
  const discoveredCompanies=basket?.fundamentalCandidates??[];
  const pct=(value:number)=>(value*100).toFixed(1)+'%';
  return <section className="analyst-screener portfolio-plans" aria-label="Screener">
    <header><h2>Screener</h2>{cardId&&<div>
      {visit && onReturn && <button type="button" onClick={onReturn}>← Return to publication</button>}
      {screens.forecasts.length>0&&<button type="button" aria-expanded={showBooks}
        onClick={()=>{setShowBooks(!showBooks);setShowInputs(false);}}>Saved books</button>}
      <button type="button" aria-expanded={showInputs} onClick={()=>{setShowInputs(!showInputs);setShowBooks(false);}}>{showInputs?'Close screen setup':'New screen'}</button>
    </div>}</header>
    {cardId&&<RightGlassDrawer isOpen={showInputs} title="New screen" onClose={()=>setShowInputs(false)}
      onOpen={()=>setShowInputs(true)} storageKey="liquidaity.analyst.screener.setup" compact defaultWidth={340}
      collapsedLabel={null} dataTestId="analyst-screener-inspector">
      {showInputs&&<form className="portfolio-plan-form" onSubmit={event=>{event.preventDefault();void scan(candidates);}}>
      <label>Symbols <small>(2–8)</small><input value={symbols} onChange={event=>setSymbols(event.target.value)}
        maxLength={104} required /></label>
      <label>Benchmark<input value={benchmark} onChange={event=>setBenchmark(event.target.value.toUpperCase())} maxLength={12} required /></label>
      <label>Data cutoff<input type="date" aria-label="Data cutoff" value={screenEnd}
        onChange={event=>setScreenEnd(event.target.value)} /></label>
      <div role="group" aria-label="Screening methodology">
        {(['jev','swing','combined'] as const).map(method =>
          <button key={method} type="button" aria-pressed={methodology===method}
            onClick={()=>setMethodology(method)}>{method==='jev'?'JEV':method==='swing'?'Swing':'Combined'}</button>)}
      </div>
      {methodology!=='jev'&&<>
        <label>Direction<select aria-label="Direction" value={swingDirection}
          onChange={event=>setSwingDirection(event.target.value as 'both'|'long'|'short')}>
          <option value="both">Long + short</option><option value="long">Long</option><option value="short">Short</option>
        </select></label>
        <label>Min avg daily $ volume<input aria-label="Minimum average daily dollar volume" type="number" min="0"
          value={swingMinDollar} onChange={event=>setSwingMinDollar(event.target.value)} /></label>
        <label>Max spread <small>(bps)</small><input aria-label="Maximum bid ask spread" type="number" min="0"
          value={swingMaxSpread} onChange={event=>setSwingMaxSpread(event.target.value)} /></label>
        <label>Min RVOL<input aria-label="Minimum relative volume" type="number" min="0" step="0.1"
          value={swingMinRvol} onChange={event=>setSwingMinRvol(event.target.value)} /></label>
        <label>Min ATR %<input aria-label="Minimum ATR percent" type="number" min="0" step="0.1"
          value={swingMinAtr} onChange={event=>setSwingMinAtr(event.target.value)} /></label>
        <label>Max ATR %<input aria-label="Maximum ATR percent" type="number" min="0" step="0.1"
          value={swingMaxAtr} onChange={event=>setSwingMaxAtr(event.target.value)} /></label>
        <label>Min ADR %<input aria-label="Minimum average daily range percent" type="number" min="0" step="0.1"
          value={swingMinAdr} onChange={event=>setSwingMinAdr(event.target.value)} /></label>
        <label>Min market cap <small>($B)</small><input aria-label="Minimum market cap" type="number" min="0" step="0.1"
          value={swingMinCap} onChange={event=>setSwingMinCap(event.target.value)} /></label>
        <label>Max market cap <small>($B)</small><input aria-label="Maximum market cap" type="number" min="0" step="0.1"
          value={swingMaxCap} onChange={event=>setSwingMaxCap(event.target.value)} /></label>
        <label style={{gridColumn:'1 / -1'}}>Sectors <small>(comma separated; blank = all)</small>
          <input aria-label="Industry sectors" value={swingSectors} onChange={event=>setSwingSectors(event.target.value)} /></label>
        <label style={{gridColumn:'1 / -1'}}><input type="checkbox" checked={swingOptions}
          onChange={event=>setSwingOptions(event.target.checked)} /> Require listed, liquid options</label>
      </>}
      <label style={{gridColumn:'1 / -1'}}>Evidence IDs by symbol
        <textarea aria-label="Evidence IDs by symbol" value={evidenceText} maxLength={4000}
          onChange={event=>setEvidenceText(event.target.value)} placeholder={'RKLB: know-id, know-id\nPL: know-id'} rows={2}/>
      </label>
      <div>
        <button type="button" disabled={busy||loading||!benchmark} onClick={()=>void scan()}>Discover stocks</button>
        <button type="submit" disabled={loading||busy||candidates.length<2||candidates.length>8}>
          {methodology==='jev'?'Screen fundamentals':methodology==='swing'?'Screen selected':'Screen combined'}</button>
      </div>
    </form>}
    </RightGlassDrawer>}
    {loading&&!basket&&<p role="status">Loading saved screens…</p>}
    {busy&&<p role="status">Reading screen…</p>}
    {!cardId&&<p>Stock screening is unavailable.</p>}
    {error&&<p role="alert">{error}</p>}
    {showBooks&&screens.forecasts.length>0&&<nav className="analyst-saved-screens" aria-label="Saved Candidate Books">
      {screens.forecasts.map(screen=><button key={screen.forecastId} type="button" disabled={busy}
        aria-current={basket?.candidateBookId===screen.forecastId}
        onClick={()=>void openSaved(screen.forecastId)}>{savedScreenLabel(screen)}</button>)}
      {screens.nextOffset!=null&&<button type="button" disabled={busy} onClick={()=>void loadOlder()}>Older screens</button>}
    </nav>}
    {!loading&&!busy&&!basket&&!error&&cardId&&<p role="status">No screen selected. New screen opens the setup.</p>}
    {basket&&<>
      <p className="analyst-screen-meta">{discovered ? `${discovered.measured} of ${discovered.seeds} measured · ${discovered.universe} · ${discovered.barsFeed.toUpperCase()} bars` :
        `${ranked.length} stocks · ${basket.benchmark} benchmark · ${basket.objective ?? (basket.horizon+' bars')}`}
        {' · '}{basket.cutoff ? 'Data through '+new Date(basket.cutoff).toLocaleString() : 'Common cutoff unavailable'}
        {basket.candidateBookId && ` · ${basket.producer || 'Hedger'} · Requested cutoff ${basket.requestedCutoff
          ? new Date(basket.requestedCutoff).toLocaleString() : 'unrecorded'}`}</p>
      {basket.methodology&&<p className="analyst-screen-meta">
        {basket.methodology.name??'Screen'} {basket.methodology.version??''} · {basket.methodology.ranked??ranked.length} ranked
        {basket.methodology.measured!=null&&` · ${basket.methodology.measured} measured`}
        {basket.methodology.rejected!=null&&` · ${basket.methodology.rejected} rejected`}
        {basket.methodology.combine&&` · ${basket.methodology.combine}`}
      </p>}
      {discovered&&!ranked.length&&<p role="status">{basket.status?.replaceAll('_',' ') || 'No comparable bars'}</p>}
      {!!discovered?.errors.length&&<p role="status">Unavailable source {discovered.errors.join(', ')}</p>}
      {discovered&&discoveredCompanies.length>=2&&<button type="button" disabled={busy}
        onClick={()=>void scan(discoveredCompanies)}>Screen {discoveredCompanies.length} companies</button>}
      <div className="analyst-screen-grid">
      {ranked.map(pick=>{
        const bars=pick.history?.filter(bar=>Number.isFinite(bar.close)&&bar.close>0)??[];
        const last=bars.at(-1),first=bars[0];
        return <article key={pick.symbol} className="analyst-stock">
          <header><strong>{pick.symbol}</strong>{rank.has(pick.symbol)&&<span>#{rank.get(pick.symbol)}</span>}</header>
          {pick.sector&&<small>{pick.sector}</small>}
          <small>{pick.discovery ? pct(pick.discovery.relative20)+' vs '+basket.benchmark+' · 20 sessions' :
            rank.has(pick.symbol)?'Shortlisted':pick.normalized?.outcome==='exclude'?'Screened out':
            pick.normalized?.outcome?.replaceAll('_',' ') || (pick.status==='complete'?'Screened':pick.status==='error'?'Error':'Needs data')}</small>
          {pick.swing&&<small>{pick.swing.eligible
            ? `${pick.swing.direction==='long'?'Long':'Short'} swing · score ${pick.swing.score.toFixed(1)}`
              +(pick.swing.combinedScore!=null?` · combined ${pick.swing.combinedScore.toFixed(1)}`:'')
            : 'Rejected · '+pick.swing.rejections.slice(0,3).join(', ').replaceAll('_',' ')}</small>}
          <div><PriceSparkline bars={bars} />{last&&first&&<small title={`${first.timestamp.slice(0,10)} to ${last.timestamp.slice(0,10)}`}>
            {optionMoney(last.close)} · {((last.close/first.close-1)*100).toFixed(1)}% · {bars.length} closes
            {pick.marketData?.feed && ' · '+pick.marketData.feed.toUpperCase()}</small>}</div>
          <button type="button" aria-label={pick.symbol+' evidence'} aria-expanded={selected===pick.symbol}
            onClick={()=>setSelected(selected===pick.symbol?undefined:pick.symbol)}>Evidence</button>
          {selected===pick.symbol&&<RightGlassDrawer isOpen title={pick.symbol} onClose={()=>setSelected(undefined)}
            storageKey="liquidaity.analyst.screener.inspector" collapsedLabel={null} compact defaultWidth={340}
            dataTestId="analyst-screener-evidence">
          <section className="portfolio-plan-wide" aria-label={pick.symbol+' forecast evidence'}>
            {onPlace && basket.candidateBookId && (pick.history?.length ?? 0) >= 2 &&
              <div>
                <button type="button" onClick={()=>onPlace({bookId:basket.candidateBookId!,symbol:pick.symbol},false)}>Pin chart to Home</button>
                <button type="button" onClick={()=>onPlace({bookId:basket.candidateBookId!,symbol:pick.symbol},true)}>Follow latest Book on Home</button>
              </div>}
            {pick.reason&&<p>{pick.reason}</p>}
            {pick.swingMetadata?.sector&&<p>Sector {pick.swingMetadata.sector}</p>}
            {pick.swingMetadata?.marketCapUsd!=null&&<p>Market cap {optionMoney(pick.swingMetadata.marketCapUsd)}</p>}
            {pick.swing&&<div>
              <p>{pick.swing.direction} swing score {pick.swing.score.toFixed(1)}
                {pick.swing.combinedScore!=null&&` · combined ${pick.swing.combinedScore.toFixed(1)}`}</p>
              {pick.swing.rejections.length>0&&<p>Rejected · {pick.swing.rejections.join(', ').replaceAll('_',' ')}</p>}
              {pick.swing.factors&&<dl className="trading-plan-terms">{Object.entries(pick.swing.factors).map(([name,value])=>
                <div key={name}><dt>{name}</dt><dd>{value==null?'Unavailable':value.toFixed(1)}
                  {pick.swing?.weights?.[name]!=null?` · weight ${pick.swing.weights[name]}`:''}</dd></div>)}</dl>}
            </div>}
            {pick.cik&&<p>CIK {pick.cik} · {pick.peerCount} peers</p>}
            {pick.native?.attractiveness&&<p>Attractiveness {pick.native.attractiveness.score.toFixed(2)}
              {pick.native.sufficiency&&' · '+pick.native.sufficiency.choice+' evidence'}</p>}
            {pick.native?.horizonDriver&&<p>Review catalyst · {pick.native.horizonDriver.choice}</p>}
            {pick.discovery&&<dl className="trading-plan-terms">
              <div><dt>5-session relative return</dt><dd>{pct(pick.discovery.relative5)}</dd></div>
              <div><dt>Last session</dt><dd>{pct(pick.discovery.return1)}</dd></div>
              <div><dt>Relative volume</dt><dd>{pick.discovery.relativeVolume.toFixed(2)}×</dd></div>
              <div><dt>Average daily dollar volume</dt><dd>{optionMoney(pick.discovery.averageDollarVolume)}</dd></div>
              <div><dt>Distance from prior 20-session high</dt><dd>{pct(pick.discovery.breakoutDistance)}</dd></div>
              <div><dt>Daily realized volatility</dt><dd>{pct(pick.discovery.realizedDailyVolatility)}</dd></div>
              <div><dt>Daily volatility change</dt><dd>{pct(pick.discovery.dailyVolatilityChange)}</dd></div>
            </dl>}
            {pick.normalized?.probabilities&&<p>{Object.entries(pick.normalized.probabilities).map(([label,value])=>
              label+' '+(value*100).toFixed(1)+'%').join(' · ')}</p>}
            {pick.forecastId&&<p>Forecast <code>{pick.forecastId}</code></p>}
            {basket.candidateBookId&&<p>Candidate book <code>{basket.candidateBookId}</code></p>}
          </section>
          </RightGlassDrawer>}
        </article>;
      })}
      </div>
    </>}
  </section>;
}
