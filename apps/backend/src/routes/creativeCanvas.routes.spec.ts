/**
 * Entity: Creative Canvas
 * Relationship: Verifies Project ownership and revision-conflict handling for saved bracket geometry.
 */
import type { Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import express from 'express';
import { afterEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ query: vi.fn(), authorize: vi.fn() }));
vi.mock('../db/pool', () => ({ pool: { query: mocks.query } }));
vi.mock('./projectAccess', () => ({ requireOwnedProject: mocks.authorize }));
import router, { isProjectCanvasMedia, validCreativeLayout } from './creativeCanvas.routes';
import { createHash } from 'node:crypto';

async function request(init?: RequestInit) {
  const app = express(); app.use(express.json()); app.use('/api/projects', router);
  const server = await new Promise<Server>(resolve => { const s = app.listen(0, '127.0.0.1', () => resolve(s)); });
  try { return await fetch(`http://127.0.0.1:${(server.address() as AddressInfo).port}/api/projects/alias/creative-canvas`, init); }
  finally { await new Promise<void>((resolve, reject) => server.close(error => error ? reject(error) : resolve())); }
}
afterEach(() => vi.resetAllMocks());

it('rejects malformed transforms, cycles and identity collisions for either canvas writer', () => {
  const frame = { id: 'front', name: 'Front', parentId: null, x: 0, y: 0, width: 380, height: 240, rotation: 0 };
  const layout = { frames: [frame], objects: [], wires: [] };
  expect(validCreativeLayout(layout)).toBe(true);
  for (const change of [{ width: -1 }, { rotation: 'bad' }, { parentId: 'front' }, { frameId: 'front' }]) {
    expect(validCreativeLayout({ ...layout, frames: [{ ...frame, ...change }] })).toBe(false);
  }
  expect(validCreativeLayout({ ...layout, frames: [frame, frame] })).toBe(false);
});

it('stores a Book reference only and confines imported media to its Project', () => {
  const item = { type:'book', id:'one', pageKey:'one', frameId:null, x:1, y:2, width:380, height:160, rotation:0,
    symbol:'FSLR', bookId:'64b61f6b-c4de-4eaf-b62c-e85437e6d79b', font:'Inter', fontSize:18, color:'#eeeedd',
    bold:false, italic:false, align:'left' };
  const valid = (patch:object) => validCreativeLayout({frames:[],wires:[],objects:[{...item,...patch}]});
  expect(valid({})).toBe(true);
  expect(valid({bookId:null})).toBe(true);
  for (const patch of [{bookId:'other'}, {projectId:'other'}, {type:'text'}, {symbol:'../file'}, {url:'https://example.com'}, {action:'trade'}])
    expect(valid(patch)).toBe(false);
  const prefix = createHash('sha256').update('first').digest('hex').slice(0,12);
  const name = 'Canvas-' + prefix + '-image.png';
  expect(isProjectCanvasMedia('first', name)).toBe(true);
  expect(isProjectCanvasMedia('other', name)).toBe(false);
  expect(isProjectCanvasMedia('first', '../' + name)).toBe(false);
});

it('does not query storage when Project ownership is denied', async () => {
  mocks.authorize.mockImplementation(async (_req, res) => { res.status(404).end(); return null; });
  expect((await request()).status).toBe(404);
  expect(mocks.query).not.toHaveBeenCalled();
});

it('rejects stale revisions instead of overwriting another editor', async () => {
  mocks.authorize.mockResolvedValue({ projectId: 'canonical', ownerUserId: 'owner' });
  mocks.query.mockResolvedValue({ rowCount: 0, rows: [] });
  const response = await request({ method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ revision: 2, layout: { frames: [{ id: 'frame', name: 'Study', parentId: null, x: 1, y: 2, width: 100, height: 100, rotation: 0 }], objects: [], wires: [] } }) });
  expect(response.status).toBe(409);
  expect(mocks.query.mock.calls[0][1][0]).toBe('canonical');
});
