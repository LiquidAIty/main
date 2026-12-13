// Entity: Authentication
// Relationship: Checks both browser sessions, submits Project account forms and signs out through each existing session owner.
// Entity: Projects
// Relationship: Restores the requested Project view across sign-in without selecting an account or granting access from the URL.

import { checkJoomlaSession } from '../features/hermes/hermesHost';
import { applicationFetch } from './applicationApi';

export function workspaceDestination(): string {
  const { pathname, search, hash } = window.location;
  if (pathname === '/login' || pathname === '/signup') {
    const saved = history.state?.usr?.destination ?? history.state?.destination;
    if (typeof saved === 'string' && /^\/(?:agentbuilder|tradingui)(?:[?#]|$)/.test(saved)) return saved;
  }
  return (pathname === '/tradingui' ? '/tradingui' : '/agentbuilder') + search + hash;
}

export async function checkWorkspaceAccess(): Promise<Awaited<ReturnType<typeof checkJoomlaSession>> | 'account'> {
  const access = await checkJoomlaSession(location.origin);
  // The private workstation retains its existing loopback Project bootstrap.
  if (access !== 'ready' || location.protocol !== 'https:') return access;
  try {
    const response = await applicationFetch('/api/projects', {
      credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(15000),
    });
    if (response.status === 401) return 'account';
    if (response.status === 403) return 'blocked';
    if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) return 'unavailable';
    const list = await response.json();
    return list?.ok === true && Array.isArray(list.projects) ? 'ready' : 'unavailable';
  } catch {
    return 'unavailable';
  }
}

export async function signInToProjects(
  action: 'login' | 'signup', account: { email: string; password: string; name?: string },
): Promise<void> {
  const response = await applicationFetch('/api/auth/' + action, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    credentials: 'include', redirect: 'error', cache: 'no-store', body: JSON.stringify(account),
  });
  const result = await response.json().catch(() => null);
  if (response.status === 429) throw new Error('Too many attempts. Wait a moment before trying again.');
  if ([400, 401, 409].includes(response.status) && typeof result?.error === 'string') throw new Error(result.error);
  if (!response.ok || typeof result?.userId !== 'string' || !result.userId.trim()) {
    throw new Error('Project access is temporarily unavailable. Please try again.');
  }
}

export async function signOutOfWorkspace(): Promise<void> {
  // Start both revocations even if either service cannot be reached.
  const [product, gateway] = await Promise.allSettled([
    applicationFetch('/api/auth/logout', {
      method: 'POST', credentials: 'include', redirect: 'error', signal: AbortSignal.timeout(15000),
    }).then(async response => response.ok && (await response.json())?.ok === true),
    import.meta.env.MODE === 'joomla'
      ? fetch('/auth/logout', {
          method: 'POST', credentials: 'same-origin', redirect: 'manual', signal: AbortSignal.timeout(15000),
        }).then(response => response.ok || response.type === 'opaqueredirect')
      : true,
  ]);
  if (product.status !== 'fulfilled' || !product.value || gateway.status !== 'fulfilled' || !gateway.value) {
    throw new Error('Sign-out could not be confirmed. Please try again.');
  }
}
