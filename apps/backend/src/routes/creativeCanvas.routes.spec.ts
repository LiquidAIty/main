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
import router, {
  deleteCreativeCanvasItem,
  isProjectCanvasMedia,
  reorderCreativeCanvasFrame,
  validCreativeLayout,
} from './creativeCanvas.routes';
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

it('accepts timed drawing slides and rejects malformed playback controls or executable content', () => {
  const frame = {id:'slide', parentId:null, name:'Report', x:0,y:0,width:1280,height:720,rotation:0,
    transition:'turn', seconds:6, caption:'A dated report'};
  const item = {id:'diagram',type:'diagram',frameId:'slide',pageKey:'diagram',x:0,y:0,width:600,
    height:300,rotation:0,font:'Inter',fontSize:16,color:'#ffffff',bold:false,italic:false,align:'left'};
  const check = (a:object,b:object) => validCreativeLayout({frames:[{...frame,...a}], objects:[{...item,...b}], wires:[]});
  expect(check({},{})).toBe(true);
  expect(check({transition:'fade'},{type:'svg'})).toBe(true);
  for (const change of [{seconds:0},{seconds:31},{seconds:2.5},{caption:'x'.repeat(181)},{transition:'script'}])
    expect(check(change,{})).toBe(false);
  expect(check({},{script:'run()'})).toBe(false);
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

it('reorders saved frames and rejects missing frames or invalid positions', () => {
  const layout = { frames: [{ id: 'cover' }, { id: 'one' }, { id: 'two' }], objects: [], wires: [] };
  expect(reorderCreativeCanvasFrame(layout, 'two', 0)).toBe(true);
  expect(layout.frames.map(frame => frame.id)).toEqual(['two', 'cover', 'one']);
  expect(reorderCreativeCanvasFrame(layout, 'missing', 0)).toBe(false);
  expect(reorderCreativeCanvasFrame(layout, 'cover', -1)).toBe(false);
  expect(reorderCreativeCanvasFrame(layout, 'cover', 3)).toBe(false);
});

it('deletes a frame subtree with attached objects and wires, preserving unrelated canvas content', () => {
  const layout = {
    frames: [{ id: 'cover' }, { id: 'report' }, { id: 'slide', parentId: 'report' }, { id: 'other' }],
    objects: [
      { id: 'cover-image', frameId: 'cover' },
      { id: 'report-image', frameId: 'report' },
      { id: 'slide-image', frameId: 'slide' },
      { id: 'other-image', frameId: 'other' },
    ],
    wires: [
      { id: 'report-link', source: 'report', target: 'slide' },
      { id: 'other-link', source: 'cover', target: 'other' },
      { id: 'other-wire', source: 'other-image', target: 'cover-image' },
    ],
  };
  expect(deleteCreativeCanvasItem(layout, 'frame', 'report')).toBe(true);
  expect(layout.frames.map(frame => frame.id)).toEqual(['cover', 'other']);
  expect(layout.objects.map(object => object.id)).toEqual(['cover-image', 'other-image']);
  expect(layout.wires.map(wire => wire.id)).toEqual(['other-link', 'other-wire']);
  expect(deleteCreativeCanvasItem(layout, 'object', 'other-image')).toBe(true);
  expect(layout.wires.map(wire => wire.id)).toEqual(['other-link']);
  expect(deleteCreativeCanvasItem(layout, 'wire', 'other-link')).toBe(true);
  expect(layout.frames.map(frame => frame.id)).toEqual(['cover', 'other']);
  expect(deleteCreativeCanvasItem(layout, 'object', 'missing')).toBe(false);
  expect(deleteCreativeCanvasItem(layout, 'unsupported', 'cover')).toBe(false);
});
