/**
 * Entity: Authentication
 * Relationship: Presents separate workspace and Project logins and returns successful sign-ins to the requested view.
 * Entity: Credentials
 * Relationship: Sends the masked sign-in form to the appropriate account owner without persisting a password in the application.
 */

import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { signInToProjects, signOutOfWorkspace } from '../lib/workspaceSession';
import { GraphPaperBackground } from '../components/graph/GraphCanvasChrome';
import { graphGlassCardStyle } from '../components/graph/graphVisualTokens';

const C = {
  primary: "#4FA2AD",
  bg: "#1F1F1F",
  panel: "#2B2B2B",
  border: "#3A3A3A",
  text: "#FFFFFF",
  neutral: "#9CA3AF",
  warn: "#D98458",
};

export default function Login({ workspaceDestination, projectDestination }: {
  workspaceDestination?: string;
  projectDestination?: string;
} = {}) {
  const workspace = Boolean(workspaceDestination);
  const hosted = workspace || Boolean(projectDestination);
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading || leaving) return;
    setLoading(true);
    setError('');
    
    try {
      if (workspaceDestination) {
        const response = await fetch('/auth/password-login', {
          method: 'POST', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ provider: 'basic', username: email.trim(), password }),
        });
        if (response.status === 429) throw new Error('Too many attempts. Wait a moment before trying again.');
        if (response.status === 401) throw new Error('Check your username and password.');
        if (!response.ok || (await response.json()).ok !== true) throw new Error('Sign-in is temporarily unavailable.');
        window.location.replace(workspaceDestination);
        return;
      }
      await signInToProjects('login', { email, password });
      if (projectDestination) window.location.replace(projectDestination);
      else navigate('/');
    } catch (err: any) {
      setError(hosted && (err instanceof TypeError || err instanceof SyntaxError)
        ? 'Sign-in is temporarily unavailable.' : err.message || 'An error occurred');
    } finally {
      if (hosted) setPassword('');
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen flex items-center justify-center" style={{ background: C.bg }}>
      {hosted && <GraphPaperBackground />}
      <div className="relative p-8 rounded-lg w-full max-w-md" style={hosted
        ? graphGlassCardStyle({ width: 'min(23rem, calc(100% - 2rem))', marginBlock: 16 })
        : { background: C.panel, border: `1px solid ${C.border}` }}>
        <div className="flex items-center gap-3 mb-6">
          {hosted ? <>
            <img src="/media/com_projectapp/client/project-home-active.svg" alt="" width="32" height="32" />
            <h1 className="text-xl font-medium">{projectDestination ? 'Sign in to your Projects' : 'LiquidAIty'}</h1>
          </> : <div
            style={{
              width: 40,
              height: 40,
              borderRadius: "50%",
              background: `radial-gradient(circle at 35% 30%, #7ED1DB 0%, ${C.primary} 55%, #2E6C75 100%)`,
              boxShadow: "0 0 0 2px #000 inset",
            }}
          />}
        </div>
        
        {error && (
          <div role="alert" className="px-4 py-3 rounded mb-4" style={{ background: "rgba(217,132,88,0.08)", border: `1px solid rgba(217,132,88,0.35)`, color: C.warn }}>
            {error}
          </div>
        )}

        <form onSubmit={handleLogin} className="space-y-4">
          <div>
            <label htmlFor="email" className="block text-sm font-medium mb-2" style={{ color: C.neutral }}>
              {workspace ? 'Username' : 'Email'}
            </label>
            <input
              id="email"
              type={workspace ? "text" : "email"}
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="w-full px-4 py-3 rounded focus-visible:outline-2 focus-visible:outline-offset-2"
              style={{ background: C.bg, border: `1px solid ${C.border}`, color: C.text }}
              placeholder={workspace ? undefined : "you@example.com"}
            />
          </div>

          <div>
            <label htmlFor="password" className="block text-sm font-medium mb-2" style={{ color: C.neutral }}>
              Password
            </label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              autoComplete="current-password"
              minLength={workspace ? undefined : 8}
              className="w-full px-4 py-3 rounded focus-visible:outline-2 focus-visible:outline-offset-2"
              style={{ background: C.bg, border: `1px solid ${C.border}`, color: C.text }}
              placeholder={workspace ? undefined : "••••••••"}
            />
          </div>

          <button
            type="submit"
            disabled={loading || leaving}
            className="w-full font-semibold py-3 px-4 rounded transition-colors"
            style={{
              background: loading ? C.panel : `rgba(79,162,173,0.18)`,
              border: `1px solid ${loading ? C.border : C.primary}`,
              color: C.text,
              cursor: loading ? 'not-allowed' : 'pointer',
            }}
          >
            {loading ? 'Logging in...' : 'Sign In'}
          </button>
        </form>

        {!workspace && <div className="mt-6 text-center">
          <p className="text-sm" style={{ color: C.neutral }}>
            Don't have an account?{' '}
            <Link to={projectDestination ? '/signup' + location.search + location.hash : '/signup'}
              replace={Boolean(projectDestination)} state={projectDestination ? {destination: projectDestination} : null}
              style={{ color: C.primary }} className="hover:underline">
              Sign up
            </Link>
          </p>
          {projectDestination && <button type="button" disabled={loading || leaving}
            className="text-sm mt-3 hover:underline" style={{ color: C.neutral }}
            onClick={async () => {
              setLeaving(true);
              setPassword('');
              try {
                await signOutOfWorkspace();
                window.location.replace('/login');
              } catch {
                setError('Sign-out could not be confirmed. Please try again.');
                setLeaving(false);
              }
            }}>{leaving ? 'Signing out…' : 'Sign out of workspace'}</button>}
        </div>}
      </div>
    </div>
  );
}
