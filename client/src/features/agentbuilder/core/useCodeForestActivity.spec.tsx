// @vitest-environment jsdom
// Entity: Agent Builder
// Relationship: Verifies CodeForest activity follows only the resumed Builder session.
import {act,cleanup,renderHook} from '@testing-library/react';
import {afterEach,describe,expect,it,vi} from 'vitest';

const gateway=vi.hoisted(()=>{
  const handlers=new Map<string,(event:any)=>void>();
  return {handlers,connect:vi.fn(async()=>{}),client:{
    connectionState:'open',
    on:(name:string,handler:(event:any)=>void)=>{handlers.set(name,handler);return()=>handlers.delete(name);},
    onState:(handler:(state:string)=>void)=>{handler('open');return()=>{};},
    request:async()=>({control:{revision:'',updated_at:0,goal:null}}),
    close:vi.fn(),
  }};
});
vi.mock('../../hermes/hermesHost',()=>({
  cardTerminalEvents:()=>gateway,
  hermesGateway:async()=>gateway.client,
}));
import useCodeForestActivity from './useCodeForestActivity';

afterEach(()=>{cleanup();gateway.handlers.clear();});
describe('Builder CodeForest activity',()=>{
  it('ignores other sessions and replayed events',async()=>{
    const {result}=renderHook(()=>useCodeForestActivity('builder',{sessionId:'chosen-session',channel:'terminal-channel'}));
    const event={session_id:'other-session',payload:{tool_id:'one',name:'read_file',args:{path:'src/a.ts'}}};
    act(()=>gateway.handlers.get('tool.start')?.(event));
    expect(result.current.liveWork.commands).toEqual([]);
    act(()=>gateway.handlers.get('tool.start')?.({...event,session_id:'chosen-session',replayed:true}));
    expect(result.current.liveWork.commands).toEqual([]);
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
});
