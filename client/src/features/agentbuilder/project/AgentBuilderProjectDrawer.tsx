/**
 * Entity: Projects
 * Relationship: Presents owned Projects, sends the chosen starter team and selects the new Project only after server readback.
 * Entity: Authentication
 * Relationship: This file exposes the authenticated user's sign-out action from the Project drawer and returns the browser to login after the session closes.
 */

import { useState } from 'react';
import type { FormEvent } from 'react';

import BuilderDrawer from '../../../components/builder/BuilderDrawer';
import { applicationFetch } from '../../../lib/applicationApi';
import { signOutOfWorkspace } from '../../../lib/workspaceSession';
import { safeText } from '../deck/deckPrimitives';
import { BUILDER_DECK_ID } from '../deck/newProjectDeck';
import { useLiquidFilmAppearance } from '../../../components/graph/LiquidFilmSettings';
import { validFilm } from '../../../components/graph/liquidFilm';

type ProjectSummary = {
  id: string;
  name?: string | null;
  code?: string | null;
};

type DrawerColors = {
  bg: string;
  border: string;
  neutral: string;
  panel: string;
  primary: string;
  text: string;
  warn: string;
};

type AgentBuilderProjectDrawerProps = {
  activeProject: string;
  beforeProjectChange?: () => Promise<boolean>;
  colors: DrawerColors;
  open: boolean;
  projects: ProjectSummary[];
  projectsApi: string;
  projectsError: unknown;
  onClose: () => void;
  refreshProjects: (
    reason: string,
    preferredProjectId?: string,
  ) => Promise<void>;
  setActiveProjectWithUrl: (projectId: string) => void;
  setProjectsError: (message: string | null) => void;
};

function errorMessage(error: unknown): string {
  return error instanceof Error && error.message
    ? error.message
    : 'Unknown error';
}

export default function AgentBuilderProjectDrawer({
  activeProject,
  beforeProjectChange,
  colors,
  open,
  projects,
  projectsApi,
  projectsError,
  onClose,
  refreshProjects,
  setActiveProjectWithUrl,
  setProjectsError,
}: AgentBuilderProjectDrawerProps) {
  const [showCreateProjectForm, setShowCreateProjectForm] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [template, setTemplate] = useState<'core' | 'trading'>('core');
  const [creating, setCreating] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const appearance = useLiquidFilmAppearance();
  const glasses = appearance?.film.optical ?? false;

  if (!open) return null;

  const signOut = async () => {
    setSigningOut(true);
    try {
      await signOutOfWorkspace();
      window.location.replace('/login');
    } catch {
      setProjectsError('Sign-out could not be confirmed. Please try again.');
      setSigningOut(false);
    }
  };

  const canLeave = async () => {
    try {
      return !beforeProjectChange || await beforeProjectChange();
    } catch (error: unknown) {
      setProjectsError(`Could not save the current Project. ${errorMessage(error)}`);
      return false;
    }
  };

  const handleCreateProject = async (event?: FormEvent) => {
    event?.preventDefault();
    const name = newProjectName.trim();
    if (!name || creating) return;
    const code = name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/(^-|-$)/g, '');

    try {
      setCreating(true);
      if (!(await canLeave())) return;
      const response = await applicationFetch(projectsApi, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          code,
          ...(template === 'trading' ? { template } : {}),
        }),
      });
      if (!response.ok) {
        const text = await response.text().catch(() => '');
        throw new Error(text || `HTTP ${response.status}`);
      }
      const data: unknown = await response.json().catch(() => null);
      const record =
        data && typeof data === 'object'
          ? (data as {
              ok?: unknown;
              id?: unknown;
              projectId?: unknown;
              template?: unknown;
              project?: { id?: unknown };
              deck?: { id?: unknown };
              meta?: { deckRevision?: unknown };
            })
          : null;
      const newId = String(record?.project?.id || record?.id || '').trim();
      if (!newId || record?.ok !== true
        || (record?.template ?? 'core') !== template
        || String(record?.projectId || '').trim() !== newId
        || String(record?.deck?.id || '').trim() !== BUILDER_DECK_ID
        || !String(record?.meta?.deckRevision || '').trim()) {
        throw new Error('project_create_readback_invalid');
      }

      setShowCreateProjectForm(false);
      setNewProjectName('');
      setTemplate('core');
      await refreshProjects('after-create', newId);
    } catch (error: unknown) {
      console.error('Create project failed', error);
      setProjectsError(`Failed to create project: ${errorMessage(error)}`);
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteProject = async (project: ProjectSummary) => {
    if (
      !confirm(
        `Delete project "${safeText(project.name || project.id)}"? This cannot be undone.`,
      )
    ) {
      return;
    }

    try {
      const response = await applicationFetch(`${projectsApi}/${project.id}`, {
        method: 'DELETE',
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      await refreshProjects('after-delete');
    } catch (error: unknown) {
      alert(`Failed to delete project: ${errorMessage(error)}`);
    }
  };

  return (
    <BuilderDrawer title="Projects" onClose={onClose} colors={colors}>
      <div data-testid="navigation-drawer" className="space-y-3">
        <div
          data-testid="drawer-projects-section"
          className="text-xs uppercase mb-2 flex items-center justify-between"
          style={{ color: colors.neutral }}
        >
          <span>Projects</span>
          <button
            disabled={creating}
            onClick={() => {
              setTemplate('core');
              setShowCreateProjectForm(current => !current);
            }}
            className="text-[11px] px-2 py-1 rounded"
            style={{
              border: `1px solid ${colors.border}`,
              color: colors.text,
            }}
            data-testid="new-project-button"
          >
            New Project
          </button>
        </div>

        {appearance ? (
          <button
            type="button"
            aria-pressed={glasses}
            data-testid="glasses-mode-button"
            title="Experimental transparent Optical Film. Voice stays on the existing Main mic; gestures are not wired yet."
            onClick={() => {
              appearance.update(validFilm({ ...appearance.film, optical: !glasses }));
              if (!glasses) onClose();
            }}
            className="w-full text-left px-3 py-2 rounded"
            style={{
              background: glasses ? 'rgba(79,162,173,0.18)' : 'transparent',
              border: `1px solid ${glasses ? colors.primary : colors.border}`,
              color: colors.text,
            }}
          >
            <span className="font-medium">Glasses mode</span>
            <span className="block text-xs" style={{ color: colors.neutral }}>
              {glasses ? 'Transparent film on' : 'Transparent film · use the Main mic for voice'}
            </span>
          </button>
        ) : null}

        {showCreateProjectForm ? (
          <form
            onSubmit={handleCreateProject}
            className="mb-2 p-2 rounded"
            style={{
              border: `1px solid ${colors.border}`,
              background: colors.bg,
            }}
            data-testid="create-project-form"
          >
            <label className="film-selector text-xs mb-2" style={{color:colors.text}}>
              Start with
              <select value={template} disabled={creating} aria-describedby="project-template-summary"
                onChange={event => setTemplate(event.currentTarget.value === 'trading' ? 'trading' : 'core')}>
                <option value="core">Core team</option>
                <option value="trading">Trading Team</option>
              </select>
            </label>
            <p id="project-template-summary" className="text-xs mb-2" style={{color:colors.neutral}}>
              {template === 'trading'
                ? '13 Cards for research. Starts without history or order permissions.'
                : '6 core Cards. Build your own team with Main.'}
            </p>
            <div className="flex gap-2">
              <input
                type="text"
                aria-label="Project name"
                disabled={creating}
                value={newProjectName}
                onChange={(event) =>
                  setNewProjectName(event.target.value)
                }
                placeholder="Project name"
                autoFocus
                className="flex-1 min-w-0 px-2 py-1 text-xs rounded focus-visible:outline"
                style={{
                  background: colors.panel,
                  border: `1px solid ${colors.border}`,
                  color: colors.text,
                }}
                data-testid="project-name-input"
              />
              <button
                type="submit"
                disabled={creating || !newProjectName.trim()}
                className="text-xs py-1 px-3 rounded font-medium"
                style={{
                  background: newProjectName.trim()
                    ? 'rgba(79,162,173,0.18)'
                    : colors.panel,
                  border: `1px solid ${
                    newProjectName.trim()
                      ? colors.primary
                      : colors.border
                  }`,
                  color: colors.text,
                  cursor: newProjectName.trim()
                    ? 'pointer'
                    : 'not-allowed',
                }}
                data-testid="create-project-submit"
              >
                {creating ? 'Creating…' : 'Create'}
              </button>
            </div>
          </form>
        ) : null}

        <div
          className="space-y-2"
          style={{ maxHeight: 400, overflowY: 'auto' }}
        >
          {projectsError ? (
            <div className="text-xs" style={{ color: colors.neutral }}>
              {safeText(projectsError)}
            </div>
          ) : null}
          {projects.map((project) => (
            <div key={project.id} className="flex items-center gap-2">
              <button
                onClick={async () => {
                  if (activeProject !== project.id && !(await canLeave())) return;
                  setActiveProjectWithUrl(project.id);
                  onClose();
                }}
                className="flex-1 text-left p-3 rounded"
                style={{
                  background:
                    activeProject === project.id
                      ? 'rgba(79,162,173,0.18)'
                      : 'transparent',
                  border: `1px solid ${
                    activeProject === project.id
                      ? colors.primary
                      : colors.border
                  }`,
                  color: colors.text,
                }}
              >
                <div className="font-medium">
                  {safeText(project.name || project.id)}
                </div>
                {project.code ? (
                  <div
                    className="opacity-60 text-xs"
                    style={{ marginTop: 2 }}
                  >
                    {safeText(project.code)}
                  </div>
                ) : null}
              </button>
              <button
                onClick={(event) => {
                  event.stopPropagation();
                  void handleDeleteProject(project);
                }}
                className="p-2 rounded"
                style={{
                  background: 'transparent',
                  border: `1px solid ${colors.border}`,
                  color: colors.warn,
                }}
                title="Delete project"
              >
                ×
              </button>
            </div>
          ))}
          {projects.length === 0 && !projectsError ? (
            <div className="text-xs" style={{ color: colors.neutral }}>
              No projects available.
            </div>
          ) : null}
        </div>

        <div
          className="mt-6 pt-4"
          style={{ borderTop: `1px solid ${colors.border}` }}
        >
          <div
            className="text-xs uppercase mb-2"
            style={{ color: colors.neutral }}
          >
            Account
          </div>
          <button
            onClick={signOut}
            disabled={signingOut}
            className="w-full text-left p-3 rounded"
            style={{
              background: 'transparent',
              border: `1px solid ${colors.border}`,
              color: colors.text,
            }}
          >
            <div className="font-medium">{signingOut ? 'Signing out…' : 'Sign Out'}</div>
          </button>
        </div>
      </div>
    </BuilderDrawer>
  );
}
