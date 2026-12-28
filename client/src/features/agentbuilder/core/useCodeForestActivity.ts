// Entity: Agent Builder
// Relationship: Projects tool events from the exact resumed Builder terminal session into CodeForest activity.
import {useEffect,useState} from 'react';
import {hermesGateway,hermesProfileClient} from '../../hermes/hermesHost';

type Entry={id:string;name:string;command:string;summary?:string;state:'running'|'complete'|'failed';
  startedAt:number|null;endedAt?:number;output:string;files?:string[];fileEffect?:'read'|'edit'};
export type BuilderMessage={id:string;kind:'reasoning'|'assistant'|'user'|'steering'|'context';title:string;text:string;at:number|null};
export type BuilderActivity={available:boolean;commands:Entry[];messages:BuilderMessage[];active:number};
type Payload={tool_id:string;name:string;args?:Record<string,unknown>|null;args_text?:string|null;
  preview?:string|null;summary?:string|null;duration_s?:number|null;result?:unknown};
type Control={revision:string;updated_at:number;goal:null|{
  title:string;status:string;turns_used:number;max_turns:number;created_at?:number|null;
  paused_reason?:string|null;subgoals:string[];
  contract:{outcome?:string;verification?:string;constraints?:string;boundaries?:string;stop_when?:string};
}};
export type BuilderGoal={
  goal:{id:string;revision:string;objective:string;phase:'active'|'paused'|'complete';
    blockedReason?:{code:string;message:string};maxGoalRounds:number};
  roundsStarted:number;createdAt:number;updatedAt:number;unit:'turns';
};
type Todo={content:string;status:'pending'|'completed'};

function filesFrom(args:Record<string,unknown>|null|undefined):string[] {
  if(!args)return [];
  const candidates=[args.file_path,args.file,args.path,...(Array.isArray(args.files)?args.files:[]),
    ...(Array.isArray(args.paths)?args.paths:[])];
  return [...new Set(candidates.filter((value):value is string=>typeof value==='string')
    .map(value=>value.replaceAll('\\','/').replace(/^\.\//,''))
    .filter(value=>!!value&&!value.startsWith('/')&&!value.includes(':')&&
      !value.split('/').some(part=>!part||part==='..'||part.startsWith('.'))))].slice(0,24);
}

export function updateBuilderActivity(previous:Entry|undefined,payload:Payload,complete:boolean,now:number):Entry {
  const name=payload.name||previous?.name||'tool';
  const writing=/edit|write|patch|create|delete|replace/i.test(name);
  const reading=/read|search|grep|find|test|inspect|source/i.test(name);
  const files=writing||reading?filesFrom(payload.args):[];
  const command=typeof payload.args?.command==='string'?payload.args.command.slice(0,1600):
    payload.args_text?.slice(0,1600)||previous?.command||'';
  const failed=payload.result&&typeof payload.result==='object'&&'isError' in payload.result&&payload.result.isError===true;
  const duration=typeof payload.duration_s==='number'&&Number.isFinite(payload.duration_s)
    ?Math.max(0,payload.duration_s*1000):0;
  return {id:payload.tool_id,name,command,summary:payload.preview||payload.summary||previous?.summary,
    state:complete?(failed?'failed':'complete'):'running',
    startedAt:previous?.startedAt??(complete&&duration?now-duration:now),
    ...(complete?{endedAt:now}:{}),output:complete?(payload.summary||''):'',
    files:files.length?files:previous?.files||[],
    fileEffect:writing?'edit':reading?'read':previous?.fileEffect};
}

export default function useCodeForestActivity(profile:string,sessionId:string|null) {
  const [snapshot,setSnapshot]=useState<BuilderActivity>({available:false,commands:[],messages:[],active:0});
  const [nativeGoal,setNativeGoal]=useState<BuilderGoal|null>(null);
  const [nativeTodos,setNativeTodos]=useState<Todo[]>([]);
  useEffect(()=>{
    setNativeGoal(null);setNativeTodos([]);
    if(!profile||!sessionId){setSnapshot({available:false,commands:[],messages:[],active:0});return;}
    let disposed=false;
    let controlVersion=0;
    const entries=new Map<string,Entry>();
    const publish=(available:boolean)=>{
      if(disposed)return;
      const commands=[...entries.values()].slice(-100);
      setSnapshot({available,commands,messages:[],active:commands.filter(item=>item.state==='running').length});
    };
    const client=hermesProfileClient(profile);
    const control=(value:Control)=>{
      if(disposed)return;
      const goal=value.goal;
      if(!goal||!['active','paused','done'].includes(goal.status)){setNativeGoal(null);setNativeTodos([]);return;}
      const fields=[['Outcome',goal.contract.outcome],['Verification',goal.contract.verification],
        ['Constraints',goal.contract.constraints],['Boundaries',goal.contract.boundaries],['Stop when',goal.contract.stop_when]];
      const objective=[goal.title,...fields.flatMap(([label,text])=>text?[label+': '+text]:[])].join('\n\n');
      setNativeGoal({goal:{id:sessionId+':'+(goal.created_at??'unknown'),revision:value.revision,objective,
        phase:goal.status==='done'?'complete':goal.status==='paused'?'paused':'active',
        ...(goal.paused_reason?{blockedReason:{code:'paused',message:goal.paused_reason}}:{}),
        maxGoalRounds:goal.max_turns},roundsStarted:goal.turns_used,
        createdAt:(goal.created_at||0)*1000,updatedAt:(value.updated_at||0)*1000,unit:'turns'});
      setNativeTodos(goal.subgoals.map(item=>({content:item.replace(/^[✓○]\s*/,''),status:item.startsWith('✓')?'completed':'pending'})));
    };
    const accept=(event:{session_id?:string;replayed?:boolean;payload?:Payload},complete:boolean)=>{
      if(event.replayed||event.session_id!==sessionId||!event.payload?.tool_id)return;
      const payload=event.payload;
      entries.set(payload.tool_id,updateBuilderActivity(entries.get(payload.tool_id),payload,complete,Date.now()));
      publish(true);
    };
    const stopStart=client.on('tool.start',event=>accept(event,false));
    const stopComplete=client.on('tool.complete',event=>accept(event,true));
    const stopControl=client.on('session.control.update',event=>{
      if(!event.replayed&&event.session_id===sessionId&&event.payload?.control){
        controlVersion++;
        control(event.payload.control);
      }
    });
    const stopState=client.onState(state=>publish(state==='open'));
    const requestedVersion=controlVersion;
    void hermesGateway(profile).then(gateway=>gateway.request<{control:Control}>('session.control.read',{profile,session_id:sessionId}))
      .then(result=>{if(controlVersion===requestedVersion)control(result.control);}).catch(()=>{});
    return ()=>{disposed=true;stopStart();stopComplete();stopControl();stopState();};
  },[profile,sessionId]);
  return {liveWork:snapshot,nativeGoal,nativeTodos};
}
