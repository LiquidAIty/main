/**
 * Entity: Trading
 * Relationship: Submits daily and five-minute Optimizer studies with the saved Quant roster, coverage and scoped study definitions.
 */
import { useEffect, useRef, useState } from 'react';
import { studyTitle } from './useNativeTrials';
import { ParameterRangeSlider } from './ParameterRangeSlider';
import type { ParameterContract, ParameterField } from './TradingBotPanel';
import { createPortal } from 'react-dom';
import { applicationFetch } from '../../lib/applicationApi';
import { hermesGateway } from '../hermes/hermesHost';
import { openBotChat } from '../hermes/useHermesMainChat';

// A gateway timeout can arrive after the worker has already accepted this submission.
export async function submitWithReceipt(scope:Scope,studyId:string,definition:Definition,uncertain:Set<string>){
  async function reconcile(){
    const {studies}=await request<Catalog>(scope,{action:'catalog'});
    return studies.find(study=>study.id===studyId);
  }
  if(uncertain.has(studyId)){
    const existing=await reconcile();
    if(existing)return existing;
  }
  try{
    return await request<{id:string}>(scope,{action:'submit',studyId,definition});
  }catch(error){
    uncertain.add(studyId);
    const receipt=await reconcile().catch(()=>undefined);
    if(receipt)return receipt;
    throw error;
  }
}

type Alternatives=Record<string,(string|number)[]>;
function parameterRange(field:ParameterField, minimum:number, maximum:number, step:number, limit:number):number[]{
  if(minimum===maximum)return [minimum];
  const minimumStep=(maximum-minimum)/(limit-1);
  const spacing=field.type==='integer'?Math.ceil(Math.max(minimumStep,step)):Math.max(minimumStep,step);
  const inside=Array.from({length:Math.min(limit-1,Math.ceil((maximum-minimum)/spacing))},(_,index)=>
    Number((minimum+spacing*index).toPrecision(12)));
  return [...inside,maximum];
}
type DateWindow={first:string;last:string};
type Limits=Record<string,[number|null,number|null]>;
type Evolution={population:number;generations:number;crossover:number;mutation:number;tournament:number;cores:number;seed:number;
  patience:number;validationStart:string|null;offspring?:number;rosterOmissions?:string[];baseBots?:string[];entrySources:string[];exitSources:string[];entryLengths:number[];exitLengths:number[];allocations?:number[];stopMultiples?:number[];
  parameterValues?:Record<string,number>;parameterAlternatives?:Record<string,number[]>;algorithmVersion?:number;
  searchMethod?:'genetic'|'tpe'};
export type Definition={name:string;ticker:string;bot:string;first:string;last:string;budget:number;
  evolution?:Evolution|null;alternatives:Alternatives;objectives:Record<string,string>;limits:Limits;
  countProfile?:'profit16'|'legacy';timeframe?:string;screenBots?:string[];periodMode?:'saved_count'|'bot_only';parentStudyId?:string|null;countWindow?:DateWindow|null;replayFrom?:string|null};
type Catalog={annualName?:string;defaultCampaignId?:string|null;annualStudies?:Record<string,string>;studies:{id:string;name:string;status:string;definition:Definition;referenceExample?:boolean;archivedDemo?:boolean;campaignId?:string|null;
  countContinuation?:{id?:string;status:string;reason?:string}}[];
  studiedDomains?:Alternatives;studiedProfile?:{policy:Record<string,string|number>;title:string;capitalPerAccount:number;directional:string[]};
  domains:Alternatives;defaults?:Record<string,string|number>;templates?:string[];markets:string[];
  bots:string[];sessions:string[];botSessions?:Record<string,string[]>;metrics:Record<string,string>;
  recentSessions?:Record<string,string[]>;
  intraday?:{bots:string[];period:[string,string];coverage:Record<string,{complete:number;sessions:number}>;engine:string};
  objectives:Record<string,string>;parameterStatus?:{fixed:string[];researchOnly:string[];requiresImplementation:string[]};
  parameterContracts?:Record<string,ParameterContract>};
type Preview={executionEngine?:string;requested:number;distinct:number;reused:number;new:number;method?:string;existingStudyId?:string;existingName?:string;initialBots?:number;inheritedConfigurations?:number;
  baselineAdded?:boolean;
  coverage?:{marketAvailable:string[];forecastEvaluation:string[]|null;evaluationSessions:number;marketBarsBeforeStart:number;newForecasts:number};
  timing?:{samples:number;medianSeconds:number;p90Seconds:number;calendarDays:number[]}|null};
type Scope={projectId:string;deckId:string;cardId:string};
const labels:Record<string,string>={opening_allocation:'Opening allocation × original',agreement_multiplier:'Both-GARCH target multiplier',
  pyramid_strength:'Count pyramid strength',
  authorization:'Count pyramid authorization',target:'Pyramid target',exit:'Position management',
  kronos:'Kronos contribution',fit_window:'Fitness window (resolved predictions)',half_life:'Fitness half-life',
  fitness_decay_unit:'Fitness decay unit',fitness_latest_share:'Most recent resolved prediction',
  entry:'Count opening size',add_vol:'Volatility contribution',add_sign:'Volatility orientation',
  entry_vol:'Opening volatility units',entry_sign:'Opening volatility orientation',exit_vol:'Exit volatility units',exit_sign:'Exit volatility orientation',
  directional_fit:'Directional fitness history',volatility_fit:'Volatility fitness history',exit_history:'Exit training history',add_history:'Pyramid training history',
  directional_weight:'Directional fitness weighting',volatility_weight:'Volatility fitness weighting',
  exit_weight:'Exit training weighting',add_weight:'Pyramid training weighting',
  exit_window:'Exit window (resolved opportunities)',add_window:'Pyramid window (resolved opportunities)',
  exit_half_life:'Exit half-life (resolved opportunities)',add_half_life:'Pyramid half-life (resolved opportunities)'};
const choices:Record<string,string>={agreement_double:'Both GARCH votes double the opening',two_negative:'Reduce added lots after two adverse readings',
  both_adverse:'Reduce added lots when both Counts oppose',K1:'Immediate sizing only',K2:'All discounted leads',K3:'Later leads for sizing',multiply:'Volatility multiplier',
  direction:'Directional Count',original:'Original bot rules',joint:'Joint economic authorization',norm:'Normalized',raw:'Raw',
  add:'Additive volatility',vol:'Volatility only',adaptive:'Adaptive',decay:'Exponential decay',equal:'Equal weight',
  R30:'Rolling outcomes',T1:'Previous month',T2:'Same month last year',T3:'Previous 12 complete months',
  observations:'Resolved observations',minutes:'Elapsed minutes',normalized:'Ordinary normalized weight',one_third:'One third to the latest',
  T4:'Recent + seasonal',T5:'Recent + seasonal + remaining annual',T6:'Previous month + anniversary session'};

function evolutionDefaults(botOnly:boolean):Evolution{
  return {population:6,generations:3,crossover:.8,mutation:.35,tournament:2,cores:1,seed:443,patience:2,
    validationStart:null,entrySources:[],exitSources:[],entryLengths:[],exitLengths:[],allocations:botOnly?[10,25]:[],
    parameterValues:{},parameterAlternatives:{}};
}

async function request<T>(scope:Scope,body:object,signal?:AbortSignal):Promise<T>{
  const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({...scope,...body})});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||'Quant study request failed.');
  return result;
}

export function QuantStudyControls({scope,selected,reference,onOpen,studySlot,annualProfile,chartAxes,draft}:{scope:Scope;selected:string;studySlot?:HTMLElement|null;annualProfile:'comparison'|'profit16';chartAxes?:string[];reference:{ticker:string;bot:string;settings?:Record<string,string|number>};
  draft?:{ticker:string;bot:string;settings:Record<string,number>};
  onOpen:(id:string,d?:Definition,across?:boolean,profile?:'comparison'|'profit16')=>void}){
  const {projectId,deckId,cardId}=scope;
  const [catalog,setCatalog]=useState<Catalog>();
  const [definition,setDefinition]=useState<Definition>();
  const [parameterStudy,setParameterStudy]=useState(false);
  const [steps,setSteps]=useState<Record<string,number>>({});
  const [preview,setPreview]=useState<Preview>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [toolsState,setToolsState]=useState('');
  const [missingLookup,setMissingLookup]=useState(false);
  const [reload,setReload]=useState(0);
  const [token,setToken]=useState(()=>crypto.randomUUID());
  const uncertain=useRef(new Set<string>());
  const currentStudy=useRef(selected);
  currentStudy.current=selected;
  const editor=useRef<HTMLDetailsElement>(null);
  const [ticker,setTicker]=useState('');
  const [frame,setFrame]=useState('1Day');
  const [evidence,setEvidence]=useState<{ticker:string;timeframe:string;sessions:number;cachedForecasts:number;requiredForecasts:number;
    missingForecasts:number|null;message:string;bots:string[];replayBudget:number;forecastSeconds:number|null;screenAvailable:boolean;countAvailable:boolean;
    suggestedWindows?:{candles:DateWindow;count:DateWindow}|null;
    suggestedForecastBudget?:{scored:number;initialization:number;extraKronos:number;seconds:number|null}|null}>();
  const openedDraft=useRef<typeof draft>(undefined);
  useEffect(()=>{
    if(!draft||!catalog||openedDraft.current===draft)return;
    const contract=catalog.parameterContracts?.[draft.bot];
    if(!contract)return;
    openedDraft.current=draft;
    const sessions=catalog.botSessions?.[draft.ticker]??catalog.sessions;
    const entries=contract.fields.filter(field=>draft.settings[field.key]!=null&&draft.settings[field.key]!==field.default)
      .map(field=>[field.key,draft.settings[field.key]] as const);
    const fixed=Object.fromEntries(entries);
    setDefinition({name:`${draft.ticker} · ${draft.bot.replaceAll('_',' ')} parameters`,ticker:draft.ticker,bot:draft.bot,
      first:sessions[0],last:sessions.at(-1)!,budget:16,alternatives:{},objectives:catalog.objectives,limits:{},periodMode:'bot_only',
      timeframe:'1Day',evolution:{...evolutionDefaults(true),allocations:[],parameterValues:fixed}});
    setParameterStudy(true);setPreview(undefined);setError('');setToken(crypto.randomUUID());
    if(editor.current)editor.current.open=true;
  },[draft,catalog]);
  useEffect(()=>{
    const controller=new AbortController();
    request<Catalog>({projectId,deckId,cardId},{action:'catalog'},controller.signal).then(c=>{
      if(controller.signal.aborted)return;
      setCatalog(c);
      setDefinition(prev=>prev??{name:'',ticker:c.markets[0],bot:c.bots[0],first:c.sessions.at(-10)??c.sessions[0],
        last:c.sessions.at(-1)!,budget:3,countProfile:c.studiedProfile?'profit16':'legacy',alternatives:c.studiedProfile?{}:{authorization:['raw'],kronos:['K1','K2']},
        objectives:c.objectives,limits:{}});
    }).catch(e=>{if(!controller.signal.aborted)setError(String(e.message));});
    return ()=>controller.abort();
  },[projectId,deckId,cardId,reload]);
  function edit(delta:Partial<Definition>){
    if(!definition)return;
    if(delta.periodMode||delta.evolution===null)setParameterStudy(false);
    setDefinition({...definition,...delta});setPreview(undefined);setError('');setToken(crypto.randomUUID());
  }
  async function control(action:'stop'|'resume'){
    setBusy(true);setError('');
    const changes=action==='resume'&&active&&definition?{
      ...(definition.budget>active.definition.budget?{extendBudget:definition.budget}:{}),
      ...((definition.evolution?.generations??0)>(active.definition.evolution?.generations??0)?{extendGenerations:definition.evolution!.generations}:{})
    }:{};
    try{await request(scope,{action,studyId:selected,...changes});setReload(v=>v+1);
      const row=catalog?.studies.find(s=>s.id===selected);if(row)onOpen(row.id,row.definition);
    }catch(e){setError(e instanceof Error?e.message:'Study control failed.');}finally{setBusy(false);}
  }
  const active=catalog?.studies.find(s=>s.id===selected);
  const chartObjectives=chartAxes?.length===2&&chartAxes[0]!==chartAxes[1]&&
    chartAxes.every(key=>key!=='peak_funding'&&Object.hasOwn(catalog?.metrics??{},key))?chartAxes:null;
  const canAdvance=active?.status==='completed'&&active.definition.periodMode==='bot_only'&&!!active.definition.evolution;
  const botOnly=definition?.periodMode==='bot_only';
  const intraday=botOnly&&definition?.timeframe==='5Min'?catalog?.intraday:undefined;
  const roster=intraday?.bots??catalog?.bots??[];
  const dailySessions=(symbol:string)=>Array.from(new Set([...(catalog?.botSessions?.[symbol]??[]),
    ...(catalog?.recentSessions?.[symbol]??[])])).sort();
  const sessions=botOnly&&definition?(intraday?.period??dailySessions(definition.ticker)):catalog?.sessions;
  function choosePeriod(period:string){
    if(!definition||!catalog)return;
    const session=period==='5Min'?catalog.intraday:undefined;
    const options=session?.bots??catalog.bots;
    const symbol=session&&!session.coverage[definition.ticker]?Object.keys(session.coverage)[0]:
      period==='saved_count'&&!catalog.markets.includes(definition.ticker)?catalog.markets[0]:definition.ticker;
    const daily=dailySessions(symbol);
    const days=session?.period??(period==='saved_count'?catalog.sessions.slice(-10):daily.length?daily:catalog.sessions);
    edit({ticker:symbol,bot:options.includes(definition.bot)?definition.bot:options[0],
      timeframe:session?'5Min':'1Day',periodMode:period==='saved_count'?'saved_count':'bot_only',
      first:days[0],last:days.at(-1)!,alternatives:period==='saved_count'&&!studied?{authorization:['original','raw']}:{},
      budget:period==='saved_count'?2:1,screenBots:[],evolution:null,countWindow:null,parentStudyId:null,replayFrom:null,
      ...(session?{limits:{}}:{})});
  }
  function clone(){
    if(!definition||!catalog)return;
    const source=active?.definition;
    const annualBot=reference.bot.split('/')[0];
    const parent=active?.id??'annual-study';
    edit(source?{...source,bot:active?.archivedDemo&&reference.bot?annualBot:source.bot,
      alternatives:reference.settings?Object.fromEntries(Object.entries(reference.settings).map(([key,value])=>[key,[value]])):source.alternatives,
      name:(source.name.slice(0,95)+' copy'),parentStudyId:parent}:{
      name:catalog.annualName??'Annual comparison',ticker:reference.ticker||catalog.markets[0],
      bot:catalog.bots.includes(annualBot)?annualBot:definition.bot,
      first:catalog.sessions[0],last:catalog.sessions.at(-1)!,periodMode:'saved_count',
      evolution:null,budget:2,countProfile:catalog.studiedProfile?'profit16':'legacy',alternatives:catalog.studiedProfile?{}:{authorization:['original','raw']},
      objectives:catalog.objectives,limits:{},parentStudyId:parent,
    });
    if(editor.current)editor.current.open=true;
  }
  function advance(){
    if(!active||!catalog)return;
    const source=active.definition;
    edit({...source,name:`${source.ticker} · Profit 16`,parentStudyId:active.id,periodMode:'saved_count',countProfile:'profit16',
      first:source.countWindow?.first??source.first,last:source.countWindow?.last??source.last,countWindow:null,
      alternatives:{pyramid_strength:[1,0,.25,.5,.75,1.5,2],opening_allocation:[1,.75,.5],
        agreement_multiplier:[2,1,1.5],kronos:['K3','K1']},screenBots:[],
      budget:Math.max(24,2*(source.evolution?.population??6)+2),
      evolution:{...evolutionDefaults(false),validationStart:source.countWindow?null:source.evolution?.validationStart??null}});
    if(editor.current)editor.current.open=true;
  }
  function prepareTicker(symbol:string,budget:number,windows?:{candles:DateWindow;count:DateWindow}|null){
    if(!catalog)return;
    const campaignId=catalog.annualStudies?.[reference.ticker]??Object.values(catalog.annualStudies??{})[0];
    const anchor=catalog.studies.find(study=>study.id===campaignId);
    const parent=active??anchor;
    const source=parent?.definition.periodMode==='bot_only'?parent.definition:null;
    edit({...source,ticker:symbol,timeframe:'1Day',name:`${symbol} · Daily bot swarm`,periodMode:'bot_only',
      bot:catalog.bots.includes(source?.bot??'')?source!.bot:catalog.bots[0],
      first:windows?.candles.first??source?.first??catalog.sessions[0],last:windows?.candles.last??source?.last??catalog.sessions.at(-1)!,
      budget:Math.max(budget,source?.budget??0),alternatives:{},countProfile:'profit16',screenBots:[],
      evolution:{...((windows?undefined:source?.evolution)??evolutionDefaults(true)),baseBots:[]},
      countWindow:windows?.count??null,replayFrom:null,parentStudyId:parent?.id??null});
    if(editor.current)editor.current.open=true;
  }
  async function inspectTools(reconnect=false){
    setBusy(true);setToolsState('Checking the saved Quant session…');
    try{
      const profile='quant-analyst';
      const gateway=await hermesGateway(profile);
      const chat=await openBotChat(gateway,profile,true,true);
      if(!chat)throw new Error('Could not open the saved Quant session.');
      try{
        const params={session_id:chat.session_id,profile};
        if(reconnect)await gateway.request('reload.mcp',{...params,confirm:true},90000);
        const catalog=await gateway.request<{sections:{tools:{name:string}[]}[]}>('tools.show',params,60000);
        const names=catalog.sections.flatMap(section=>section.tools.map(t=>t.name));
        const lookup=names.find(n=>n==='trading.get_backtest'||n==='trading_get_backtest'||n.endsWith('_trading_get_backtest'));
        setMissingLookup(!lookup);setToolsState(lookup?'Available in Quant: '+lookup:'Saved ticker lookup is absent from the current Quant session.');
      }finally{
        if(chat.subscription_id)await gateway.request('session.detach',{session_id:chat.session_id,subscription_id:chat.subscription_id,profile});
      }
    }catch(e){setToolsState(e instanceof Error?e.message:'Quant session unavailable.');}
    finally{setBusy(false);}
  }
  const evo=definition?.evolution;
  const campaignStudies=catalog?.defaultCampaignId?catalog.studies.filter(s=>s.campaignId===catalog.defaultCampaignId):[];
  const studied=definition?.countProfile==='profit16';
  const continuing=!!definition?.replayFrom;
  const defaults=studied?{...catalog?.studiedProfile?.policy,opening_allocation:1,agreement_multiplier:2,pyramid_strength:1}:catalog?.defaults;
  const setEvo=(delta:Partial<Evolution>)=>{if(evo)edit({evolution:{...evo,...delta}});};
  const parameterContract=definition&&catalog?.parameterContracts?.[definition.bot];
  const fixedParameters=evo?.parameterValues??{};
  const searchedParameters=evo?.parameterAlternatives??{};
  const selectedParameterCount=new Set([...Object.keys(fixedParameters),...Object.keys(searchedParameters)]).size;
  const invalidParameter=parameterContract?.fields.find(field=>Object.hasOwn(fixedParameters,field.key)&&
    (!Number.isFinite(fixedParameters[field.key])||fixedParameters[field.key]<field.bounds[0]||
      fixedParameters[field.key]>field.bounds[1]||(field.type==='integer'&&!Number.isInteger(fixedParameters[field.key]))));
  function optimizeParameters(){
    if(!definition||!catalog||!parameterContract?.searchable)return;
    const days=dailySessions(definition.ticker);
    const available=days.length?days:catalog.sessions;
    const first=available.includes(definition.first)?definition.first:available[0];
    const last=available.includes(definition.last)&&definition.last>=first?definition.last:available.at(-1)!;
    edit({name:`${definition.ticker} · ${definition.bot.replaceAll('_',' ')} parameters`.slice(0,100),
      timeframe:'1Day',periodMode:'bot_only',first,last,budget:16,screenBots:[],parentStudyId:null,
      replayFrom:null,countWindow:null,alternatives:{},evolution:{...evolutionDefaults(true),allocations:[]}});
    setParameterStudy(true);
  }
  async function run(submit:boolean){
    if(invalidParameter||!definition)return;
    const single=parameterStudy&&!Object.keys(searchedParameters).length&&definition.evolution;
    const requested:Definition=single?{...definition,budget:1,evolution:Object.keys(fixedParameters).length?
      {...single,population:1,tournament:1,generations:1,patience:0,validationStart:null,searchMethod:'genetic'}:null}:definition;
    setBusy(true);setError('');
    try{
      if(submit){
        if(!definition)return;
        const result=await submitWithReceipt(scope,token,requested,uncertain.current);
        if(currentStudy.current===selected)onOpen(result.id,requested);
        uncertain.current.delete(token);
        setPreview(undefined);setToken(crypto.randomUUID());setReload(v=>v+1);
      }else setPreview(await request<Preview>(scope,{action:'plan',definition:requested}));
    }catch(e){setError(e instanceof Error?e.message:'Study request failed.');}finally{setBusy(false);}
  }
  return <section aria-label="Project study controls">
    <h3>Project studies</h3>
    <details><summary>Quant tool connection</summary>
      <button disabled={busy} onClick={()=>void inspectTools()}>Check Quant tools</button>
      {missingLookup&&<button disabled={busy} onClick={()=>void inspectTools(true)}>Reconnect Quant tools</button>}
      {toolsState&&<p role="status">{toolsState}</p>}
    </details>
    {error&&<p role="alert">{error}</p>}
    {catalog&&definition&&<>
      {studySlot&&createPortal(<label>Study <select aria-label="Study" value={selected||(annualProfile==='comparison'?'comparison':'')} onChange={e=>{
        const study=catalog.studies.find(s=>s.id===e.target.value);
        if(study){edit(study.definition);onOpen(study.id,study.definition,study.archivedDemo);}else onOpen('',undefined,false,e.target.value==='comparison'?'comparison':'profit16');
      }}><optgroup label="Default study"><option value="">Annual campaign · Originals and Profit 16</option></optgroup>
        {campaignStudies.length>0&&<optgroup label="Current campaign">{campaignStudies.map(s=><option key={s.id} value={s.id}>{studyTitle(s.name)}</option>)}</optgroup>}
        <optgroup label="Earlier research"><option value="comparison">Exploratory comparison · 30 configurations</option>{catalog.studies.filter(s=>s.archivedDemo).map(s=><option key={s.id} value={s.id}>{studyTitle(s.name)}</option>)}</optgroup>
        <optgroup label="Other project studies">{catalog.studies.filter(s=>!s.archivedDemo&&!campaignStudies.includes(s)).map(s=><option key={s.id} value={s.id}>{studyTitle(s.name)}</option>)}</optgroup></select></label>,studySlot)}
      <button disabled={busy} onClick={clone}>{reference.settings?'Clone selected configuration':active?'Clone study':'Derive from annual reference'}</button>
      {active?.countContinuation?.id?<button type="button" disabled={busy} onClick={()=>onOpen(active.countContinuation!.id!)}>Open Count optimization</button>
        :canAdvance&&<button type="button" disabled={busy} onClick={advance}>Advance profitable bots to Count</button>}
      {active?.countContinuation?.reason&&<p role="status">{active.countContinuation.reason}</p>}
      {active&&['running','stopping','paused'].includes(active.status)&&<button disabled={busy||active.status==='stopping'}
        onClick={()=>void control(active.status==='paused'?'resume':'stop')}>{active.status==='paused'?'Resume':active.status==='stopping'?'Checkpointing…':'Stop after current evaluation'}</button>}
      <button disabled={busy} onClick={()=>setReload(v=>v+1)}>Refresh study list</button>
      <details><summary>Add Ticker</summary>
        <div className="forecast-topbar quant-backtests-toolbar"><label>Ticker <input value={ticker} onChange={e=>{setTicker(e.target.value.toUpperCase());setEvidence(undefined);}}/></label>
          <label>Timeframe <select value={frame} onChange={e=>{setFrame(e.target.value);setEvidence(undefined);}}>{['15Min','1Hour','4Hour','1Day','1Week'].map(v=><option key={v}>{v}</option>)}</select></label>
          <button disabled={!ticker.trim()||busy} onClick={async()=>{setBusy(true);setError('');try{
            const next=await request<NonNullable<typeof evidence>>(scope,{action:'evidence',definition:{...definition,ticker:ticker.trim(),timeframe:frame,first:catalog.sessions[0],last:catalog.sessions.at(-1),countProfile:'profit16'}});
            setEvidence(next);
          }catch(e){setError(e instanceof Error?e.message:'Evidence lookup failed.');}finally{setBusy(false);}}}>Check evidence</button></div>
        {evidence&&<div role="status"><p>{evidence.message}</p><p>{evidence.sessions} sessions · {evidence.cachedForecasts} saved forecasts · {evidence.missingForecasts??'Unknown'} without a completed forecast · {evidence.replayBudget} original bots{!evidence.countAvailable&&evidence.forecastSeconds!=null&&' · estimated serial inference '+Math.ceil(evidence.forecastSeconds/60)+' min'}</p>
          {evidence.suggestedForecastBudget&&<p>{evidence.suggestedForecastBudget.scored} scored forecasts · {evidence.suggestedForecastBudget.initialization} fitness forecasts · {evidence.suggestedForecastBudget.extraKronos} early Kronos forecasts. {evidence.suggestedForecastBudget.seconds!=null&&
            `About ${Math.ceil(evidence.suggestedForecastBudget.seconds/60)} minutes of serial inference at recorded model medians with an empty cache.`}</p>}
          {evidence.screenAvailable&&<button onClick={()=>prepareTicker(evidence.ticker,evidence.replayBudget,evidence.suggestedWindows)}>Set up daily bot swarm</button>}
          {evidence.countAvailable&&<button onClick={()=>{edit({ticker:evidence.ticker,timeframe:frame,countProfile:'profit16',
            name:evidence.ticker+' Count comparison',periodMode:'saved_count',alternatives:{},budget:2,evolution:null,parentStudyId:null,replayFrom:null});
            if(editor.current)editor.current.open=true;}}>Set up Count study</button>}</div>}
      </details>
      <details ref={editor}><summary>Custom optimization</summary>
        <fieldset disabled={busy}><legend>Historical replay</legend>
          <div className="forecast-topbar quant-backtests-toolbar">
            <label>Study name <input value={definition.name} maxLength={100} onChange={e=>edit({name:e.target.value})}/></label>
            <label>Base bot <select value={definition.bot} onChange={e=>{
              const screenBots=definition.screenBots?.filter(b=>b!==e.target.value);
              edit({bot:e.target.value,...(screenBots&&!evo&&botOnly?{screenBots,budget:screenBots.length+1}:{}),
                ...(evo?{evolution:{...evo,parameterValues:{},parameterAlternatives:{}}}:{})});
            }}>{roster.map(b=><option key={b}>{b}</option>)}</select></label>
            {!intraday&&!evo&&parameterContract?.searchable&&<button type="button" onClick={optimizeParameters}>Optimize bot parameters</button>}
            <label>Study market <select value={definition.ticker} onChange={e=>{
              const ticker=e.target.value;
              const available=dailySessions(ticker);
              const days=intraday?.period??(botOnly&&available.length?available:catalog.sessions);
              edit({ticker,first:days.includes(definition.first)?definition.first:days[0],last:days.includes(definition.last)?definition.last:days.at(-1)!,countWindow:null,replayFrom:null});
            }}>{(intraday?Object.keys(intraday.coverage):Array.from(new Set([...catalog.markets,
              ...(botOnly?Object.keys(catalog.recentSessions??{}):[]),definition.ticker]))).map(t=><option key={t}>{t}</option>)}</select></label>
            {catalog.studiedProfile&&!botOnly&&definition.countProfile==='legacy'&&<button type="button" onClick={()=>edit({
              countProfile:'profit16',alternatives:{},budget:2,evolution:null,replayFrom:null})}>Use active Profit 16</button>}
            {catalog.botSessions&&<label>Research period <select value={intraday?'5Min':botOnly?'bot_only':'saved_count'}
              onChange={e=>choosePeriod(e.target.value)}>
              <option value="saved_count">Saved forecasts and Count</option><option value="bot_only">Original bot on saved candles</option>
              {catalog.intraday?.bots.length&&Object.keys(catalog.intraday.coverage).length>0?
                <option value="5Min">Day trading on saved 5-minute candles</option>:null}
            </select></label>}
            {intraday?<span>{intraday.period.join(' – ')} · {intraday.coverage[definition.ticker]?.complete} of {intraday.coverage[definition.ticker]?.sessions} sessions</span>:<>
            {(['first','last'] as const).map(k=><label key={k}>{k==='first'?'First session':'Last session'} {definition.countWindow?
              <input type="date" value={definition[k]} onChange={e=>edit({[k]:e.target.value})}/>:<select value={definition[k]} onChange={e=>edit({[k]:e.target.value,...(k==='first'&&e.target.value<=String(definition.replayFrom??'')?{replayFrom:null}:{})})}>
              {sessions?.map(d=><option key={d}>{d}</option>)}</select>}</label>)}
            {definition.countWindow&&(['first','last'] as const).map(k=><label key={'count'+k}>Count {k} session
              <input type="date" value={definition.countWindow![k]} onChange={e=>edit({countWindow:{...definition.countWindow!,[k]:e.target.value}})}/></label>)}
            <><label>Study mode <select value={evo?'evolution':'grid'} onChange={e=>edit(e.target.value==='grid'?{evolution:null,budget:botOnly?1:2,alternatives:botOnly?{}:definition.alternatives,replayFrom:null}:{
              budget:16,screenBots:[],alternatives:botOnly?{}:studied?{pyramid_strength:[1,.5,1.5,2],agreement_multiplier:[2,1,1.5]}:{authorization:['original','raw'],target:['direction','multiply']},
              evolution:evolutionDefaults(botOnly)})}>
              <option value="grid">Targeted comparison</option><option value="evolution">Evolutionary search</option></select></label>
            <label>{parameterStudy?'Trial count':'Evaluation budget'} <input type="number" min={1} max={evo||botOnly?undefined:8} disabled={parameterStudy&&!Object.keys(searchedParameters).length} value={parameterStudy&&!Object.keys(searchedParameters).length?1:definition.budget} onChange={e=>edit({budget:Number(e.target.value)})}/></label></>
            </>}
          </div>
          {!botOnly&&studied&&evo&&catalog.markets.includes(definition.ticker)&&definition.first>catalog.sessions[0]&&<label>
            <input type="checkbox" checked={continuing} onChange={e=>edit(e.target.checked?{
              replayFrom:catalog.sessions[0],
              evolution:{...evo,validationStart:null,entrySources:[],exitSources:[],entryLengths:[],exitLengths:[],allocations:[],stopMultiples:[],rosterOmissions:[]},
              alternatives:Object.fromEntries(Object.entries(definition.alternatives).filter(([key])=>['pyramid_strength','agreement_multiplier'].includes(key))),
            }:{replayFrom:null})}/> Carry annual positions into the selected period
          </label>}
          {catalog.studiedProfile&&<p>Starting capital {new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0}).format(catalog.studiedProfile.capitalPerAccount)}</p>}
          {botOnly&&!evo&&<details><summary>Additional bots to screen</summary><button type="button" onClick={()=>edit({
            screenBots:roster.filter(b=>b!==definition.bot),budget:roster.length})}>Select all {roster.length} bots</button>
            <div className="lab-parameters">{roster.filter(b=>b!==definition.bot).map(b=><label key={b}>
            <input type="checkbox" checked={definition.screenBots?.includes(b)??false} onChange={e=>{
              const bots=e.target.checked?[...(definition.screenBots??[]),b]:(definition.screenBots??[]).filter(v=>v!==b);edit({screenBots:bots,budget:1+bots.length});}}/>{b.replaceAll('_',' ')}</label>)}</div></details>}
          {definition.parentStudyId&&<p>Source study {definition.parentStudyId==='annual-study'?'Annual reference':definition.parentStudyId}</p>}
          {evo&&<>
            {!continuing&&parameterContract&&parameterContract.fields.length>0&&<details open>
              <summary>Bot parameters</summary>
              {parameterStudy&&Object.keys(searchedParameters).length>0&&<label>Search method <select value={evo.searchMethod??'genetic'}
                onChange={event=>setEvo({searchMethod:event.target.value as Evolution['searchMethod']})}>
                <option value="genetic">Genetic search</option><option value="tpe">Bayesian TPE</option>
              </select></label>}
              <div className="lab-parameter-sliders">{parameterContract.fields.map(field=>{
                const key=definition.bot+'/'+field.key;
                const current=Number(draft?.bot===definition.bot?draft.settings[field.key]??field.default:
                  reference.bot.split('/')[0]===definition.bot?reference.settings?.[field.key]??field.default:field.default);
                const values=searchedParameters[field.key]??[fixedParameters[field.key]??current];
                const low=Math.min(...values),high=Math.max(...values);
                const step=steps[key]??(values.length>1?values[1]-values[0]:field.type==='integer'?1:.1);
                const change=(min:number,max:number,spacing=step)=>{
                  const fixed={...fixedParameters}, ranges={...searchedParameters};
                  delete fixed[field.key];delete ranges[field.key];
                  if(min!==max)ranges[field.key]=parameterRange(field,min,max,spacing,parameterContract.maxAlternativesPerParameter);
                  else if(min!==field.default)fixed[field.key]=min;
                  setEvo({parameterValues:fixed,parameterAlternatives:ranges});
                };
                return <ParameterRangeSlider key={key} field={field} current={current} minimum={low} maximum={high}
                  step={step} count={values.length} disabled={busy||!Object.hasOwn(fixedParameters,field.key)&&
                  !Object.hasOwn(searchedParameters,field.key)&&selectedParameterCount>=parameterContract.maxParametersPerStudy}
                  onRange={change} onStep={next=>{setSteps(previous=>({...previous,[key]:next}));change(low,high,next);}}/>;
              })}</div>
            </details>}
            <div className="lab-parameters">{([['population','Population'],['generations','Maximum generations'],['crossover','Crossover probability'],
            ['mutation','Mutation probability per variable'],['tournament','Tournament size'],['cores','CPU cores'],['seed','Random seed'],['patience','Unchanged generations before stopping (0 disables)']] as const).map(([k,label])=>
            <label key={k}>{label} <input type="number" step={k==='mutation'||k==='crossover'?'.01':'1'} value={evo[k]} onChange={e=>setEvo({[k]:Number(e.target.value)})}/></label>)}
            {!continuing&&<label>Opening allocation alternatives (% of equity, space separated) <input key={definition.name+'-allocation'} defaultValue={evo.allocations?.join(' ')??''}
              onBlur={e=>setEvo({allocations:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label>}
            {!parameterStudy&&!continuing&&(catalog.templates?.includes(definition.bot)||definition.bot==='channel_20_10')&&<label>ATR stop alternatives (N multiples, space separated)
              <input key={definition.name+'-stop'} defaultValue={evo.stopMultiples?.join(' ')??''} onBlur={e=>setEvo({stopMultiples:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label>}
            <label>Offspring per later generation <input type="number" min="1" value={evo.offspring??evo.population} onChange={e=>setEvo({offspring:Number(e.target.value)})}/></label>
            {!continuing&&<label>Evaluation period <select value={evo.validationStart??''} onChange={e=>setEvo({validationStart:e.target.value||null})}>
              <option value="">Full period · historical research</option>
              {catalog.sessions.filter(day=>day>definition.first&&day<=definition.last).map(day=><option key={day}>{day}</option>)}</select></label>}</div>
            {!continuing&&!botOnly&&studied&&catalog.studiedProfile&&<details><summary>Alternative forecast roster</summary><div className="lab-parameters">{catalog.studiedProfile.directional.filter(m=>m!=='kronos-mini.ohlc').map(m=><label key={m}>
              <input type="checkbox" checked={evo.rosterOmissions?.includes(m)??false} onChange={e=>setEvo({rosterOmissions:e.target.checked?[...(evo.rosterOmissions??[]),m]:(evo.rosterOmissions??[]).filter(v=>v!==m)})}/>Omit {m}</label>)}</div></details>}
            {!parameterStudy&&<details><summary>Additional complete bots</summary>
              {botOnly&&<button type="button" onClick={()=>edit({
                evolution:{...evo,baseBots:catalog.bots.filter(b=>b!==definition.bot)},
                budget:Math.max(definition.budget,catalog.bots.length+(evo.generations-1)*(evo.offspring??evo.population)+(evo.validationStart?2:0)),
              })}>Use all {catalog.bots.length} daily bots</button>}
              <div className="lab-parameters">{catalog.bots.filter(b=>b!==definition.bot).map(b=><label key={b}>
              <input type="checkbox" checked={evo.baseBots?.includes(b)??false} onChange={e=>setEvo({baseBots:e.target.checked?[...(evo.baseBots??[]),b]:(evo.baseBots??[]).filter(x=>x!==b)})}/>{b.replaceAll('_',' ')}</label>)}</div></details>}
            {!parameterStudy&&!continuing&&catalog.templates?.includes(definition.bot)&&<div className="lab-parameters">{(['entry','exit'] as const).map(role=><fieldset key={role}><legend>{role} alternatives</legend>
              {catalog.templates?.filter(b=>b!==definition.bot).map(b=><label key={b}><input type="checkbox" checked={evo[`${role}Sources`].includes(b)}
                onChange={e=>{const key=`${role}Sources` as const;setEvo({[key]:e.target.checked?[...evo[key],b]:evo[key].filter(v=>v!==b)});}}/>{b.replaceAll('_',' ')}</label>)}
              <label>Alternative lengths (space separated) <input key={definition.name+role+'-length'} defaultValue={evo[`${role}Lengths`].join(' ')}
                onBlur={e=>setEvo({[`${role}Lengths`]:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label></fieldset>)}</div>}
          </>}
          {!botOnly&&<><div className="lab-parameters">{Object.entries(studied?catalog.studiedDomains??{}:catalog.domains).filter(([key])=>{
            if(continuing)return ['agreement_multiplier','pyramid_strength'].includes(key);
            if(studied)return ['opening_allocation','agreement_multiplier','pyramid_strength','kronos','entry','exit','fit_window','half_life'].includes(key);
            const options=(field:string)=>definition.alternatives[field]??[catalog.defaults?.[field]];
            const any=(field:string,values:string[])=>options(field).some(v=>values.includes(String(v)));
            const add=any('authorization',['raw','adaptive']);
            const exit=any('exit',['adaptive','add','joint']);
            const directional=add||exit||any('entry',['direction','add','multiply']);
            const volatility=(add&&any('target',['multiply','add']))||any('exit',['add','joint'])||any('entry',['vol','add','multiply']);
            if(key==='entry_vol'||key==='entry_sign')return any('entry',['vol','add','multiply']);
            if(key==='exit_vol'||key==='exit_sign')return any('exit',['add','joint']);
            if(key==='target')return add;
            if(key==='add_vol'||key==='add_sign')return add&&any('target',['add','multiply']);
            if(key==='kronos'||key==='directional_fit'||key==='directional_weight')return directional;
            if(key==='volatility_fit'||key==='volatility_weight')return volatility;
            if(key==='fit_window')return (directional&&any('directional_fit',['R30']))||(volatility&&any('volatility_fit',['R30']));
            if(key==='half_life'||key==='fitness_decay_unit')return (directional&&any('directional_weight',['decay']))||(volatility&&any('volatility_weight',['decay']));
            if(key==='fitness_latest_share')return directional||volatility;
            if(key==='add_history'||key==='add_weight')return any('authorization',['adaptive']);
            if(key==='exit_history'||key==='exit_weight')return exit;
            if(key==='exit_window')return exit&&any('exit_history',['R30']);
            if(key==='add_window')return any('authorization',['adaptive'])&&any('add_history',['R30']);
            if(key==='exit_half_life')return exit&&any('exit_weight',['decay']);
            if(key==='add_half_life')return any('authorization',['adaptive'])&&any('add_weight',['decay']);
            return true;
          }).map(([key,options])=><fieldset key={key}><legend>{labels[key]??key}</legend>
            {options.map(v=>{
              const current=definition.alternatives[key]??[(defaults as Record<string,string|number>|undefined)?.[key]??options[0]];
              return <label key={v}><input type="checkbox" checked={current.includes(v)}
                onChange={()=>{
                  const next={...definition.alternatives};
                  const values=current.includes(v)?current.filter(o=>o!==v):[...current,v];
                  if(values.length)next[key]=values;else delete next[key];
                  edit({alternatives:next});
                }}/>
                {key==='pyramid_strength'?(v===0?'Off':`${v}×`):choices[v]??v}</label>;
            })}</fieldset>)}</div>
            {catalog.parameterStatus&&<details><summary>Fixed and unavailable parameters</summary>
              {Object.entries(catalog.parameterStatus).map(([k,items])=><div key={k}>
                <strong>{k==='fixed'?'Fixed':k==='researchOnly'?'Research only':'Requires implementation'}</strong>
                <ul>{items.map(item=><li key={item}>{item}</li>)}</ul>
              </div>)}
            </details>}</>}
          <details><summary>Study objectives and constraints</summary>
            {chartObjectives&&<button type="button" onClick={()=>edit({objectives:Object.fromEntries(chartObjectives.map(key=>[key,
              definition.objectives[key]??catalog.objectives[key]??(['drawdown','dollar_drawdown','peak_commitment','avg_commitment',
                'exposure','fees','compute_seconds','turnover'].includes(key)?'min':'max')]))})}>Use chart axes as objectives</button>}
            <div className="options-table-wrap"><table className="options-table">
            <thead><tr><th>Metric</th><th>Objective</th><th>Minimum</th><th>Maximum</th></tr></thead><tbody>
            {Object.entries(catalog.metrics).map(([k,label])=><tr key={k}><th>{label}</th><td>
              {k!=='peak_funding'&&<select aria-label={'Study objective '+label} value={definition.objectives[k]??''} onChange={e=>{
                const next={...definition.objectives};if(e.target.value)next[k]=e.target.value;else delete next[k];edit({objectives:next});}}>
                <option value="">Display only</option><option value="max">Maximize</option><option value="min">Minimize</option></select>}</td>
              {[0,1].map(i=><td key={i}><input aria-label={'Study '+label+(i?' maximum':' minimum')} type="number" step="any"
                value={definition.limits[k]?.[i]??''} onChange={e=>{const pair:[number|null,number|null]=[...(definition.limits[k]??[null,null])];
                  pair[i]=e.target.value===''?null:Number(e.target.value);edit({limits:{...definition.limits,[k]:pair}});}}/></td>)}</tr>)}</tbody></table></div></details>
          {invalidParameter&&<p role="status">{invalidParameter.label} requires a {invalidParameter.type==='integer'?'whole number':'number'} between {invalidParameter.bounds[0]} and {invalidParameter.bounds[1]}.</p>}
          <button disabled={!definition.name.trim()||!!invalidParameter} onClick={()=>void run(false)}>Preview evaluations</button>
          {preview?.existingStudyId&&<button onClick={()=>onOpen(preview.existingStudyId!,definition)}>Reopen completed study · {studyTitle(preview.existingName??'')}</button>}
          {preview&&!preview.existingStudyId&&<><p>{preview.method==='evolution'?`Up to ${preview.requested} training and validation evaluations. Reuse is checked as candidates are generated.`:
            `${preview.requested} submitted combinations · ${preview.distinct} distinct · ${preview.reused} reusable · ${preview.new} new evaluations`}</p>
            {preview.initialBots!=null&&<p>First generation includes all {preview.initialBots} selected daily bots.</p>}
            {preview.inheritedConfigurations!=null&&<p>{preview.inheritedConfigurations} profitable swarm configurations pinned to their saved settings.</p>}
            {preview.baselineAdded&&<p>The matched original uses one budget slot. Count evaluations start after it earns positive net profit.</p>}
            {preview.coverage&&<p>{preview.executionEngine&&preview.executionEngine+' · '}{preview.coverage.evaluationSessions} evaluation sessions · {preview.coverage.marketBarsBeforeStart} earlier saved candles available
              {' · '}{preview.coverage.forecastEvaluation?`Saved forecast dates ${preview.coverage.forecastEvaluation.join(' – ')}`:'Bot-only replay'}
              {' · '}{preview.coverage.newForecasts} new forecasts</p>}
            {preview.timing?<p>Measured replay time {preview.timing.medianSeconds}s median · {preview.timing.p90Seconds}s at the 90th percentile
              {' · '}{preview.timing.samples} recorded replays of {preview.timing.calendarDays.join('–')} calendar days. Setup and queue time vary.</p>:
              <p>Timing for this replay length is unavailable.</p>}
            <button onClick={()=>void run(true)}>{parameterStudy&&!Object.keys(searchedParameters).length?'Run one backtest':'Run optimization'}</button></>}
        </fieldset>
      </details>
    </>}
  </section>;
}
