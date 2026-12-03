/**
 * Entity: Trading
 * Relationship: Submits bounded Quant studies and reopens their Project-owned definitions in the solution explorer.
 */
import { useEffect, useRef, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { hermesGateway } from '../hermes/hermesHost';
import { openBotChat } from '../hermes/useHermesMainChat';

type Alternatives=Record<string,(string|number)[]>;
type Limits=Record<string,[number|null,number|null]>;
type Evolution={population:number;generations:number;crossover:number;mutation:number;tournament:number;cores:number;seed:number;
  patience:number;validationStart:string;baseBots?:string[];entrySources:string[];exitSources:string[];entryLengths:number[];exitLengths:number[];allocations?:number[];stopMultiples?:number[]};
type Definition={name:string;ticker:string;bot:string;first:string;last:string;budget:number;
  evolution?:Evolution|null;alternatives:Alternatives;objectives:Record<string,string>;limits:Limits;
  periodMode?:'saved_count'|'bot_only';parentStudyId?:string|null};
type Catalog={studies:{id:string;name:string;status:string;definition:Definition;referenceExample?:boolean}[];
  domains:Alternatives;defaults?:Record<string,string|number>;templates?:string[];markets:string[];
  bots:string[];sessions:string[];botSessions?:Record<string,string[]>;metrics:Record<string,string>;
  objectives:Record<string,string>;parameterStatus?:{fixed:string[];researchOnly:string[];requiresImplementation:string[]}};
type Preview={requested:number;distinct:number;reused:number;new:number;method?:string;existingStudyId?:string;existingName?:string;
  coverage?:{marketAvailable:string[];forecastEvaluation:string[]|null;evaluationSessions:number;marketBarsBeforeStart:number;newForecasts:number};
  timing?:{samples:number;medianSeconds:number;p90Seconds:number;calendarDays:number[]}|null};
type Scope={projectId:string;deckId:string;cardId:string};
const labels:Record<string,string>={authorization:'Count pyramid authorization',target:'Pyramid target',exit:'Count exit',
  kronos:'Kronos contribution',fit_window:'Fitness window (resolved predictions)',half_life:'Fitness half-life (resolved predictions)',
  entry:'Count opening size',add_vol:'Volatility contribution',add_sign:'Volatility orientation',
  entry_vol:'Opening volatility units',entry_sign:'Opening volatility orientation',exit_vol:'Exit volatility units',exit_sign:'Exit volatility orientation',
  directional_fit:'Directional fitness history',volatility_fit:'Volatility fitness history',exit_history:'Exit training history',add_history:'Pyramid training history',
  directional_weight:'Directional fitness weighting',volatility_weight:'Volatility fitness weighting',
  exit_weight:'Exit training weighting',add_weight:'Pyramid training weighting',
  exit_window:'Exit window (resolved opportunities)',add_window:'Pyramid window (resolved opportunities)',
  exit_half_life:'Exit half-life (resolved opportunities)',add_half_life:'Pyramid half-life (resolved opportunities)'};
const choices:Record<string,string>={K1:'Next candle',K2:'All discounted leads',K3:'Later leads for sizing',multiply:'Volatility multiplier',
  direction:'Directional Count',original:'Original bot rules',joint:'Joint economic authorization',norm:'Normalized',raw:'Raw',
  add:'Additive volatility',vol:'Volatility only',adaptive:'Adaptive',decay:'Exponential decay',equal:'Equal weight',
  R30:'Rolling outcomes',T1:'Previous month',T2:'Same month last year',T3:'Previous 12 complete months',
  T4:'Recent + seasonal',T5:'Recent + seasonal + remaining annual',T6:'Previous month + anniversary session'};

async function request<T>(scope:Scope,body:object,signal?:AbortSignal):Promise<T>{
  const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({...scope,...body})});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||'Quant study request failed.');
  return result;
}

export function QuantStudyControls({scope,selected,reference,onOpen}:{scope:Scope;selected:string;reference:{ticker:string;bot:string};
  onOpen:(id:string,d?:Definition)=>void}){
  const {projectId,deckId,cardId}=scope;
  const [catalog,setCatalog]=useState<Catalog>();
  const [definition,setDefinition]=useState<Definition>();
  const [preview,setPreview]=useState<Preview>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [toolsState,setToolsState]=useState('');
  const [missingLookup,setMissingLookup]=useState(false);
  const [reload,setReload]=useState(0);
  const [token,setToken]=useState(()=>crypto.randomUUID());
  const editor=useRef<HTMLDetailsElement>(null);
  useEffect(()=>{
    const controller=new AbortController();
    request<Catalog>({projectId,deckId,cardId},{action:'catalog'},controller.signal).then(c=>{
      if(controller.signal.aborted)return;
      setCatalog(c);
      setDefinition(prev=>prev??{name:'',ticker:c.markets[0],bot:c.bots[0],first:c.sessions.at(-10)??c.sessions[0],
        last:c.sessions.at(-1)!,budget:2,alternatives:{authorization:['raw'],kronos:['K1','K2']},
        objectives:c.objectives,limits:{}});
    }).catch(e=>{if(!controller.signal.aborted)setError(String(e.message));});
    return ()=>controller.abort();
  },[projectId,deckId,cardId,reload]);
  function edit(delta:Partial<Definition>){
    if(!definition)return;
    setDefinition({...definition,...delta});setPreview(undefined);setError('');setToken(crypto.randomUUID());
  }
  async function control(action:'stop'|'resume'){
    setBusy(true);setError('');
    try{await request(scope,{action,studyId:selected});setReload(v=>v+1);
      const row=catalog?.studies.find(s=>s.id===selected);if(row)onOpen(row.id,row.definition);
    }catch(e){setError(e instanceof Error?e.message:'Study control failed.');}finally{setBusy(false);}
  }
  const active=catalog?.studies.find(s=>s.id===selected);
  const botOnly=definition?.periodMode==='bot_only';
  const sessions=botOnly&&definition?catalog?.botSessions?.[definition.ticker]:catalog?.sessions;
  function clone(){
    if(!definition||!catalog)return;
    const source=active?.definition;
    const annualBot=reference.bot.split('/')[0];
    const parent=active?.id??'annual-study';
    edit(source?{...source,name:(source.name.slice(0,95)+' copy'),parentStudyId:parent}:{
      name:'Annual reference comparison',ticker:reference.ticker||catalog.markets[0],
      bot:catalog.bots.includes(annualBot)?annualBot:definition.bot,
      first:catalog.sessions[0],last:catalog.sessions.at(-1)!,periodMode:'saved_count',
      evolution:null,budget:2,alternatives:{authorization:['original','raw']},
      objectives:catalog.objectives,limits:{},parentStudyId:parent,
    });
    if(editor.current)editor.current.open=true;
  }
  async function inspectTools(reconnect=false){
    setBusy(true);setToolsState('Checking the saved Quant session…');
    try{
      const profile='quant-analyst';
      const gateway=await hermesGateway(profile);
      const chat=await openBotChat(gateway,profile,false,true);
      if(!chat)throw new Error('Open a Quant conversation before checking its tools.');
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
  const setEvo=(delta:Partial<Evolution>)=>{if(evo)edit({evolution:{...evo,...delta}});};
  async function run(submit:boolean){
    setBusy(true);setError('');
    try{
      if(submit){
        const result=await request<{id:string}>(scope,{action:'submit',studyId:token,definition});
        onOpen(result.id,definition);setPreview(undefined);setToken(crypto.randomUUID());setReload(v=>v+1);
      }else setPreview(await request<Preview>(scope,{action:'plan',definition}));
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
      <label>Open study <select value={selected} onChange={e=>{
        const study=catalog.studies.find(s=>s.id===e.target.value);
        if(study){edit(study.definition);onOpen(study.id,study.definition);}else onOpen('');
      }}><option value="">Annual reference</option>{catalog.studies.map(s=><option key={s.id} value={s.id}>{s.name}{s.referenceExample?' · Reference example':''}</option>)}</select></label>
      <button disabled={busy} onClick={clone}>{active?'Clone study':'Derive from annual reference'}</button>
      {active&&['running','stopping','paused'].includes(active.status)&&<button disabled={busy||active.status==='stopping'}
        onClick={()=>void control(active.status==='paused'?'resume':'stop')}>{active.status==='paused'?'Resume':active.status==='stopping'?'Checkpointing…':'Stop after current evaluation'}</button>}
      <button disabled={busy} onClick={()=>setReload(v=>v+1)}>Refresh study list</button>
      <details ref={editor}><summary>Define a bounded study</summary>
        <fieldset disabled={busy}><legend>Historical replay</legend>
          <div className="forecast-topbar quant-backtests-toolbar">
            <label>Study name <input value={definition.name} maxLength={100} onChange={e=>edit({name:e.target.value})}/></label>
            <label>Base bot <select value={definition.bot} onChange={e=>edit({bot:e.target.value})}>{catalog.bots.map(b=><option key={b}>{b}</option>)}</select></label>
            <label>Study market <select value={definition.ticker} onChange={e=>{
              const ticker=e.target.value;
              const days=botOnly?catalog.botSessions?.[ticker]??catalog.sessions:catalog.sessions;
              edit({ticker,first:days.includes(definition.first)?definition.first:days[0],last:days.includes(definition.last)?definition.last:days.at(-1)!});
            }}>{catalog.markets.map(t=><option key={t}>{t}</option>)}</select></label>
            {catalog.botSessions&&<label>Research period <select value={botOnly?'bot_only':'saved_count'} onChange={e=>edit(e.target.value==='bot_only'?{
              periodMode:'bot_only',first:catalog.botSessions![definition.ticker][0],last:catalog.botSessions![definition.ticker].at(-1)!,
              alternatives:{},budget:1,evolution:null,
            }:{periodMode:'saved_count',first:catalog.sessions.at(-10)??catalog.sessions[0],last:catalog.sessions.at(-1)!,
              alternatives:{authorization:['original','raw']},budget:2})}>
              <option value="saved_count">Saved forecasts and Count</option><option value="bot_only">Original bot on saved candles</option>
            </select></label>}
            {(['first','last'] as const).map(k=><label key={k}>{k==='first'?'First session':'Last session'} <select value={definition[k]} onChange={e=>edit({[k]:e.target.value})}>
              {sessions?.map(d=><option key={d}>{d}</option>)}</select></label>)}
            {!botOnly&&<><label>Search method <select value={evo?'evolution':'grid'} onChange={e=>edit(e.target.value==='grid'?{evolution:null,budget:2}:{
              budget:16,alternatives:{authorization:['original','raw'],target:['direction','multiply']},
              evolution:{population:6,generations:3,crossover:.8,mutation:.35,tournament:2,cores:1,seed:443,patience:2,
              validationStart:catalog.sessions.at(-3)!,entrySources:[],exitSources:[],entryLengths:[],exitLengths:[]}})}>
              <option value="grid">Targeted comparison</option><option value="evolution">Evolutionary search</option></select></label>
            <label>Evaluation budget <input type="number" min={1} max={evo?undefined:8} value={definition.budget} onChange={e=>edit({budget:Number(e.target.value)})}/></label></>}
          </div>
          <p>{evo?'Unselected components retain the original strategy settings.':'Locked to the original strategy signals, risk settings and opening investment.'} Each replay starts flat with $100,000.</p>
          {definition.parentStudyId&&<p>Source study {definition.parentStudyId==='annual-study'?'Annual reference':definition.parentStudyId}</p>}
          {evo&&<><div className="lab-parameters">{([['population','Population'],['generations','Maximum generations'],['crossover','Crossover probability'],
            ['mutation','Mutation probability per variable'],['tournament','Tournament size'],['cores','CPU cores'],['seed','Random seed'],['patience','Unchanged generations before stopping (0 disables)']] as const).map(([k,label])=>
            <label key={k}>{label} <input type="number" step={k==='mutation'||k==='crossover'?'.01':'1'} value={evo[k]} onChange={e=>setEvo({[k]:Number(e.target.value)})}/></label>)}
            <label>Opening allocation alternatives (% of equity, space separated) <input key={definition.name+'-allocation'} defaultValue={evo.allocations?.join(' ')??''}
              onBlur={e=>setEvo({allocations:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label>
            {(catalog.templates?.includes(definition.bot)||definition.bot==='channel_20_10')&&<label>ATR stop alternatives (N multiples, space separated)
              <input key={definition.name+'-stop'} defaultValue={evo.stopMultiples?.join(' ')??''} onBlur={e=>setEvo({stopMultiples:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label>}
            <label>First validation session <select value={evo.validationStart} onChange={e=>setEvo({validationStart:e.target.value})}>
              {catalog.sessions.filter(day=>day>definition.first&&day<=definition.last).map(day=><option key={day}>{day}</option>)}</select></label></div>
            <details><summary>Additional complete bots</summary><div className="lab-parameters">{catalog.bots.filter(b=>b!==definition.bot).map(b=><label key={b}>
              <input type="checkbox" checked={evo.baseBots?.includes(b)??false} onChange={e=>setEvo({baseBots:e.target.checked?[...(evo.baseBots??[]),b]:(evo.baseBots??[]).filter(x=>x!==b)})}/>{b.replaceAll('_',' ')}</label>)}</div></details>
            {catalog.templates?.includes(definition.bot)&&<div className="lab-parameters">{(['entry','exit'] as const).map(role=><fieldset key={role}><legend>{role} alternatives</legend>
              {catalog.templates?.filter(b=>b!==definition.bot).map(b=><label key={b}><input type="checkbox" checked={evo[`${role}Sources`].includes(b)}
                onChange={e=>{const key=`${role}Sources` as const;setEvo({[key]:e.target.checked?[...evo[key],b]:evo[key].filter(v=>v!==b)});}}/>{b.replaceAll('_',' ')}</label>)}
              <label>Alternative lengths (space separated) <input key={definition.name+role+'-length'} defaultValue={evo[`${role}Lengths`].join(' ')}
                onBlur={e=>setEvo({[`${role}Lengths`]:e.target.value.trim().split(/[ ,]+/).filter(Boolean).map(Number)})}/></label></fieldset>)}</div>}
          </>}
          {!botOnly&&<><div className="lab-parameters">{Object.entries(catalog.domains).filter(([key])=>{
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
            if(key==='half_life')return (directional&&any('directional_weight',['decay']))||(volatility&&any('volatility_weight',['decay']));
            if(key==='add_history'||key==='add_weight')return any('authorization',['adaptive']);
            if(key==='exit_history'||key==='exit_weight')return exit;
            if(key==='exit_window')return exit&&any('exit_history',['R30']);
            if(key==='add_window')return any('authorization',['adaptive'])&&any('add_history',['R30']);
            if(key==='exit_half_life')return exit&&any('exit_weight',['decay']);
            if(key==='add_half_life')return any('authorization',['adaptive'])&&any('add_weight',['decay']);
            return true;
          }).map(([key,options])=><fieldset key={key}><legend>{labels[key]??key}</legend>
            {options.map(v=>{
              const current=definition.alternatives[key]??[catalog.defaults?.[key]??options[0]];
              return <label key={v}><input type="checkbox" checked={current.includes(v)}
                onChange={()=>{
                  const next={...definition.alternatives};
                  const values=current.includes(v)?current.filter(o=>o!==v):[...current,v];
                  if(values.length)next[key]=values;else delete next[key];
                  edit({alternatives:next});
                }}/>
                {choices[v]??v}</label>;
            })}</fieldset>)}</div>
            {catalog.parameterStatus&&<details><summary>Fixed and unavailable parameters</summary>
              {Object.entries(catalog.parameterStatus).map(([k,items])=><div key={k}>
                <strong>{k==='fixed'?'Fixed':k==='researchOnly'?'Research only':'Requires implementation'}</strong>
                <ul>{items.map(item=><li key={item}>{item}</li>)}</ul>
              </div>)}
            </details>}</>}
          <details><summary>Study objectives and constraints</summary><div className="options-table-wrap"><table className="options-table">
            <thead><tr><th>Metric</th><th>Objective</th><th>Minimum</th><th>Maximum</th></tr></thead><tbody>
            {Object.entries(catalog.metrics).map(([k,label])=><tr key={k}><th>{label}</th><td>
              {k!=='peak_funding'&&<select aria-label={'Study objective '+label} value={definition.objectives[k]??''} onChange={e=>{
                const next={...definition.objectives};if(e.target.value)next[k]=e.target.value;else delete next[k];edit({objectives:next});}}>
                <option value="">Display only</option><option value="max">Maximize</option><option value="min">Minimize</option></select>}</td>
              {[0,1].map(i=><td key={i}><input aria-label={'Study '+label+(i?' maximum':' minimum')} type="number" step="any"
                value={definition.limits[k]?.[i]??''} onChange={e=>{const pair:[number|null,number|null]=[...(definition.limits[k]??[null,null])];
                  pair[i]=e.target.value===''?null:Number(e.target.value);edit({limits:{...definition.limits,[k]:pair}});}}/></td>)}</tr>)}</tbody></table></div></details>
          <button disabled={!definition.name.trim()} onClick={()=>void run(false)}>Preview evaluations</button>
          {preview?.existingStudyId&&<button onClick={()=>onOpen(preview.existingStudyId!,definition)}>Reopen completed study · {preview.existingName}</button>}
          {preview&&!preview.existingStudyId&&<><p>{preview.method==='evolution'?`Up to ${preview.requested} training and validation evaluations. Reuse is checked as candidates are generated.`:
            `${preview.requested} submitted combinations · ${preview.distinct} distinct · ${preview.reused} reusable · ${preview.new} new evaluations`}</p>
            {preview.coverage&&<p>{preview.coverage.evaluationSessions} evaluation sessions · {preview.coverage.marketBarsBeforeStart} earlier saved candles available
              {' · '}{preview.coverage.forecastEvaluation?`Saved forecast dates ${preview.coverage.forecastEvaluation.join(' – ')}`:'Bot-only replay'}
              {' · '}{preview.coverage.newForecasts} new forecasts</p>}
            {preview.timing?<p>Measured replay time {preview.timing.medianSeconds}s median · {preview.timing.p90Seconds}s at the 90th percentile
              {' · '}{preview.timing.samples} recorded replays of {preview.timing.calendarDays.join('–')} calendar days. Setup and queue time vary.</p>:
              <p>Timing for this replay length is unavailable.</p>}
            <button onClick={()=>void run(true)}>Launch study</button></>}
        </fieldset>
      </details>
    </>}
  </section>;
}
