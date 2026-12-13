// @vitest-environment jsdom
// Entity: AgentGraph
// Relationship: Verifies Entity Work publications open their retained body and exact Wiki section within the shared Inspector.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import AgentGraphWorkInspector from './AgentGraphWorkInspector';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

it('opens one authored part of a published Entity Work by its stable anchor', async () => {
  const projectId = '6e2f21ce-b7da-46db-af36-0aa96612c327';
  const workId = 'd9f610bb-a2e4-4212-a88e-92e7106487c7';
  const subject = { authority: 'thinkgraph' as const, id: 'subject-1' };
  vi.stubEnv('VITE_PROJECT_WIKI_ORIGIN', 'https://wiki.example.test');
  vi.stubGlobal('fetch', vi.fn(async (input: string) => {
    const query = new URL(input, 'https://example.test').searchParams;
    if (query.get('view') === 'subject-publications') return Response.json({
      projectId, subject, nextOffset: null, works: [{ project_id: projectId, record_id: workId,
        card_id: 'research', author: 'Research', title: 'Water balance', content: 'Original retained analysis.',
        source_references: ['field record'], parts: [{ anchor: 'assumptions', title: 'Assumptions' }],
      }],
    });
    return Response.json({ projectId, subject, records: [], nextOffset: null });
  }));
  render(<AgentGraphWorkInspector projectId={projectId} subject={subject} renderText={text => text} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Water balance' }));
  expect(screen.getByText('Original retained analysis.')).toBeTruthy();
  expect(screen.getByText('Produced by Research')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Assumptions' }));
  const view = screen.getByTitle('Work in MediaWiki');
  const url = new URL(view.getAttribute('src')!);
  expect(url.searchParams.get('title')).toBe(`Project/${projectId}/Works/${workId}`);
  expect(url.hash).toBe('#assumptions');
  expect(screen.getByText('field record')).toBeTruthy();
});

it('opens a related section and follows the owning Entity without displaying the report twice', async () => {
  const projectId = '6e2f21ce-b7da-46db-af36-0aa96612c327';
  const subject = { authority: 'thinkgraph' as const, id: 'reference' };
  const ownerSubject = { authority: 'thinkgraph', id: 'owner' };
  const openOwner = vi.fn();
  vi.stubEnv('VITE_PROJECT_WIKI_ORIGIN', 'https://wiki.example.test');
  vi.stubGlobal('fetch', vi.fn(async (input: string) => String(input).includes('subject-publications')
    ? Response.json({ projectId, subject, nextOffset: null, works: [{ project_id: projectId,
      record_id: 'd9f610bb-a2e4-4212-a88e-92e7106487c7', title: 'Water balance', referenceOnly: true, ownerSubject,
      parts: [{ anchor: 'assumptions', title: 'Assumptions' }], content: 'Body belongs on the owning Entity',
    }] }) : Response.json({ projectId, subject, records: [], nextOffset: null })));
  render(<AgentGraphWorkInspector projectId={projectId} subject={subject} renderText={text => text}
    resolveSubject={member => member.id === 'owner' ? { title: 'Water supply', open: openOwner } : undefined} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Water balance' }));
  expect(screen.queryByText('Body belongs on the owning Entity')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Assumptions' }));
  expect(new URL(screen.getByTitle('Work in MediaWiki').getAttribute('src')!).hash).toBe('#assumptions');
  fireEvent.click(screen.getByRole('button', { name: 'Open Work at Water supply' }));
  expect(openOwner).toHaveBeenCalledOnce();
});
