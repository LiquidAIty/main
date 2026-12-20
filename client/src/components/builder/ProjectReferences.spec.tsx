// @vitest-environment jsdom
// Entity: Main Chat
// Relationship: Checks shared Markdown rendering, identifier disclosure and Project scope for saved Work references.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useContext } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { ProjectReferences, projectRecordReader, ReferenceContext } from './ProjectReferences';
import { createCanonicalEntityMatcher } from './canonicalEntityLinks';
import { renderChatMarkdown } from '../main/MainProjectChat';
import { applicationFetch } from '../../lib/applicationApi';
import type { GraphProjectionV1 } from '../knowledge/knowledgeGraphProjection';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
const get = vi.mocked(applicationFetch);
const id = '6a2bd5f5-78c1-4df1-8906-76c1c9f6acde';
const cards = [{ cardId: 'a', title: 'Research' }];
const reader = () => projectRecordReader('p', cards, new AbortController().signal, undefined, cards.map(card => card.cardId));
const counts = () => get.mockResolvedValueOnce(Response.json({ projectId: 'p', workCounts: { a: 1 } }));
function works(project = 'p') {
  get.mockResolvedValueOnce(Response.json({ projectId: 'p', cardId: 'a', works: [
    { record_id: id, project_id: project, deck_id: 'deck_builder', card_id: 'a', details: { title: 'Recorded title' }, content: 'Evidence' },
  ] }));
}
afterEach(() => { cleanup(); get.mockReset(); });
it('links a singular inline study ID only in an assistant answer and preserves a literal human ID', async () => {
  get.mockResolvedValueOnce(Response.json({ studies: [{ id, name: 'Recorded SPY study' }] }));
  const body = 'Study: `' + id + '`';
  const { container } = render(<ProjectReferences cards={cards} projectId="p" quantCard="a" showGraph={vi.fn()}>
    {renderChatMarkdown('Study: ' + id, 'user', null, undefined)}
    {renderChatMarkdown(body, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect((await screen.findByRole('link', { name: 'Recorded SPY study' })).getAttribute('href')).toContain('quantStudy=' + id);
  expect(container.textContent).toContain('Study: ' + id);
  expect(get).toHaveBeenCalledTimes(1);
});

it('opens the named study link returned by the saved backtest tool without printing its target', async () => {
  get.mockResolvedValueOnce(Response.json({ projectId: 'p', studies: [{ id, name: 'October SPY Turtle' }] }));
  const { container } = render(<ProjectReferences cards={cards} projectId="p" quantCard="a" showGraph={vi.fn()}>
    {renderChatMarkdown('[October SPY Turtle](study:' + id + ')', 'assistant', null, undefined)}
  </ProjectReferences>);
  const link = await screen.findByRole('link', {name: 'October SPY Turtle'});
  expect(link.getAttribute('href')).toBe('/agentbuilder?projectId=p&workspace=quant&quantView=optimization&quantStudy=' + id);
  expect(container.textContent).not.toContain(id);
});

it('reopens only an exact evidence reference and never links the fingerprint as a study ID', async () => {
  const fingerprint = 'c'.repeat(64);
  get.mockResolvedValueOnce(Response.json({ projectId: 'p',
    studies: [{ id, name: 'October SPY Turtle', evidenceReference: fingerprint }] }));
  render(<ProjectReferences cards={cards} projectId="p" quantCard="a" showGraph={vi.fn()}>
    {renderChatMarkdown('**References:** Study `' + id + '`; evidence `' + fingerprint + '`.', 'assistant', null, undefined)}
  </ProjectReferences>);
  const evidence = await screen.findByRole('link', {name: 'October SPY Turtle evidence'});
  expect(evidence.getAttribute('href')).toContain('quantStudy=' + id);
  expect(evidence.getAttribute('href')).not.toContain(fingerprint);
  expect(screen.getByRole('link', {name: 'October SPY Turtle'})).toBeTruthy();
  expect(get).toHaveBeenCalledTimes(1);
});

it('does not guess a study when two records share an evidence key', async () => {
  const evidenceReference = 'f'.repeat(64);
  get.mockResolvedValueOnce(Response.json({ studies: [{ id, name: 'First',evidenceReference },
    { id: 'other', name: 'Second', evidenceReference }] }));
  const lookup = projectRecordReader('p',cards,new AbortController().signal,'a');
  expect(await lookup(evidenceReference,'evidence')).toBe('Unresolved');
});

it('shares the Quant catalog across a list of exact study IDs and preserves the original chat tab', async () => {
  const other = '45000000-0000-4567-8000-000000000042';
  get.mockResolvedValueOnce(Response.json({ studies: [{ id, name: 'First study' }, { id: other, name: 'Second study' }] }));
  render(<ProjectReferences cards={cards} projectId="p" quantCard="a" showGraph={vi.fn()}>
    {renderChatMarkdown('Prior matched studies: ' + id + ', ' + other, 'assistant', null, undefined)}
  </ProjectReferences>);
  const link = await screen.findByRole('link', { name: 'Second study' });
  expect(link.getAttribute('target')).toBe('_blank');
  expect(link.getAttribute('href')).toBe('/agentbuilder?projectId=p&workspace=quant&quantView=optimization&quantStudy=' + other);
  expect(get).toHaveBeenCalledTimes(1);
  expect(JSON.parse(String(get.mock.calls[0][1]?.body))).toEqual({ projectId: 'p', deckId: 'deck_builder', cardId: 'a', action: 'catalog' });
});
it('keeps unknown task identifiers as ordinary text and code literals intact', () => {
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('Root `t_12345678` and Report t_12345678', 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.querySelector('code')?.textContent).toBe('t_12345678');
  expect(container.textContent).toContain('Report t_12345678');
  expect(screen.queryByRole('button')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('keeps unresolved mission identifiers as ordinary text without inventing a task target', () => {
  const { container } = render(<ProjectReferences cards={cards} projectId="p" magneticCardId="a" showGraph={vi.fn()}>
    {renderChatMarkdown('Report t_12345678', 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toBe('Report t_12345678');
  expect(screen.queryByRole('button')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('opens an existing loaded task reference', () => {
  const showGraph = vi.fn();
  const open = vi.fn();
  function ActiveReference() { return <output>{useContext(ReferenceContext)?.active?.kind}</output>; }
  render(<ReferenceContext.Provider value={{
    active: null, tasks: [{ id: 't_12345678', title: 'Saved mission', kind: 'mission' }],
    setTasks: vi.fn(), lookup: vi.fn(), resolveEntity: vi.fn(() => null), focusEntity: vi.fn(() => false), open,
  }}>
    {renderChatMarkdown('Report t_12345678', 'assistant', null, undefined)}
    <ActiveReference />
  </ReferenceContext.Provider>);
  expect(screen.getByRole('button', { name: 'Saved mission' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Saved mission' }));
  expect(open).toHaveBeenCalledWith(expect.objectContaining({ id: 't_12345678', kind: 'mission' }));
  expect(showGraph).not.toHaveBeenCalled();
});
it('keeps unresolved chat references as ordinary text', async () => {
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('Revision ' + id, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toContain('Revision ' + id);
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('keeps untyped UUID identifiers as ordinary text without trying another record authority', () => {
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('Unlabeled record ' + id, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toContain('Unlabeled record ' + id);
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.queryByRole('button')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('keeps publication and backtest destinations bound to their returned record', async () => {
  const lookup = projectRecordReader('p', cards, new AbortController().signal, 'a');
  get.mockResolvedValueOnce(Response.json({ layout: { frames: [{ id, name: 'Annual review' }] } }));
  expect(await lookup(id, 'publication')).toMatchObject({ title: 'Annual review', href: '/agentbuilder?projectId=p&workspace=home&publication=' + id });
  get.mockResolvedValueOnce(Response.json({ runs: [{ id, title: 'Annual run' }] }));
  expect(await lookup(id, 'backtest')).toMatchObject({ title: 'Annual run', href: '/agentbuilder?projectId=p&workspace=quant&backtest=' + id });
});
it('routes exact Know IDs through the existing canonical graph focus contract', () => {
  const knowId = '20fb9c7f-640d-588c-ad05-1fad808401c8';
  const entityId = '9bce4a10-cd20-4a74-9865-43372e6bbc55';
  const projectId = 'cc1deb71-d059-46b8-975d-e2473dacf132';
  const canonicalName = 'Opening drive';
  const directory = { schemaVersion: 'graph-entity-directory' as const, projectId, complete: true as const,
    counts: { engraphis: 0, graphiti: 1, total: 1 }, revisions: { engraphis: 'think-r1', graphiti: 'know-r1' },
    entities: [{ authority: 'knowgraph' as const, canonicalName, graphitiEntityId: entityId }],
    sha256: 'a'.repeat(64), bytes: 512, estimatedTokens: 128, readDurationMs: 1 };
  const thinkgraph: GraphProjectionV1 = { schemaVersion: 'thinkgraph.engraphis.v1', projectId,
    nodes: [], edges: [], canonicalEntityDirectory: directory };
  const knowgraph: GraphProjectionV1 = { schemaVersion: 'knowgraph.graphiti.v1', projectId, nodes: [{
    id: entityId, label: canonicalName, canonicalName, projectId,
    properties: { evidence: [{ graphitiEntityId: entityId, graphitiEpisodeId: knowId, title: 'SMB opening-drive gate, trigger and relative-volume threshold' }] },
  }], edges: [] };
  const entityMatcher = createCanonicalEntityMatcher({ thinkgraph, knowgraph });
  expect(entityMatcher).not.toBeNull();
  const target = entityMatcher!.segmentMessage('assistant', knowId)[0].target;
  expect(target).toBeDefined();
  const onEntityFocus = vi.fn();
  render(<ProjectReferences cards={cards} projectId={projectId} showGraph={vi.fn()} entityMatcher={entityMatcher}>
    {renderChatMarkdown('Know ' + knowId, 'assistant', entityMatcher, onEntityFocus)}
  </ProjectReferences>);
  fireEvent.click(screen.getByRole('button', { name: 'Open SMB opening-drive gate, trigger and relative-volume threshold in graph' }));
  expect(onEntityFocus).toHaveBeenCalledExactlyOnceWith(target);
  expect(get).not.toHaveBeenCalled();
});
it('reads a Know title from the authenticated KnowGraph record reader when it is not in the current projection', async () => {
  const knowId = '20fb9c7f-640d-588c-ad05-1fad808401c8';
  const projectId = 'cc1deb71-d059-46b8-975d-e2473dacf132';
  get.mockResolvedValueOnce(Response.json({ id: knowId, graphitiEpisodeId: knowId,
    ownerEntityId: '9bce4a10-cd20-4a74-9865-43372e6bbc55',
    title: 'SMB opening-drive gate, trigger and relative-volume threshold' }));
  const lookup = projectRecordReader(projectId, cards, new AbortController().signal);
  expect(await lookup(knowId, 'know')).toMatchObject({ id: knowId, kind: 'know',
    title: 'SMB opening-drive gate, trigger and relative-volume threshold' });
  expect(get.mock.calls[0][0]).toBe(`/api/knowgraph/record?projectId=${projectId}&knowId=${knowId}`);
});
it('uses a Markdown table column header to resolve Know IDs through KnowGraph', async () => {
  const knowId = '20fb9c7f-640d-588c-ad05-1fad808401c8';
  const projectId = 'cc1deb71-d059-46b8-975d-e2473dacf132';
  const title = 'SMB swing guide: aligned daily, hourly and intraday timeframes';
  get.mockResolvedValueOnce(Response.json({ id: knowId, graphitiEpisodeId: knowId,
    ownerEntityId: '9bce4a10-cd20-4a74-9865-43372e6bbc55', title }));
  const showGraph = vi.fn();
  function ActiveReference() { return <output>{useContext(ReferenceContext)?.active?.kind}</output>; }
  render(<ProjectReferences cards={cards} projectId={projectId} showGraph={showGraph}>
    {renderChatMarkdown(`| Know ID | Finding |\n| --- | --- |\n| ${knowId} | Timeframes align to the trade. |`, 'assistant', null, undefined)}
    <ActiveReference />
  </ProjectReferences>);
  const link = await screen.findByRole('button', { name: title });
  expect(get.mock.calls[0][0]).toBe(`/api/knowgraph/record?projectId=${projectId}&knowId=${knowId}`);
  expect(screen.queryByText(knowId)).toBeNull();
  fireEvent.click(link);
  expect(showGraph).toHaveBeenCalledOnce();
  expect(screen.getByText('know')).toBeTruthy();
});
it('keeps unknown relationship identifiers as ordinary text', () => {
  const relationship = '854db2d1-d01d-5d89-96b4-23adc6656701';
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('Relationship ' + relationship, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toContain('Relationship ' + relationship);
  expect(screen.queryByRole('button')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('keeps unknown relationship identifiers in tables as ordinary text', () => {
  const relationship = '854db2d1-d01d-5d89-96b4-23adc6656701';
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown(`| Relationship ID | Evidence |\n| --- | --- |\n| ${relationship} | AI trading workflow supports the screening research. |`, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toContain(relationship);
  expect(screen.queryByRole('button')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('keeps unknown UUIDs, hashes and identifier-like strings as ordinary text', () => {
  const hash = 'a'.repeat(64);
  const commit = 'b'.repeat(40);
  const mem = 'mem_ABCDEFGHIJKLMNOPQRST';
  const { container } = render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown(`Record ${id}, hash ${hash}, commit ${commit}, memory ${mem}`, 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(container.textContent).toContain(id);
  expect(container.textContent).toContain(hash);
  expect(container.textContent).toContain(commit);
  expect(container.textContent).toContain(mem);
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('shares authorized reads and opens the original Work from both prose and inline identifiers', async () => {
  counts(); works();
  const open = vi.fn();
  render(<ProjectReferences cards={cards} projectId="p" workerCardIds={cards.map(card => card.cardId)} showGraph={open}>
    {renderChatMarkdown('Work ' + id + ' and Work ' + id, 'assistant', null, undefined)}
  </ProjectReferences>);
  const buttons = await screen.findAllByRole('button', { name: 'Recorded title' });
  expect(buttons).toHaveLength(2);
  expect(buttons[0].getAttribute('title')).toBeNull();
  expect(screen.queryByText(id)).toBeNull();
  expect(get).toHaveBeenCalledTimes(2);
  fireEvent.click(buttons[0]);
  expect(open).toHaveBeenCalledOnce();
});
it('rejects mismatched ownership without releasing a title', async () => {
  counts(); works('other');
  expect(await reader()(id, 'work')).toBe('Access restricted');
});
it.each([[403,'Access restricted'],[404,'Not found'],[503,'Temporarily unavailable']] as const)(
  'distinguishes %s', async (status, expected) => {
    get.mockResolvedValueOnce(new Response(null, { status }));
    expect(await reader()(id, 'work')).toBe(expected);
  });
it.each(['assistant','user'])('renders escaped Markdown and nested emphasis for %s while preserving literal examples', role => {
  const text = '\\# Heading\n\\## Subheading\n\\_\\*\\*Bold\\*\\*\\_\n\n~~~py\n# literal **stars**\n~~~\n\n\u0060\\# code\u0060';
  const { container } = render(<>{renderChatMarkdown(text, role, null, undefined)}</>);
  expect(screen.getAllByRole('heading')).toHaveLength(2);
  expect(container.querySelector('em strong')?.textContent).toBe('Bold');
  expect(container.querySelector('pre code')?.textContent).toBe('# literal **stars**');
  expect(screen.getByText('\\# code').tagName).toBe('CODE');
});
it('re-renders an incomplete stream and never resolves URLs, code blocks or technical expressions', () => {
  const view = (value:string) => <ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown(value, 'assistant', null, undefined)}
  </ProjectReferences>;
  const { container, rerender } = render(view('**Start'));
  rerender(view('**Start**\n\n~~~\n' + id + '\n~~~\n\n[Source](https://example.org/' + id + ')\n\n\u0060hash = ' + id + '\u0060'));
  expect(container.querySelector('strong')?.textContent).toBe('Start');
  expect(container.querySelector('pre')?.textContent).toBe(id);
  expect(container.querySelector('a')?.href).toContain(id);
  expect(get).not.toHaveBeenCalled();
});
