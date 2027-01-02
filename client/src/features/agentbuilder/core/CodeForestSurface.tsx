// Entity: Agent Builder
// Relationship: Mounts the shared CodeForest workspace beside the existing Project conversation.
import {useEffect,useRef,useState} from 'react';
import {useLiquidFilmAppearance, type AgentActivity} from '../../../components/graph/LiquidFilmSettings';
import type {Film, MoonObservation, Theme} from '../../../components/graph/liquidFilm';
import type {BuilderActivity} from './useCodeForestActivity';

type Props={projectId:string;onDraft:(text:string)=>void;liveWork:BuilderActivity;sessionId:string|null;sourceRevision:number;
  agentActivity:AgentActivity;
  repositoryRoot?:string;onRepositoryChange?:(root:string)=>void};
type MountOptions={
  repositoryId:string;
  apiBase:string;
  film?:Film;filmSaved?:boolean;filmTemporary?:boolean;onFilmChange?:(value:Film|null)=>void;
  theme?:Theme;themeSaved?:boolean;themeTemporary?:boolean;onThemeChange?:(value:Theme|null)=>void;
  observation?:MoonObservation|null;
  agentActivity:AgentActivity;
  shareContext:(text:string)=>Promise<void>;
  draftPrompt:(text:string)=>Promise<void>;
  liveWork:BuilderActivity;
  sessionId?:string;
  sessionTitle?:string;
  hostRevision:number;
  onRepositoryChange?:(root:string)=>void;
};
type Mounted={update:(options:MountOptions)=>void;dispose:()=>void};
type WorkbenchModule={mountCodeForest:(element:HTMLElement,options:MountOptions)=>Mounted};

const moduleUrl=import.meta.env.BASE_URL+'assets/codeforest-workbench.js';
export const DEFAULT_CODEFOREST_REPOSITORY_ROOT=String(import.meta.env.VITE_CODEFOREST_REPOSITORY_ROOT||'').replaceAll('\\','/');
const apiBase=String(import.meta.env.VITE_CODEFOREST_API_ORIGIN||'http://127.0.0.1:5288');

export default function CodeForestSurface({projectId,onDraft,liveWork,sessionId,sourceRevision,agentActivity,repositoryRoot=DEFAULT_CODEFOREST_REPOSITORY_ROOT,onRepositoryChange}:Props) {
  const element=useRef<HTMLDivElement>(null);
  const mounted=useRef<Mounted|null>(null);
  const [error,setError]=useState('');
  const appearance=useLiquidFilmAppearance();
  const options=useRef<MountOptions|undefined>(undefined);
  const seenRevision=useRef(sourceRevision);
  const stage=async(text:string)=>{onDraft(text);};
  options.current={repositoryId:repositoryRoot,apiBase,
    film:appearance?.film,filmSaved:appearance?.saved,filmTemporary:appearance?.temporary,onFilmChange:appearance?.update,
    theme:appearance?.resolvedTheme ?? appearance?.theme,themeSaved:appearance?.themeSaved,themeTemporary:appearance?.themeTemporary,onThemeChange:appearance?.updateTheme,
    observation:appearance?.observation ?? null,
    agentActivity,
    shareContext:stage,draftPrompt:stage,
    liveWork,sessionId:sessionId||undefined,sessionTitle:'Builder',hostRevision:sourceRevision,
    onRepositoryChange};

  useEffect(()=>{
    let active=true;
    setError('');
    void import(/* @vite-ignore */ moduleUrl).then((module:WorkbenchModule)=>{
      if(!active||!element.current||!options.current)return;
      mounted.current=module.mountCodeForest(element.current,options.current);
    }).catch(cause=>{if(active)setError(cause instanceof Error?cause.message:'CodeForest is unavailable.');});
    return ()=>{active=false;mounted.current?.dispose();mounted.current=null;};
  },[projectId]);
  useEffect(()=>{
    if(seenRevision.current!==sourceRevision){
      seenRevision.current=sourceRevision;
      if(options.current)mounted.current?.update(options.current);
    }
  },[sourceRevision]);
  useEffect(()=>{if(options.current)mounted.current?.update(options.current);},[
    appearance?.film,appearance?.theme,appearance?.resolvedTheme,appearance?.saved,appearance?.temporary,appearance?.themeSaved,appearance?.observation,
    appearance?.themeTemporary,appearance?.update,appearance?.updateTheme,agentActivity,onDraft,liveWork,
    sessionId,sourceRevision,repositoryRoot,
  ]);

  return <div style={{height:'100%',width:'100%',minWidth:0,minHeight:0}}>
    {error&&<p role="alert">CodeForest is unavailable. {error}</p>}
    <div ref={element} style={{height:'100%',width:'100%',minWidth:0,minHeight:0}}/>
  </div>;
}
