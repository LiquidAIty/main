/**
 * Entity: ThinkGraph
 * Relationship: This file transports exact Project projection and neighborhood reads from the Engraphis-owned ThinkGraph endpoint without reshaping them in TypeScript.
 * Entity: KnowGraph
 * Relationship: This file transports exact Project projection and neighborhood reads from the Graphiti-owned KnowGraph endpoint without reshaping them in TypeScript.
 * Entity: CodeGraph
 * Relationship: This file transports one fixed-purpose saved-Builder CodeGraph read without exposing raw provider operations to the browser.
 */
// Entity: Application Transport
// Relationship: Bounds Python rails requests, records the transport failure code, and retries only interrupted bodyless GET connections once.
// Entity: Building Modeling
// Relationship: Accepts the NRGSIM caller's explicit long-request dispatcher without changing other Python rails consumers.
import type { Dispatcher } from 'undici';

function trimBaseUrl(value: string): string {
  return value.replace(/\/+$/, '');
}

function pythonRailsBaseUrl(): string {
  const configured = trimBaseUrl(String(process.env.PYTHON_RAILS_URL || '').trim());
  if (!configured) {
    throw new Error('missing_required_config: PYTHON_RAILS_URL');
  }
  return configured;
}

const PYTHON_RAILS_TRANSPORT_CODES = new Set([
  'EAI_AGAIN',
  'ECONNREFUSED',
  'ECONNRESET',
  'EHOSTUNREACH',
  'ENETUNREACH',
  'ENOTFOUND',
  'EPIPE',
  'ETIMEDOUT',
  'UND_ERR_CONNECT_TIMEOUT',
  'UND_ERR_SOCKET',
  'UND_ERR_HEADERS_TIMEOUT',
  'UND_ERR_BODY_TIMEOUT',
]);

function isPythonRailsTransportError(error: any, timedOut: boolean): boolean {
  if (timedOut || error?.name === 'AbortError' || error?.name === 'TimeoutError') return true;
  const code = String(error?.cause?.code || error?.code || '').trim();
  return PYTHON_RAILS_TRANSPORT_CODES.has(code);
}

export class PythonRailsHttpError extends Error {
  readonly code: string;

  constructor(
    readonly status: number,
    readonly detail: string,
    readonly responseDetail?: unknown,
  ) {
    const code = `python_rails_http_${status}`;
    super(detail, { cause: { code, status } });
    this.name = 'PythonRailsHttpError';
    this.code = code;
  }
}

export class PythonRailsResponseError extends Error {
  readonly code = 'PYTHON_RAILS_RESPONSE_INVALID';

  constructor(cause: unknown) {
    super('python_rails_response_invalid_json', { cause });
    this.name = 'PythonRailsResponseError';
  }
}

export class PythonRailsUnavailableError extends Error {
  readonly code = 'PYTHON_RAILS_UNAVAILABLE';

  constructor(readonly baseUrl: string, cause: unknown) {
    super(`PYTHON_RAILS_UNAVAILABLE: baseUrl=${baseUrl}`, { cause });
    this.name = 'PythonRailsUnavailableError';
  }
}

/** Transport-only request to the long-lived Python rails service. */
export async function requestPythonRailsJson(
  endpointPath: string,
  init: RequestInit,
  options: { timeoutMs?: number; dispatcher?: Dispatcher } = {},
): Promise<unknown> {
  const controller = new AbortController();
  const requestedTimeout = Number(options.timeoutMs);
  const timeoutMs = Number.isFinite(requestedTimeout) && requestedTimeout > 0
    ? requestedTimeout
    : 120_000;
  let timedOut = false;
  const timeout = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    const baseUrl = pythonRailsBaseUrl();
    try {
      const request: RequestInit & { dispatcher?: Dispatcher } = { ...init, signal: controller.signal };
      if (options.dispatcher) request.dispatcher = options.dispatcher;
      const send = () => fetch(`${baseUrl}${endpointPath}`, request);
      const response = await send().catch((error: any) => {
        const code = error?.cause?.code ?? error?.code;
        if (controller.signal.aborted || init.signal?.aborted || (init.method ?? 'GET').toUpperCase() !== 'GET'
            || init.body != null || !['ECONNRESET','EPIPE','UND_ERR_SOCKET'].includes(code)) throw error;
        // Reuse the original deadline. Never replay writes or a response with a partial body.
        console.warn('[PYTHON_RAILS]', { runtime:'read_connection_interrupted', code });
        return send();
      });
      const text = await response.text();
      let data: unknown = null;
      if (text) {
        try {
          data = JSON.parse(text);
        } catch (error) {
          if (response.ok) {
            throw new PythonRailsResponseError(error);
          }
        }
      }
      if (!response.ok) {
        const detail = String(
          (data as any)?.detail || response.statusText || 'python_rails_request_failed',
        ).trim();
        throw new PythonRailsHttpError(response.status, detail, (data as any)?.detail);
      }
      return data;
    } catch (error: any) {
      if (!isPythonRailsTransportError(error, timedOut)) throw error;
      console.error('[PYTHON_RAILS]', {
        runtime: 'transport_unavailable',
        method: init.method ?? 'GET',
        service: endpointPath.split(/[/?]/)[1],
        code: timedOut ? 'DEADLINE_EXCEEDED' : error?.cause?.code || error?.code || error?.name,
        timeoutMs,
      });
      throw new PythonRailsUnavailableError(baseUrl, error);
    }
  } finally {
    clearTimeout(timeout);
  }
}

/** Read one Engraphis project projection without reshaping it in TypeScript. */
export async function fetchThinkGraphProjection(
  projectId: string,
): Promise<unknown> {
  const query = new URLSearchParams({ projectId });
  return requestPythonRailsJson(`/thinkgraph/projection?${query.toString()}`, { method: 'GET' });
}

/** Read one bounded Engraphis neighborhood without reshaping it in TypeScript. */
export async function fetchThinkGraphNeighborhood(
  projectId: string,
  canonicalId: string,
): Promise<unknown> {
  const query = new URLSearchParams({ projectId, canonicalId });
  return requestPythonRailsJson(`/thinkgraph/neighborhood?${query.toString()}`, { method: 'GET' });
}

/** Forward a complete Project scene or an explicitly bounded Graphiti projection. */
export async function fetchKnowGraphProjection(
  projectId: string,
  limit: number | null,
): Promise<unknown> {
  const query = new URLSearchParams({ projectId });
  if (limit === null) query.set('complete', 'true');
  else query.set('limit', String(limit));
  return requestPythonRailsJson(`/knowgraph/projection?${query.toString()}`, { method: 'GET' });
}

/** Read one bounded Graphiti neighborhood without reshaping it in TypeScript. */
export async function fetchKnowGraphNeighborhood(
  projectId: string,
  nodeId: string,
  limit: number,
): Promise<unknown> {
  const query = new URLSearchParams({
    projectId,
    nodeId,
    limit: String(limit),
  });
  return requestPythonRailsJson(`/knowgraph/neighborhood?${query.toString()}`, { method: 'GET' });
}

/** Transport one fixed-purpose CodeGraph read without exposing provider operations. */
export async function fetchCodeGraphRead(payload: {
  projectId: string;
  deckId: 'deck_builder';
  cardId: 'builder';
  mode: 'projection' | 'file' | 'source';
  developerSourceAccess?: true;
  filePath?: string;
  filePaths?: string[];
}): Promise<unknown> {
  return requestPythonRailsJson('/codegraph/read', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
