// Entity: WorldView
// Relationship: Serves the native providers, workstation photoreal asset metadata and public files through the existing loopback server.
import { createServer } from 'node:http';
import { resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import express from 'express';
import {
  createWorldViewHttpProviders,
  worldViewBrowserAccess,
} from '../../agent-products/gods-eye-view/vite.config.js';

const publicDirectory = fileURLToPath(new URL('../../agent-products/gods-eye-view/public/', import.meta.url));
const workstation = 'http://127.0.0.1:4173';
const earthEndpoint = '/v1/assets/2275207/endpoint';

// Supply only the Earth tileset descriptor to Cesium. Never publish the
// installation's ion token, forward browser auth or accept a caller's URL.
async function earthMetadata(req, res) {
  res.set('Cache-Control', 'private, no-store');
  if (req.method !== 'GET' || req.get('host') !== '127.0.0.1:4173'
      || req.get('sec-fetch-site') !== 'same-origin'
      || (req.get('origin') && req.get('origin') !== workstation)) return res.sendStatus(403);
  const token = process.env.CESIUM_ION_TOKEN?.trim();
  if (!token) return res.sendStatus(503);
  try {
    const reply = await fetch('https://api.cesium.com' + earthEndpoint, {
      headers: { Authorization: 'Bearer ' + token, Referer: workstation + '/', Origin: workstation },
      redirect: 'error', signal: AbortSignal.timeout(15000),
    });
    if (!reply.ok) return res.sendStatus(502);
    const { type, externalType, options, attributions } = await reply.json();
    const root = new URL(options.url);
    if (type !== '3DTILES' || externalType !== type || !Array.isArray(attributions)
        || root.origin !== 'https://tile.googleapis.com' || root.pathname !== '/v1/3dtiles/root.json'
        || root.username || root.password || !root.searchParams.get('key')) return res.sendStatus(502);
    const metadata = { type, externalType, options: { url: root.href }, attributions };
    if (JSON.stringify(metadata).includes(token)) return res.sendStatus(502);
    return res.json(metadata);
  } catch {
    return res.sendStatus(502);
  }
}

export function createWorldViewServer() {
  const app = express();
  const server = createServer(app);
  const providers = createWorldViewHttpProviders();
  let disposed = false;
  const dispose = () => {
    if (disposed) return;
    disposed = true;
    for (const provider of providers) provider.dispose?.();
  };
  app.disable('x-powered-by');
  app.get('/cesium-ion' + earthEndpoint, earthMetadata);
  app.use((req, res, next) => {
    if (req.method === 'GET' && req.get('origin') === workstation
        && /^\/api\/(?:celestrak\/[a-z0-9-]+|launches|ais-live)$/.test(req.path)) {
      res.set('Access-Control-Allow-Origin', workstation).vary('Origin');
    }
    next();
  });
  app.use(worldViewBrowserAccess);
  app.get(['/', '/health'], (_req, res) => {
    res.set('Cache-Control', 'no-store').json({
      ok: true,
      service: 'worldview',
      providers: providers.map((provider) => provider.name),
    });
  });
  try {
    for (const provider of providers) provider.install(app, server);
  } catch (error) {
    dispose();
    throw error;
  }
  // Provider POST handlers own their raw body streams. Mount no body parser.
  app.use(express.static(publicDirectory, {
    dotfiles: 'deny',
    index: false,
    redirect: false,
    fallthrough: true,
    maxAge: '1h',
  }));
  app.use((_req, res) => res.status(404).json({ error: 'worldview_route_not_found' }));
  app.use((error, _req, res, next) => {
    if (res.headersSent) return next(error);
    return res.status(error.status === 403 ? 403 : 500).json({ error: 'worldview_request_failed' });
  });
  server.on('close', dispose);
  return server;
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const port = Number(process.env.WORLDVIEW_PORT || 4174);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('WORLDVIEW_PORT must be an integer from 1 to 65535');
  }
  const server = createWorldViewServer();
  server.listen(port, '127.0.0.1', () => {
    console.info(`WorldView providers listening on http://127.0.0.1:${port}`);
  });
  const shutdown = () => {
    const forceClose = setTimeout(() => server.closeAllConnections(), 10_000);
    forceClose.unref();
    server.close((error) => {
      clearTimeout(forceClose);
      if (error) {
        console.error(error);
        process.exitCode = 1;
      }
    });
    server.closeIdleConnections();
  };
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);
}
