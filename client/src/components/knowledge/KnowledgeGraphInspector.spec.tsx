// @vitest-environment jsdom

/**
 * Graph + less = more: less code that does the same work as more code is more useful.
 * Entity names the feature; Relationship explains why this file belongs and what it contributes.
 * Use codebase-memory-mcp cli to search tags, trace structure both ways, check coverage, then read source.
 * Change the smallest existing path; remove what it replaces, never duplicate, and update tags when meaning changes.
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies the shared inspector renders bounded graph records, identities, times, relationships, sources, and deletion controls without requiring the renderer.
 *
 * Entity: ThinkGraph
 * Relationship: This file verifies exact Think summaries and structured relationships remain readable and removable through the shared evidence presentation.
 *
 * Entity: KnowGraph
 * Relationship: This file verifies atomic Knows render finding, interpretation, direction and verified source while historical paired records remain explicit and readable.
 *
 * Entity: CodeGraph
 * Relationship: This file verifies the shared Inspector keeps exact File/Symbol/Feature identity and loads bounded source only through an explicit action.
 */

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  CodeGraphNodeDetails,
  INSPECTOR_RECORD_LIMIT,
  KnowGraphKnow,
  KnowSourceList,
  ThinkRecordCard,
  knowEvidenceIdentity,
  sourceLinks,
  type KnowInspectorRecord,
} from './KnowledgeGraphInspector';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('shared knowledge inspector', () => {
  it('loads only cited excerpts, opens the full exchange deliberately, and permits collapse', async () => {
    const source = {
      status: 'available', conversationId: 'chat-one', assistantMessageId: 'answer-one',
      completedAt: '2026-10-30T10:00:00Z', chunks: [{ id: 'question-one:0', status: 'available',
        role: 'user', content: 'Supporting excerpt.', index: 0, count: 2 }],
    };
    const fetch = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ sources: [source] }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ sources: [{ ...source, messages: [
        { messageId: 'question-one', role: 'user', content: 'Original user question.', createdAt: '2026-10-30T09:59:00Z' },
        { messageId: 'answer-one', role: 'assistant', content: 'Original Main response.', createdAt: '2026-10-30T10:00:00Z' },
      ],
    }] }) });
    vi.stubGlobal('fetch', fetch);
    render(<ThinkRecordCard projectId="project-one" item={{ id: 'think-one', summary: 'Derived reasoning.',
      metadata: { thinkgraph_origin: { source_chunks: [{ id: 'question-one:0' }] } } }} heading="Think" />);
    expect(fetch).not.toHaveBeenCalled();
    const details = screen.getByText('Source excerpts (1)').closest('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    expect(await screen.findByText('Supporting excerpt.')).toBeTruthy();
    expect(screen.queryByText('Original user question.')).toBeNull();
    expect(screen.queryByText('Original Main response.')).toBeNull();
    expect(fetch).toHaveBeenCalledWith('/api/thinkgraph/sources?projectId=project-one&memoryId=think-one', expect.any(Object));
    fireEvent.click(screen.getByRole('button', { name: 'Open full exchange' }));
    expect(await screen.findByText('Original user question.')).toBeTruthy();
    expect(screen.getByText('Original Main response.')).toBeTruthy();
    expect(fetch).toHaveBeenLastCalledWith('/api/thinkgraph/sources?projectId=project-one&memoryId=think-one&includeExchange=true', expect.any(Object));
    fireEvent.click(screen.getByRole('button', { name: 'Collapse' }));
    expect(details.open).toBe(false);
  });

  it.each([
    [[], 'This Think is saved. No original conversation link could be resolved.'],
    [[{ conversationId: 'saved', assistantMessageId: 'answer', status: 'unavailable' }],
      'The conversation link is saved. The exchange could not be opened.'],
  ] as const)('keeps the Think visible without an unusable exchange action (%j)', async (sources, message) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ sources }) }));
    render(<ThinkRecordCard projectId="project-one" item={{ id: 'think-one', summary: 'Saved reasoning.' }} heading="Think" />);
    const details = screen.getByText('Source excerpts (0)').closest('details')!;
    details.open = true;
    fireEvent(details, new Event('toggle'));
    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.getByText('Saved reasoning.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Open full exchange' })).toBeNull();
  });

  it('shows retained research intent without claiming execution', () => {
    render(<ThinkRecordCard item={{ id: 'think-one', summary: 'Reasoning.', researchRequested: true }} heading="Think" />);
    expect(screen.getByText('Research')).toBeTruthy();
    expect(screen.queryByText('Research question')).toBeNull();
  });

  it('shows the research question and follows saved result references without replacing the Think', () => {
    const open = vi.fn();
    render(<ThinkRecordCard item={{ id: 'think-one', summary: 'Original reasoning.', metadata: {
      structured_extraction: { think: { researchRequested: false, researchState: 'researched',
        researchQuestion: 'Does the independent signal help?', researchRequestVersion: 1,
        researchedByKnowIds: ['know-one'] } },
    } }} heading="Think" onOpenResearchReference={open} />);
    expect(screen.getByText('Original reasoning.')).toBeTruthy();
    expect(screen.getByText('Researched')).toBeTruthy();
    expect(screen.getByText('Does the independent signal help?')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Open research Know know-one' }));
    expect(open).toHaveBeenCalledWith('knowgraph', 'know-one');
  });

  it('uses only the exact attached Graphiti episode identity for a Know', () => {
    expect(knowEvidenceIdentity({ graphitiEpisodeId: 'episode-1' })).toBe('episode-1');
    expect(knowEvidenceIdentity({ graphitiEpisodeId: '  ' })).toBeNull();
    expect(knowEvidenceIdentity({ graphitiFactUuid: 'fact-1' })).toBeNull();
  });

  it('keeps same-domain documents distinct while collapsing exact source URLs', () => {
    const links = sourceLinks({
      source_description: JSON.stringify([
        'https://investors.rocketlabcorp.com/news/third-quarter-2025-results',
        'https://investors.rocketlabcorp.com/news/fourth-quarter-2025-results',
        'https://investors.rocketlabcorp.com/news/third-quarter-2025-results',
      ]),
    });

    expect(links.map(link => [link.label, link.publisher, link.url])).toEqual([
      [
        'Third quarter 2025 results',
        'investors.rocketlabcorp.com',
        'https://investors.rocketlabcorp.com/news/third-quarter-2025-results',
      ],
      [
        'Fourth quarter 2025 results',
        'investors.rocketlabcorp.com',
        'https://investors.rocketlabcorp.com/news/fourth-quarter-2025-results',
      ],
    ]);
  });

  it('exposes only credential-free HTTPS citation links', () => {
    const links = sourceLinks({
      source_description: JSON.stringify([
        'https://example.test/report?document=10#page=2',
        'http://example.test/insecure',
        'javascript:alert(1)',
        'https://user:password@example.test/private',
        'https://example.test/private?access_token=secret',
        'https://example.test\\@attacker.test/source',
      ]),
    });

    expect(links.map(link => link.url)).toEqual([
      'https://example.test/report?document=10#page=2',
    ]);
  });

  it('renders one Think with its exact structured relationship and deletion action', () => {
    const remove = vi.fn();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<ThinkRecordCard
      heading="Think"
      item={{
        id: 'memory-one',
        title: 'Launch thesis',
        summary: 'Electron cadence must convert into attributable launch revenue.',
        metadata: {
          structured_extraction: {
            relations: [{
              source: 'Electron cadence',
              relation: 'must convert into',
              target: 'Launch revenue',
            }],
          },
        },
      }}
      onRemove={remove}
    />);

    expect(screen.getByText('Electron cadence must convert into attributable launch revenue.'))
      .toBeTruthy();
    expect(screen.getByText('Electron cadence must convert into Launch revenue'))
      .toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Delete record' }));
    expect(remove).toHaveBeenCalledTimes(1);
  });

  it('renders one first-class Know as finding, interpretation, direction, and citation', () => {
    const record: KnowInspectorRecord = {
      episodeId: 'episode-atomic',
      know: {
        title: 'Rocket Lab result',
        kind: 'Know',
        researchOriginThinkId: 'origin-think',
        researchRequestVersion: 3,
        observation: 'Rocket Lab reported one source-backed operating result.',
        interpretation: 'The result informs demand but does not decide the thesis.',
        citation: {
          url: 'https://example.test/result',
          resolvedUrl: 'https://example.test/archive/result',
          title: 'Rocket Lab quarterly result',
          publisher: 'Rocket Lab',
          evidence: 'The exact source passage remains inspectable.',
          publishedAt: '2026-10-19',
          retrievedAt: '2026-10-20T08:00:00Z',
        },
        direction: {
          proposition: 'Rocket Lab can compound launch revenue.',
          relation: 'supports',
        },
      },
      episode: {},
    };

    const openOrigin = vi.fn();
    const { container } = render(<>
      <KnowGraphKnow record={record} heading="Know" onOpenResearchReference={openOrigin} />
      <KnowSourceList records={[record]} />
    </>);

    expect(screen.getByText('Finding')).toBeTruthy();
    expect(screen.getByText('Rocket Lab reported one source-backed operating result.'))
      .toBeTruthy();
    expect(screen.getByText('Interpretation')).toBeTruthy();
    const published = container.querySelector('time[datetime="2026-10-19"]');
    expect(published?.textContent).toBe(new Intl.DateTimeFormat(undefined,
      { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' }).format(new Date('2026-10-19')));
    expect(screen.getByText('The result informs demand but does not decide the thesis.'))
      .toBeTruthy();
    expect(screen.getByText((content, element) => (
      Boolean(element?.classList.contains('graph-know-direction'))
      && content.includes('Rocket Lab can compound launch revenue.')
    ))).toBeTruthy();
    expect(screen.queryByText('For')).toBeNull();
    expect(screen.queryByText('Against')).toBeNull();
    expect(screen.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual([
      'https://example.test/archive/result',
      'https://example.test/archive/result',
    ]);
    fireEvent.click(screen.getByText('Source passage'));
    expect(screen.getByText('The exact source passage remains inspectable.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Open originating Think origin-think' }));
    expect(openOrigin).toHaveBeenCalledWith('thinkgraph', 'origin-think');
  });

  it('shows a citation publication year without treating it as epoch seconds', () => {
    const { container } = render(<KnowGraphKnow heading="HAR-RV" record={{
      episodeId: 'd9343cdf-752a-5a36-9ff5-1831d94ba684',
      know: { citation: { publishedAt: '2009', retrievedAt: '2026-11-07T23:56:30Z' } },
      episode: {},
    }} />);
    const year = container.querySelector('time[datetime="2009"]');
    expect(year?.textContent).toBe('2009');
    expect(container.querySelector('time[datetime="2026-11-07T23:56:30.000Z"]')).not.toBeNull();
    expect(container.textContent).not.toMatch(/1969|1970/);
  });

  it('edits the exact Know through its writer without deleting, adding or losing citation fields', async () => {
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true }) });
    vi.stubGlobal('fetch', fetch);
    const onRemove = vi.fn();
    render(<KnowGraphKnow projectId="project-one" heading="Know" onRemove={onRemove} record={{
      episodeId: 'existing-know', episode: {}, know: {
        observation: 'Original finding.', interpretation: 'Bounded interpretation.',
        citation: { url: 'https://example.test/report', title: 'Report', publisher: 'Publisher',
          evidence: 'The original supporting passage.', publishedAt: '2026', retrievedAt: '2026-11-01' },
      },
    }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Edit record' }));
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Finding'), { target: { value: 'Corrected finding.' } });
    fireEvent.click(screen.getByRole('button', { name: /^Save$/ }));
    await screen.findByRole('button', { name: 'Edit record' });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][0]).toBe('/api/knowgraph/edit-know');
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
      project_id: 'project-one', uuid: 'existing-know', observation: 'Corrected finding.',
      interpretation: 'Bounded interpretation.', citation: {
        url: 'https://example.test/report', title: 'Report', publisher: 'Publisher',
        evidence: 'The original supporting passage.', publishedAt: '2026', retrievedAt: '2026-11-01',
      },
    });
    expect(onRemove).not.toHaveBeenCalled();
  });

  it('keeps a complete Know readable and deduplicates its safe citation source', () => {
    const record: KnowInspectorRecord = {
      episodeId: 'episode-one',
      know: {
        title: 'Rocket Lab evidence',
        kind: 'Know',
        observation: 'Current observation stays intact.',
        interpretation: 'Bounded interpretation stays distinct.',
        citation: {
          url: 'https://example.test/source-one',
          title: 'Primary source',
          publisher: 'Example',
          evidence: 'The exact passage stays inspectable.',
        },
      },
      episode: {
        source_description: JSON.stringify([
          'https://example.test/source-one',
          'https://example.test/source-one',
        ]),
      },
    };

    render(<>
      <KnowGraphKnow record={record} heading="Know" />
      <KnowSourceList records={[record]} />
    </>);

    expect(screen.getByText('Current observation stays intact.')).toBeTruthy();
    expect(screen.getByText('Bounded interpretation stays distinct.')).toBeTruthy();
    expect(screen.queryByText('Paired Know')).toBeNull();
    expect(screen.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual([
      'https://example.test/source-one',
      'https://example.test/source-one',
    ]);
    expect(INSPECTOR_RECORD_LIMIT).toBe(2);
  });

  it('opens only a repository File on explicit action and shows its directed file connections', () => {
    const onOpenFile = vi.fn(), onLoadSource = vi.fn();
    render(<CodeGraphNodeDetails
      node={{ id: 'source-file:client/run.ts', label: 'run.ts', authority: 'codegraph', type: 'File',
        properties: { recordKind: 'file', filePath: 'client/run.ts', features: ['CodeGraph'],
          contributions: [{ feature: 'CodeGraph', relationship: 'Renders file connections.' }] } }}
      source={null} sourceLoading={false} sourceError={null} onOpenFile={onOpenFile} onLoadSource={onLoadSource}
      connections={[{ filePath: 'client/caller.ts', direction: 'incoming', kind: 'CALLS' }]}
    />);
    expect(onLoadSource).not.toHaveBeenCalled();
    expect(screen.getByText('Renders file connections.', { exact: false })).toBeTruthy();
    expect(screen.queryByText('Qualified identity')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Load source' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open file' }));
    expect(onLoadSource).toHaveBeenCalledWith('client/run.ts');
    fireEvent.click(screen.getByRole('button', { name: 'client/caller.ts' }));
    expect(onOpenFile).toHaveBeenCalledWith('client/caller.ts');
  });
});
