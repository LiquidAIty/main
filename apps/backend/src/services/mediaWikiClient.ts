/**
 * Entity: Creative Canvas
 * Relationship: Uses MediaWiki's authenticated Action API for canvas page revisions and uploaded media while keeping authored content outside spatial PostgreSQL metadata.
 */

type WikiSession = { url: URL; cookie: string; csrf: string };

function configured(): URL {
  const configuredUrl=String(process.env.MEDIAWIKI_API_URL||'').trim();
  const server=String(process.env.MEDIAWIKI_SERVER||'http://127.0.0.1:8081').replace(/\/$/,'');
  const raw = configuredUrl || `${server}/wiki/api.php`;
  const url = new URL(raw);
  if (!['http:', 'https:'].includes(url.protocol)) throw new Error('mediawiki_configuration_invalid');
  return url;
}

// A canvas can request many pages at once. Share the in-flight login, never a failed session.
let pendingLogin: Promise<WikiSession> | undefined;
function login(): Promise<WikiSession> {
  return pendingLogin ??= openSession().finally(() => { pendingLogin = undefined; });
}

async function openSession(): Promise<WikiSession> {
  const url = configured();
  const username = String(process.env.MEDIAWIKI_BOT_USERNAME || '').trim();
  const password = String(process.env.MEDIAWIKI_BOT_PASSWORD || '');
  if (!username || !password) throw new Error('mediawiki_not_configured');
  const tokenResponse = await fetch(`${url}?${new URLSearchParams({ action: 'query', meta: 'tokens', type: 'login', format: 'json' })}`, {
  });
  if (!tokenResponse.ok) throw new Error('mediawiki_login_failed');
  const tokenBody: any = await tokenResponse.json();
  const loginToken = tokenBody?.query?.tokens?.logintoken;
  const cookies = tokenResponse.headers.getSetCookie().map(value => value.split(';', 1)[0]).filter(Boolean);
  if (!loginToken) throw new Error('mediawiki_login_failed');
  const form = new URLSearchParams({ action: 'login', lgname: username, lgpassword: password, lgtoken: loginToken, format: 'json' });
  const logged = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded', Cookie: cookies.join('; ') }, body: form });
  if (!logged.ok) throw new Error('mediawiki_login_failed');
  const loggedBody: any = await logged.json();
  if (loggedBody?.login?.result !== 'Success') throw new Error('mediawiki_login_failed');
  const sessionCookies = [...cookies, ...logged.headers.getSetCookie().map(value => value.split(';', 1)[0]).filter(Boolean)];
  const cookie = [...new Map(sessionCookies.map(value => [value.split('=', 1)[0], value])).values()].join('; ');
  const csrfResponse = await fetch(`${url}?${new URLSearchParams({ action: 'query', meta: 'tokens', format: 'json' })}`, { headers: { Cookie: cookie } });
  const csrfBody: any = await csrfResponse.json();
  const csrf = csrfBody?.query?.tokens?.csrftoken;
  if (!csrf) throw new Error('mediawiki_login_failed');
  return { url, cookie, csrf };
}

export async function mediaWikiReadPage(title: string): Promise<{ missing: boolean; text: string; baseRevision: number | null }> {
  const session = await login();
  const query = new URLSearchParams({ action: 'query', prop: 'revisions', rvprop: 'ids|content', rvslots: 'main', titles: title, format: 'json', formatversion: '2' });
  const response = await fetch(`${session.url}?${query}`, { headers: { Cookie: session.cookie } });
  if (!response.ok) throw new Error('mediawiki_read_failed');
  const body: any = await response.json();
  const page = body?.query?.pages?.[0];
  const rev = page?.revisions?.[0];
  if (!page || (!page.missing && (!Number.isSafeInteger(rev?.revid) || typeof rev?.slots?.main?.content !== 'string'))) {
    throw new Error('mediawiki_read_failed');
  }
  return { missing: Boolean(page?.missing), text: String(rev?.slots?.main?.content ?? ''), baseRevision: Number.isSafeInteger(rev?.revid) ? rev.revid : null };
}

export async function mediaWikiEditPage(title: string, text: string, baseRevision: number | null): Promise<{ baseRevision: number }> {
  const session = await login();
  const form = new URLSearchParams({ action: 'edit', title, text, token: session.csrf, format: 'json', summary: 'Edit creative canvas content' });
  if (baseRevision === null) form.set('createonly', '1'); else form.set('baserevid', String(baseRevision));
  const response = await fetch(session.url, { method: 'POST', headers: { Cookie: session.cookie, 'Content-Type': 'application/x-www-form-urlencoded' }, body: form });
  const body: any = await response.json();
  if (body?.error?.code === 'editconflict' || body?.error?.code === 'articleexists') throw new Error('mediawiki_edit_conflict');
  const next = body?.edit?.newrevid ?? (body?.edit?.nochange !== undefined ? baseRevision : null);
  if (!response.ok || body?.edit?.result !== 'Success' || !Number.isSafeInteger(next)) throw new Error('mediawiki_edit_failed');
  return { baseRevision: next };
}

export async function mediaWikiParseText(text: string): Promise<string> {
  const session = await login();
  const form = new URLSearchParams({ action: 'parse', text, contentmodel: 'wikitext', prop: 'text', disablelimitreport: '1', format: 'json', formatversion: '2' });
  const response = await fetch(session.url, { method: 'POST', headers: { Cookie: session.cookie, 'Content-Type': 'application/x-www-form-urlencoded' }, body: form });
  const body: any = await response.json();
  const html = body?.parse?.text;
  if (!response.ok || typeof html !== 'string') throw new Error('mediawiki_parse_failed');
  return html;
}

export async function mediaWikiUpload(filename: string, mimeType: string, base64: string): Promise<{ mediaName: string }> {
  const session = await login();
  const bytes = Buffer.from(base64, 'base64');
  if (!bytes.length || bytes.length > 8 * 1024 * 1024) throw new Error('mediawiki_upload_size_invalid');
  const form = new FormData();
  form.set('action', 'upload'); form.set('filename', filename); form.set('token', session.csrf);
  form.set('format', 'json'); form.set('ignorewarnings', '1');
  form.set('file', new Blob([bytes], { type: mimeType }), filename);
  const response = await fetch(session.url, { method: 'POST', headers: { Cookie: session.cookie }, body: form });
  const body: any = await response.json();
  if (!response.ok || body?.upload?.result !== 'Success') throw new Error(body?.error?.code === 'permissiondenied' ? 'mediawiki_upload_denied' : 'mediawiki_upload_failed');
  return { mediaName: String(body.upload.filename) };
}

export async function mediaWikiReadMedia(filename: string): Promise<{ bytes: Buffer; mimeType: string }> {
  const session = await login();
  const query = new URLSearchParams({ action: 'query', prop: 'imageinfo', iiprop: 'url|mime', titles: `File:${filename}`, format: 'json', formatversion: '2' });
  const response = await fetch(`${session.url}?${query}`, { headers: { Cookie: session.cookie } });
  const body: any = await response.json();
  const info = body?.query?.pages?.[0]?.imageinfo?.[0];
  if (!response.ok || !info?.url) throw new Error('mediawiki_media_missing');
  const file = await fetch(info.url);
  if (!file.ok) throw new Error('mediawiki_media_missing');
  return { bytes: Buffer.from(await file.arrayBuffer()), mimeType: String(info.mime || file.headers.get('content-type') || 'application/octet-stream') };
}
