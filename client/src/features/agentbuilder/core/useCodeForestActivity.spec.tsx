// @vitest-environment jsdom
// Entity: Agent Builder
// Relationship: Verifies CodeForest activity follows only the resumed Builder session.
import {act,cleanup,renderHook} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';

const gateway=vi.hoisted(()=>{
  const handlers=new Map<string,(event:any)=>void>();
  let replay:any[]=[];
  return {handlers,setReplay:(events:any[])=>{replay=events;},client:{
    connectionState:'open',
    on:(name:string,handler:(event:any)=>void)=>{handlers.set(name,handler);return()=>handlers.delete(name);},
    onState:(handler:(state:string)=>void)=>{handler('open');return()=>{};},
    request:vi.fn(async(method:string)=>method==='session.events.since'
      ?{events:replay,latest_seq:0,last_sequence:0,epoch:'',replay_epoch:'',truncated:false,snapshot_required:false,count:replay.length}
      :{control:{revision:'',updated_at:0,goal:null}}),
  }};
});
vi.mock('../../hermes/hermesHost',()=>({
  hermesProfileClient:()=>gateway.client,
  hermesGateway:async()=>gateway.client,
}));
import useCodeForestActivity from './useCodeForestActivity';

afterEach(()=>{cleanup();gateway.handlers.clear();gateway.setReplay([]);gateway.client.request.mockClear();});
describe('Builder CodeForest activity',()=>{
  it('follows only the Builder session and accepts a replayed event once',async()=>{
    const {result}=renderHook(()=>useCodeForestActivity('builder',{sessionId:'chosen-session',channel:'terminal-channel'}));
    await act(async()=>{});
    const event={session_id:'other-session',payload:{tool_id:'one',name:'read_file',args:{path:'src/a.ts'}}};
    act(()=>gateway.handlers.get('tool.start')?.(event));
    expect(result.current.liveWork.commands).toEqual([]);
    act(()=>gateway.handlers.get('tool.start')?.({...event,session_id:'chosen-session',replayed:true}));
    expect(result.current.liveWork.commands[0]).toMatchObject({state:'running',files:['src/a.ts']});
    act(()=>gateway.handlers.get('tool.start')?.({...event,session_id:'chosen-session',replayed:true}));
    expect(result.current.liveWork.commands).toHaveLength(1);
    act(()=>gateway.handlers.get('tool.start')?.({...event,session_id:'chosen-session'}));
    expect(result.current.liveWork.commands[0]).toMatchObject({state:'running',files:['src/a.ts']});
    act(()=>gateway.handlers.get('tool.complete')?.({...event,session_id:'chosen-session'}));
    expect(result.current.liveWork.commands[0].state).toBe('complete');
    const reply={session_id:'chosen-session',admission_id:'turn-1',payload:{text:'I checked the source.'}};
    act(()=>gateway.handlers.get('message.complete')?.({...reply,session_id:'main-session'}));
    expect(result.current.liveWork.messages).toEqual([]);
    act(()=>gateway.handlers.get('message.complete')?.(reply));
    expect(result.current.liveWork.messages).toMatchObject([{kind:'assistant',title:'Builder',text:'I checked the source.'}]);
  });
  it('replays the session event window and normalizes structured absolute file paths',async()=>{
    gateway.setReplay([{type:'tool.start',session_id:'chosen-session',payload:{tool_id:'replayed-one',name:'read_file',
      args:{path:'C:\\Projects\\LiquidAIty\\main\\client\\src\\features\\agentbuilder\\core\\useCodeForestActivity.ts'}}}]);
    const {result}=renderHook(()=>useCodeForestActivity('builder',{sessionId:'chosen-session',channel:'terminal-channel'}));
    await act(async()=>{});
    expect(result.current.liveWork.commands[0]).toMatchObject({id:'replayed-one',state:'running',fileEffect:'read',
      files:['C:/Projects/LiquidAIty/main/client/src/features/agentbuilder/core/useCodeForestActivity.ts']});
  });
});
