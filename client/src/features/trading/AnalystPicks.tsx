/**
 * Entity: Trading
 * Relationship: Displays the saved Analyst's observed market discovery and dated Jev Opportunity Book with source evidence.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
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
};
type Basket = {benchmark:string; timeframe:string;horizon:number;cutoff:string|null;candidates:CandidatePick[];
  objective?:string; candidateBookId?:string; shortlist?:string[]; asOf?:string; ranking?:string; status?:string;
  fundamentalCandidates?:string[];
  coverage?: { seeds:number; measured:number; universe:string; errors:string[]; barsFeed:string }};
type SavedScreen = {forecastId:string;savedAt?:string;candidateCount:number};
type ScreenPage = {forecasts:SavedScreen[];nextOffset:number|null};

function savedScreenLabel(screen:SavedScreen) {
  const date = screen.savedAt && new Date(screen.savedAt).toLocaleString(undefined,
    { month:'short', day:'numeric', hour:'numeric', minute:'2-digit', second:'2-digit', timeZone:'America/New_York' });
  return `${date || 'Just saved'} · ${screen.candidateCount} stocks`;
}

async function readScreen<T>(query:string, signal?:AbortSignal):Promise<T> {
  const response=await applicationFetch('/api/trading/forecasts?'+query,{credentials:'include',signal});
  const data=await response.json();
  if (!response.ok) throw new Error(data.error||data.detail||'Saved screens unavailable.');
  return data;
}

function PriceSparkline({ bars }: { bars: {timestamp:string;close:number}[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const surface = canvas.current;
    const context = surface?.getContext('2d');
    if (!surface || !context || bars.length < 2) return;
    const low = Math.min(...bars.map(bar=>bar.close)), high = Math.max(...bars.map(bar=>bar.close));
    context.clearRect(0,0,surface.width,surface.height);
    context.strokeStyle = bars.at(-1)!.close >= bars[0].close ? '#79d0bd' : '#e3919a';
    context.lineWidth = 2;
    context.beginPath();
    bars.forEach((bar,index) => {
      const x = 2 + index * (surface.width - 4) / (bars.length - 1);
      const y = high === low ? surface.height / 2 : 2 + (high - bar.close) * (surface.height - 4) / (high - low);
      if (index) context.lineTo(x,y);
      else context.moveTo(x,y);
    });
    context.stroke();
  },[bars]);
  return bars.length>=2?<canvas ref={canvas} width="200" height="44" role="img" aria-label={bars.length+' observed closes'} />:
    <span>Price history unavailable</span>;
}

export function AnalystPicks({projectId,deckId,cardId}: {projectId:string; deckId:string; cardId:string}) {
  const [symbols,setSymbols]=useState('');
  const [benchmark,setBenchmark]=useState('SPY');
  const [timeframe,setTimeframe]=useState('1Day');
  const [horizon,setHorizon]=useState('5');
  const [basket,setBasket]=useState<Basket>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [showInputs,setShowInputs]=useState(true);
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
        if(page.forecasts[0]) {
          const saved=await readScreen<Basket>(scope+'&forecastId='+encodeURIComponent(page.forecasts[0].forecastId),controller.signal);
          if(controller.signal.aborted)return;
          setBasket(saved);setShowInputs(false);
        }
      }catch(failure){if(!controller.signal.aborted)setError(failure instanceof Error?failure.message:'Saved screens unavailable.');}
      finally{if(!controller.signal.aborted)setLoading(false);}
    })();
    return ()=>controller.abort();
  },[scope]);
  const openSaved=async(forecastId:string)=>{
    setBusy(true);setError('');
    try {
      setBasket(await readScreen<Basket>(scope+'&forecastId='+encodeURIComponent(forecastId)));
      setShowInputs(false);setSelected(undefined);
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
  const scan=async(component: 'jev.fundamental' | 'jev.relative' | 'market.discovery', names=candidates)=>{
    if (!cardId || busy || loading) return;
    setBusy(true);setError('');
    try {
      const discovery=component==='market.discovery';
      const relative=component==='jev.relative';
      const response=await applicationFetch('/api/trading/forecast',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({projectId,deckId,cardId,symbol:benchmark,benchmark,timeframe:relative?timeframe:'1Day',
          horizon:relative?Number(horizon):undefined,candidates:discovery?undefined:names,component,
          operation:'current'})});
      const data=await response.json();
      if (!response.ok || !Array.isArray(data.candidates)) throw new Error(data.error||data.detail||'Scan unavailable.');
      setBasket(data);
      if(data.candidateBookId){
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
  return <section className="analyst-screener portfolio-plans" aria-label="Analyst Screener">
    <header><h2>Analyst Screener</h2>{cardId&&<div>
      <button type="button" disabled={busy||loading||!benchmark} onClick={()=>void scan('market.discovery')}>Discover stocks</button>
      {discovered&&discoveredCompanies.length>=2&&<button type="button" disabled={busy}
        onClick={()=>void scan('jev.fundamental',discoveredCompanies)}>Screen {discoveredCompanies.length} companies</button>}
      <button type="button" aria-expanded={showInputs} onClick={()=>setShowInputs(!showInputs)}>{showInputs?'Hide scan setup':'New screen'}</button>
    </div>}</header>
    {cardId&&showInputs&&<form className="portfolio-plan-form" onSubmit={event=>{event.preventDefault();void scan('jev.fundamental');}}>
      <label>Symbols <small>(2–8)</small><input value={symbols} onChange={event=>setSymbols(event.target.value)}
        maxLength={104} required /></label>
      <label>Benchmark<input value={benchmark} onChange={event=>setBenchmark(event.target.value.toUpperCase())} maxLength={12} required /></label>
      <label>Timeframe<select value={timeframe} onChange={event=>setTimeframe(event.target.value)}>
        {['1Hour','2Hour','4Hour','1Day','1Week'].map(frame=><option key={frame}>{frame}</option>)}
      </select></label>
      <label>Horizon in bars<input type="number" min="1" max="64" value={horizon} onChange={event=>setHorizon(event.target.value)} required /></label>
      <div>
        <button type="submit" disabled={loading||busy||candidates.length<2||candidates.length>8}>Screen fundamentals</button>
        <button type="button" disabled={loading||busy||!benchmark||candidates.length<2||candidates.length>8}
          onClick={()=>void scan('jev.relative')}>Scan relative returns</button>
      </div>
    </form>}
    {loading&&<p role="status">Loading Analyst screens…</p>}
    {busy&&<p role="status">Reading screen…</p>}
    {!cardId&&<p>Analyst forecasting is unavailable without its saved model grant.</p>}
    {error&&<p role="alert">{error}</p>}
    {screens.forecasts.length>0&&<nav className="analyst-saved-screens" aria-label="Saved Analyst screens">
      {screens.forecasts.map(screen=><button key={screen.forecastId} type="button" disabled={busy}
        aria-current={basket?.candidateBookId===screen.forecastId}
        onClick={()=>void openSaved(screen.forecastId)}>{savedScreenLabel(screen)}</button>)}
      {screens.nextOffset!=null&&<button type="button" disabled={busy} onClick={()=>void loadOlder()}>Older screens</button>}
    </nav>}
    {basket&&<>
      <p className="analyst-screen-meta">{discovered ? `${discovered.measured} of ${discovered.seeds} measured · ${discovered.universe} · ${discovered.barsFeed.toUpperCase()} bars` :
        `${ranked.length} stocks · ${basket.benchmark} benchmark · ${basket.objective ?? (basket.horizon+' bars')}`}
        {' · '}{basket.cutoff ? 'Through '+(basket.asOf ?? basket.cutoff.slice(0,10)) : 'Common cutoff unavailable'}</p>
      {discovered&&!ranked.length&&<p role="status">{basket.status?.replaceAll('_',' ') || 'No comparable bars'}</p>}
      {!!discovered?.errors.length&&<p role="status">Unavailable source {discovered.errors.join(', ')}</p>}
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
          <div><PriceSparkline bars={bars} />{last&&first&&<small title={`${first.timestamp.slice(0,10)} to ${last.timestamp.slice(0,10)}`}>
            {optionMoney(last.close)} · {((last.close/first.close-1)*100).toFixed(1)}% · {bars.length} closes
            {pick.marketData?.feed && ' · '+pick.marketData.feed.toUpperCase()}</small>}</div>
          <button type="button" aria-label={pick.symbol+' evidence'} aria-expanded={selected===pick.symbol}
            onClick={()=>setSelected(selected===pick.symbol?undefined:pick.symbol)}>Evidence</button>
          {selected===pick.symbol&&<section className="portfolio-plan-wide" aria-label={pick.symbol+' forecast evidence'}>
            {pick.reason&&<p>{pick.reason}</p>}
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
            {(pick.evidenceRefs??[]).map(ref=><p key={ref}>{ref}</p>)}
          </section>}
        </article>;
      })}
      </div>
    </>}
  </section>;
}
