/**
 * Entity: Authentication
 * Relationship: Verifies revoked browser sessions cannot turn into local-owner requests and preserves the initial development launch.
 */
import type { Request, Response } from 'express';
import { beforeEach, expect, it, vi } from 'vitest';
import { authMiddleware } from './auth';

const store = vi.hoisted(()=>({
  LOCAL_USER_EMAIL:'local-user@localhost', getUserBySessionId:vi.fn(), createLocalSession:vi.fn(), setSessionCookie:vi.fn(),
}));
vi.mock('../auth/sessionStore',()=>store);
vi.mock('../security/requestAccess',()=>({isLocalDevLoopbackRequest:()=>true}));

beforeEach(()=>{
  vi.resetAllMocks();
  store.createLocalSession.mockResolvedValue({user:{id:'owner',email:store.LOCAL_USER_EMAIL},session:{id:'local-session'}});
});

async function attempt(sid?:string){
  const req={cookies:{sid}} as unknown as Request;
  const res={locals:{},status:vi.fn().mockReturnThis(),json:vi.fn()} as unknown as Response;
  const next=vi.fn();
  await authMiddleware(req,res,next);
  return {req,res,next};
}

it('refuses a revoked or expired session without upgrading the browser to the workstation owner',async()=>{
  store.getUserBySessionId.mockResolvedValue(null);
  const {res,next}=await attempt('revoked-session');
  expect(res.status).toHaveBeenCalledWith(401);
  expect(next).not.toHaveBeenCalled();
  expect(store.createLocalSession).not.toHaveBeenCalled();
  expect(store.setSessionCookie).not.toHaveBeenCalled();
  expect(res.locals.allowCodexAccount).not.toBe(true);
});

it('retains customer ownership and keeps personal provider access unavailable',async()=>{
  store.getUserBySessionId.mockResolvedValue({id:'customer',email:'customer@example.invalid'});
  const {req,res,next}=await attempt('active-session');
  expect(req).toMatchObject({userId:'customer'});
  expect(res.locals.allowCodexAccount).toBe(false);
  expect(next).toHaveBeenCalledOnce();
});

it('keeps a fresh local development launch available',async()=>{
  const {req,next}=await attempt();
  expect(req).toMatchObject({userId:'owner'});
  expect(next).toHaveBeenCalledOnce();
  expect(store.setSessionCookie).toHaveBeenCalledOnce();
});
