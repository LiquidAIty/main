// @vitest-environment jsdom
// Entity: Project Knowledge Graph
// Relationship: Verifies opt-in Code loading and forwards exact visual edge selection to the single spatial renderer.
// Entity: Magnetic Tasks
// Relationship: Verifies Magnetic anchors the saved worker homes and confirmed activity changes their paint without rebuilding the graph geometry.

import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { JoinedKnowledgeGraphSurface } from './KnowledgeAuthorityGraphSurface';
import { agentContributionDiameter, magneticKnowledgeHomes, magneticLayoutAnchors, magneticWireCurvature } from './MagneticGraphActivity';
import { emptyCodeGraphProjection } from './codeGraphProjection';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';

import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';
import { galaxyRelationshipWidth, type GraphDepthScene } from './knowledgeGraphSpatialLayout';
vi.mock('./knowledgeGraphWebGL', () => ({ createKnowledgeGraphWebGL: vi.fn() }));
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
    setScene: vi.fn<(scene: GraphDepthScene) => void>(), updateFocus: vi.fn(), setKnowledgePresentation: vi.fn(),
    setCoordinationActive: vi.fn(), destroy: vi.fn(), captureView: vi.fn(() => ({ positions: new Map() })),
  };
  const create = vi.mocked(createKnowledgeGraphWebGL);
  create.mockClear();
  create.mockReturnValue(renderer as unknown as ReturnType<typeof createKnowledgeGraphWebGL>);
  return { renderer, create };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('opens the normal shared Entity Inspector from a canonical word link in a Card Work', async () => {
  const { create, renderer } = mountGraph();
  const subject = { label: 'Rocket Lab', canonicalName: 'Rocket Lab', projectId: 'project' };
  const runId = `hermes-task:${'a'.repeat(64)}`;
  const original = 'Worker reviewed the retained Rocket Lab evidence.';
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).includes('runId=')
    ? Response.json({ projectId: 'project', cardId: 'worker', runId, content: original, resultKind: 'result', title: 'Rocket Lab evidence review' }) : Response.json({
    projectId: 'project', cardId: 'worker', reports: [], thinks: [],
    works: [{ record_id: 'report', record_kind: 'research_report', content: 'Updated evidence for Rocket Lab.', source_references: [] }],
  }));
  try {
    render(<JoinedKnowledgeGraphSurface projections={{
      thinkgraph: { ...thinkgraph, edges: [], nodes: [{ ...subject, id: 'think-rocket', properties: {
        contributorCardIds: ['worker'], contributionRefs: [{ cardId: 'worker', thinkId: 'think-one', runId },
          { cardId: 'worker', thinkId: 'think-one', runId },
          { cardId: 'worker', thinkId: 'think-one', runId: `hermes-delivery:${'b'.repeat(64)}` }],
      } }], canonicalEntityDirectory: {
        schemaVersion: 'graph-entity-directory', projectId: 'project', complete: true,
        counts: { engraphis: 1, graphiti: 1, total: 1 }, revisions: { engraphis: 'think-r1', graphiti: 'know-r1' },
        entities: [{ authority: 'both', canonicalName: 'Rocket Lab', engraphisEntityId: 'think-rocket', graphitiEntityId: 'know-rocket' }],
        sha256: 'a'.repeat(64), bytes: 512, estimatedTokens: 128, readDurationMs: 0,
      } },
      knowgraph: { ...knowgraph, nodes: [{ ...subject, id: 'know-rocket', properties: {
        contributionRefs: [{ cardId: 'worker', knowId: 'know-one' }],
      } }] },
    }} agents={{ cards: [{ cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false }],
      magneticCardId: null, blueWorkers: [], cardTitlesByProfile: { worker: 'Worker' } }} />);
    const [, , events] = create.mock.calls[0];
    const geometryUpdates = renderer.setScene.mock.calls.length;
    act(() => events.node('agentgraph:project:worker'));
    fireEvent.click(await screen.findByRole('button', { name: 'Updated evidence for Rocket Lab.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Open Rocket Lab in graph' }));
    expect(screen.getByRole('complementary', { name: 'Rocket Lab' })).toBeTruthy();
    const wires = renderer.setScene.mock.lastCall?.[0].links.filter(edge => edge.layer === 'agentgraph') || [];
    expect(wires).toHaveLength(1);
    expect(wires[0].members?.[0].records).toHaveLength(2);
    fireEvent.click(screen.getByRole('tab', { name: 'Works' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Rocket Lab evidence review' }));
    await screen.findByText('Produced by Worker');
    const workerLink = screen.getByRole('button', { name: 'Open Worker in graph' });
    expect(workerLink.parentElement?.textContent).toBe(original);
    expect(fetchMock.mock.calls.some(([path]) => String(path).includes('hermes-delivery'))).toBe(false);
    fireEvent.click(workerLink);
    expect(screen.getByRole('complementary', { name: 'Worker' })).toBeTruthy();
    expect(renderer.setScene).toHaveBeenCalledTimes(geometryUpdates);
  } finally { fetchMock.mockRestore(); }
});

it('keeps one selectable home in the physics layout when the exact blue worker starts', async () => {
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
        { cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false },
        { cardId: 'learner', profile: 'learner', title: 'Learner', hasTaskHistory: false },
        { cardId: 'team', profile: 'team', title: 'Team', hasTaskHistory: false }],
      magneticCardId: 'bus', blueWorkers: ['worker'], cardTitlesByProfile: { worker: 'Worker', magnetic: 'Magnetic' },
    }} />);
    const anchor = 'agentgraph:project:worker';
    const geometryUpdates = renderer.setScene.mock.calls.length;
    const projected = renderer.setScene.mock.lastCall?.[0] as { nodes: Array<{ id: string; layout_anchor?: { x: number; y: number; radius: number } }>; links: Array<{ id: string }> };
    expect(projected.nodes.filter(node => node.id === anchor)).toHaveLength(1);
    expect(projected.nodes.some(node => node.id === 'agentgraph:project:learner' || node.id === 'agentgraph:project:team')).toBe(false);
    expect(projected.nodes.find(node => node.id === anchor)?.layout_anchor?.radius).toBeCloseTo(6.6);
    expect(projected.nodes.find(node => node.id === 'agentgraph:project:bus')?.layout_anchor)
      .toMatchObject({ x: 0, y: 0, radius: 33, collisionRadius: 51 });
    expect(document.querySelector('.magnetic-graph-core')?.getAttribute('data-coordinating')).toBe('false');
    expect(document.querySelector('.magnetic-graph-core')?.textContent).toBe('');
    expect(document.querySelector('.magnetic-graph-core')?.hasAttribute('title')).toBe(false);
    const home = document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Worker"]')!;
    expect(home.style.width).toBe('22px');
    expect(projected.links.some(link => link.id.includes('membership'))).toBe(false);
    expect(projected.links.some(link => link.id === 'thinkgraph:edge')).toBe(true);
    await act(async () => { release(Response.json({ columns: [{ tasks: [mission, worker] }] })); });
    await waitFor(() => expect(document.querySelector('[aria-label="Open Worker task activity"]')?.hasAttribute('aria-hidden')).toBe(false));
    const avatar = document.querySelector<HTMLButtonElement>('[aria-label="Open Worker task activity"]')!;
    expect(avatar.getAttribute('data-working')).toBe('true');
    expect(avatar.style.width).toBe(home.style.width);
    expect(avatar.style.height).toBe(home.style.height);
    expect(document.querySelector('.magnetic-graph-core')?.getAttribute('data-coordinating')).toBe('true');
    expect(renderer.setScene).toHaveBeenCalledTimes(geometryUpdates);
    fireEvent.click(home);
    expect(renderer.setScene.mock.lastCall?.[0].links.some(link => link.layer === 'membership')).toBe(false);
    expect(screen.getByRole('region', { name: 'Worker details' })).toBeTruthy();
    await screen.findByText('No published Works.');
    fireEvent.click(document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Magnetic"]')!);
    expect(screen.getByRole('region', { name: 'Magnetic details' })).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Works' })).toBeNull();
    expect(screen.getByRole('tab', { name: 'Assignment' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByText('Supporting records')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Activity' }));
    expect(screen.getByRole('tabpanel', { name: 'Activity' })).toBeTruthy();
    expect(screen.getByRole('list', { name: 'Mission roster' })).toBeTruthy();
    expect(screen.getByRole('list', { name: 'Worker tasks' })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Activity' }), { key: 'ArrowRight' });
    expect(screen.getByRole('tabpanel', { name: 'Assignment' })).toBeTruthy();
  } finally { fetchMock.mockRestore(); }
});

it('gives repeated contributions more wire weight with an upper bound', () => {
  expect(galaxyRelationshipWidth(2)).toBeGreaterThan(galaxyRelationshipWidth(1));
  expect(galaxyRelationshipWidth(4)).toBeGreaterThan(galaxyRelationshipWidth(2));
  expect(galaxyRelationshipWidth(100)).toBe(3.3);
});

it('spaces mixed contribution sizes around Magnetic without collisions or a uniform ring', () => {
  const workers = ['Quant', 'Analyst', 'Trader', 'Designer', 'Hedger', 'WorldView']
    .map((id, index) => ({ id, diameter: 22 + index * 4 }));
  const anchors = magneticLayoutAnchors('Magnetic', workers);
  expect(anchors).toEqual(magneticLayoutAnchors('Magnetic', workers));
  const homes = [...anchors.values()];
  expect(new Set(homes.slice(1).map(home => Math.round(Math.hypot(home.x, home.y)))).size).toBeGreaterThan(2);
  homes.forEach((home, index) => {
    for (const other of homes.slice(0, index)) {
      expect(Math.hypot(home.x - other.x, home.y - other.y)).toBeGreaterThan(home.radius + other.radius);
    }
  });
});

it('tightens a mission orbit without increasing the worker body', () => {
  const worker = { id: 'Analyst', diameter: 26 };
  const outer = magneticLayoutAnchors('Magnetic', [worker]).get(worker.id)!;
  const inner = magneticLayoutAnchors('Magnetic', [{ ...worker, relevance: 1 }]).get(worker.id)!;
  expect(inner.radius).toBe(outer.radius);
  expect(Math.hypot(outer.x, outer.y) - Math.hypot(inner.x, inner.y)).toBeCloseTo(23);
});

it('places a worker between verified subjects and leaves an unproven home near Magnetic', () => {
  const orbits = magneticLayoutAnchors('Magnetic', [{ id: 'Analyst', diameter: 26 }, { id: 'New', diameter: 22 }]);
  const positions = [{ id: 'a', x: 110, y: 50, radius: 5 }, { id: 'b', x: 170, y: 50, radius: 5 }];
  const wires = [{ from: 'Analyst', to: 'a', kind: 'contribution' as const, contributionCount: 2 },
    { from: 'Analyst', to: 'b', kind: 'contribution' as const, contributionCount: 2 },
    { from: 'New', to: 'a', kind: 'contribution' as const, contributionCount: 1 }];
  const homes = magneticKnowledgeHomes('Magnetic', orbits, positions, wires, new Map());
  expect(homes.get('Analyst')).toEqual({ x: 140, y: 50 });
  expect(homes.has('New')).toBe(false);
  expect(magneticKnowledgeHomes('Magnetic', orbits, positions, wires, homes)).toEqual(homes);
});

it('bends a center-crossing wire and leaves other relationships in their existing arrangement', () => {
  const center = { x: 0, y: 0, radius: 30 };
  const left = { x: -80, y: 0 }, right = { x: 80, y: 0 };
  const bend = magneticWireCurvature(left, right, center)!;
  expect(Math.abs(bend) * 160 / 2).toBeCloseTo(center.radius);
  expect(magneticWireCurvature(right, left, center)).toBe(-bend);
  expect(magneticWireCurvature({ ...left, y: 40 }, { ...right, y: 40 }, center)).toBeUndefined();
});

it('sizes agents with the requested mass, a visible floor and a bounded maximum', () => {
  expect(agentContributionDiameter(0, 0, 0, 0, 0)).toBe(22);
  expect(agentContributionDiameter(2, 1, 1, 2, 2)).toBe(30);
  expect(agentContributionDiameter(500, 400, 200, 100, 20)).toBe(42);
  expect(agentContributionDiameter(0, 0, 0, 0, 0, true)).toBe(22);
  expect(agentContributionDiameter(2, 1, 1, 2, 2, true)).toBe(32);
  expect(agentContributionDiameter(500, 400, 200, 100, 20, true)).toBe(62);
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

it('hands spatial selection the exact displayed edge and clears it on background click', () => {
  const { create, renderer } = mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} />);
  const [, , events] = create.mock.calls[0];
  expect(screen.getByLabelText('3D project graph').tabIndex).toBe(0);
  act(() => events.edge('thinkgraph:edge'));
  expect(renderer.updateFocus).toHaveBeenLastCalledWith(expect.objectContaining({ node: null, edge: 'thinkgraph:edge' }));
  expect(screen.getByTestId('thinkgraph-edge-inspector').getAttribute('data-provider-id')).toBe('edge');
  expect(screen.getByRole('complementary', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Close drawer' }));
  expect(screen.getByRole('button', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Open graph settings' })).toBeNull();
  act(() => events.selectNode('thinkgraph:a'));
  expect(renderer.updateFocus).toHaveBeenLastCalledWith(expect.objectContaining({ node: 'thinkgraph:a', edge: null }));
  expect(screen.queryByRole('complementary', { name: 'A' })).toBeNull();
  act(() => events.node('thinkgraph:a'));
  expect(screen.getByRole('complementary', { name: 'A' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  act(() => events.clear());
  expect(renderer.updateFocus).toHaveBeenLastCalledWith(expect.objectContaining({ node: null, edge: null }));
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  expect(screen.getByRole('combobox', { name: 'Layout' })).toBeTruthy();
});
