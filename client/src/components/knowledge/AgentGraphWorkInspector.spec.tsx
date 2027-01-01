// @vitest-environment jsdom
// Entity: AgentGraph
// Relationship: Checks publication, Wiki, ranking, reciprocal backtest Work and confirmed research selection behavior in the shared Inspector.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import AgentGraphWorkInspector from './AgentGraphWorkInspector';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

it('shows Learner skill references from the selected Entity and opens their original Works', async () => {
  const projectId = 'project';
  const subject = { authority: 'thinkgraph' as const, id: 'subject' };
  const refs = ['hermes-skill:agent-xvhztm/review-agent-output'];
  const works = [
    { card_id: 'card_assist_xvhztm', record_id: 'real-ref', title: 'Review procedure', source_references: refs },
    { card_id: 'different-card', record_id: 'other-ref', title: 'Unrelated procedure',
      source_references: ['hermes-skill:agent-xvhztm/other-procedure'] },
  ].map(work => ({ ...work, project_id: projectId, author: work.card_id, content: 'Applicability and provenance.' }));
  vi.stubGlobal('fetch', vi.fn(async (input: string) => Response.json({
    projectId, subject, records: [], works: String(input).includes('subject-publications') ? works : [],
  })));
  const props = { projectId, subject, renderText: (text: string) => text };
  const { rerender } = render(<AgentGraphWorkInspector {...props} />);
  expect(await screen.findByRole('button', { name: 'review-agent-output' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'other-procedure' })).toBeNull();
  rerender(<AgentGraphWorkInspector {...props} showLearnedSkills={false} />);
  expect(screen.queryByRole('button', { name: 'review-agent-output' })).toBeNull();
  rerender(<AgentGraphWorkInspector {...props} />);
  fireEvent.click(screen.getByRole('button', { name: 'review-agent-output' }));
  expect(screen.getByRole('heading', { name: 'Review procedure' })).toBeTruthy();
  expect(screen.getByText(refs[0])).toBeTruthy();
});

it.each([true, false])('opens the same Quant Work from either subject (bot view %s)', async byBot => {
  const ticker = { authority:'knowgraph' as const, id:'ticker' };
  const bot = { authority:'thinkgraph' as const, id:'strategy' };
  const subject = byBot ? bot : ticker, other = byBot ? ticker : bot;
  const projectId = 'project', workId = 'record-1';
  const title = byBot ? 'SPY' : 'Turtle';
  const open = vi.fn();
  let selected = false;
  const api = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'PUT') {
      expect(JSON.parse(String(init.body))).toEqual({projectId,workId,selected:true});
      selected = true;
      return Response.json({projectId,workId,selected});
    }
    const query = new URL(url, 'https://example.test').searchParams;
    if (query.get('view') === 'backtests') {
      expect(query.get('entityId')).toBe(subject.id);
      expect(query.get('top')).toBe('10');
      return Response.json({ projectId,subject,total:1,byBot,cohorts:{a:{first:'2026-01-01',last:'2026-10-01'}},
        cohort:'a',studies:{},families:[],metric:'realized',metrics:{realized:'Net realized profit'},
        count:1,population:1,eligible:1,profitable:1,measured:1,
        selected:selected?{a:{workId,subject:other,name:title}}:{},
        groups:[{key:'pair',value:45,works:[{id:workId,botName:'Turtle',ticker:'SPY',eligible:true,selected,
          other,metrics:{realized:45},configuration:{system:1},study:'study',solution:'solution'}]}],
        codes:byBot||selected?[{path:'workbench_bots.py',bots:['Turtle']}]:[] });
    }
    return Response.json({projectId,subject,works:[],records:[],nextOffset:null,backtestCount:1});
  });
  vi.stubGlobal('fetch',api);
  render(<AgentGraphWorkInspector projectId={projectId} subject={subject} renderText={text=>text}
    resolveSubject={ref=>ref.id===other.id ? {title,open}:undefined} />);
  fireEvent.click(await screen.findByRole('button',{name:title}));
  expect(open).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('checkbox',{name:'Select '+title}));
  await screen.findByText('Quant · 1 backtests · 1 selected');
  expect(screen.getByText('workbench_bots.py')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open'}));
  expect(screen.getByText(/Work · record-1/)).toBeTruthy();
  expect(screen.getByText('$45.00')).toBeTruthy();
});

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
