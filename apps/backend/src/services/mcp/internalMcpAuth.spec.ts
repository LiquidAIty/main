/**
 * Entity: MCP Host
 * Relationship: Verifies loopback-only MCP transport and shared Project-stack issuance without per-profile credentials.
 * Entity: Credentials
 * Relationship: This file verifies missing, short, or foreign internal process secrets are rejected without weakening timing-safe comparison.
 * Entity: Authentication
 * Relationship: This file verifies the internal bearer contains the exact issuer, audience, subject, lifetime, scope, and principal claims expected by the MCP host.
 */

import { createHmac, timingSafeEqual } from 'node:crypto';
import { describe, expect, it } from 'vitest';

import {
  createInternalMcpBearer,
  internalMcpProcessSecretAuthorized,
  resolveInternalMcpUrl,
} from './internalMcpAuth';

const env = {
  LIQUIDAITY_INTERNAL_MCP_SECRET: '0123456789abcdef0123456789abcdef',
  LIQUIDAITY_INTERNAL_MCP_URL: 'http://127.0.0.1:8765/mcp',
};

function verifyBearer(token: string): Record<string, any> {
  const [header, payload, signature, extra] = token.split('.');
  if (!header || !payload || !signature || extra) throw new Error('internal_mcp_token_invalid');
  const expected = createHmac('sha256', env.LIQUIDAITY_INTERNAL_MCP_SECRET)
    .update(`${header}.${payload}`)
    .digest();
  const actual = Buffer.from(signature, 'base64url');
  if (actual.length !== expected.length || !timingSafeEqual(actual, expected)) {
    throw new Error('internal_mcp_token_invalid');
  }
  return JSON.parse(Buffer.from(payload, 'base64url').toString('utf8'));
}

describe('internal MCP catalog authentication', () => {
  it('signs the catalog-reader principal and rejects unknown or incomplete principals', () => {
    const claims = verifyBearer(createInternalMcpBearer({ kind: 'catalog-reader' }, env, 1000));
    expect(claims).toMatchObject({
      iss: 'liquidaity-runtime',
      aud: 'liquidaity-internal-mcp',
      sub: 'catalog-reader',
      iat: 1000,
      principal: { kind: 'catalog-reader' },
    });
    expect(() => createInternalMcpBearer({ kind: 'unknown' } as any, env))
      .toThrow('internal_mcp_principal_kind_invalid');
    expect(() => createInternalMcpBearer({ kind: 'card-runtime' } as any, env))
      .toThrow('internal_mcp_principal_kind_invalid');
  });

  it('refuses the removed per-profile credential scheme even with complete Card fields', () => {
    const principal = { kind: 'card-runtime' as const, ownerUserId: 'owner',
      projectId: 'project', deckId: 'deck', profile: 'research' };
    expect(() => createInternalMcpBearer(principal as any, env, 1000)).toThrow('internal_mcp_principal_kind_invalid');
  });

  it('signs one Project-stack scope without a profile or embedded grants', () => {
    const principal = { kind: 'project-runtime' as const, ownerUserId: 'owner',
      projectId: 'project', deckId: 'deck' };
    expect(verifyBearer(createInternalMcpBearer(principal, env, 1000)).principal).toEqual(principal);
    for (const extra of [{ profile: 'main' }, { grantedTools: ['calculator'] }]) {
      expect(() => createInternalMcpBearer({ ...principal, ...extra } as any, env))
        .toThrow('internal_mcp_project_scope_invalid');
    }
    for (const field of ['ownerUserId', 'projectId', 'deckId']) {
      expect(() => createInternalMcpBearer({ ...principal, [field]: '' }, env))
        .toThrow('internal_mcp_project_scope_invalid');
    }
  });

  it('accepts only the canonical loopback MCP seam', () => {
    expect(resolveInternalMcpUrl(env)).toBe('http://127.0.0.1:8765/mcp');
    expect(() => resolveInternalMcpUrl({ ...env, LIQUIDAITY_INTERNAL_MCP_URL: 'https://example.com/mcp' }))
      .toThrow('internal_mcp_url_must_be_loopback_http');
  });

  it('authenticates the process bridge secret without accepting short or foreign values', () => {
    expect(internalMcpProcessSecretAuthorized(env.LIQUIDAITY_INTERNAL_MCP_SECRET, env)).toBe(true);
    expect(internalMcpProcessSecretAuthorized('wrong', env)).toBe(false);
    expect(internalMcpProcessSecretAuthorized('', env)).toBe(false);
    expect(internalMcpProcessSecretAuthorized('short', {
      LIQUIDAITY_INTERNAL_MCP_SECRET: 'short',
    })).toBe(false);
  });
});
