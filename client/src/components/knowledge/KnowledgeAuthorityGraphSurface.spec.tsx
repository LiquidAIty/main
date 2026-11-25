// @vitest-environment jsdom
// Entity: Project Knowledge Graph
// Relationship: Verifies opt-in Code loading and forwards exact visual edge selection to the shared 2D renderer.
// Entity: Magnetic Tasks
// Relationship: Verifies native worker activity changes a saved Card's paint without rebuilding its graph geometry.

import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { JoinedKnowledgeGraphSurface } from './KnowledgeAuthorityGraphSurface';
import { emptyCodeGraphProjection } from './codeGraphProjection';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';

vi.mock('../../vendor/engraphis/vendor/d3.min.js', () => ({}));
vi.mock('../../vendor/engraphis/vendor/force-graph.min.js', () => ({}));
vi.mock('../../vendor/engraphis/engraphis-graph.js', () => ({}));
vi.mock('../../features/hermes/hermesHost', () => ({
  hermesRequest: async () => ({ sessions: [{ id: 'bot-session' }] }),
  hermesWebappHost: () => ({ fetchJSON: async (path: string) => (await fetch(path)).json() }),
}));

const thinkgraph: GraphProjectionV1 = { schemaVersion: 'thinkgraph.engraphis.v1', authority: 'engraphis',
  projectId: 'project', nodes: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
  edges: [{ id: 'edge', source: 'a', target: 'b', predicate: 'SUPPORTS' }] };
const knowgraph: GraphProjectionV1 = { schemaVersion: 'knowgraph.projection.v1', authority: 'knowgraph',
  projectId: 'project', nodes: [], edges: [] };
const codeGraph = { projection: emptyCodeGraphProjection('project'), status: 'idle' as const,
  error: null, warning: null, freshness: 'unverified' };

function mountGraph() {
  const renderer = {
    setCollapse: vi.fn(), setPreset: vi.fn(() => ({})), setSettings: vi.fn(), setStyle: vi.fn(),
    setThemeColors: vi.fn(), setData: vi.fn(), setHighlight: vi.fn(), setKnowledgePresentation: vi.fn(),
    nodeWeights: vi.fn(() => ({})), resume: vi.fn(), destroy: vi.fn(),
    captureView: vi.fn(() => ({ positions: [] })),
  };
  const create = vi.fn((_host, _options: Parameters<typeof window.EngraphisGraph.create>[1]) => renderer);
  vi.stubGlobal('EngraphisGraph', { create });
  return { renderer, create };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('opens the normal shared Entity Inspector from a canonical word link in a Card Work', async () => {
  const { create, renderer } = mountGraph();
  const subject = { label: 'Rocket Lab', canonicalName: 'Rocket Lab', projectId: 'project' };
  const runId = `hermes-delivery:${'a'.repeat(64)}`;
  const original = 'Worker reviewed the retained Rocket Lab evidence.';
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).includes('runId=')
    ? Response.json({ projectId: 'project', runId, content: original, resultKind: 'result' }) : Response.json({
    projectId: 'project', cardId: 'worker', reports: [], thinks: [],
    works: [{ record_id: 'report', record_kind: 'research_report', content: 'Updated evidence for Rocket Lab.', source_references: [] }],
  }));
  try {
    render(<JoinedKnowledgeGraphSurface projections={{
      thinkgraph: { ...thinkgraph, edges: [], nodes: [{ ...subject, id: 'think-rocket', properties: {
        contributorCardIds: ['worker'], contributionRefs: [{ cardId: 'worker', thinkId: 'think-one', runId }],
      } }], canonicalEntityDirectory: {
        schemaVersion: 'graph-entity-directory', projectId: 'project', complete: true,
        counts: { engraphis: 1, graphiti: 1, total: 1 }, revisions: { engraphis: 'think-r1', graphiti: 'know-r1' },
        entities: [{ authority: 'both', canonicalName: 'Rocket Lab', engraphisEntityId: 'think-rocket', graphitiEntityId: 'know-rocket' }],
        sha256: 'a'.repeat(64), bytes: 512, estimatedTokens: 128, readDurationMs: 0,
      } },
      knowgraph: { ...knowgraph, nodes: [{ ...subject, id: 'know-rocket' }] },
    }} agents={{ cards: [{ cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false }],
      magneticCardId: null, blueWorkers: [], cardTitlesByProfile: { worker: 'Worker' } }} />);
    const [, events] = create.mock.calls[0];
    const geometryUpdates = renderer.setData.mock.calls.length;
    act(() => events.onNodeClick({ id: 'agentgraph:project:worker' }));
    expect(document.querySelectorAll('.graph-agent-contribution')).toHaveLength(1);
    fireEvent.click(await screen.findByText('research report'));
    fireEvent.click(screen.getByRole('button', { name: 'Open Rocket Lab in graph' }));
    expect(screen.getByRole('complementary', { name: 'Rocket Lab' })).toBeTruthy();
    expect(document.querySelectorAll('.graph-agent-contribution[data-kind="contribution"]')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Open original Work · Worker' }));
    await screen.findByText('Original retained result · Worker');
    const workerLink = screen.getByRole('button', { name: 'Open Worker in graph' });
    expect(workerLink.parentElement?.textContent).toBe(original);
    fireEvent.click(workerLink);
    expect(screen.getByRole('complementary', { name: 'Worker' })).toBeTruthy();
    expect(renderer.setData).toHaveBeenCalledTimes(geometryUpdates);
  } finally { fetchMock.mockRestore(); }
});

it('keeps one selectable home outside the physics layout when the exact blue worker starts', async () => {
  const { renderer } = mountGraph();
  const mission = { id: 'root', assignee: 'magnetic', title: 'Mission', status: 'blocked', session_id: 'bot-session',
    workflow_template_id: 'liquidaity-magnetic-v1', current_step_key: 'magnetic-orchestration', created_at: 1 };
  const worker = { id: 'worker-task', assignee: 'worker', status: 'running', session_id: 'bot-session',
    current_run_id: 8, current_run_started_at: 3, created_at: 2 };
  let release!: (value: Response) => void;
  const board = new Promise<Response>(resolve => { release = resolve; });
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const path = String(input);
    if (path.includes('/card-missions')) return Response.json({ projectId: 'project', cardId: 'bus', rootIds: ['root'] });
    if (path.includes('/board?')) return board;
    if (path.endsWith('/root')) return Response.json({ task: mission });
    if (path.endsWith('/worker-task')) return Response.json({ task: worker,
      runs: [{ id: 8, profile: 'worker', status: 'running' }], events: [
        { kind: 'created', payload: { creator_task_id: 'root' } },
        { kind: 'owner_admitted', run_id: 8, payload: { session_id: 'worker-8' } },
      ] });
    return Response.json({ projectId: 'project', cardId: 'worker', works: [], reports: [], thinks: [] });
  });
  try {
    render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} agents={{
      cards: [{ cardId: 'bus', profile: 'magnetic', title: 'Magnetic', hasTaskHistory: true },
        { cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false }],
      magneticCardId: 'bus', blueWorkers: ['worker'], cardTitlesByProfile: { worker: 'Worker', magnetic: 'Magnetic' },
    }} />);
    const anchor = 'agentgraph:project:worker';
    const geometryUpdates = renderer.setData.mock.calls.length;
    const projected = renderer.setData.mock.lastCall?.[0] as { nodes: Array<{ id: string }>; links: Array<{ id: string }> };
    expect(projected.nodes.filter(node => node.id === anchor)).toHaveLength(0);
    const home = document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Worker"]')!;
    expect(home.style.width).toBe('22px');
    expect(document.querySelectorAll('.graph-agent-contribution[data-kind="membership"]')).toHaveLength(1);
    expect(projected.links.some(link => link.id === 'thinkgraph:edge')).toBe(true);
    await act(async () => { release(Response.json({ columns: [{ tasks: [mission, worker] }] })); });
    await waitFor(() => expect(document.querySelector('[aria-label="Open Worker task activity"]')?.hasAttribute('aria-hidden')).toBe(false));
    expect(renderer.setData).toHaveBeenCalledTimes(geometryUpdates);
    fireEvent.click(home);
    expect(screen.getByRole('region', { name: 'Worker details' })).toBeTruthy();
    await screen.findByText('No published Works.');
  } finally { fetchMock.mockRestore(); }
});

it('makes Code opt-in and never enables it after a failed projection load', async () => {
  mountGraph();
  const open = vi.fn<() => Promise<GraphProjectionV1 | null>>()
    .mockResolvedValueOnce(null).mockResolvedValueOnce(codeGraph.projection);
  const configure = vi.fn(async () => {});
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} codeGraph={codeGraph}
    onOpenCodeGraph={open} onConfigureCodeCategories={configure} />);
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  const toggle = screen.getByRole('switch', { name: 'Code layer' });
  expect(toggle.getAttribute('aria-checked')).toBe('false');
  expect(toggle.textContent).toContain('Not loaded');
  await act(async () => { fireEvent.click(toggle); });
  expect(open).toHaveBeenCalledTimes(1);
  expect(configure).not.toHaveBeenCalled();
  fireEvent.click(toggle);
  await waitFor(() => expect(configure).toHaveBeenCalledWith({ visible: true }));
});

it('hands 2D selection the exact displayed edge and clears it on background click', () => {
  const { create, renderer } = mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} />);
  const [, events] = create.mock.calls[0];
  expect(screen.getByRole('region', { name: '2D graph viewport' }).tabIndex).toBe(0);
  act(() => events.onLinkClick({ id: 'thinkgraph:edge' }));
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, 'thinkgraph:edge');
  expect(screen.getByTestId('thinkgraph-edge-inspector').getAttribute('data-provider-id')).toBe('edge');
  expect(screen.getByRole('complementary', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Close drawer' }));
  expect(screen.getByRole('button', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Open graph settings' })).toBeNull();
  act(() => events.onNodeClick({ id: 'thinkgraph:a' }));
  expect(screen.getByRole('complementary', { name: 'A' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  act(() => events.onBackgroundClick());
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, null);
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  expect(screen.getByRole('combobox', { name: 'Layout' })).toBeTruthy();
});
