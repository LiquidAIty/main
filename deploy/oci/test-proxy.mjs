// Entity: Oracle Deployment
// Relationship: Exercises the Joomla document, authenticated Hermes sockets and provider routes through the production Caddyfile using isolated HTTP fixtures.
import assert from 'node:assert/strict';
import { createServer, request } from 'node:http';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import test from 'node:test';

test('Caddy preserves Hermes ownership, provider authentication and refreshed cookies', async () => {
  const calls = [];
  const servers = [];
  const listen = async (owner) => {
    const server = createServer(async (req, res) => {
      let body = '';
      for await (const chunk of req) body += chunk;
      calls.push({ owner, url: req.url, method: req.method, body, headers: req.headers });
      if (owner === 'joomla') {
        res.setHeader('Set-Cookie', 'cms=test; HttpOnly');
      }
      if (owner === 'hermes' && req.url === '/api/auth/me') {
        if (req.headers.cookie === 'session=outage') {
          res.writeHead(503).end('authentication unavailable');
        } else if (!['session=valid', 'session=refresh'].includes(req.headers.cookie)) {
          res.writeHead(401, { 'Content-Type': 'application/json' }).end('{"error":"unauthenticated"}');
        } else {
          if (req.headers.cookie === 'session=refresh') {
            res.setHeader('Set-Cookie', ['access=fresh; HttpOnly; Path=/', 'refresh=rotated; HttpOnly; Path=/']);
          }
          res.writeHead(200, { 'Content-Type': 'application/json' }).end('{"user_id":"fixture"}');
        }
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify({ owner, url: req.url, method: req.method, body }));
    });
    server.on('upgrade', (req, socket) => {
      calls.push({ owner, url: req.url, method: 'UPGRADE', headers: req.headers });
      const accept = createHash('sha1').update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
      socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
      socket.on('error', () => {});
      socket.on('end', () => socket.destroy());
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    servers.push(server);
    return `127.0.0.1:${server.address().port}`;
  };
  const hermes = await listen('hermes');
  const product = await listen('product');
  const worldview = await listen('worldview');
  const mcp = await listen('mcp');
  const joomla = await listen('joomla');
  const reserve = createServer();
  reserve.listen(0, '127.0.0.1');
  await once(reserve, 'listening');
  const port = reserve.address().port;
  await new Promise(resolve => reserve.close(resolve));
  const origin = `http://127.0.0.1:${port}`;
  const upgrade = (path, cookie) => new Promise((resolve, reject) => {
    const req = request(origin + path, { headers: {
      Connection: 'Upgrade', Upgrade: 'websocket', 'Sec-WebSocket-Version': '13',
      'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==', ...(cookie ? { Cookie: cookie } : {}),
    } });
    req.setTimeout(5000, () => req.destroy(new Error('Upgrade timeout')));
    req.on('error', reject);
    req.on('upgrade', (res, socket) => { socket.destroy(); resolve(res.statusCode); });
    req.on('response', res => { res.resume(); resolve(res.statusCode); });
    req.end();
  });
  const caddy = spawn('caddy', ['run', '--config', new URL('./Caddyfile', import.meta.url).pathname, '--adapter', 'caddyfile'], {
    env: { ...process.env, LIQUIDAITY_DOMAIN: origin, HERMES_HTTP_ORIGIN: hermes,
      PRODUCT_HTTP_ORIGIN: product, WORLDVIEW_HTTP_ORIGIN: worldview, MCP_HTTP_ORIGIN: mcp,
      JOOMLA_HTTP_PORT: joomla.split(':')[1] },
    stdio: ['ignore', 'ignore', 'pipe'],
  });
  let diagnostics = '';
  caddy.stderr.on('data', chunk => { diagnostics += chunk; });
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100 && caddy.exitCode === null; attempt += 1) {
      try { ready = (await fetch(origin + '/api/health')).ok; } catch {}
      if (ready) break;
      await delay(50);
    }
    assert.ok(ready, diagnostics);
    const headers = { Cookie: 'session=valid', Authorization: 'Bearer fixture',
      'X-Hermes-Session-Token': 'fixture', Referer: origin + '/agentbuilder?projectId=private' };
    for (const path of ['/', '/login', '/signup', '/agentbuilder', '/tradingui',
      '/media/com_projectapp/client/assets/index-1.js', '/templates/workspacepaper/shell.css']) {
      const document = !path.includes('.');
      const response = await fetch(origin + path + '?projectId=private&option=com_users&tmpl=component', { headers });
      assert.equal(response.status, 200, path);
      assert.equal(response.headers.get('set-cookie'), null, path);
      assert.equal(response.headers.get('referrer-policy'), 'no-referrer', path);
      if (document) assert.match(response.headers.get('content-security-policy'), /frame-ancestors 'none'/);
      const sent = calls.at(-1);
      assert.equal(sent.owner, 'joomla');
      assert.equal(sent.url, document ? '/index.php?option=com_projectapp&view=workspace' : path);
      for (const name of ['cookie', 'authorization', 'x-hermes-session-token', 'referer']) {
        assert.equal(sent.headers[name], undefined);
      }
    }
    const count = calls.length;
    for (const path of ['/administrator/', '/index.php', '/media/com_projectapp/client/index.php',
      '/templates/workspacepaper/index.php', '/installation/', '/configuration.php']) {
      assert.equal((await fetch(origin + path)).status, 404);
    }
    assert.equal((await fetch(origin + '/login', { method:'POST', body:'private' })).status, 405);
    assert.equal(calls.length, count);
    for (const path of ['/auth/password-login', '/auth/logout', '/api/auth/ws-ticket']) {
      const response = await fetch(origin + path, { method:'POST', headers });
      assert.equal((await response.json()).owner, 'hermes');
      assert.equal(calls.at(-1).headers.cookie, 'session=valid');
    }
    assert.equal(await upgrade('/api/pty'), 101);
    assert.equal(calls.at(-1).owner, 'hermes');
    assert.deepEqual(await (await fetch(origin + '/product/api/projects')).json(), {
      owner: 'product', url: '/api/projects', method: 'GET', body: '',
    });
    assert.equal((await (await fetch(origin + '/api/webapp/socket-ticket')).json()).owner, 'hermes');
    assert.equal((await (await fetch(origin + '/mcp')).json()).owner, 'mcp');
    const before = calls.filter(call => call.owner === 'worldview').length;
    assert.equal((await fetch(origin + '/worldview-native/api/launches')).status, 401);
    assert.equal((await fetch(origin + '/worldview-native/api/launches', { headers: { Cookie: 'session=outage' } })).status, 503);
    assert.equal(calls.filter(call => call.owner === 'worldview').length, before);
    const answer = await fetch(origin + '/worldview-native/api/realtime', {
      method: 'POST', headers: { Cookie: 'session=refresh', 'Content-Type': 'application/json' }, body: '{"message":"fixture"}',
    });
    assert.equal(answer.status, 200);
    assert.deepEqual(answer.headers.getSetCookie().sort(), ['access=fresh; HttpOnly; Path=/', 'refresh=rotated; HttpOnly; Path=/']);
    assert.deepEqual(await answer.json(), { owner: 'worldview', url: '/api/realtime', method: 'POST', body: '{"message":"fixture"}' });
    const forwarded = calls.findLast(call => call.owner === 'worldview');
    assert.equal(forwarded.headers.cookie, undefined);
    assert.equal(forwarded.headers.authorization, undefined);
    assert.equal(calls.findLast(call => call.url === '/api/auth/me').method, 'GET');
    assert.equal(await upgrade('/api/ws'), 101);
    assert.equal(calls.findLast(call => call.method === 'UPGRADE').owner, 'hermes');
    assert.equal(await upgrade('/worldview-native/api/realtime'), 401);
    assert.equal(await upgrade('/worldview-native/api/realtime', 'session=valid'), 101);
    const upgradedProvider = calls.findLast(call => call.method === 'UPGRADE');
    assert.equal(upgradedProvider.owner, 'worldview');
    assert.equal(upgradedProvider.headers.cookie, undefined);
  } finally {
    if (caddy.exitCode === null) { caddy.kill('SIGTERM'); await once(caddy, 'exit'); }
    await Promise.all(servers.map(server => new Promise(resolve => server.close(resolve))));
  }
});
