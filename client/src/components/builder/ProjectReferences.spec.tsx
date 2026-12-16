// @vitest-environment jsdom
// Entity: Main Chat
// Relationship: Checks shared Markdown rendering, identifier disclosure and Project scope for saved Work references.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ProjectReferences, projectRecordReader } from './ProjectReferences';
import { renderChatMarkdown } from '../main/MainProjectChat';
import { applicationFetch } from '../../lib/applicationApi';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
const get = vi.mocked(applicationFetch);
const id = '6a2bd5f5-78c1-4df1-8906-76c1c9f6acde';
const cards = [{ cardId: 'a', title: 'Research' }];
const reader = () => projectRecordReader('p', cards, new AbortController().signal);
const counts = () => get.mockResolvedValueOnce(Response.json({ projectId: 'p', workCounts: { a: 1 } }));
function works(project = 'p') {
  get.mockResolvedValueOnce(Response.json({ projectId: 'p', cardId: 'a', works: [
    { record_id: id, project_id: project, deck_id: 'deck_builder', card_id: 'a', details: { title: 'Recorded title' }, content: 'Evidence' },
  ] }));
}
afterEach(() => { cleanup(); get.mockReset(); });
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
it('preserves a task ID without inventing a link before the Project verifies it', () => {
  render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('Root `t_12345678`', 'assistant', null, undefined)}
  </ProjectReferences>);
  expect(screen.getByText('t_12345678').tagName).toBe('CODE');
  expect(screen.queryByText('Unresolved task reference')).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
it('opens the original mission from Home through the Project-bound graph reader', () => {
  const showGraph = vi.fn();
  render(<ProjectReferences cards={cards} projectId="p" magneticCardId="a" showGraph={showGraph}>
    {renderChatMarkdown('Report `t_12345678`', 'assistant', null, undefined)}
  </ProjectReferences>);
  fireEvent.click(screen.getByRole('button', {name:'t_12345678'}));
  expect(showGraph).toHaveBeenCalledTimes(1);
  expect(get).not.toHaveBeenCalled();
});
it('declines an unknown destination and lets the reader expand its exact ID', async () => {
  render(<ProjectReferences cards={cards} projectId="p" showGraph={vi.fn()}>
    {renderChatMarkdown('[Unknown](revision:' + id + ')', 'assistant', null, undefined)}
  </ProjectReferences>);
  fireEvent.click(screen.getByRole('button', { name: 'Unresolved revision reference' }));
  expect(screen.getByText(id).tagName).toBe('CODE');
  expect(get).not.toHaveBeenCalled();
});
it('keeps publication and backtest destinations bound to their returned record', async () => {
  const lookup = projectRecordReader('p', cards, new AbortController().signal, 'a');
  get.mockResolvedValueOnce(Response.json({ layout: { frames: [{ id, name: 'Annual review' }] } }));
  expect(await lookup(id, 'publication')).toMatchObject({ title: 'Annual review', href: '/agentbuilder?projectId=p&workspace=home&publication=' + id });
  get.mockResolvedValueOnce(Response.json({ runs: [{ id, title: 'Annual run' }] }));
  expect(await lookup(id, 'backtest')).toMatchObject({ title: 'Annual run', href: '/agentbuilder?projectId=p&workspace=quant&backtest=' + id });
});
it('shares authorized reads and opens the original Work from both prose and inline identifiers', async () => {
  counts(); works();
  const open = vi.fn();
  render(<ProjectReferences cards={cards} projectId="p" showGraph={open}>
    {renderChatMarkdown('Work ' + id + ' and ' + '\u0060' + id + '\u0060', 'assistant', null, undefined)}
  </ProjectReferences>);
  const buttons = await screen.findAllByRole('button', { name: 'Recorded title' });
  expect(buttons).toHaveLength(2);
  expect(buttons[0].title).toBe(id);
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
