/**
 * Entity: Trading
 * Relationship: Submits bounded Quant studies and reopens their Project-owned definitions in the solution explorer.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';

type Alternatives=Record<string,(string|number)[]>;
type Limits=Record<string,[number|null,number|null]>;
type Definition={name:string;ticker:string;bot:string;first:string;last:string;budget:number;
  alternatives:Alternatives;objectives:Record<string,string>;limits:Limits};
type Catalog={studies:{id:string;name:string;status:string;definition:Definition}[];domains:Alternatives;markets:string[];
  bots:string[];sessions:string[];metrics:Record<string,string>;objectives:Record<string,string>};
type Preview={requested:number;distinct:number;reused:number;new:number};
type Scope={projectId:string;deckId:string;cardId:string};
const labels:Record<string,string>={authorization:'Count pyramid authorization',target:'Pyramid target',exit:'Count exit',
  kronos:'Kronos forecast leads',fit_window:'Resolved fitness window',half_life:'Fitness half-life'};
const choices:Record<string,string>={K1:'Next candle',K2:'All discounted leads',K3:'Later leads for sizing',multiply:'Volatility multiplier',
  direction:'Directional Count',original:'Original bot rules'};

async function request<T>(scope:Scope,body:object,signal?:AbortSignal):Promise<T>{
  const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({...scope,...body})});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||'Quant study request failed.');
  return result;
}

export function QuantStudyControls({scope,selected,onOpen}:{scope:Scope;selected:string;onOpen:(id:string,d?:Definition)=>void}){
  const {projectId,deckId,cardId}=scope;
  const [catalog,setCatalog]=useState<Catalog>();
  const [definition,setDefinition]=useState<Definition>();
  const [preview,setPreview]=useState<Preview>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [reload,setReload]=useState(0);
  const [token,setToken]=useState(()=>crypto.randomUUID());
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
    {error&&<p role="alert">{error}</p>}
    {catalog&&definition&&<>
      <label>Open study <select value={selected} onChange={e=>{
        const study=catalog.studies.find(s=>s.id===e.target.value);
        if(study){edit(study.definition);onOpen(study.id,study.definition);}else onOpen('');
      }}><option value="">Annual reference</option>{catalog.studies.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
      <details><summary>Define a bounded study</summary>
        <fieldset disabled={busy}><legend>Historical replay</legend>
          <div className="forecast-topbar quant-backtests-toolbar">
            <label>Study name <input value={definition.name} maxLength={100} onChange={e=>edit({name:e.target.value})}/></label>
            <label>Base bot <select value={definition.bot} onChange={e=>edit({bot:e.target.value})}>{catalog.bots.map(b=><option key={b}>{b}</option>)}</select></label>
            <label>Study market <select value={definition.ticker} onChange={e=>edit({ticker:e.target.value})}>{catalog.markets.map(t=><option key={t}>{t}</option>)}</select></label>
            {(['first','last'] as const).map(k=><label key={k}>{k==='first'?'First session':'Last session'} <select value={definition[k]} onChange={e=>edit({[k]:e.target.value})}>
              {catalog.sessions.map(d=><option key={d}>{d}</option>)}</select></label>)}
            <label>Evaluation budget <input type="number" min={1} max={8} value={definition.budget} onChange={e=>edit({budget:Number(e.target.value)})}/></label>
          </div>
          <p>Locked to the original strategy signals, risk settings and opening investment. Each candidate starts flat with $100,000.</p>
          <div className="lab-parameters">{Object.entries(catalog.domains).map(([key,options])=><fieldset key={key}><legend>{labels[key]}</legend>
            {options.map(v=>{
              const defaults:Record<string,string|number>={authorization:'original',target:'direction',exit:'original',kronos:'K2',fit_window:30,half_life:15};
              const current=definition.alternatives[key]??[defaults[key]];
              return <label key={v}><input type="checkbox" checked={current.includes(v)}
                onChange={()=>edit({alternatives:{...definition.alternatives,[key]:current.includes(v)?current.filter(o=>o!==v):[...current,v]}})}/>
                {choices[v]??v}</label>;
            })}</fieldset>)}</div>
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
          {preview&&<><p>{preview.requested} submitted combinations · {preview.distinct} distinct · {preview.reused} reusable · {preview.new} new evaluations</p>
            <button onClick={()=>void run(true)}>Launch study</button></>}
        </fieldset>
      </details>
    </>}
  </section>;
}
