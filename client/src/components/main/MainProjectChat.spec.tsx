// @vitest-environment jsdom
/**
 * Entity: Main Chat
 * Relationship: This file verifies the bounded conversation viewport, draft-preserving composer, voice controls, and visible transport-error presentation.
 * Entity: Agent Messaging
 * Relationship: Verifies roster suggestions and inline attribution of native Hermes replies without a separate inbox.
 * Entity: Main Attachments
 * Relationship: Verifies unchanged text and accepted images reach the supplied callback, invalid image selections are rejected, and rejected submissions preserve the draft without claiming Hermes execution.
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies current assistant Entity names open exact graph focus targets without exposing markup or linking user text.
 * Entity: Trading Workbench
 * Relationship: Verifies named analytical links stay within the current Project and open only supported views.
 */

import React from 'react';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { VirtuosoMockContext } from 'react-virtuoso';

import MainProjectChat, { renderChatMarkdown, safeText } from './MainProjectChat';
import * as hermesHost from '../../features/hermes/hermesHost';
import { createCanonicalEntityMatcher } from '../builder/canonicalEntityLinks';

const colors = {
  primary: '#4fa2ad',
  bg: '#111',
  panel: '#222',
  border: '#333',
  text: '#fff',
  neutral: '#777',
};

function scrollVirtualViewportToBottom(totalCount: number, itemHeight: number, viewportHeight: number) {
  const scroller = screen.getByTestId('main-chat-message-list');
  const scrollHeight = Math.max(viewportHeight, totalCount * itemHeight);
  Object.defineProperties(scroller, {
    offsetHeight: { configurable: true, value: viewportHeight },
    scrollHeight: { configurable: true, value: scrollHeight },
  });
  scroller.scrollTop = Math.max(0, scrollHeight - viewportHeight);
  fireEvent.scroll(scroller);
}

describe('MainProjectChat', () => {
  it('sends an image-only message through the existing composer', async () => {
    const onSend = vi.fn();
    const { container } = render(<MainProjectChat messages={[]} onSend={onSend} colors={colors} knowledgeProjectId="project-1" />);
    const files = container.querySelector('input[type="file"][multiple]')!;
    fireEvent.change(files, { target: { files: [new File(['pixels'], 'image.png', { type: 'image/png' })] } });
    await screen.findByRole('button', { name: 'Remove image.png' }, { timeout: 4000 });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('', { images: [expect.objectContaining({ name: 'image.png' })] });
  });

  it('renders image-only history and uses the existing composer action to resume a native hold', async () => {
    const onResumeQueue = vi.fn();
    const fetchJSON = vi.fn().mockResolvedValue({ data_url: 'data:image/png;base64,cGl4ZWxz' });
    const webapp = vi.spyOn(hermesHost, 'hermesWebappHost').mockReturnValue({ buildWsUrl: vi.fn(), fetchJSON });
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat colors={colors} onSend={vi.fn()} onResumeQueue={onResumeQueue} knowledgeProjectId="project-1"
          messages={[{ role: 'user', text: '', rowId: 7,
            images: [{ name: 'chart.png', path: '/profile/images/chart.png' }] }]} />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(1, 96, 300);
    expect(await screen.findByRole('img', { name: 'chart.png' })).toBeTruthy();
    expect(fetchJSON).toHaveBeenCalledWith('/api/media?path=%2Fprofile%2Fimages%2Fchart.png',
      expect.objectContaining({ signal: expect.any(AbortSignal) }));
    fireEvent.click(screen.getByRole('button', { name: 'Resume queue' }));
    expect(onResumeQueue).toHaveBeenCalledOnce();
    webapp.mockRestore();
  });
  it('preserves literal apostrophe entities and saved message text unchanged', async () => {
    const message = { role: 'user', text: 'KnowGraph&#39;s source; &#039;all&#x27; quotes&apos;.' };
    const original = message.text;
    expect(safeText(message.text)).toBe(original);
    const direct = render(renderChatMarkdown(safeText(message.text), 'user', null, undefined));
    expect(direct.container.textContent).toBe(original);
    direct.unmount();
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat messages={[message]} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors} />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(1, 96, 300);
    const frame = await screen.findByTestId('main-chat-message-frame');
    expect(frame.textContent).toContain(original);
    expect(message.text).toBe(original);
  });

  it('renders Marked-escaped prose literally and preserves stored HTML entities and code text while keeping raw HTML inert', () => {
    const literal = 'KnowGraph&amp;amp;#39;s &amp;apos; &#39; &amp;lt;script&amp;gt; &amp;amp;';
    expect(safeText(literal)).toBe(literal);
    const inlineCode = '&#39; &amp;apos; &lt;b&gt; &amp; &#x27;';
    const rendered = render(renderChatMarkdown(
      'highest-net-P&L row with a < b & c > d\n\n' + literal
        + '\n\n`' + inlineCode + '`\n\n```html\n&#39; <b>literal</b>\n```\n\n<img src=x onerror=alert(1)>',
      'assistant', null, undefined,
    ));
    expect(rendered.container.textContent).toContain('highest-net-P&L row with a < b & c > d');
    expect(rendered.container.textContent).not.toContain('&amp;L');
    expect(rendered.container.textContent).toContain(literal);
    expect(rendered.container.querySelector('code')?.textContent).toBe(inlineCode);
    expect(rendered.container.querySelector('pre code')?.textContent).toContain('&#39; <b>literal</b>');
    expect(rendered.container.querySelector('img,[onerror]')).toBeNull();
  });

  it('renders Hermes messages without a synthetic notice label', async () => {
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[
            { role: 'assistant', speaker: 'KnowGraph', text: 'Message from another agent', status: 'complete' },
            { role: 'assistant', text: 'Background process finished', status: 'complete' },
          ]}
          onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(2, 96, 300);
    expect(await screen.findByText('@KnowGraph')).toBeTruthy();
    expect(screen.queryByTestId('main-chat-notice-kind')).toBeNull();
    expect(screen.queryByText('System notice')).toBeNull();
  });

  it('renders Hermes machine notices and agent deliveries with the Desktop presentation rules', async () => {
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 500, itemHeight: 96 }}>
        <MainProjectChat
          messages={[
            {
              role: 'system',
              displayKind: 'process_complete',
              text: '2 Background Processes Finished',
              asyncResult: 'Background process proc_abc completed normally\nCommand: python.exe',
              status: 'complete',
            },
            {
              role: 'user',
              text: 'Message from 🤖 KnowGraph (@knowgraph): KnowGraph result',
              status: 'complete',
            },
            { role: 'assistant', text: 'Normal reply.', status: 'complete' },
          ]}
          onSend={vi.fn()}
          knowledgeProjectId="project-1"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(3, 96, 500);

    expect(await screen.findByTestId('main-chat-timeline-notice')).toBeTruthy();
    expect(screen.getByText('2 Background Processes Finished')).toBeTruthy();
    expect(screen.queryByText(/^\[IMPORTANT:/)).toBeNull();
    const toggle = screen.getByText('2 Background Processes Finished').closest('button');
    expect(toggle).toBeTruthy();
    fireEvent.click(toggle!);
    expect((await screen.findByTestId('main-chat-timeline-detail')).textContent)
      .toContain('Command: python.exe');

    const agentNote = screen.getByTestId('main-chat-agent-message-note');
    expect(agentNote.textContent).toContain('Message from KnowGraph');
    expect(agentNote.textContent).toContain('show message');
    expect(screen.getByText('Normal reply.')).toBeTruthy();
    expect(screen.queryByText('System notice')).toBeNull();
    expect(screen.queryByText('Internal notice')).toBeNull();
  });

  it('keeps background-result disclosure state bound to its Hermes message identity', async () => {
    const note = (rowId: number, text: string, detail: string) => ({
      role: 'system', displayKind: 'process_complete', text, asyncResult: detail,
      status: 'complete' as const, rowId,
    });
    const chat = (messages: ReturnType<typeof note>[]) => (
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat messages={messages} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors} />
      </VirtuosoMockContext.Provider>
    );
    const rendered = render(chat([note(101, 'First background result', 'first details')]));
    scrollVirtualViewportToBottom(1, 96, 300);
    fireEvent.click(await screen.findByRole('button', { name: 'First background result' }));
    expect((await screen.findByTestId('main-chat-timeline-detail')).textContent).toContain('first details');

    rendered.rerender(chat([note(102, 'Second background result', 'second details')]));
    scrollVirtualViewportToBottom(1, 96, 300);
    const second = await screen.findByRole('button', { name: 'Second background result' });
    expect(second.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByText('second details')).toBeNull();
  });

  it('renders internal notifications as compact system timeline events without a user bubble', async () => {
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[
            {
              role: 'system',
              displayKind: 'internal_notification',
              text: 'Kernel wake',
              asyncResult: '[internal notification payload] The kernel wake fired.',
              status: 'complete',
            },
            {
              role: 'system',
              displayKind: 'internal_notification',
              text: 'Message from 🤖 KnowGraph (@knowgraph): delivered finding',
              status: 'complete',
            },
          ]}
          onSend={vi.fn()}
          knowledgeProjectId="project-1"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(2, 96, 300);

    const notice = await screen.findByTestId('main-chat-timeline-notice');
    expect(notice.dataset.displayKind).toBe('internal_notification');
    expect(notice.textContent).toBe('Kernel wake');
    expect(screen.queryByTestId('main-chat-message-frame')).toBeNull();
    fireEvent.click(screen.getByText('Kernel wake'));
    expect((await screen.findByTestId('main-chat-timeline-detail')).textContent)
      .toContain('The kernel wake fired.');
    const agentNote = screen.getByTestId('main-chat-agent-message-note');
    expect(agentNote.textContent).toContain('Message from KnowGraph');
    expect(screen.queryByTestId('main-chat-message-frame')).toBeNull();
  });

  it('sends apostrophes as literal text to the Hermes callback', () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    const draft = "KnowGraph's sourced findings";
    fireEvent.change(screen.getByTestId('main-chat-input'), { target: { value: draft } });
    fireEvent.click(screen.getByTestId('main-chat-submit'));
    expect(onSend).toHaveBeenCalledExactlyOnceWith(draft);
  });

  it('shows a plain author once without deriving it from mentions in the body', async () => {
    const body = '@Builder was mentioned; this answer is from KnowGraph.';
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 600, itemHeight: 96 }}>
        <MainProjectChat
          messages={[
            { role: 'assistant', speaker: 'KnowGraph', text: body },
            { role: 'assistant', speaker: 'Main', text: 'Main answer.' },
            { role: 'assistant', speaker: 'Builder', text: 'Builder answer.' },
          ]}
          onSend={() => undefined}
          knowledgeProjectId="project-1"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(3, 96, 600);
    await waitFor(() => expect(screen.getAllByTestId('main-chat-message-speaker')).toHaveLength(2));
    expect(screen.getAllByTestId('main-chat-message-speaker').map((node) => node.textContent))
      .toEqual(['@KnowGraph', '@Builder']);
    expect(screen.queryByText('@Main', { exact: true })).toBeNull();
    expect(screen.getByText('Main answer.')).toBeTruthy();
    expect(screen.getByText('Builder answer.')).toBeTruthy();
    for (const node of screen.getAllByTestId('main-chat-message-speaker')) {
      expect(node.getAttribute('style')).toBeNull();
    }
    expect(screen.getByText(body)).toBeTruthy();
  });

  beforeEach(() => {
    Object.defineProperty(HTMLElement.prototype, 'scrollTo', {
      configurable: true,
      value(this: HTMLElement, options: ScrollToOptions | number, y?: number) {
        this.scrollTop = typeof options === 'number' ? (y || 0) : (options.top || 0);
        this.dispatchEvent(new Event('scroll'));
      },
    });
  });

  afterEach(() => {
    cleanup();
    delete (HTMLElement.prototype as { scrollTo?: unknown }).scrollTo;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('replaces the one circular Send control with the square Stop control for the active operation', () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    const { unmount } = render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    const send = screen.getByRole('button', { name: 'Send' });
    expect(send.className).toContain('rounded-full');
    expect((send as HTMLButtonElement).style.width).toBe('40px');
    expect((send as HTMLButtonElement).style.height).toBe('40px');
    expect((send as HTMLButtonElement).disabled).toBe(true);
    expect(send.dataset.state).toBe('inactive');
    expect(send.querySelector('svg')?.getAttribute('stroke')).toBe('#D0D0D0');
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull();

    unmount();
    render(
      <MainProjectChat
        busy
        messages={[]}
        onSend={onSend}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.queryByTestId('main-chat-active-indicator')).toBeNull();
    expect(screen.queryByText('Working…')).toBeNull();
    expect((screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement).disabled).toBe(false);
    expect(screen.queryByRole('button', { name: 'Send' })).toBeNull();
    const stop = screen.getByRole('button', { name: 'Stop' });
    expect(stop).toBe(screen.getByTestId('main-chat-stop'));
    expect((stop as HTMLButtonElement).disabled).toBe(false);
    expect(stop.dataset.state).toBe('running');
    expect((stop as HTMLButtonElement).style.background).toBe('rgb(34, 184, 199)');
    expect(stop.className).toContain('rounded-full');
    expect((stop as HTMLButtonElement).style.width).toBe('40px');
    expect((stop as HTMLButtonElement).style.height).toBe('40px');
    const square = stop.querySelector('span');
    expect(square?.style.width).toBe('10px');
    expect(square?.style.height).toBe('10px');
    expect(square?.style.background).toBe('rgb(255, 255, 255)');
    expect(stop.textContent).toBe('');
    fireEvent.click(stop);
    expect(onStop).toHaveBeenCalledOnce();
    expect(onSend).not.toHaveBeenCalled();
  });

  it('uses gray, orange and blue composer states with running precedence and draft restoration', () => {
    const onSend = vi.fn();
    const onStop = vi.fn();
    const view = render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;
    let button = screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.dataset.state).toBe('inactive');
    expect(button.querySelector('svg')?.getAttribute('stroke')).toBe('#D0D0D0');

    fireEvent.change(input, { target: { value: 'Ready draft' } });
    button = screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    expect(button.dataset.state).toBe('selected');
    expect(button.querySelector('svg')?.getAttribute('stroke')).toBe('#DDA77D');

    view.rerender(
      <MainProjectChat
        busy
        messages={[]}
        onSend={onSend}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    const stop = screen.getByRole('button', { name: 'Stop' }) as HTMLButtonElement;
    expect(stop.dataset.state).toBe('running');
    expect(stop.style.background).toBe('rgb(34, 184, 199)');
    expect(screen.queryByRole('button', { name: 'Send' })).toBeNull();
    fireEvent.click(stop);
    expect(onStop).toHaveBeenCalledOnce();
    expect(onSend).not.toHaveBeenCalled();

    view.rerender(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    button = screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement;
    expect(button.dataset.state).toBe('selected');
    expect(button.disabled).toBe(false);
    expect(button.querySelector('svg')?.getAttribute('stroke')).toBe('#DDA77D');

    fireEvent.change(input, { target: { value: '' } });
    button = screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement;
    expect(button.dataset.state).toBe('inactive');
    expect(button.disabled).toBe(true);
    expect(button.querySelector('svg')?.getAttribute('stroke')).toBe('#D0D0D0');
  });

  it('renders Markdown around canonical Entity links without exposing markers', async () => {
    const onEntityFocus = vi.fn();
    const targets = new Map(['Electron', 'Neutron', 'Rocket Lab'].map(name => [name, {
      canonicalName: name,
      members: [{ authority: 'thinkgraph', entityId: `provider-${name}` }],
    }]));
    const entityMatcher = {
      revisionKey: 'markdown-link-proof',
      segmentMessage: (role: string, text: string) => {
        if (role !== 'assistant') return [{ text }];
        const matches = [...targets.keys()].flatMap(name => {
          const start = text.indexOf(name);
          return start < 0 ? [] : [{ start, end: start + name.length, name }];
        }).sort((left, right) => left.start - right.start);
        if (!matches.length) return [{ text }];
        const segments: Array<{ text: string; target?: unknown }> = [];
        let cursor = 0;
        for (const match of matches) {
          if (match.start > cursor) segments.push({ text: text.slice(cursor, match.start) });
          segments.push({ text: match.name, target: targets.get(match.name) });
          cursor = match.end;
        }
        if (cursor < text.length) segments.push({ text: text.slice(cursor) });
        return segments;
      },
    } as any;
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[{
            role: 'assistant',
            text: '**Electron** and *Neutron* refine the Rocket Lab, thesis.\n```text\nexecution_requested: false\n```',
            status: 'complete',
          }]}
          onSend={vi.fn()}
          knowledgeProjectId="project-1"
          colors={colors}
          entityMatcher={entityMatcher}
          onEntityFocus={onEntityFocus}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(1, 96, 300);

    const electron = await screen.findByRole('button', { name: 'Open Electron in graph' });
    const neutron = screen.getByRole('button', { name: 'Open Neutron in graph' });
    const rocket = screen.getByRole('button', { name: 'Open Rocket Lab in graph' });
    expect((electron as HTMLButtonElement).style.fontStyle).toBe('italic');
    expect((electron as HTMLButtonElement).style.textDecorationStyle).toBe('dotted');
    expect((electron as HTMLButtonElement).style.color).not.toBe(colors.primary);
    expect(electron.closest('strong')).not.toBeNull();
    expect(neutron.closest('em')).not.toBeNull();
    expect(rocket.parentElement?.textContent).toContain('Rocket Lab, thesis.');
    expect(screen.getByTestId('main-chat-message-frame').textContent).not.toContain('*');
    expect(screen.getByText('execution_requested: false').closest('pre')).toBeTruthy();
    expect(screen.getByTestId('main-chat-message-frame').textContent).not.toContain('```');
    fireEvent.click(rocket);
    expect(onEntityFocus).toHaveBeenCalledWith(targets.get('Rocket Lab'));
  });

  it('renders exact Run-linked Knows as graph focus controls', async () => {
    const onEvidenceFocus = vi.fn();
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[{
            role: 'assistant',
            text: 'The sourced research is ready.',
            linkedEvidenceIds: ['know-one', 'know-two'],
            status: 'complete',
          }]}
          onSend={vi.fn()}
          knowledgeProjectId="project-1"
          colors={colors}
          onEvidenceFocus={onEvidenceFocus}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(1, 96, 300);

    const first = await screen.findByRole('button', { name: 'Open Know 1 in graph' }, { timeout: 4000 });
    const second = screen.getByRole('button', { name: 'Open Know 2 in graph' });
    expect(first.textContent).toBe('Know 1');
    expect(second.textContent).toBe('Know 2');
    fireEvent.click(second);
    expect(onEvidenceFocus).toHaveBeenCalledExactlyOnceWith('know-two');
  });

  it('renders actual graph references as words and exact clickable targets, including backticked ids', async () => {
    const onEntityFocus = vi.fn();
    const entityId = 'entity-rklb';
    const knowId = 'a363493b-25ae-5032-ac90-82e9fd9d0189';
    const entityMatcher = createCanonicalEntityMatcher({
      thinkgraph: {
        schemaVersion: 'thinkgraph.engraphis.v1', projectId: 'project-1', nodes: [], edges: [],
        canonicalEntityDirectory: {
          schemaVersion: 'graph-entity-directory', projectId: 'project-1', complete: true,
          entities: [{ authority: 'knowgraph', canonicalName: 'RKLB', graphitiEntityId: entityId }],
          counts: { engraphis: 0, graphiti: 1, total: 1 }, revisions: { engraphis: 't1', graphiti: 'k1' },
          sha256: 'a'.repeat(64), bytes: 100, estimatedTokens: 25, readDurationMs: 1,
        },
      },
      knowgraph: {
        schemaVersion: 'knowgraph.graphiti.v1', projectId: 'project-1', edges: [],
        nodes: [{ id: entityId, label: 'RKLB', canonicalName: 'RKLB', projectId: 'project-1', properties: {
          evidence: [{ graphitiEntityId: entityId, graphitiEpisodeId: knowId, title: 'RKLB cash-flow finding' }],
        } }],
      },
    });
    const message = { role: 'assistant', text: `Entity: ${entityId}. Saved Know: \`${knowId}\`. Code: \`RKLB\`.` };
    render(<VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
      <MainProjectChat messages={[message]} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors}
        entityMatcher={entityMatcher} onEntityFocus={onEntityFocus} />
    </VirtuosoMockContext.Provider>);
    scrollVirtualViewportToBottom(1, 96, 300);
    const know = await screen.findByRole('button', { name: 'Open RKLB cash-flow finding in graph' });
    const frame = screen.getByTestId('main-chat-message-frame');
    expect(frame.textContent).not.toContain(knowId);
    expect(frame.textContent).not.toContain(entityId);
    expect(frame.querySelector('code')?.textContent).toBe('RKLB');
    fireEvent.click(know);
    expect(onEntityFocus).toHaveBeenCalledWith(expect.objectContaining({ graphitiEpisodeId: knowId, view: 'knowgraph' }));
    fireEvent.click(screen.getByRole('button', { name: 'Open RKLB in graph' }));
    expect(onEntityFocus).toHaveBeenLastCalledWith(expect.objectContaining({ canonicalName: 'RKLB', members: [
      { authority: 'knowgraph', entityId },
    ] }));
    expect(message.text).toContain(knowId);
  });

  it('opens assistant analytical links in the current Project without carrying another view selection', async () => {
    const currentUrl = window.location.href;
    window.history.replaceState(null, '', '/agentbuilder?projectId=project-1&workspace=analyst&analystSubject=GLD');
    try {
      render(<VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat messages={[{ role: 'assistant', speaker: 'Analyst', text: [
          '[First Solar research](analyst-entity:First%20Solar)',
          '[Evaluated bots](trading-view:quant-optimization)',
          '[Options](trading-view:designer)',
          '[Unsupported action](trading-view:trading-execute)',
        ].join('\n') }]} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors} />
      </VirtuosoMockContext.Provider>);
      scrollVirtualViewportToBottom(1, 96, 300);
      const subject = await screen.findByRole('link', { name: 'First Solar research' });
      expect(subject.getAttribute('href')).toBe('/agentbuilder?projectId=project-1&workspace=analyst&analystSubject=First+Solar');
      expect(screen.getByRole('link', { name: 'Evaluated bots' }).getAttribute('href'))
        .toBe('/agentbuilder?projectId=project-1&workspace=quant&quantView=optimization');
      expect(screen.getByRole('link', { name: 'Options' }).getAttribute('href'))
        .toBe('/agentbuilder?projectId=project-1&workspace=designer');
      expect(screen.queryByRole('link', { name: 'Unsupported action' })).toBeNull();
    } finally {
      window.history.replaceState(null, '', currentUrl);
    }
  });

  it('renders streamed GFM tables with safe source links and preserves the original content', async () => {
    const message = { role: 'assistant', text: '| Agent | Read |\n| --- | --- |\n| **Analyst** | [Source](https://example.org/) |\n\n<img src=x onerror=alert(1)>\n\n[unsafe](javascript:alert(1))' };
    const original = message.text;
    render(<VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
      <MainProjectChat messages={[message]} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors}/>
    </VirtuosoMockContext.Provider>);
    scrollVirtualViewportToBottom(1, 96, 300);
    const table = await screen.findByRole('table');
    expect(table.querySelector('td strong')?.textContent).toBe('Analyst');
    expect(table.querySelector('a')?.href).toBe('https://example.org/');
    const frame = screen.getByTestId('main-chat-message-frame');
    expect(frame.querySelector('img,script,[onerror],a[href^="javascript"]')).toBeNull();
    expect(message.text).toBe(original);
  });

  it('renders an attributed Hermes reply inline once after a history refresh, without a reply selector', async () => {
    const request = { role: 'user', text: '@Analyst give me the source' };
    const reply = { role: 'assistant', speaker: 'Analyst', text: 'Direct **answer**', rowId: 2 };
    const chat = (messages: React.ComponentProps<typeof MainProjectChat>['messages']) => (
      <VirtuosoMockContext.Provider value={{ viewportHeight: 500, itemHeight: 80 }}>
        <MainProjectChat messages={messages} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors}/>
      </VirtuosoMockContext.Provider>
    );
    const view = render(chat([request]));
    view.rerender(chat([request, reply]));
    scrollVirtualViewportToBottom(2, 80, 500);
    expect(await screen.findByText('@Analyst')).toBeTruthy();
    expect(screen.getByText('answer').tagName).toBe('STRONG');
    view.rerender(chat([request, { ...reply }]));
    expect(screen.getAllByText('@Analyst')).toHaveLength(1);
    expect(screen.getAllByTestId('main-chat-message-frame')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /Read reply|Hide reply|Agent replies|Back to conversation/ })).toBeNull();
  });

  it('keeps intraword underscores literal while retaining intentional underscore emphasis', async () => {
    render(
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[{
            role: 'assistant',
            text: [
              'MAIN_RESTORE_OK BUILDER_RESTORE_OK snake_case file_name.py',
              '_intentional emphasis_ _outer_identifier_value_',
            ].join('\n'),
            status: 'complete',
          }]}
          onSend={vi.fn()}
          knowledgeProjectId="project-1"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>,
    );
    scrollVirtualViewportToBottom(1, 96, 300);

    const frame = await screen.findByTestId('main-chat-message-frame');
    expect(frame.textContent).toContain('MAIN_RESTORE_OK');
    expect(frame.textContent).toContain('BUILDER_RESTORE_OK');
    expect(frame.textContent).toContain('snake_case');
    expect(frame.textContent).toContain('file_name.py');
    expect([...frame.querySelectorAll('em')].map(element => element.textContent)).toEqual([
      'intentional emphasis',
      'outer_identifier_value',
    ]);
  });

  it('does not show Stop before the server has supplied the active Run identity', () => {
    const onStop = vi.fn();
    render(
      <MainProjectChat
        connecting
        messages={[]}
        onSend={vi.fn()}
        onStop={onStop}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.queryByText('Connecting…')).toBeNull();
    expect(screen.queryByTestId('main-chat-active-indicator')).toBeNull();
    expect(screen.queryByText('Working…')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull();
    const send = screen.getByRole('button', { name: 'Send' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    expect(send.dataset.state).toBe('inactive');
    expect(onStop).not.toHaveBeenCalled();
  });

  it('uses one mic control for idle, listening, and explicit stop', () => {
    const onVoiceStart = vi.fn();
    const onVoiceStop = vi.fn();
    const { rerender } = render(
      <MainProjectChat
        messages={[]}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
        voicePhase="idle"
        onVoiceStart={onVoiceStart}
        onVoiceStop={onVoiceStop}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Start voice' }));
    expect(onVoiceStart).toHaveBeenCalledOnce();

    rerender(
      <MainProjectChat
        messages={[]}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
        voicePhase="listening"
        onVoiceStart={onVoiceStart}
        onVoiceStop={onVoiceStop}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Stop and transcribe voice' }));
    expect(onVoiceStop).toHaveBeenCalledOnce();
  });

  it('shows history rejoin and prevents a send until it completes', () => {
    const onSend = vi.fn();
    render(
      <MainProjectChat
        historyLoading
        messages={[]}
        onSend={onSend}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.queryByText('Loading conversation…')).toBeNull();
    expect(screen.queryByTestId('main-chat-active-indicator')).toBeNull();
    expect((screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement).disabled).toBe(true);
    const send = screen.getByRole('button', { name: 'Send' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(send);
    expect(onSend).not.toHaveBeenCalled();
  });

  it('keeps conversation identity and navigation out of Main Chat', () => {
    render(
      <MainProjectChat
        messages={[]}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.queryByTestId('main-chat-conversation-bar')).toBeNull();
    expect(screen.queryByRole('button', { name: /new chat|rejoin|conversation/i })).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
    const page = readFileSync(path.resolve(process.cwd(), 'client/src/pages/agentbuilder.tsx'), 'utf8');
    expect(page).not.toMatch(/startNewConversation|syncConversationFromUrl|setConversationId|onNewConversation/);
    expect(page).toContain('const conversationId = canvasProjectId;');
    expect(page).not.toContain('selectedConversationId(');
  });

  it('keeps delegation and preview controls out of the chat composer', () => {
    render(
      <MainProjectChat
        messages={[]}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.getAllByRole('button')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Add attachment' })).not.toBeNull();
    expect(screen.getByRole('textbox', { name: 'Message' })).not.toBeNull();
    expect(screen.queryByTestId('main-chat-current-responder')).toBeNull();
  });

  it('uses the parent-owned draft so an imported Main task reaches the one chat composer', () => {
    const onSend = vi.fn();
    function ControlledChat() {
      const [draft, setDraft] = React.useState('Imported Main task.');
      return (
        <MainProjectChat
          messages={[]}
          onSend={onSend}
          knowledgeProjectId="project-1"
          colors={colors}
          draft={draft}
          onDraftChange={setDraft}
        />
      );
    }
    render(<ControlledChat />);
    expect((screen.getByTestId('main-chat-input') as HTMLTextAreaElement).value).toBe('Imported Main task.');
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('Imported Main task.');
    expect((screen.getByTestId('main-chat-input') as HTMLTextAreaElement).value).toBe('');
  });

  it('sends the exact non-empty user text without trimming it', () => {
    const onSend = vi.fn();
    render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    fireEvent.change(screen.getByTestId('main-chat-input'), {
      target: { value: '  Exact user text.  ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('  Exact user text.  ');
  });

  it('admits one submission while the owner promise is unsettled', async () => {
    let settle: ((accepted: boolean) => void) | null = null;
    const onSend = vi.fn(() => new Promise<boolean>((resolve) => { settle = resolve; }));
    render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    fireEvent.change(screen.getByTestId('main-chat-input'), {
      target: { value: 'Send exactly once.' },
    });
    const button = screen.getByRole('button', { name: 'Send' });
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    expect(onSend).toHaveBeenCalledTimes(1);
    await act(async () => { settle?.(true); });
    expect((screen.getByTestId('main-chat-input') as HTMLTextAreaElement).value).toBe('');
  });

  it('retains the draft when the owner rejects submission before acceptance', () => {
    const onSend = vi.fn(() => false);
    render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: 'Keep this draft.' } });

    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(onSend).toHaveBeenCalledWith('Keep this draft.');
    expect(input.value).toBe('Keep this draft.');
  });

  it('wraps multiline drafts, sends on Enter and preserves Shift+Enter and composing input', () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;
    expect(input.tagName).toBe('TEXTAREA');
    expect(input.style.whiteSpace).toBe('pre-wrap');
    expect(input.style.overflowX).toBe('hidden');
    fireEvent.change(input, { target: { value: '@Builder First line\nSecond line' } });
    expect(fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })).toBe(true);
    expect(fireEvent.keyDown(input, { key: 'Enter', isComposing: true })).toBe(true);
    expect(onSend).not.toHaveBeenCalled();
    expect(fireEvent.keyDown(input, { key: 'Enter' })).toBe(false);
    expect(onSend).toHaveBeenCalledWith('@Builder First line\nSecond line');
    expect(input.value).toBe('');
  });

  it('grows and reflows the composer as its panel narrows, bounding tall drafts without visible scrollbars', () => {
    let panelWidth = 600;
    let neededHeight = 72;
    const resizeCallbacks = new Map<Element, () => void>();
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => panelWidth);
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(() => neededHeight);
    vi.stubGlobal('ResizeObserver', vi.fn(function ResizeObserverMock(
      callback: ResizeObserverCallback,
    ) {
      return {
        observe: (element: Element) => resizeCallbacks.set(
          element,
          () => callback([], {} as ResizeObserver),
        ),
        unobserve: vi.fn(),
        disconnect: vi.fn(),
      };
    }));
    render(<MainProjectChat messages={[]} onSend={vi.fn()} knowledgeProjectId="project-1" colors={colors} />);
    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;
    expect(input.style.height).toBe('72px');
    expect(input.parentElement!.hasAttribute('data-narrow')).toBe(false);
    neededHeight = 120;
    fireEvent.change(input, { target: { value: 'A wrapped draft with several lines.' } });
    expect(input.style.height).toBe('120px');
    panelWidth = 300;
    neededHeight = 180;
    act(() => resizeCallbacks.get(input.parentElement!)!());
    expect(input.style.height).toBe('180px');
    expect(getComputedStyle(input).flexBasis).toBe('100%');
    expect(getComputedStyle(input).order).toBe('-1');
    expect(input.value).toBe('A wrapped draft with several lines.');
    neededHeight = 900;
    fireEvent.change(input, { target: { value: 'Long draft. '.repeat(100) } });
    expect(Number.parseFloat(input.style.height)).toBeLessThanOrEqual(240);
    expect(input.style.overflowY).toBe('auto');
    expect(getComputedStyle(input).getPropertyValue('scrollbar-width')).toBe('none');
    panelWidth = 600;
    act(() => resizeCallbacks.get(input.parentElement!)!());
    expect(input.parentElement!.hasAttribute('data-narrow')).toBe(false);
    neededHeight = 40;
    fireEvent.change(input, { target: { value: '' } });
    expect(input.style.height).toBe('40px');
  });

  it('previews removable image files and sends the selected records through the existing composer while retaining PDF ingestion', async () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    fireEvent.click(screen.getByRole('button', { name: 'Add attachment' }));
    expect(screen.getByRole('menuitem', { name: /Attach files/ })).not.toBeNull();
    expect(screen.getByRole('menuitem', { name: /Import PDF to Project knowledge/ })).not.toBeNull();
    const files = screen.getByLabelText('Chat attachment files');
    fireEvent.change(files, { target: { files: [new File(['pixels'], 'scene.png', { type: 'image/png' })] } });
    expect(await screen.findByAltText('scene.png')).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Remove scene.png' }));
    expect(screen.queryByAltText('scene.png')).toBeNull();
    fireEvent.change(files, { target: { files: [new File(['pixels'], 'scene.png', { type: 'image/png' })] } });
    await screen.findByAltText('scene.png');
    fireEvent.change(screen.getByTestId('main-chat-input'), { target: { value: '@WorldView Inspect this image.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('@WorldView Inspect this image.', {
      images: [{ name: 'scene.png', mediaType: 'image/png', dataUrl: 'data:image/png;base64,cGl4ZWxz', kind: 'user-upload' }],
    });
    expect(screen.queryByAltText('scene.png')).toBeNull();
  });

  it('attaches Markdown skill files and images from the chat attachment picker and sends them with the message', async () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    const picker = screen.getByLabelText('Chat attachment files');
    expect((picker as HTMLInputElement).accept).toContain('.md');
    fireEvent.change(picker, { target: { files: [
      new File(['# Calm skill\nKeep routine state peripheral.'], 'calm-skill.md', { type: 'text/markdown' }),
      new File(['pixels'], 'chart.png', { type: 'image/png' }),
    ] } });
    expect(await screen.findByAltText('chart.png')).not.toBeNull();
    expect(await screen.findByText('calm-skill.md')).not.toBeNull();
    fireEvent.change(screen.getByTestId('main-chat-input'), { target: { value: 'Use this skill for later sessions.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSend).toHaveBeenCalledWith('Use this skill for later sessions.', {
      images: [{ name: 'chart.png', mediaType: 'image/png', dataUrl: 'data:image/png;base64,cGl4ZWxz', kind: 'user-upload' }],
      files: [{ name: 'calm-skill.md', text: '# Calm skill\nKeep routine state peripheral.' }],
    });
    expect(screen.queryByText('calm-skill.md')).toBeNull();
  });

  it('rejects unsupported chat attachment file types without sending', async () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    const picker = screen.getByLabelText('Chat attachment files');
    fireEvent.change(picker, { target: { files: [new File(['bytes'], 'archive.zip', { type: 'application/zip' })] } });
    await screen.findByText('Choose images, text, or Markdown files for the message. Import a PDF separately.');
    expect(screen.queryByText('archive.zip')).toBeNull();
    expect(onSend).not.toHaveBeenCalled();
  });

  it('accepts pasted images and rejects unsupported, oversized and over-count selections before sending', async () => {
    const onSend = vi.fn();
    render(<MainProjectChat messages={[]} onSend={onSend} knowledgeProjectId="project-1" colors={colors} />);
    const pasted = new File(['pixels'], 'pasted.png', { type: 'image/png' });
    fireEvent.paste(screen.getByTestId('main-chat-input'), {
      clipboardData: { items: [{ kind: 'file', type: 'image/png', getAsFile: () => pasted }] },
    });
    await screen.findByAltText('pasted.png');
    const files = screen.getByLabelText('Chat attachment files');
    fireEvent.change(files, { target: { files: [new File(['svg'], 'vector.svg', { type: 'image/svg+xml' })] } });
    await screen.findByText('Choose a PNG, JPEG, WebP or GIF image.');
    const oversized = new File(['pixels'], 'large.png', { type: 'image/png' });
    Object.defineProperty(oversized, 'size', { value: 2 * 1024 * 1024 + 1 });
    fireEvent.change(files, { target: { files: [oversized] } });
    await screen.findByText('Each image must be between 1 byte and 2 MB.');
    fireEvent.change(files, { target: { files: Array.from({ length: 4 }, () => pasted) } });
    await screen.findByText('A message can include at most 4 images.');
    expect(screen.getAllByRole('img')).toHaveLength(1);
    expect(onSend).not.toHaveBeenCalled();
  });

  it('filters the saved callable roster and completes the selected address with Tab', () => {
    render(
      <MainProjectChat
        messages={[]}
        mentionTargets={[
          {
            title: 'Builder', address: 'Builder', profile: 'builder',
          },
          {
            title: 'Trading', address: 'Trading', profile: 'trading',
          },
        ]}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: '@b' } });
    expect(screen.getByTestId('main-chat-address-Builder').textContent).toContain('@Builder');
    expect(screen.queryByTestId('main-chat-address-Trading')).toBeNull();
    fireEvent.keyDown(input, { key: 'Tab' });
    expect(input.value).toBe('@Builder ');
  });

  it('mounts only a bounded Virtuoso window for the 114-message Trading history', async () => {
    const messages = Array.from({ length: 114 }, (_, index) => ({
      role: index % 2 === 0 ? 'user' as const : 'assistant' as const,
      text: index % 5 === 0
        ? `Trading message ${index}: ${'variable height evidence '.repeat(8)}`
        : `Trading message ${index}`,
      status: 'complete' as const,
    }));

    const renderChat = (items: typeof messages) => (
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 64 }}>
        <MainProjectChat
          messages={items}
          onSend={vi.fn()}
          knowledgeProjectId="trading-project"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>
    );
    const { rerender } = render(renderChat(messages));

    scrollVirtualViewportToBottom(114, 64, 300);

    await screen.findByText('Trading message 113');
    await waitFor(() => {
      const mountedRows = screen.getAllByTestId('main-chat-message-row').length;
      expect(mountedRows).toBeGreaterThan(0);
      expect(mountedRows).toBeLessThan(114);
    });
    expect(screen.queryByText('Trading message 0')).toBeNull();

    const scroller = screen.getByTestId('main-chat-message-list');
    scroller.scrollTop = 3200;
    fireEvent.scroll(scroller);
    expect(await screen.findByRole('button', { name: 'Return to latest' })).not.toBeNull();

    const readerPosition = scroller.scrollTop;
    rerender(renderChat([
      ...messages,
      {
        role: 'assistant',
        text: 'Trading message 114',
        status: 'complete',
      },
    ]));
    Object.defineProperty(scroller, 'scrollHeight', { configurable: true, value: 115 * 64 });
    await waitFor(() => expect(scroller.scrollTop).toBe(readerPosition));
  });

  it.each(['assistant', 'user'] as const)('fills the Main lane for long %s messages and sizes short bubbles to their text', async (role) => {
    let viewportWidth = 1520;
    let notifyResize: () => void = () => undefined;
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => viewportWidth);
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      font: '',
      measureText: (text: string) => ({ width: Array.from(text).length * 7.5 }),
    } as unknown as CanvasRenderingContext2D);
    vi.stubGlobal('ResizeObserver', vi.fn(function ResizeObserverMock(
      callback: ResizeObserverCallback,
    ) {
      notifyResize = () => callback([], {} as ResizeObserver);
      return { observe: vi.fn(), unobserve: vi.fn(), disconnect: vi.fn() };
    }));

    const chat = (status: 'pending' | 'complete', text?: string) => (
      <VirtuosoMockContext.Provider value={{ viewportHeight: 300, itemHeight: 96 }}>
        <MainProjectChat
          messages={[{
            role,
            text: text ?? 'This variable-height message reflows through Pretext as Main changes width without replacing the conversation. A long message can use the expanded workspace while the same text wraps again when you drag Main back into a split view.',
            status,
          }]}
          onSend={vi.fn()}
          knowledgeProjectId="trading-project"
          colors={colors}
        />
      </VirtuosoMockContext.Provider>
    );
    const { rerender } = render(chat('pending'));
    scrollVirtualViewportToBottom(1, 96, 300);

    const frame = await screen.findByTestId('main-chat-message-frame');
    expect(frame.parentElement?.style.justifyContent).toBe(role === 'user' ? 'flex-end' : 'flex-start');
    expect(frame.style.width).toBe('100%');
    expect(screen.getByTestId('main-chat-message-row').style.width).toBe('100%');
    rerender(chat('complete'));
    expect(frame.style.width).toBe('100%');
    const scroller = screen.getByTestId('main-chat-message-list');
    scroller.scrollTop = 37;
    const readerPosition = scroller.scrollTop;
    viewportWidth = 300;
    await act(async () => notifyResize());
    expect(frame.style.width).toBe('100%');
    expect(scroller.scrollTop).toBe(readerPosition);
    viewportWidth = 1520;
    await act(async () => notifyResize());
    rerender(chat('complete', 'Short text.'));
    expect(Number.parseFloat(frame.style.width)).toBeLessThan(160);
  });

  it('shows a runtime transport failure as status instead of assistant speech', () => {
    render(
      <MainProjectChat
        messages={[]}
        error="card_tools_unavailable:cbm.search_graph"
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.getByTestId('main-chat-error').textContent)
      .toBe('card_tools_unavailable:cbm.search_graph');
    expect(screen.queryAllByText('card_tools_unavailable:cbm.search_graph')).toHaveLength(1);
  });

  it('renders and answers the Hermes approval request without replacing the composer', () => {
    const onApproval = vi.fn();
    render(
      <MainProjectChat
        messages={[]}
        pendingRequest={{
          id: 'approval-1', kind: 'approval', command: 'python card.py',
          description: 'Run the enabled Card script.', choices: ['once', 'deny'],
        }}
        onApproval={onApproval}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    expect(screen.getByTestId('main-chat-input')).not.toBeNull();
    expect(screen.getByText('python card.py')).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Approve once' }));
    expect(onApproval).toHaveBeenCalledWith('approval-1', 'once');
  });

  it('returns a multi-select clarify answer in Hermes JSON-array form', () => {
    const onClarify = vi.fn();
    render(
      <MainProjectChat
        messages={[]}
        pendingRequest={{
          id: 'clarify-1', kind: 'clarify', questions: [{
            qid: 'checks', question: 'Which checks?',
            choices: ['lint', 'tests'], multi_select: true,
          }],
        }}
        onClarify={onClarify}
        onSend={vi.fn()}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );

    fireEvent.click(screen.getByLabelText('lint'));
    fireEvent.click(screen.getByLabelText('tests'));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and continue' }));
    expect(onClarify).toHaveBeenCalledWith('clarify-1', {
      checks: JSON.stringify(['lint', 'tests']),
    });
  });

  it('shows DeepThought as shadow text and Tab accepts it without submitting', async () => {
    const onSend = vi.fn();
    const question = 'How could a finer grind change both the recovery ceiling and the mill’s operating cost? What would make that trade-off break first?';
    render(
      <MainProjectChat
        messages={[]}
        onSend={onSend}
        deepthought={question}
        knowledgeProjectId="project-1"
        colors={colors}
      />,
    );
    const input = screen.getByTestId('main-chat-input') as HTMLTextAreaElement;

    expect(input.value).toBe('');
    expect(input.placeholder).toBe(question);
    fireEvent.change(input, { target: { value: 'My own question' } });
    expect(input.value).toBe('My own question');
    expect(input.placeholder).toBe('');
    fireEvent.change(input, { target: { value: '' } });
    fireEvent.keyDown(input, { key: 'Tab' });
    expect(input.value).toBe(question);
    expect(input.placeholder).toBe('');
    expect(onSend).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: `${question} Why?` } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(onSend).toHaveBeenCalledExactlyOnceWith(`${question} Why?`));
  });

});
