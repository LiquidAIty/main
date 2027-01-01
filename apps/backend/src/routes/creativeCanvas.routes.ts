/**
 * Entity: Creative Canvas
 * Relationship: Stores owner-scoped Project geometry, drawings and optional slide timing with revision checks, independently of Card topology and wiki content.
 */
import { Router } from 'express';
import { pool } from '../db/pool';
import { requireOwnedProject } from './projectAccess';
import { createHash } from 'node:crypto';
import { mediaWikiReadPage, mediaWikiEditPage, mediaWikiUpload, mediaWikiReadMedia, mediaWikiParseText } from '../services/mediaWikiClient';

const router = Router();

function hasFrameCycle(frames: any[]): boolean {
  const parents = new Map(frames.map(frame => [frame.id, frame.parentId]));
  for (const frame of frames) {
    const seen = new Set<string>([frame.id]);
    let parent = frame.parentId;
    while (parent) {
      if (seen.has(parent)) return true;
      seen.add(parent);
      parent = parents.get(parent) ?? null;
    }
  }
  return false;
}

router.get('/:projectId/creative-canvas', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  try {
    const result = await pool.query('SELECT revision, layout FROM ag_catalog.project_creative_canvas WHERE project_id=$1', [access.projectId]);
    const row = result.rows[0];
    return res.json({ ok: true, revision: row ? Number(row.revision) : 0, layout: row?.layout ?? { frames: [], objects: [], wires: [] } });
  } catch {
    return res.status(503).json({ ok: false, error: 'creative_canvas_storage_unavailable' });
  }
});

export function isProjectCanvasMedia(projectId: string, mediaName: unknown): mediaName is string {
  const prefix = createHash('sha256').update(projectId).digest('hex').slice(0, 12);
  return typeof mediaName === 'string' && new RegExp('^canvas-' + prefix + '-[a-z0-9-]{1,80}\\.(png|jpg|webp|gif|pdf)$', 'i').test(mediaName);
}

export function reorderCreativeCanvasFrame(layout: any, id: string, index: unknown): boolean {
  if (typeof index !== 'number' || !Number.isSafeInteger(index) || index < 0 || index >= layout.frames.length) return false;
  const current = layout.frames.findIndex((frame: any) => frame.id === id);
  if (current < 0) return false;
  const [frame] = layout.frames.splice(current, 1);
  layout.frames.splice(index, 0, frame);
  return true;
}

export function deleteCreativeCanvasItem(layout: any, type: string, id: string): boolean {
  if (type === 'frame') {
    if (!layout.frames.some((frame: any) => frame.id === id)) return false;
    const removed = new Set([id]);
    let expanded = true;
    while (expanded) {
      expanded = false;
      for (const frame of layout.frames) {
        if (frame.parentId && removed.has(frame.parentId) && !removed.has(frame.id)) {
          removed.add(frame.id);
          expanded = true;
        }
      }
    }
    for (const object of layout.objects) if (object.frameId && removed.has(object.frameId)) removed.add(object.id);
    layout.frames = layout.frames.filter((frame: any) => !removed.has(frame.id));
    layout.objects = layout.objects.filter((object: any) => !removed.has(object.id));
    layout.wires = layout.wires.filter((wire: any) => !removed.has(wire.source) && !removed.has(wire.target));
    return true;
  }
  if (type === 'object') {
    if (!layout.objects.some((object: any) => object.id === id)) return false;
    layout.objects = layout.objects.filter((object: any) => object.id !== id);
    layout.wires = layout.wires.filter((wire: any) => wire.source !== id && wire.target !== id);
    return true;
  }
  if (type === 'wire') {
    if (!layout.wires.some((wire: any) => wire.id === id)) return false;
    layout.wires = layout.wires.filter((wire: any) => wire.id !== id);
    return true;
  }
  return false;
}

export function validCreativeLayout(layout: any): boolean {
  return !(!layout || !Array.isArray(layout.frames)
    || !Array.isArray(layout.objects) || !Array.isArray(layout.wires)
    || layout.frames.length > 300 || layout.objects.length > 500 || layout.wires.length > 1000
    || Object.keys(layout).some(key => !['frames', 'objects', 'wires'].includes(key))
    || new Set([...layout.frames, ...layout.objects, ...layout.wires].map((item: any) => item?.id)).size !== layout.frames.length + layout.objects.length + layout.wires.length
    || layout.frames.some((f: any) => !f || typeof f.id !== 'string' || f.id.length > 80
      || ![f.x, f.y, f.width, f.height, f.rotation].every(Number.isFinite)
      || f.width < 0.001 || f.height < 0.001 || f.width > 10000 || f.height > 10000
      || !(f.parentId === null || typeof f.parentId === 'string' && layout.frames.some((p: any) => p.id === f.parentId && p.id !== f.id))
      || typeof f.name !== 'string' || f.name.length > 120
      || (f.inPresentation !== undefined && typeof f.inPresentation !== 'boolean')
      || (f.seconds !== undefined && (!Number.isInteger(f.seconds) || f.seconds < 2 || f.seconds > 30))
      || (f.caption !== undefined && (typeof f.caption !== 'string' || f.caption.length > 180))
      || (f.transition !== undefined && !['turn', 'fade', 'cut'].includes(f.transition))
      || Object.keys(f).some(key => !['id', 'parentId', 'name', 'x', 'y', 'width', 'height', 'rotation', 'inPresentation', 'seconds', 'caption', 'transition'].includes(key)))
    || hasFrameCycle(layout.frames)
    || layout.objects.some((o: any) => !o || typeof o.id !== 'string' || !['text', 'image', 'pdf', 'svg', 'diagram', 'book'].includes(o.type)
      || ![o.x, o.y, o.width, o.height, o.rotation].every(Number.isFinite) || o.width < 0.001 || o.height < 0.001
      || o.width > 10000 || o.height > 10000 || typeof o.pageKey !== 'string' || o.pageKey !== o.id
      || (o.frameId !== null && !layout.frames.some((f: any) => f.id === o.frameId))
      || typeof o.font !== 'string' || o.font.length > 80 || !Number.isFinite(o.fontSize) || o.fontSize < 0.001 || o.fontSize > 144
      || typeof o.color !== 'string' || !/^#[0-9a-f]{6}$/i.test(o.color) || typeof o.bold !== 'boolean' || typeof o.italic !== 'boolean'
      || !['left','center','right'].includes(o.align) || (o.mediaName !== undefined && (typeof o.mediaName !== 'string' || o.mediaName.length > 240))
      || (o.type === 'book'
        ? typeof o.symbol !== 'string' || !/^[A-Z][A-Z0-9.-]{0,11}$/.test(o.symbol) || o.mediaName !== undefined
          || !(o.bookId === null || (typeof o.bookId === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(o.bookId)))
        : o.symbol !== undefined || o.bookId !== undefined)
      || Object.keys(o).some(key => !['id', 'type', 'pageKey', 'frameId', 'x', 'y', 'width', 'height', 'rotation', 'font', 'fontSize', 'color', 'bold', 'italic', 'align', 'mediaName', 'bookId', 'symbol'].includes(key)))
      || layout.wires.some((w: any) => !w || typeof w.id !== 'string' || !['blue', 'orange'].includes(w.color)
        || typeof w.source !== 'string' || typeof w.target !== 'string' || w.source === w.target
        || (w.color === 'blue' && !layout.objects.some((o: any) => o.id === w.source && o.frameId && o.frameId === layout.objects.find((x: any) => x.id === w.target)?.frameId))
        || (w.color === 'orange' && (!layout.frames.some((f: any) => f.id === w.source) || !layout.frames.some((f: any) => f.id === w.target)))
        || (w.color === 'orange' && (typeof w.relationshipPageKey !== 'string' || w.relationshipPageKey !== w.id))
        || (w.color === 'blue' && (!Number.isSafeInteger(w.order) || w.relationshipPageKey !== undefined))
        || Object.keys(w).some(key => !['id', 'source', 'target', 'color', 'relationshipPageKey', 'order'].includes(key))));
}

router.put('/:projectId/creative-canvas', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  const { revision, layout } = req.body || {};
  if (!Number.isSafeInteger(revision) || revision < 0 || !validCreativeLayout(layout)) {
    return res.status(400).json({ ok: false, error: 'creative_canvas_layout_invalid' });
  }
  try {
    const result = revision === 0
      ? await pool.query(`INSERT INTO ag_catalog.project_creative_canvas (project_id,layout)
          VALUES ($1,$2::jsonb) ON CONFLICT DO NOTHING RETURNING revision`, [access.projectId, JSON.stringify(layout)])
      : await pool.query(`UPDATE ag_catalog.project_creative_canvas SET layout=$2::jsonb, revision=revision+1, updated_at=NOW()
          WHERE project_id=$1 AND revision=$3 RETURNING revision`, [access.projectId, JSON.stringify(layout), revision]);
    if (!result.rowCount) return res.status(409).json({ ok: false, error: 'creative_canvas_conflict' });
    return res.json({ ok: true, revision: Number(result.rows[0].revision) });
  } catch {
    return res.status(503).json({ ok: false, error: 'creative_canvas_storage_unavailable' });
  }
});

function pageTitle(projectId: string, pageKey: string) {
  const project = createHash('sha256').update(projectId).digest('hex').slice(0, 16);
  return `Project_Canvas_${project}_${pageKey}`;
}

router.get('/:projectId/creative-canvas/content/:pageKey', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  if (!/^[A-Za-z0-9-]{1,80}$/.test(req.params.pageKey)) return res.status(400).json({ ok: false, error: 'canvas_page_key_invalid' });
  try {
    const page = await mediaWikiReadPage(pageTitle(access.projectId, req.params.pageKey));
    return res.json({ ok: true, ...page });
  } catch (error) {
    const code = error instanceof Error ? error.message : '';
    return res.status(code === 'mediawiki_not_configured' ? 503 : 502).json({ ok: false, error: code || 'mediawiki_read_failed' });
  }
});

router.put('/:projectId/creative-canvas/content/:pageKey', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  const pageKey = req.params.pageKey;
  const text = req.body?.text;
  const baseRevision = req.body?.baseRevision;
  if (!/^[A-Za-z0-9-]{1,80}$/.test(pageKey) || typeof text !== 'string' || text.length > 100000
    || !(baseRevision === null || Number.isSafeInteger(baseRevision) && baseRevision > 0)) return res.status(400).json({ ok: false, error: 'canvas_content_invalid' });
  try {
    const result = await mediaWikiEditPage(pageTitle(access.projectId, pageKey), text, baseRevision);
    return res.json({ ok: true, ...result });
  } catch (error) {
    const code = error instanceof Error ? error.message : '';
    return res.status(code === 'mediawiki_edit_conflict' ? 409 : code === 'mediawiki_not_configured' ? 503 : 502)
      .json({ ok: false, error: code || 'mediawiki_edit_failed' });
  }
});

router.post('/:projectId/creative-canvas/preview', async (req, res) => {
  const access=await requireOwnedProject(req,res,req.params.projectId);if(!access)return;
  const text=req.body?.text;if(typeof text!=='string'||text.length>100000)return res.status(400).json({ok:false,error:'canvas_preview_invalid'});
  try{return res.json({ok:true,html:await mediaWikiParseText(text)})}catch(error){const code=error instanceof Error?error.message:'';return res.status(code==='mediawiki_not_configured'?503:502).json({ok:false,error:code||'mediawiki_preview_failed'})}
});

router.post('/:projectId/creative-canvas/media', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  const { name, mimeType, data, objectId } = req.body || {};
  if (typeof name !== 'string' || name.length > 180 || typeof mimeType !== 'string'
    || !['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'application/pdf'].includes(mimeType)
    || typeof objectId !== 'string' || !/^[A-Za-z0-9-]{1,80}$/.test(objectId)
    || typeof data !== 'string' || !/^data:[^;,]+;base64,/.test(data) || data.length > 12_000_000) return res.status(400).json({ ok: false, error: 'canvas_media_invalid' });
  try {
    const projectPrefix = createHash('sha256').update(access.projectId).digest('hex').slice(0, 12);
    const extension = ({'image/png':'png','image/jpeg':'jpg','image/gif':'gif','image/webp':'webp','application/pdf':'pdf'} as Record<string,string>)[mimeType];
    const mediaName = `canvas-${projectPrefix}-${objectId}.${extension}`;
    const result = await mediaWikiUpload(mediaName, mimeType, data.slice(data.indexOf(',') + 1));
    return res.json({ ok: true, ...result });
  } catch (error) {
    const code = error instanceof Error ? error.message : '';
    return res.status(code === 'mediawiki_not_configured' ? 503 : 502).json({ ok: false, error: code || 'mediawiki_upload_failed' });
  }
});

router.get('/:projectId/creative-canvas/media/:objectId', async (req, res) => {
  const access = await requireOwnedProject(req, res, req.params.projectId);
  if (!access) return;
  try {
    const saved = await pool.query('SELECT layout FROM ag_catalog.project_creative_canvas WHERE project_id=$1', [access.projectId]);
    const object = (saved.rows[0]?.layout?.objects || []).find((item: any) => item.id === req.params.objectId && typeof item.mediaName === 'string');
    if (!object || !isProjectCanvasMedia(access.projectId, object.mediaName)) {
      return res.status(404).json({ ok: false, error: 'canvas_media_missing' });
    }
    const media = await mediaWikiReadMedia(object.mediaName);
    res.setHeader('Content-Type', media.mimeType);
    res.setHeader('Cache-Control', 'private, max-age=300');
    return res.send(media.bytes);
  } catch {
    return res.status(502).json({ ok: false, error: 'canvas_media_unavailable' });
  }
});

export default router;
