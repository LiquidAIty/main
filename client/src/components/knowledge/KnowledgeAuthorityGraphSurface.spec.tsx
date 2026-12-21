// @vitest-environment jsdom
// Entity: Project Knowledge Graph
// Relationship: Verifies complete chronological 3D scene capture, opt-in Code loading, and exact visual edge selection without changing 2D.
// Entity: CodeGraph
// Relationship: Checks painted layer controls, Code status isolation, File navigation and restoration of the source Inspector.
// Entity: Magnetic Tasks
// Relationship: Verifies independent planet homes, selection-only contributions, saved membership and live reads scoped to the executing worker turn.

import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { JoinedKnowledgeGraphSurface } from './KnowledgeAuthorityGraphSurface';
import { ReferenceContext } from '../builder/ProjectReferences';
import { agentContributionDiameter, magneticLayoutAnchors, magneticWireCurvature } from './MagneticGraphActivity';
import { emptyCodeGraphProjection } from './codeGraphProjection';
import type { GraphProjectionV1 } from './knowledgeGraphProjection';

const depthViewSpy = vi.hoisted(() => vi.fn());
vi.mock('../../vendor/engraphis/vendor/d3.min.js', () => ({}));
vi.mock('../../vendor/engraphis/vendor/force-graph.min.js', () => ({}));
vi.mock('../../vendor/engraphis/engraphis-graph.js', () => ({}));
vi.mock('./KnowledgeGraphDepthView', () => ({ default: (props: unknown) => { depthViewSpy(props); return null; } }));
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
  const setData = vi.fn();
  const renderer = {
    setCollapse: vi.fn(), setPreset: vi.fn(() => ({})), setSettings: vi.fn(), setStyle: vi.fn(),
    setThemeColors: vi.fn(), setData, setHighlight: vi.fn(), setKnowledgePresentation: vi.fn(),
    nodeWeights: vi.fn(() => ({})), resume: vi.fn(), pause: vi.fn(), destroy: vi.fn(),
    captureView: vi.fn(() => ({ positions: [], center: { x: 0, y: 0 }, zoom: 1 })),
    captureDepthScene: vi.fn(() => {
      const data = setData.mock.lastCall?.[0] as { nodes?: unknown[]; links?: unknown[] } | undefined;
      return { nodes: data?.nodes || [], links: data?.links || [] };
    }),
  };
  const create = vi.fn((_host, _options: Parameters<typeof window.EngraphisGraph.create>[1]) => renderer);
  vi.stubGlobal('EngraphisGraph', { create, PRESETS: { constellation: { link: 16, repel: 34, size: 5 } } });
  return { renderer, create };
}

afterEach(() => { cleanup(); depthViewSpy.mockClear(); vi.unstubAllGlobals(); });

it('sends every enabled Entity into a chronological 3D funnel without requiring Magnetic', async () => {
  const { renderer } = mountGraph();
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 0));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => window.clearTimeout(id));
  const nodes = Array.from({ length: 140 }, (_, index) => ({ id: `node-${index}`, label: `Node ${index}`,
    properties: { supportingRecords: [{ id: `think-${index}`, authority: 'thinkgraph',
      acquiredAt: Date.parse('2026-11-29T12:00:00Z') - index * 86_400_000 }] } }));
  render(<JoinedKnowledgeGraphSurface projections={{
    thinkgraph: { ...thinkgraph, nodes, edges: [] }, knowgraph,
  }} />);
  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  await waitFor(() => expect(depthViewSpy).toHaveBeenCalled());
  const scene = (depthViewSpy.mock.lastCall?.[0] as { scene: { nodes: unknown[];
    knowledgeDepth?: ReadonlyMap<string, number>; sharedPlane?: boolean } }).scene;
  expect(scene.nodes).toHaveLength(140);
  expect(scene.knowledgeDepth?.size).toBe(140);
  expect(scene.sharedPlane).toBeUndefined();
  expect(renderer.setData.mock.lastCall?.[0].nodes).toHaveLength(140);
});

it('hides and restores 3D agent homes without removing the knowledge scene', async () => {
  mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{thinkgraph,knowgraph}} agents={{
    cards:[{cardId:'bus',profile:'magnetic',title:'Magnetic',hasTaskHistory:false}],
    magneticCardId:'bus',blueWorkers:[],cardTitlesByProfile:{magnetic:'Magnetic'},
  }}/>);
  fireEvent.click(screen.getByRole('button',{name:'3D'}));
  fireEvent.click(screen.getByRole('button',{name:'Open graph settings'}));
  const toggle=screen.getByRole('checkbox',{name:'Agents'});
  await waitFor(()=>expect(depthViewSpy.mock.lastCall?.[0].activityHomes).toHaveLength(1));
  fireEvent.click(toggle);
  expect(depthViewSpy.mock.lastCall?.[0].activityHomes).toHaveLength(0);
  expect(document.querySelector('.magnetic-graph-core')).toBeNull();
  expect(depthViewSpy.mock.lastCall?.[0].scene.nodes).toHaveLength(2);
  fireEvent.click(toggle);
  expect(depthViewSpy.mock.lastCall?.[0].activityHomes).toHaveLength(1);
});

it('keeps independent Code features and the Entity shortcut across 2D and 3D', async () => {
  const { renderer } = mountGraph();
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 0));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => window.clearTimeout(id));
  const projection = { ...codeGraph.projection, nodes: [
    { id: 'shared-code', label: 'A', properties: { recordKind: 'feature', featureName: 'A' } },
    { id: 'code-only', label: 'Code only', properties: { recordKind: 'feature', featureName: 'Code only' } },
  ] };
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} codeGraph={{
    ...codeGraph, projection, visible: true, status: 'ready',
    selectedCategoryIds: ['shared-code', 'code-only'],
  }} />);
  const nodes = () => renderer.setData.mock.lastCall?.[0].nodes as Array<{
    id: string; material_code_present?: boolean; authority?: string;
  }>;
  await waitFor(() => expect(nodes()).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: 'thinkgraph:a', material_code_present: true }),
    expect.objectContaining({ id: 'codegraph:code-only' }),
  ])));
  expect(nodes().some(node => node.id === 'codegraph:shared-code')).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  await waitFor(() => {
    const scene = depthViewSpy.mock.lastCall?.[0].scene;
    expect(scene?.nodes.some((node: { id: string }) => node.id === 'thinkgraph:a')).toBe(true);
    expect(scene?.nodes).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: 'thinkgraph:a', material_code_present: true }),
      expect.objectContaining({ id: 'codegraph:code-only' }),
    ]));
    expect(scene?.nodes.some((node: {id:string}) => node.id === 'codegraph:shared-code')).toBe(true);
  });

  fireEvent.click(screen.getByRole('button', { name: '2D' }));
  await waitFor(() => expect(nodes().some(node => node.id === 'codegraph:code-only')).toBe(true));
});

it('highlights on hover without opening or replacing the Inspector and opens on one click', async () => {
  mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} />);
  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  await waitFor(() => expect(depthViewSpy).toHaveBeenCalled());
  const canvas = document.createElement('canvas');
  document.querySelector('.knowledge-authority-canvas')!.appendChild(canvas);
  const pick = (id?: string, details = false) => {
    const view = depthViewSpy.mock.lastCall![0];
    act(() => id ? view.onNode(id, details) : view.onClear());
    fireEvent.click(canvas);
  };
  for (const id of ['a', 'b']) {
    pick('thinkgraph:' + id);
    expect(depthViewSpy.mock.lastCall![0].selectedId).toBe('thinkgraph:' + id);
    if (id === 'a') expect(screen.queryByRole('button', {name: 'Move panel'})).toBeNull();
    else expect(screen.getByTestId('thinkgraph-node-inspector').getAttribute('data-provider-id')).toBe('a');
    pick('thinkgraph:' + id, true);
    expect(screen.getByTestId('thinkgraph-node-inspector').getAttribute('data-provider-id')).toBe(id);
    expect(screen.getByRole('button', {name: 'Move panel'})).toBeTruthy();
  }
  pick();
  expect(screen.queryByRole('button', {name:'Move panel'})).toBeNull();
});

it('opens an exact relationship reference in the existing graph edge Inspector', async () => {
  mountGraph();
  const relationship = '854db2d1-d01d-5d89-96b4-23adc6656701';
  const source = { ...thinkgraph, nodes: [
    { id: 'drive', label: 'Opening drive', canonicalName: 'Opening drive', projectId: 'project' },
    { id: 'spy', label: 'SPY', canonicalName: 'SPY', projectId: 'project' },
  ], edges: [{ id: relationship, source: 'drive', target: 'spy', predicate: 'SUPPORTS' }],
  canonicalEntityDirectory: { schemaVersion: 'graph-entity-directory' as const, projectId: 'project', complete: true as const,
    counts: { engraphis: 2, graphiti: 0, total: 2 }, revisions: { engraphis: 'think-r1', graphiti: 'know-r1' },
    entities: [
      { authority: 'thinkgraph' as const, canonicalName: 'Opening drive', engraphisEntityId: 'drive' },
      { authority: 'thinkgraph' as const, canonicalName: 'SPY', engraphisEntityId: 'spy' },
    ], sha256: 'a'.repeat(64), bytes: 512, estimatedTokens: 128, readDurationMs: 1 } };
  function ReferencedSurface() {
    const [active, setActive] = useState<any>({ id: relationship, title: relationship, kind: 'relationship' });
    return <ReferenceContext.Provider value={{ active, tasks: [], setTasks: vi.fn(), lookup: vi.fn(),
      resolveEntity: vi.fn(() => null), focusEntity: vi.fn(() => false), open: setActive }}>
      <JoinedKnowledgeGraphSurface projections={{ thinkgraph: source, knowgraph }}
        statuses={{ thinkgraph: 'ready', knowgraph: 'ready' }} />
    </ReferenceContext.Provider>;
  }
  render(<ReferencedSurface />);
  await waitFor(() => expect(screen.getByTestId('thinkgraph-edge-inspector').getAttribute('data-provider-id')).toBe(relationship));
});

it('preserves individual Engraphis relationship widths in the 3D scene', async () => {
  const { renderer } = mountGraph();
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 0));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => window.clearTimeout(id));
  const links = [
    { id: 'thinkgraph:strong', source: 'thinkgraph:a', target: 'thinkgraph:b', predicate: 'SUPPORTS', visual_width: 2.75 },
    { id: 'thinkgraph:weak', source: 'thinkgraph:b', target: 'thinkgraph:a', predicate: 'RELATES', visual_width: 0.65 },
  ];
  renderer.captureDepthScene.mockReturnValue({ nodes: [], links });
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} />);
  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  await waitFor(() => expect(depthViewSpy).toHaveBeenCalled());
  expect(depthViewSpy.mock.lastCall?.[0].scene.links).toMatchObject(links);
});

it('shows the latest worker contributions at rest and isolates all its subjects on hover', async () => {
  const { create } = mountGraph();
  const turn = { card: 'worker', session: 'session' };
  let latestTurn = 'latest';
  vi.stubGlobal('fetch', async (input: string) => String(input).includes('view=activity') ? Response.json({
    projectId: 'project', latest: [{ ...turn, turn: latestTurn, outcome: 'completed' }], activeSessions: [],
    workSubjects: [{ ...turn, turn: 'older', authority: 'thinkgraph', entity: 'a' },
      { ...turn, turn: 'latest', authority: 'thinkgraph', entity: 'b' }], knowledge: [], codeFiles: [],
  }) : Response.json({ projectId: 'project', works: [], reports: [], thinks: [] }));
  const graph = (activityRevision: number, working = false) => <JoinedKnowledgeGraphSurface
    projections={{ thinkgraph, knowgraph }} activityRevision={activityRevision} agents={{
      cards: [{ cardId: 'bus', profile: 'magnetic', title: 'Magnetic', hasTaskHistory: false },
        { cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false, runtimeKnown: true, working, executingSessions: working ? ['session'] : [] }],
      magneticCardId: 'bus', blueWorkers: ['worker'], cardTitlesByProfile: { worker: 'Worker' },
    }} />;
  const { rerender } = render(graph(0));
  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  await waitFor(() => expect(document.querySelector('button[aria-label="Inspect Worker"]')).toBeTruthy());
  expect(await screen.findByRole('button', { name: 'Worker contribution to B' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Worker contribution to A' })).toBeNull();
  const worker = document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Worker"]')!;
  fireEvent.pointerEnter(worker);
  expect(screen.queryByRole('region', { name: 'Worker details' })).toBeNull();
  expect(depthViewSpy.mock.lastCall![0].selectedId).toBe('agentgraph:project:worker');
  expect(screen.queryByRole('button', { name: 'Worker contribution to A' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Worker contribution to B' })).toBeTruthy();
  fireEvent.pointerLeave(worker);
  expect(depthViewSpy.mock.lastCall![0].selectedId).toBeNull();
  expect(await screen.findByRole('button', { name: 'Worker contribution to B' })).toBeTruthy();
  fireEvent.click(worker);
  expect(depthViewSpy.mock.lastCall![0].selectedId).toBeNull();
  expect(screen.getByRole('region', { name: 'Worker details' })).toBeTruthy();
  act(() => create.mock.lastCall![1].onBackgroundClick());
  expect(screen.queryByRole('button', { name: 'Worker contribution to A' })).toBeNull();
  expect(await screen.findByRole('button', { name: 'Worker contribution to B' })).toBeTruthy();
  rerender(graph(0, true));
  expect(screen.queryByRole('button', { name: 'Worker contribution to B' })).toBeNull();
  latestTurn = 'no-contributions';
  rerender(graph(1));
  await waitFor(() => expect(screen.queryByRole('button', { name: /Worker contribution to/ })).toBeNull());
});

it('separates the saved roster from reads that match the running session, turn and provider', async () => {
  mountGraph();
  const turn = { card: 'worker', session: 'session', turn: 'running' };
  const read = { ...turn, authority: 'thinkgraph', record: 'record-a' };
  vi.stubGlobal('fetch', async (input: string) => String(input).includes('view=activity') ? Response.json({
    projectId: 'project', latest: [], activeSessions: [turn], workSubjects: [], knowledge: [], codeFiles: [],
    activeReads: [read, read, { ...read, record: 'record-b', turn: 'old' },
      { ...read, record: 'record-b', authority: 'knowgraph' }, { ...read, record: 'record-b', session: 'elsewhere' }],
  }) : Response.json({ projectId: 'project', works: [], reports: [], thinks: [] }));
  const projections = { thinkgraph: { ...thinkgraph, nodes: thinkgraph.nodes.map(node => ({
    ...node, properties: { supportingRecordIds: [`record-${node.id}`] },
  })) }, knowgraph };
  const graph = (running: boolean) => <JoinedKnowledgeGraphSurface projections={projections} agents={{
    cards: [{ cardId: 'bus', profile: 'magnetic', title: 'Magnetic', hasTaskHistory: false },
      { cardId: 'worker', profile: 'worker', title: 'Worker', hasTaskHistory: false,
        executingSessions: running ? ['session'] : [] }],
    magneticCardId: 'bus', blueWorkers: ['worker'], cardTitlesByProfile: { worker: 'Worker' },
  }} />;
  const { rerender } = render(graph(true));
  fireEvent.click(screen.getByRole('button', { name: '3D' }));
  expect(await screen.findByRole('button', { name: 'Worker retrieved evidence from A' })).toBeTruthy();
  expect(document.querySelectorAll('[data-relationship="consumption"]')).toHaveLength(1);
  expect(document.querySelector('[data-relationship="contribution"]')).toBeNull();
  rerender(graph(false));
  expect(document.querySelector('[data-relationship="consumption"]')).toBeNull();
  fireEvent.click(document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Magnetic"]')!);
  expect(screen.queryByRole('button', { name: 'Magnetic team member · Worker' })).toBeNull();
  expect(document.querySelector('[data-relationship="coordination"]')).toBeNull();
});

it('opens the normal shared Entity Inspector from a canonical word link in a Card Work', async () => {
  const { create, renderer } = mountGraph();
  const subject = { label: 'Rocket Lab', canonicalName: 'Rocket Lab', projectId: 'project' };
  const runId = `hermes-delivery:${'a'.repeat(64)}`;
  const original = 'Worker reviewed the retained Rocket Lab evidence.';
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).includes('runId=')
    ? Response.json({ projectId: 'project', cardId: 'worker', runId, content: original, resultKind: 'result' }) : Response.json({
    projectId: 'project', cardId: 'worker', reports: [], thinks: [],
    works: [{ record_id: 'report', record_kind: 'research_report', content: 'Updated evidence for Rocket Lab.', source_references: [] }],
  }));
  try {
    render(<JoinedKnowledgeGraphSurface projections={{
      thinkgraph: { ...thinkgraph, edges: [], nodes: [{ ...subject, id: 'think-rocket', properties: {
        contributorCardIds: ['worker'], contributionRefs: [{ cardId: 'worker', thinkId: 'think-one', runId },
          { cardId: 'worker', thinkId: 'think-one', runId }],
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
    const [, events] = create.mock.calls[0];
    fireEvent.click(screen.getByRole('button', { name: '3D' }));
    const geometryUpdates = renderer.setData.mock.calls.length;
    act(() => events.onNodeDoubleClick!({ id: 'agentgraph:project:worker' }));
    expect(document.querySelectorAll('.graph-agent-contribution')).toHaveLength(0);
    fireEvent.click(await screen.findByRole('button', { name: 'Updated evidence for Rocket Lab.' }));
    fireEvent.click(screen.getByRole('button', { name: 'Open Rocket Lab in graph' }));
    expect(screen.getByRole('complementary', { name: 'Rocket Lab' })).toBeTruthy();
    expect(document.querySelectorAll('.graph-agent-contribution')).toHaveLength(0);
    fireEvent.click(await screen.findByRole('button', { name: original }));
    await screen.findByRole('heading', { name: original });
    const workerLink = screen.getByRole('button', { name: 'Open Worker in graph' });
    expect(workerLink.parentElement?.textContent).toBe(original);
    fireEvent.click(workerLink);
    expect(screen.getByRole('complementary', { name: 'Worker' })).toBeTruthy();
    expect(renderer.setData).toHaveBeenCalledTimes(geometryUpdates);
  } finally { fetchMock.mockRestore(); }
});

it('keeps Magnetic out of the 2D scene and one selectable home in 3D when the exact blue worker starts', async () => {
  const { renderer, create } = mountGraph();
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
    const scene2D = renderer.setData.mock.lastCall?.[0] as { nodes: Array<{ id: string; layout_anchor?: unknown }>; links: Array<{ id: string }> };
    expect(scene2D.nodes.map(node => node.id)).toEqual(['thinkgraph:a', 'thinkgraph:b']);
    expect(scene2D.nodes.some(node => node.layout_anchor)).toBe(false);
    expect(scene2D.links.map(link => link.id)).toEqual(['thinkgraph:edge']);
    expect(document.querySelector('.magnetic-graph-core')).toBeNull();
    expect(create.mock.lastCall?.[1].originalLabelPlacement?.()).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
    fireEvent.click(screen.getByRole('button', { name: 'Inspect Magnetic' }));
    expect(screen.getByRole('region', { name: 'Magnetic details' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '3D' }));
    expect(create.mock.lastCall?.[1].originalLabelPlacement?.()).toBe(false);
    expect(screen.queryByRole('region', { name: 'Magnetic details' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Graph Inspector' }));
    expect(screen.getByRole('region', { name: 'Magnetic details' })).toBeTruthy();
    act(() => create.mock.lastCall?.[1].onBackgroundClick());
    const geometryUpdates = renderer.setData.mock.calls.length;
    const projected = renderer.setData.mock.lastCall?.[0] as { nodes: Array<{ id: string; layout_anchor?: { x: number; y: number; radius: number } }>; links: Array<{ id: string }> };
    expect(projected.nodes.map(node => node.id)).toEqual(['thinkgraph:a', 'thinkgraph:b']);
    expect(projected.nodes.some(node => node.layout_anchor)).toBe(false);
    await waitFor(() => expect(depthViewSpy).toHaveBeenCalled());
    const view = depthViewSpy.mock.lastCall![0];
    expect(view.scene.nodes.map((node: { id: string }) => node.id)).toEqual(['thinkgraph:a', 'thinkgraph:b']);
    expect(view.activityHomes).toEqual([
      expect.objectContaining({ id: 'agentgraph:project:bus', anchor: expect.objectContaining({ x: 0, y: 0, radius: 44 }) }),
      expect.objectContaining({ id: anchor, anchor: expect.objectContaining({ radius: expect.closeTo(6.6) }) }),
    ]);
    expect(document.querySelector('.magnetic-graph-core')?.getAttribute('data-coordinating')).toBe('false');
    expect(document.querySelector('.magnetic-graph-core')?.textContent).toBe('');
    expect(document.querySelector('.magnetic-graph-core')?.hasAttribute('title')).toBe(false);
    const home = document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Worker"]')!;
    expect(document.querySelector('.magnetic-graph-activity svg')).toBeNull();
    expect(home.getAttribute('aria-label')).toBe('Inspect Worker');
    expect(document.querySelectorAll('.graph-agent-contribution[data-kind="membership"]')).toHaveLength(0);
    expect(projected.links.some(link => link.id === 'thinkgraph:edge')).toBe(true);
    await act(async () => { release(Response.json({ columns: [{ tasks: [mission, worker] }] })); });
    await waitFor(() => expect(home.getAttribute('data-working')).toBe('true'));
    expect(document.querySelectorAll('.magnetic-graph-worker')).toHaveLength(1);
    expect(document.querySelectorAll('.magnetic-accretion')).toHaveLength(0);
    expect(document.querySelector('.magnetic-graph-core')?.getAttribute('data-coordinating')).toBe('true');
    expect(renderer.setData).toHaveBeenCalledTimes(geometryUpdates);
    fireEvent.click(home);
    expect(document.querySelectorAll('.graph-agent-contribution')).toHaveLength(0);
    expect(depthViewSpy.mock.lastCall![0].scene).toBe(view.scene);
    expect(depthViewSpy.mock.lastCall![0].selectedId).toBeNull();
    expect(screen.getByRole('region', { name: 'Worker details' })).toBeTruthy();
    fireEvent.keyDown(home, { key: 'Enter', shiftKey: true });
    expect(screen.getByRole('region', { name: 'Worker details' })).toBeTruthy();
    await screen.findByText('No published Works.');
    fireEvent.click(screen.getByRole('tab', {name:'Tasks'}));
    expect(screen.getByRole('tabpanel', {name:'Tasks'}).textContent).toContain('worker-task');
    fireEvent.click(screen.getByRole('tab', {name:'Works'}));
    const magnetic = document.querySelector<HTMLButtonElement>('button[aria-label="Inspect Magnetic"]')!;
    fireEvent.click(magnetic);
    expect(screen.getByRole('region', { name: 'Magnetic details' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Magnetic assignments to Worker · 1' })).toBeTruthy();
    fireEvent.doubleClick(magnetic);
    expect(screen.getByRole('region', { name: 'Magnetic details' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Magnetic assignments to Worker · 1' })
      .getAttribute('data-relationship')).toBe('coordination');
    expect(screen.queryByRole('button', { name: /Magnetic contribution/ })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Works' })).toBeNull();
    expect(screen.getByRole('tab', { name: 'Missions' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByText('Supporting records')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Tasks' }));
    expect(screen.getByRole('tabpanel', { name: 'Tasks' })).toBeTruthy();
    expect(screen.queryByRole('list', { name: 'Mission roster' })).toBeNull();
    expect(screen.getByRole('list', { name: 'Worker tasks' })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Tasks' }), { key: 'ArrowRight' });
    expect(screen.getByRole('tabpanel', { name: 'Missions' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '2D' }));
    expect(renderer.setData.mock.lastCall?.[0]).toEqual(scene2D);
    expect(document.querySelector('.magnetic-graph-core')).toBeNull();
  } finally { fetchMock.mockRestore(); }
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
  expect(toggle.querySelector('canvas.code-sphere')?.getAttribute('aria-hidden')).toBe('true');
  for (const label of ['Think', 'Know', 'Code']) {
    const swatch = screen.getByRole('switch', { name: label + ' layer' }).querySelector('canvas');
    expect(swatch?.dataset.sphere).toBe(label.toLowerCase() + 'graph');
    expect(swatch?.getAttribute('aria-hidden')).toBe('true');
  }
  expect(toggle.getAttribute('aria-checked')).toBe('false');
  expect(toggle.textContent).toContain('Not loaded');
  await act(async () => { fireEvent.click(toggle); });
  expect(open).toHaveBeenCalledTimes(1);
  expect(configure).not.toHaveBeenCalled();
  fireEvent.click(toggle);
  await waitFor(() => expect(configure).toHaveBeenCalledWith({ visible: true }));
});

it('keeps unselected metadata issues in Code settings without labelling the galaxy stale', () => {
  mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }}
    statuses={{ thinkgraph: 'ready', knowgraph: 'ready' }}
    codeGraph={{ ...codeGraph, visible: true, status: 'ready', freshness: 'partial', index: {
      generation: '2026-12-13T08:07:59Z', paths: [{
        path: 'client/unrelated.ts', state: 'not_tracked', freshness: 'not_tracked', status: 'no_recorded_issue',
      }],
    } }} />);
  expect(screen.queryByTestId('knowledge-authority-warning')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  fireEvent.click(screen.getByRole('button', { name: 'Code settings' }));
  expect(screen.getByTestId('codegraph-scope').textContent).toContain('partially indexed');
  expect(screen.getByText(/client\/unrelated\.ts/)).toBeTruthy();
});

it('keeps provider failures and a shared connection interruption distinct from an incomplete file index', () => {
  mountGraph();
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }}
    statuses={{ thinkgraph: 'ready', knowgraph: 'error' }}
    errors={{ stream: 'Live updates disconnected. Reconnecting.', knowgraph: 'read failed' }}
    codeGraph={{ ...codeGraph, visible: true, status: 'ready', freshness: 'stale', warning: 'codegraph_file_not_indexed' }} />);
  const banner = screen.getByTestId('knowledge-authority-warning');
  expect(banner.textContent).toContain('Code · incomplete');
  expect(banner.textContent).toContain('codegraph_file_not_indexed');
  expect(banner.textContent).toContain('Know · unavailable');
  expect(banner.textContent).toContain('Reconnecting');
  expect(banner.textContent).not.toContain('Think');
  expect(banner.hasAttribute('open')).toBe(false);
  expect(screen.queryByText(/Graph failed/)).toBeNull();
});

it.each(['thinkgraph', 'knowgraph'] as const)('follows directed %s relationships and returns to the original node', provider => {
  const { create, renderer } = mountGraph();
  const data = provider === 'thinkgraph' ? { thinkgraph, knowgraph }
    : { thinkgraph: { ...thinkgraph, nodes: [], edges: [] }, knowgraph: { ...knowgraph, nodes: thinkgraph.nodes, edges: thinkgraph.edges } };
  render(<JoinedKnowledgeGraphSurface projections={data} />);
  const [, events] = create.mock.calls[0];
  act(() => events.onNodeClick({ id: provider + ':a' }));
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(provider + ':a', null);
  expect(screen.getByRole('button', { name: 'Move panel' })).toBeTruthy();
  act(() => events.onNodeDoubleClick!({ id: provider + ':a' }));
  fireEvent.click(screen.getByText('Relationships · 1'));
  fireEvent.click(screen.getByRole('button', { name: 'Inspect Outgoing SUPPORTS · B' }));
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, provider + ':edge');
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  expect(screen.getByTestId(provider + '-node-inspector').getAttribute('data-provider-id')).toBe('a');
  fireEvent.click(screen.getByText('Relationships · 1'));
  fireEvent.click(screen.getByRole('button', { name: 'B' }));
  expect(screen.getByTestId(provider + '-node-inspector').getAttribute('data-provider-id')).toBe('b');
  fireEvent.click(screen.getByText('Relationships · 1'));
  expect(screen.getByRole('button', { name: 'Inspect Incoming SUPPORTS · A' })).toBeTruthy();
});

it('opens file neighbors on the same graph and restores source even if the next read finishes late', async () => {
  const { create, renderer } = mountGraph();
  const projection = { ...codeGraph.projection, nodes: [
    { id: 'feature', label: 'A', properties: { recordKind: 'feature', featureName: 'A' } },
    { id: 'one', label: 'one.ts', properties: { recordKind: 'file', features: ['A'], filePath: 'one.ts' } },
    { id: 'two', label: 'two.ts', properties: { recordKind: 'file', features: [], filePath: 'two.ts' } },
  ], edges: [{ id: 'calls', source: 'two', target: 'one', predicate: 'CALLS', properties: { structuralAuthority: 'cbm' } }] };
  let finish!: () => void;
  const delayed = new Promise<void>(resolve => { finish = resolve; });
  const read = vi.fn(async (file: string) => {
    if (file === 'two.ts') await delayed;
    return { graphSystem: 'repository', sourceReference: file, recordKind: 'file', type: 'File', title: file,
      content: 'Source of ' + file, properties: { project: 'project', file, startLine: 1, endLine: 1 },
      provenance: {}, asOf: '2026-12-01', readOperation: 'repository-file', truncated: false } as const;
  });
  render(<JoinedKnowledgeGraphSurface projections={{ thinkgraph, knowgraph }} onReadCodeGraphSource={read}
    codeGraph={{ ...codeGraph, projection, selectedCategoryIds: ['feature'], visible: true, status: 'ready' }} />);
  const [, events] = create.mock.calls[0];
  act(() => events.onNodeDoubleClick!({ id: 'thinkgraph:a' }));
  fireEvent.click(screen.getByRole('tab', { name: 'Code' }));
  fireEvent.click(screen.getByRole('button', { name: 'View source one.ts' }));
  expect(await screen.findByText('Source of one.ts')).toBeTruthy();
  const scene = renderer.setData.mock.lastCall?.[0];
  expect(scene.nodes.map((n: { id: string }) => n.id).sort()).toEqual(['codegraph:one', 'codegraph:two', 'thinkgraph:a']);
  expect(scene.nodes.find((n: { id: string }) => n.id === 'codegraph:two').material_role).toBe('CODE_MATERIAL');
  act(() => events.onNodeDoubleClick!({ id: 'codegraph:two' }));
  expect(read).toHaveBeenLastCalledWith('two.ts');
  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  await act(async () => { finish(); await delayed; });
  expect(screen.getByText('Source of one.ts')).toBeTruthy();
  expect(screen.queryByText('Source of two.ts')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Project graph' }));
  expect(screen.getByRole('button', { name: 'View source one.ts' })).toBeTruthy();
  expect(screen.queryByRole('navigation', { name: 'Graph navigation' })).toBeNull();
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
  fireEvent.keyDown(screen.getByRole('complementary', { name: 'Graph Inspector' }), {key:'Escape'});
  expect(screen.getByRole('button', { name: 'Graph Inspector' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Open graph settings' })).toBeNull();
  act(() => events.onNodeClick({ id: 'thinkgraph:a' }));
  expect(screen.getByRole('complementary', { name: 'A' })).toBeTruthy();
  act(() => events.onNodeDoubleClick!({ id: 'thinkgraph:a' }));
  expect(screen.getByRole('complementary', { name: 'A' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Graph settings' })).toBeNull();
  act(() => events.onBackgroundClick());
  expect(renderer.setHighlight).toHaveBeenLastCalledWith(null, null);
  fireEvent.click(screen.getByRole('button', { name: 'Open graph settings' }));
  expect(screen.getByRole('combobox', { name: 'Layout' })).toBeTruthy();
});
