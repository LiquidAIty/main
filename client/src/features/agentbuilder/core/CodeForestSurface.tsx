// Entity: Agent Builder
// Relationship: Mounts the shared CodeForest workspace beside the existing Project conversation.
import {useEffect,useMemo,useRef,useState} from 'react';
import {useLiquidFilmAppearance} from '../../../components/graph/LiquidFilmSettings';
import type {Film} from '../../../components/graph/liquidFilm';
import useCodeForestActivity,{type BuilderActivity,type BuilderGoal,type BuilderMessage} from './useCodeForestActivity';

type RequestMessage={id?:string;submissionId?:string;rowId?:number;role:string;text:string;speaker?:string;timestamp?:number;displayKind?:string};
type Props={projectId:string;onDraft:(text:string)=>void;profile:string;sessionId:string|null;sourceRevision:number;requestMessages?:RequestMessage[];
  repositoryRoot?:string;onRepositoryChange?:(root:string)=>void;onActivityBusy?:(busy:boolean)=>void};
type MountOptions={
  repositoryId:string;
  apiBase:string;
  film?:Film&{graph:boolean};
  shareContext:(text:string)=>Promise<void>;
  draftPrompt:(text:string)=>Promise<void>;
  liveWork:BuilderActivity;
  nativeGoal:BuilderGoal|null;
  nativeTodos:Array<{content:string;status:'pending'|'completed'}>;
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

export default function CodeForestSurface({projectId,onDraft,profile,sessionId,sourceRevision,requestMessages=[],repositoryRoot=DEFAULT_CODEFOREST_REPOSITORY_ROOT,onRepositoryChange,onActivityBusy}:Props) {
  const element=useRef<HTMLDivElement>(null);
  const mounted=useRef<Mounted|null>(null);
  const [error,setError]=useState('');
  const appearance=useLiquidFilmAppearance();
  const {liveWork,nativeGoal,nativeTodos}=useCodeForestActivity(profile,sessionId);
  const codingActive=liveWork.active>0||nativeGoal?.goal.phase==='active';
  const activityBusyRef=useRef(onActivityBusy);activityBusyRef.current=onActivityBusy;
  useEffect(()=>{activityBusyRef.current?.(codingActive);},[codingActive]);
  const chatMessages=useMemo<BuilderMessage[]>(()=>requestMessages.filter(message=>message.text).slice(-60).map((message,index)=>({
    id:String(message.id??message.submissionId??message.rowId??index),
    kind:message.role==='user'?'user':message.displayKind==='reasoning'?'reasoning':message.role==='assistant'?'assistant':'context',
    title:message.displayKind||message.speaker||'',text:message.text,at:message.timestamp??null,
  })),[requestMessages]);
  const options=useRef<MountOptions|undefined>(undefined);
  const seenRevision=useRef(sourceRevision);
  const stage=async(text:string)=>{onDraft(text);};
  options.current={repositoryId:repositoryRoot,apiBase,
    film:appearance?{...appearance.film,graph:false}:undefined,shareContext:stage,draftPrompt:stage,
    liveWork:{...liveWork,messages:chatMessages},nativeGoal,nativeTodos,sessionId:sessionId||undefined,sessionTitle:'Builder',hostRevision:sourceRevision,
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
  useEffect(()=>{if(options.current)mounted.current?.update(options.current);},[appearance?.film,onDraft,liveWork,chatMessages,nativeGoal,nativeTodos,sessionId,sourceRevision,repositoryRoot]);

  return <div style={{height:'100%',width:'100%',minWidth:0,minHeight:0}}>
    {error&&<p role="alert">CodeForest is unavailable. {error}</p>}
    <div ref={element} style={{height:'100%',width:'100%',minWidth:0,minHeight:0}}/>
  </div>;
}
