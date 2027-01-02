/**
 * Entity: Agent Canvas
 * Relationship: Shows saved Cards' runtime status and starts a separate native session for a selected agent.
 * Entity: Hermes
 * Relationship: Mounts the Magnetic Kanban recovery controls in the Hermes Controller Inspector below its session controls.
 */
import { useState } from 'react';
import type {
  CanonicalCreateParams,
  CanonicalProfilesResult,
  CanonicalSnapshot,
  SessionStats,
} from '../../../../../HermesLatest/apps/shared/src/gateway-contract.generated';
import { randomUuid } from '../../../../../HermesLatest/apps/shared/src/session-http-mutations';
import { graphCompanionTabButtonStyle } from '../../../components/graph/graphVisualTokens';
import { hermesGateway } from '../../hermes/hermesHost';
import { TaskgraphInspector, useTaskgraphStatus } from '../tasks/MagneticTasksTab';
import { ProfessionalGlyph } from '../core/AgentBuilderRail';
import type { ProfessionalIcon } from '../rail/railVisibility';

export type AgentTeamMember = {
  cardId: string;
  title: string;
  profile: string;
  icon?: ProfessionalIcon | null;
  runtime?: { available?: boolean; running?: boolean };
};

export default function AgentTeamInspector({ agents, open = true, magneticProfile = '', magneticCardId = '', projectId = '' }: {
  agents: AgentTeamMember[]; open?: boolean; magneticProfile?: string; magneticCardId?: string; projectId?: string;
}) {
  const [starting, setStarting] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [contexts, setContexts] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState<{ text: string; error?: boolean } | null>(null);
  const recoveryStatus = useTaskgraphStatus(
    magneticProfile,
    '',
    magneticProfile && magneticCardId && projectId ? { projectId, cardId: magneticCardId } : undefined,
  );

  async function startSessions(targets: AgentTeamMember[]) {
    if (targets.length > 1 && !window.confirm(`Start a new session for all ${targets.length} agents?`)) return;
    setFeedback(null);
    const failures: string[] = [];
    for (const agent of targets) {
      setStarting(agent.cardId);
      try {
        const gateway = await hermesGateway(agent.profile);
        const session = await gateway.request<CanonicalSnapshot>('session.create', {
          source: 'gui',
          follow_profile_config: true,
          request_id: randomUuid(),
        } satisfies CanonicalCreateParams);
        if (!session?.session_id) throw new Error('Hermes did not return a session ID.');
      } catch (error) {
        const reason = error instanceof Error ? error.message : String(error);
        failures.push(`${agent.title}: ${reason}`);
      }
    }
    setStarting(null);
    setFeedback(failures.length ? {
      text: `${targets.length - failures.length} of ${targets.length} sessions started. ${failures.join(' ')}`, error: true,
    } : { text: targets.length === 1 ? `New session started for ${targets[0].title}.` : `${targets.length} new sessions started.` });
  }

  async function checkContext() {
    setChecking(true);
    setFeedback(null);
    setContexts({});
    try {
      const gateway = await hermesGateway(agents[0].profile);
      const roster = await gateway.request<CanonicalProfilesResult>('profiles.list', {});
      const measurements = await Promise.all(agents.map(async agent => {
        const chat = roster.profiles.find(profile => profile.name === agent.profile)?.canonical_session;
        if (!chat) return [agent.cardId, 'Context unavailable'] as const;
        try {
          const owner = await hermesGateway(agent.profile);
          const stats = await owner.request<SessionStats>('session.stats', { session_id: chat.resolved_id || chat.id });
          const limit = stats.context_length ?? stats.config_context_length;
          const percent = limit && limit > 0 && Number.isFinite(stats.context_tokens)
            ? Math.round(100 * stats.context_tokens / limit) : null;
          return [agent.cardId, percent === null ? 'Context unavailable' : `Bot Chat context ${percent}%`] as const;
        } catch {
          return [agent.cardId, 'Context unavailable'] as const;
        }
      }));
      setContexts(Object.fromEntries(measurements));
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      setFeedback({ text: reason, error: true });
    } finally {
      setChecking(false);
    }
  }

  if (!open) return null;

  const busy = starting !== null || checking;
  const buttonStyle = graphCompanionTabButtonStyle(false, { padding: '4px 7px' });
  return <div data-testid="agent-team-inspector" style={{ display: 'flex', flexDirection: 'column', minHeight: 0, height: '100%', gap: 7 }}>
    {agents.length > 0 && <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
      <button type="button" style={buttonStyle} disabled={busy} onClick={() => void checkContext()}>
        {checking ? 'Checking context…' : 'Check context'}
      </button>
      {agents.length > 1 && <button type="button" style={buttonStyle} disabled={busy}
        onClick={() => void startSessions(agents)}>New sessions for all</button>}
    </div>}
    {magneticProfile && <div data-testid="agent-manager-magnetic-recovery">
      <TaskgraphInspector status={recoveryStatus} label="Magnetic"
        cardTitlesByProfile={Object.fromEntries(agents.map(agent => [agent.profile, agent.title]))}
        showRecoveryControls />
    </div>}
    <ul data-testid="agent-team-list" style={{ listStyle: 'none', margin: 0, padding: 0, overflowY: 'auto', flex: 1 }}>
      {agents.map(agent => {
        const running = agent.runtime?.running === true;
        const status = running ? 'Working' : agent.runtime?.available ? 'Idle' : 'Status unavailable';
        return <li key={agent.cardId} data-testid="agent-team-row"
          style={{ display: 'flex', alignItems: 'center', gap: 7, padding: '6px 7px' }}>
          {agent.icon && <ProfessionalGlyph icon={agent.icon} size={18} state={running ? 'running' : 'inactive'} />}
          <span style={{ flex: 1, minWidth: 0 }}>
            <strong style={{ display: 'block' }}>{agent.title}</strong>
            <small>{status}</small>
            {contexts[agent.cardId] && <small style={{ display: 'block' }}>{contexts[agent.cardId]}</small>}
          </span>
          <button type="button" aria-label={`Start new session for ${agent.title}`} disabled={busy}
            style={buttonStyle} onClick={() => void startSessions([agent])}>
            {starting === agent.cardId ? 'Starting…' : 'New session'}
          </button>
        </li>;
      })}
      {agents.length === 0 && <li>No Hermes agents in this Project.</li>}
    </ul>
    {feedback && <p role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
  </div>;
}
