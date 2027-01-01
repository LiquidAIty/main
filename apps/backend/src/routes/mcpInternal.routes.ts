// Entity: MCP Host
// Relationship: This file exposes process-secret-only context and Card-editor projections to the supervised MCP host without creating a public arbitrary-Card API.
// Entity: Authentication
// Relationship: This file resolves a verified external issuer and subject to one existing local user grant before exposing application context.
// Entity: Credentials
// Relationship: This file rejects every internal request that does not carry the exact shared MCP process secret.
// Entity: Projects
// Relationship: Resolves the canonical owned Project and limits agent execution to its verified Hermes installation.
// Entity: Saved Cards
// Relationship: This file resolves one enabled persisted Card and returns only its exact profile, caller identity, and saved tool ceiling.
// Entity: IDD
// Relationship: This file returns the canonical Card-editor materialization for one exact Project, deck, and Card to the internal MCP process.
// Entity: CodeGraph
// Relationship: Carries authenticated Builder category selections and owner-checked source refresh signals to the active Project view.
// Entity: Project Knowledge Graph
// Relationship: Accepts the supervised Python rails startup signal and reuses each open stream's existing Project identity.
// Entity: Creative Canvas
// Relationship: Restricts Builder to granted Project canvas edits including timed slides and editable drawings, referenced media and Wiki pages, and validated layout revisions while allowing Main read-only inspection.

import { createHash } from 'node:crypto';
import { Router, type Request } from 'express';

import { resolveExternalIdentityProjectGrant } from '../auth/externalIdentityGrantStore';
import { DEFAULT_PROJECT_DECK_ID } from '../decks/defaultProjectDeck';
import { getDeckDocument } from '../decks/deckDomainClient';
import { internalMcpProcessSecretAuthorized } from '../services/mcp/internalMcpAuth';
import { assertCardProfileOwner, getOwnedProjectByReference } from '../services/projectStore';
import { materializeCardEditor } from './builderIdd.routes';
import { configureCodeCategories, notifyGraphServiceReady, notifyThinkGraphChanged, requestWorldViewAction } from './thinkGraph.routes';
import { pool } from '../db/pool';
import { mediaWikiEditPage, mediaWikiParseText, mediaWikiReadMedia, mediaWikiReadPage, mediaWikiUpload } from '../services/mediaWikiClient';
import {
  deleteCreativeCanvasItem,
  isProjectCanvasMedia,
  reorderCreativeCanvasFrame,
  validCreativeLayout,
} from './creativeCanvas.routes';
import {
  exactStrings,
  objectRecord,
  projectCardAuthority,
} from '../services/projectCardAuthority';

const mcpInternalRoutes = Router();

function processAuthorized(req: Request): boolean {
  return internalMcpProcessSecretAuthorized(req.headers['x-liquidaity-internal-mcp-secret']);
}

// Entity: WorldView
// Relationship: Authorizes the saved WorldView Card's exact view-control grant before routing to its active Project globe.
mcpInternalRoutes.post('/worldview/action', async (req, res) => {
  if (!processAuthorized(req)) return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  const { projectId, ownerUserId, deckId, cardId, action, arguments: args } = req.body || {};
  if (![projectId, ownerUserId, deckId, cardId, action].every(value => typeof value === 'string' && value)
    || !args || typeof args !== 'object' || Array.isArray(args))
    return res.status(400).json({ ok: false, error: 'worldview_action_scope_required' });
  try {
    const project = await getOwnedProjectByReference(projectId, ownerUserId);
    if (!project) return res.status(403).json({ ok: false, error: 'worldview_project_access_denied' });
    const { deck } = await getDeckDocument(project.id, deckId);
    const card = deck?.nodes.find(candidate => candidate.id === cardId && candidate.enabled !== false);
    if (card?.runtime.kind !== 'hermes' || card.runtime.profile !== 'worldview'
      || !card.runtimeOptions?.tools?.includes('worldview.action'))
      return res.status(403).json({ ok: false, error: 'worldview_action_not_granted' });
    return res.json(await requestWorldViewAction(project.id, card.id, action, args));
  } catch {
    return res.status(502).json({ ok: false, error: 'worldview_action_unavailable' });
  }
});

mcpInternalRoutes.post('/graph-ready', (req, res) => {
  if (!processAuthorized(req)) return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  notifyGraphServiceReady();
  return res.json({ ok: true });
});

mcpInternalRoutes.post('/graph-changed', async (req, res) => {
  if (!processAuthorized(req)) {
    return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  }
  const { projectId, ownerUserId, authority, deepthought } = req.body || {};
  if (typeof projectId !== 'string' || typeof ownerUserId !== 'string'
    || !['thinkgraph', 'knowgraph', 'agentgraph', 'codegraph'].includes(authority)
    || (deepthought !== undefined && (authority !== 'thinkgraph' || typeof deepthought !== 'string' || deepthought.length > 320))) {
    return res.status(400).json({ ok: false, error: 'graph_change_scope_required' });
  }
  const project = await getOwnedProjectByReference(projectId, ownerUserId);
  if (!project) return res.status(403).json({ ok: false, error: 'graph_project_access_denied' });
  notifyThinkGraphChanged(project.id, authority, deepthought);
  return res.json({ ok: true });
});

mcpInternalRoutes.post('/code-categories', async (req, res) => {
  if (!processAuthorized(req)) return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  const { projectId, ownerUserId, enable, disable, selectionId, categories } = req.body || {};
  if (typeof projectId !== 'string' || typeof ownerUserId !== 'string')
    return res.status(400).json({ ok: false, error: 'graph_change_scope_required' });
  const project = await getOwnedProjectByReference(projectId, ownerUserId);
  if (!project) return res.status(403).json({ ok: false, error: 'graph_project_access_denied' });
  try { return res.json(await configureCodeCategories(project.id, { enable, disable, selectionId, categories })); }
  catch (error) { return res.status(400).json({ ok: false, error: error instanceof Error ? error.message : 'code_selection_failed' }); }
});

mcpInternalRoutes.post('/context', async (req, res) => {
  if (!processAuthorized(req)) {
    return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  }
  const issuer = String(req.body?.issuer || '').trim();
  const subject = String(req.body?.subject || '').trim();
  const requestedProjectId = String(req.body?.projectId || '').trim();
  const profile = String(req.body?.profile || '').trim();
  if (!issuer || !subject) {
    return res.status(400).json({ ok: false, error: 'verified_issuer_and_subject_required' });
  }
  try {
    const grant = await resolveExternalIdentityProjectGrant(issuer, subject);
    if (!grant) {
      return res.status(403).json({ ok: false, error: 'external_identity_grant_required' });
    }
    const project = requestedProjectId
      ? await getOwnedProjectByReference(requestedProjectId, grant.userId)
      : await getOwnedProjectByReference(grant.projectId, grant.userId);
    if (!project) {
      return res.status(403).json({ ok: false, error: 'external_identity_project_access_denied' });
    }
    const { deck, meta } = await getDeckDocument(project.id, DEFAULT_PROJECT_DECK_ID);
    const matchingCards = (deck?.nodes || []).filter((card) => (
      card.runtime.kind === 'hermes'
      && card.enabled !== false
      && (
        profile
          ? card.runtime.profile.toLowerCase() === profile.toLowerCase()
          : card.runtime.mode === 'main'
      )
    ));
    if (matchingCards.length !== 1) {
      return res.status(409).json({ ok: false, error: 'persisted_card_profile_unavailable' });
    }
    const matchedCard = matchingCards[0];
    const grantedTools = exactStrings(objectRecord(matchedCard.runtimeOptions).tools);
    return res.json({
      ok: true,
      context: {
        projectId: project.id,
        deckId: DEFAULT_PROJECT_DECK_ID,
        conversationId: project.id,
        callerCardId: matchedCard.id,
        grantedTools,
        mainEntryAuthorized: meta.hermesBound === true && matchedCard.runtime.mode === 'main',
      },
    });
  } catch (error) {
    return res.status(502).json({
      ok: false,
      error: error instanceof Error ? error.message : 'external_mcp_context_failed',
    });
  }
});

mcpInternalRoutes.post('/card-context', async (req, res) => {
  if (!processAuthorized(req)) {
    return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  }
  const projectId = String(req.body?.projectId || '').trim();
  const ownerUserId = String(req.body?.ownerUserId || '').trim();
  const deckId = String(req.body?.deckId || '').trim();
  const profile = String(req.body?.profile || '').trim().toLowerCase();
  const conversationId = String(req.body?.conversationId || '').trim();
  if (!ownerUserId || !projectId || !deckId || !profile) {
    return res.status(400).json({ ok: false, error: 'card_runtime_context_required' });
  }
  try {
    const project = await getOwnedProjectByReference(projectId, ownerUserId);
    if (!project) {
      return res.status(403).json({ ok: false, error: 'card_runtime_project_access_denied' });
    }
    const authority = await projectCardAuthority(project.id, deckId);
    await assertCardProfileOwner(profile, ownerUserId, project.id, deckId);
    const matches = authority.cards.filter((candidate) => (
      candidate.card.enabled !== false
      && candidate.card.runtime.kind === 'hermes'
      && candidate.profile.toLowerCase() === profile
    ));
    if (matches.length !== 1) {
      return res.status(409).json({ ok: false, error: 'persisted_card_profile_unavailable' });
    }
    const matched = matches[0];
    return res.json({
      ok: true,
      context: {
        projectId: project.id,
        deckId,
        conversationId: conversationId || project.id,
        callerCardId: matched.card.id,
        grantedTools: exactStrings(objectRecord(matched.card.runtimeOptions).tools),
        mainEntryAuthorized: false,
      },
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : 'card_runtime_context_failed';
    return res.status(message === 'active_project_binding_required' || message === 'card_profile_owner_conflict' ? 403 : 502)
      .json({ ok: false, error: message });
  }
});

mcpInternalRoutes.post('/card-editor', async (req, res) => {
  if (!processAuthorized(req)) {
    return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  }
  const projectId = String(req.body?.projectId || '').trim();
  const deckId = String(req.body?.deckId || '').trim();
  const cardId = String(req.body?.cardId || '').trim();
  if (!projectId || !deckId || !cardId) {
    return res.status(400).json({ ok: false, error: 'card_editor_scope_required' });
  }
  try {
    return res.json({ ok: true, ...(await materializeCardEditor(projectId, deckId, cardId)) });
  } catch (error) {
    return res.status(503).json({
      ok: false,
      error: error instanceof Error ? error.message : 'card_editor_context_unavailable',
    });
  }
});

mcpInternalRoutes.post('/creative-canvas', async (req, res) => {
  if (!processAuthorized(req)) return res.status(403).json({ ok: false, error: 'internal_mcp_authorization_required' });
  const projectId=String(req.body?.projectId||'').trim(),deckId=String(req.body?.deckId||'').trim(),cardId=String(req.body?.cardId||'').trim();
  const operation=String(req.body?.operation||'').trim(),args=req.body?.arguments;
  if(!projectId||!deckId||!cardId||!['creative_canvas.read','creative_canvas.edit','creative_canvas.write_content'].includes(operation)||!args||typeof args!=='object'||Array.isArray(args))return res.status(400).json({ok:false,error:'creative_canvas_scope_invalid'});
  try {
    const project=await pool.query('SELECT id,owner_user_id FROM ag_catalog.projects WHERE id=$1',[projectId]);
    if(!project.rows.length)return res.status(404).json({ok:false,error:'project_not_found'});
    const ownerUserId=String(project.rows[0].owner_user_id||'');
    const authority=await projectCardAuthority(projectId,deckId);
    const readOnly=operation==='creative_canvas.read';
    const caller=authority.cards.find(binding=>binding.card.id===cardId&&binding.card.runtime.kind==='hermes'
      &&(binding.profile==='builder'||(readOnly&&binding.profile==='main')));
    if(!caller)return res.status(403).json({ok:false,error:'creative_canvas_builder_required'});
    await assertCardProfileOwner(caller.profile,ownerUserId,projectId,deckId);
    const grants=exactStrings(objectRecord(caller.card.runtimeOptions).tools);
    if(!grants.includes(operation))return res.status(403).json({ok:false,error:'creative_canvas_tool_not_granted'});
    if(operation==='creative_canvas.read'){
      const stored=await pool.query('SELECT revision,layout FROM ag_catalog.project_creative_canvas WHERE project_id=$1',[projectId]);
      const row=stored.rows[0];const layout=row?.layout??{frames:[],objects:[],wires:[]};let content:any=null;const contentKey=String(args.pageKey||'');
      const preview=args.preview===true;if(preview&&!contentKey)return res.status(400).json({ok:false,error:'creative_canvas_preview_page_required'});
      if(contentKey){const referenced=[...(layout.objects||[]),...(layout.wires||[])].some((part:any)=>part.pageKey===contentKey||part.relationshipPageKey===contentKey);
        if(!referenced)return res.status(404).json({ok:false,error:'canvas_content_reference_missing'});content=await mediaWikiReadPage(`Project_Canvas_${require('node:crypto').createHash('sha256').update(projectId).digest('hex').slice(0,16)}_${contentKey}`)}
      const assets=(layout.objects||[]).filter((part:any)=>typeof part.mediaName==='string').map((part:any)=>({objectId:part.id,mediaName:part.mediaName,frameId:part.frameId??null}));
      const pages=[...new Set([...(layout.objects||[]).map((part:any)=>part.pageKey),...(layout.wires||[]).map((part:any)=>part.relationshipPageKey)].filter((key:any)=>typeof key==='string'&&key))];
      const previewHtml=preview&&content&&!content.missing&&content.text?await mediaWikiParseText(content.text):null;
      return res.json({ok:true,projectId,revision:row?Number(row.revision):0,layout,assets,pages,...(contentKey?{content}:{}),...(previewHtml!==null?{previewHtml}: {})});
    }
    if(operation==='creative_canvas.write_content'){
      const pageKey=String(args.pageKey||''),text=args.text,baseRevision=args.baseRevision;
      if(!/^[A-Za-z0-9-]{1,80}$/.test(pageKey)||typeof text!=='string'||text.length>100000||!(baseRevision===null||Number.isSafeInteger(baseRevision)&&baseRevision>0))return res.status(400).json({ok:false,error:'creative_canvas_content_invalid'});
      const stored=await pool.query('SELECT layout FROM ag_catalog.project_creative_canvas WHERE project_id=$1',[projectId]);const layout=stored.rows[0]?.layout??{objects:[],wires:[]};
      if(![...(layout.objects||[]),...(layout.wires||[])].some((part:any)=>part.pageKey===pageKey||part.relationshipPageKey===pageKey))return res.status(404).json({ok:false,error:'canvas_content_reference_missing'});
      const projectHash=require('node:crypto').createHash('sha256').update(projectId).digest('hex').slice(0,16);return res.json({ok:true,...await mediaWikiEditPage(`Project_Canvas_${projectHash}_${pageKey}`,text,baseRevision)});
    }
    const {action,expectedRevision}=args;
    if(!Number.isSafeInteger(expectedRevision)||expectedRevision<0)return res.status(400).json({ok:false,error:'creative_canvas_revision_required'});
    const stored=await pool.query('SELECT revision,layout FROM ag_catalog.project_creative_canvas WHERE project_id=$1',[projectId]);
    const current=stored.rows[0];if(Number(current?.revision||0)!==expectedRevision)return res.status(409).json({ok:false,error:'creative_canvas_conflict'});
    if (action === 'upload_image') {
      const image = objectRecord(args.image);
      const mime = image?.mimeType;
      const extension = mime === 'image/png' ? 'png' : mime === 'image/jpeg' ? 'jpg' : mime === 'image/webp' ? 'webp' : null;
      if (!extension || typeof image?.base64 !== 'string' || image.base64.length > 12_000_000) {
        return res.status(400).json({ ok: false, error: 'creative_canvas_media_invalid' });
      }
      const bytes = Buffer.from(image.base64, 'base64');
      if (!bytes.length || bytes.length > 8 * 1024 * 1024 || bytes.toString('base64') !== image.base64) {
        return res.status(400).json({ ok: false, error: 'creative_canvas_media_invalid' });
      }
      const prefix = createHash('sha256').update(projectId).digest('hex').slice(0, 12);
      const digest = createHash('sha256').update(bytes).digest('hex');
      const filename = `canvas-${prefix}-generated-${digest}.${extension}`;
      const uploaded = await mediaWikiUpload(filename, String(mime), image.base64);
      if (!isProjectCanvasMedia(projectId, uploaded.mediaName)) {
        return res.status(502).json({ ok: false, error: 'creative_canvas_media_invalid' });
      }
      return res.json({ ok: true, ...uploaded, revision: expectedRevision });
    }
    const layout=current?.layout??{frames:[],objects:[],wires:[]};const next={frames:[...(layout.frames||[])],objects:[...(layout.objects||[])],wires:[...(layout.wires||[])]};
    const id=String(args.id||'');
    if(action==='create_frame'){
      const frame=args.frame;if(!frame||typeof frame.id!=='string'||!/^[A-Za-z0-9-]{1,80}$/.test(frame.id)||!Number.isFinite(frame.x)||!Number.isFinite(frame.y)||!Number.isFinite(frame.width)||!Number.isFinite(frame.height)||!Number.isFinite(frame.rotation)||frame.width<0.001||frame.width>10000||frame.height<0.001||frame.height>10000||typeof frame.name!=='string'||frame.name.length>120||!(frame.parentId===null||typeof frame.parentId==='string'&&next.frames.some((f:any)=>f.id===frame.parentId))||Object.keys(frame).some(key=>!['id','parentId','name','x','y','width','height','rotation','inPresentation','seconds','caption','transition'].includes(key)))return res.status(400).json({ok:false,error:'creative_canvas_frame_invalid'});
      if(next.frames.length>=300||[...next.frames,...next.objects,...next.wires].some((f:any)=>f.id===frame.id))return res.status(409).json({ok:false,error:'creative_canvas_frame_conflict'});next.frames.push(frame);
    } else if (action === 'create_svg' || action === 'create_diagram') {
      const item = args.object;
      if (!item || typeof item.id !== 'string' || !/^[A-Za-z0-9-]{1,80}$/.test(item.id)
          || Object.keys(item).some(key => !['id', 'frameId', 'x', 'y', 'width', 'height', 'rotation'].includes(key))) {
        return res.status(400).json({ok:false, error:'creative_canvas_drawing_invalid'});
      }
      next.objects.push({...item, type:action === 'create_svg' ? 'svg' : 'diagram', pageKey:item.id,
        font:'Inter', fontSize:18, color:'#f1eee7', bold:false, italic:false, align:'left'});
    } else if(action==='create_text'){
      const object=args.object;if(!object||object.type!=='text'||typeof object.id!=='string'||!/^[A-Za-z0-9-]{1,80}$/.test(object.id)||object.pageKey!==object.id||!Number.isFinite(object.x)||!Number.isFinite(object.y)||!Number.isFinite(object.width)||!Number.isFinite(object.height)||object.width<0.001||object.height<0.001||object.width>10000||object.height>10000||!Number.isFinite(object.rotation)||typeof object.font!=='string'||object.font.length>80||!Number.isFinite(object.fontSize)||object.fontSize<0.001||object.fontSize>144||typeof object.color!=='string'||!/^#[0-9a-f]{6}$/i.test(object.color)||typeof object.bold!=='boolean'||typeof object.italic!=='boolean'||!['left','center','right'].includes(object.align)||!(object.frameId===null||typeof object.frameId==='string'&&next.frames.some((f:any)=>f.id===object.frameId))||Object.keys(object).some(key=>!['id','type','pageKey','frameId','x','y','width','height','rotation','font','fontSize','color','bold','italic','align'].includes(key)))return res.status(400).json({ok:false,error:'creative_canvas_text_invalid'});
      if(next.objects.length>=500||[...next.frames,...next.objects,...next.wires].some((o:any)=>o.id===object.id))return res.status(409).json({ok:false,error:'creative_canvas_object_conflict'});next.objects.push(object);
    } else if (action === 'place_book' || action === 'import_media') {
      const item = args.object;
      if (!item || typeof item.id !== 'string' || !/^[A-Za-z0-9-]{1,80}$/.test(item.id)
          || !next.frames.some((frame:any) => frame.id === item.frameId)
          || Object.keys(item).some(key => !['id','frameId','x','y','width','height','rotation',
            ...(action === 'place_book' ? ['bookId','symbol'] : ['mediaName'])].includes(key))) {
        return res.status(400).json({ok:false,error:'creative_canvas_placement_invalid'});
      }
      let type = 'book';
      if (action === 'import_media') {
        if (!isProjectCanvasMedia(projectId, item.mediaName))
          return res.status(400).json({ok:false,error:'creative_canvas_project_media_required'});
        const media = await mediaWikiReadMedia(item.mediaName);
        if (!['image/png','image/jpeg','image/webp','image/gif','application/pdf'].includes(media.mimeType)
            || !media.bytes.length || media.bytes.length > 8 * 1024 * 1024)
          return res.status(400).json({ok:false,error:'creative_canvas_media_invalid'});
        type = media.mimeType === 'application/pdf' ? 'pdf' : 'image';
      }
      next.objects.push({...item, type, pageKey:item.id, font:'Inter',fontSize:18,color:'#f1eee7',
        bold:false,italic:false,align:'left'});
    } else if (action === 'reuse_media') {
      const source = next.objects.find((item: any) => item.id === id);
      const placement = args.object;
      if (!source || !['image', 'pdf'].includes(source.type) || !source.mediaName
          || !placement || typeof placement.id !== 'string' || !/^[A-Za-z0-9-]{1,80}$/.test(placement.id)
          || Object.keys(placement).some(key => !['id', 'frameId', 'x', 'y', 'width', 'rotation'].includes(key))
          || ![placement.x, placement.y, placement.width, placement.rotation].every(Number.isFinite)
          || !next.frames.some((frame: any) => frame.id === placement.frameId)) {
        return res.status(400).json({ok:false, error:'creative_canvas_media_invalid'});
      }
      next.objects.push({...source, ...placement, pageKey:placement.id,
        height:source.height * placement.width / source.width});
    } else if(action==='transform'){
      const selectionType=args.type;const collection=selectionType==='frame'?next.frames:selectionType==='object'?next.objects:null;const target=collection?.find((item:any)=>item.id===id);if(!target||!args.patch||typeof args.patch!=='object'||Object.keys(args.patch).some(key=>!['x','y','width','height','rotation','frameId','parentId','name','inPresentation','seconds','caption','transition','font','fontSize','color','bold','italic','align'].includes(key))||Object.values(args.patch).some(value=>typeof value==='number'&&!Number.isFinite(value)))return res.status(400).json({ok:false,error:'creative_canvas_transform_invalid'});
      if(selectionType==='frame'&&args.patch.parentId!==undefined&&args.patch.parentId!==null){if(args.patch.parentId===id||!next.frames.some((f:any)=>f.id===args.patch.parentId))return res.status(400).json({ok:false,error:'creative_canvas_parent_invalid'});let ancestor=next.frames.find((f:any)=>f.id===args.patch.parentId);while(ancestor?.parentId){if(ancestor.parentId===id)return res.status(400).json({ok:false,error:'creative_canvas_parent_cycle'});ancestor=next.frames.find((f:any)=>f.id===ancestor.parentId)}}
      if(selectionType==='object'&&args.patch.frameId!==undefined&&args.patch.frameId!==null&&!next.frames.some((f:any)=>f.id===args.patch.frameId))return res.status(400).json({ok:false,error:'creative_canvas_parent_invalid'});
      Object.assign(target,args.patch);
    } else if(action==='reorder_frame'){
      if(!reorderCreativeCanvasFrame(next,id,args.index))return res.status(400).json({ok:false,error:'creative_canvas_frame_order_invalid'});
    } else if(action==='delete'){
      if(!deleteCreativeCanvasItem(next,String(args.type||''),id))return res.status(400).json({ok:false,error:'creative_canvas_delete_invalid'});
    } else if(action==='connect'){
      const wire=args.wire;if(!wire||typeof wire.id!=='string'||!/^[A-Za-z0-9-]{1,80}$/.test(wire.id)||wire.source===wire.target||!['blue','orange'].includes(wire.color))return res.status(400).json({ok:false,error:'creative_canvas_wire_invalid'});
      if(wire.color==='blue'&&(!next.objects.some((o:any)=>o.id===wire.source&&o.frameId&&o.frameId===next.objects.find((x:any)=>x.id===wire.target)?.frameId)||!Number.isSafeInteger(wire.order)))return res.status(400).json({ok:false,error:'creative_canvas_blue_wire_invalid'});
      if(wire.color==='orange'&&(!next.frames.some((f:any)=>f.id===wire.source)||!next.frames.some((f:any)=>f.id===wire.target)||wire.relationshipPageKey!==wire.id))return res.status(400).json({ok:false,error:'creative_canvas_orange_wire_invalid'});
      if(Object.keys(wire).some(key=>!['id','source','target','color','order','relationshipPageKey'].includes(key)))return res.status(400).json({ok:false,error:'creative_canvas_wire_invalid'});
      if(next.wires.length>=1000||next.wires.some((w:any)=>w.id===wire.id))return res.status(409).json({ok:false,error:'creative_canvas_wire_conflict'});next.wires.push(wire);
    } else return res.status(400).json({ok:false,error:'creative_canvas_action_invalid'});
    if (!validCreativeLayout(next)) return res.status(400).json({ ok:false, error:'creative_canvas_layout_invalid' });
    const saved=expectedRevision===0
      ? await pool.query('INSERT INTO ag_catalog.project_creative_canvas (project_id,layout) VALUES ($1,$2::jsonb) ON CONFLICT DO NOTHING RETURNING revision',[projectId,JSON.stringify(next)])
      : await pool.query('UPDATE ag_catalog.project_creative_canvas SET layout=$2::jsonb,revision=revision+1,updated_at=NOW() WHERE project_id=$1 AND revision=$3 RETURNING revision',[projectId,JSON.stringify(next),expectedRevision]);
    if(!saved.rowCount)return res.status(409).json({ok:false,error:'creative_canvas_conflict'});return res.json({ok:true,revision:Number(saved.rows[0].revision),action,objectId:id||args.frame?.id||args.object?.id||args.wire?.id});
  } catch(error) {
    const message=error instanceof Error?error.message:'creative_canvas_operation_failed';
    const denied=message==='active_project_binding_required'||message==='card_profile_owner_conflict';
    return res.status(denied ? 403 : message==='mediawiki_not_configured'?503:502).json({ok:false,error:message});
  }
});

export default mcpInternalRoutes;
