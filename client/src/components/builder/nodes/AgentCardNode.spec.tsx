// @vitest-environment jsdom

// Entity: Saved Cards
// Relationship: This file verifies shared Card geometry, identity presentation, and truthful live activity badges.
// Entity: Card Topology
// Relationship: This file verifies the node renders separate orange orchestrator and blue Magnetic connection controls from saved authority.

import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import AgentCardNode from './AgentCardNode';

const { updateNodeInternals } = vi.hoisted(() => ({ updateNodeInternals: vi.fn() }));

vi.mock('@xyflow/react', () => ({
  useUpdateNodeInternals: () => updateNodeInternals,
  Handle: ({
    'aria-label': ariaLabel,
    id,
    className,
    style,
    type,
  }: {
    'aria-label'?: string;
    id?: string;
    className?: string;
    style?: React.CSSProperties;
    type?: string;
  }) => (
    <span aria-label={ariaLabel} className={className} data-handle-id={id} data-handle-type={type} style={style} />
  ),
  Position: { Left: 'left', Right: 'right' },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const baseCard = {
  id: 'card-test',
  kind: 'agent' as const,
  templateId: 'template-test',
  title: 'Test Agent',
  subtitle: 'Runtime-specific card shape',
  position: { x: 0, y: 0 },
  runtime: { kind: 'hermes' as const, mode: 'delegate' as const, profile: 'test-agent' },
};

describe('AgentCardNode shared Card geometry', () => {
  it('fits the saved job title in two lines while retaining the full title and legacy fallback', () => {
    const job = 'Performance and Strategy Researcher '.repeat(3).trim();
    const { rerender } = render(<AgentCardNode data={{ ...baseCard, professionalJob: job }} />);
    expect(screen.getByTitle(job).textContent).toBe(job);
    expect(screen.getByTitle(job).style.getPropertyValue('-webkit-line-clamp')).toBe('2');
    rerender(<AgentCardNode data={{ ...baseCard, professionalJob: ' ' }} />);
    expect(screen.getByTitle(baseCard.subtitle).textContent).toBe(baseCard.subtitle);
  });

  it('refreshes connection geometry when a Card crosses the bus, but not for a same-side move', () => {
    const { rerender } = render(<AgentCardNode data={{ ...baseCard, busX: 140,
      position: { x: 300, y: 200 } }} />);
    expect(screen.getByLabelText('Test Agent Magnetic worker output').style.left).toBe('-7px');
    updateNodeInternals.mockClear();

    rerender(<AgentCardNode data={{ ...baseCard, busX: 140, position: { x: -120, y: 200 } }} />);
    expect(screen.getByLabelText('Test Agent Magnetic worker output').style.right).toBe('-7px');
    expect(updateNodeInternals).toHaveBeenCalledExactlyOnceWith(baseCard.id);
    updateNodeInternals.mockClear();

    rerender(<AgentCardNode data={{ ...baseCard, busX: 140, position: { x: -180, y: 220 } }} />);
    expect(updateNodeInternals).not.toHaveBeenCalled();

    rerender(<AgentCardNode data={{ ...baseCard, busX: 140, position: { x: 300, y: 220 } }} />);
    expect(updateNodeInternals).toHaveBeenCalledExactlyOnceWith(baseCard.id);
  });

  it('remeasures handles when saved orchestration authority adds or removes its connector', () => {
    const { rerender } = render(<AgentCardNode data={baseCard} />);
    updateNodeInternals.mockClear();
    rerender(<AgentCardNode data={{ ...baseCard, runtimeOptions: { orchestrator: true } }} />);
    expect(updateNodeInternals).toHaveBeenCalledExactlyOnceWith(baseCard.id);
    updateNodeInternals.mockClear();
    rerender(<AgentCardNode data={baseCard} />);
    expect(updateNodeInternals).toHaveBeenCalledExactlyOnceWith(baseCard.id);
  });

  it.each([
    ['worldview-card', 'worldview', 'worldview'],
    ['designer-card', 'agent-gjt2ed', 'designer'],
    ['quant-card', 'quant-analyst', 'quant'],
    ['analyst-card', 'signal-analyst', 'analyst'],
    ['card_trading_workbench', 'trading', 'trading'],
    ['think-card', 'thinkgraph', 'knowledge'],
    ['know-card', 'knowgraph', 'knowledge'],
  ])('renders the same resolved idle workspace glyph on %s', (id, profile, workspace) => {
    const { container } = render(<AgentCardNode data={{ ...baseCard, id,
      title: 'Renamed Card', runtime: { kind: 'hermes', mode: 'delegate', profile } }} />);
    const mark = container.querySelector('[data-card-ui-icon]') as HTMLElement;
    expect(mark.dataset.cardUiIcon).toBe(workspace);
    expect(mark.dataset.iconState).toBe('inactive');
    expect(mark.getAttribute('aria-hidden')).toBe('true');
    expect(mark.style.pointerEvents).toBe('none');
    expect(mark.style.opacity).toBe('0.52');
    expect(mark.style.width).toBe('20px');
    expect(mark.style.color).toBe('rgb(208, 208, 208)');
    if (workspace === 'worldview') expect(mark.style.filter).toContain('grayscale(1)');
    expect(mark.querySelector('[data-professional-icon]')).not.toBeNull();
    expect(mark.querySelector(workspace==='worldview'?'canvas':'svg')).not.toBeNull();
    expect(screen.getByText('Renamed Card')).toBeTruthy();
    expect((container.firstElementChild as HTMLElement).style.width).toBe('124px');
  });

  it('uses gray, orange selection/focus, blue running and restores state after completion', () => {
    const data = {...baseCard, runtime:{...baseCard.runtime,profile:'bear'},
      runtimeOptions:{tools:['trading.pick_stocks']}};
    const {container, rerender} = render(<AgentCardNode data={data} selected/>);
    const mark = container.querySelector('[data-card-ui-icon="hedger"]') as HTMLElement;
    expect(mark.querySelector('[data-professional-icon="hedger"]')).not.toBeNull();
    expect(mark.dataset.running).toBe('false');
    expect(mark.dataset.iconState).toBe('selected');
    expect(mark.style.color).toBe('rgb(221, 167, 125)');
    expect(mark.style.opacity).toBe('1');
    rerender(<AgentCardNode data={{...data,isRuntimeActive:true}} selected/>);
    expect(mark.dataset.running).toBe('true');
    expect(mark.dataset.iconState).toBe('running');
    expect(mark.style.color).toBe('rgb(34, 184, 199)');
    rerender(<AgentCardNode data={{...data,isRuntimeActive:true}}/>);
    expect(mark.dataset.iconState).toBe('running');
    rerender(<AgentCardNode data={{...data,isRuntimeActive:false}} selected/>);
    expect(mark.dataset.iconState).toBe('selected');
    expect(mark.style.color).toBe('rgb(221, 167, 125)');
    rerender(<AgentCardNode data={{...data,isRuntimeActive:false}}/>);
    expect(mark.dataset.iconState).toBe('inactive');
    expect(mark.style.color).toBe('rgb(208, 208, 208)');
    expect(mark.style.opacity).toBe('0.52');
    rerender(<AgentCardNode data={{...data,isInspecting:true}}/>);
    expect(mark.dataset.iconState).toBe('selected');
    expect(mark.style.color).toBe('rgb(221, 167, 125)');
  });

  it('removes the glyph for No Icon and keeps custom artwork selections on ThinkGraph, KnowGraph and Designer', () => {
    for (const profile of ['thinkgraph', 'knowgraph', 'agent-gjt2ed']) {
      const { container, unmount } = render(<AgentCardNode data={{
        ...baseCard,
        id: `${profile}-no-icon`,
        runtime: { kind: 'hermes', mode: 'delegate', profile },
        professionalIcon: 'quant',
        professionalIconEnabled: false,
      }} />);
      expect(container.querySelector('[data-card-ui-icon]')).toBeNull();
      unmount();
    }
    const { container } = render(<AgentCardNode data={{
      ...baseCard,
      id: 'designer-presenter',
      runtime: { kind: 'hermes', mode: 'delegate', profile: 'agent-gjt2ed' },
      professionalIcon: 'presenter',
      professionalIconEnabled: true,
    }} />);
    expect(container.querySelector('[data-card-ui-icon]')?.getAttribute('data-card-ui-icon')).toBe('presenter');
    expect(container.querySelector('svg[data-professional-icon="presenter"]')).not.toBeNull();
  });

  it('does not infer an agent UI from a title or add interaction to its mark', () => {
    const { container } = render(<AgentCardNode data={{ ...baseCard, title: 'Trader WorldView',
      runtime: { kind: 'hermes', mode: 'delegate', profile: 'ordinary' } }} />);
    expect(container.querySelector('[data-card-ui-icon]')).toBeNull();
    expect(container.querySelector('button')).toBeNull();
  });

  it('shows one orange connector only on saved orchestrators and keeps ordinary Card inputs on the normal port', () => {
    const card = { ...baseCard, runtime: { kind: 'hermes' as const, mode: 'delegate' as const, profile: 'receiver' } };
    const { rerender } = render(<AgentCardNode data={card} />);
    expect(screen.queryByLabelText('Test Agent orchestrator connector')).toBeNull();
    expect(screen.getByLabelText('Test Agent Magnetic worker output')).not.toBeNull();
    expect(screen.queryByLabelText('Test Agent bot input')).toBeNull();
    expect(screen.getByLabelText('Test Agent input').getAttribute('data-handle-type')).toBe('target');
    rerender(<AgentCardNode data={{
      ...card,
      title: 'Main',
      runtime: { kind: 'hermes', mode: 'main', profile: 'main' },
    }} />);
    const directHandle = screen.getByLabelText('Main orchestrator connector');
    expect(directHandle.getAttribute('data-handle-id')).toBe('card-control');
    expect(directHandle.getAttribute('data-handle-type')).toBe('source');
    rerender(<AgentCardNode data={{
      ...card,
      runtimeOptions: { orchestrator: true },
    }} />);
    expect(screen.getByLabelText('Test Agent orchestrator connector').getAttribute('data-handle-id')).toBe('card-control');
    rerender(<AgentCardNode data={{
      ...card,
      title: 'Main',
      runtime: { kind: 'hermes', mode: 'main', profile: 'main' },
      enabled: false,
    }} />);
    expect(screen.queryByLabelText('Main orchestrator connector')).toBeNull();
  });

  it('keeps Main and ordinary agents on the same compact rounded Card geometry', () => {
    const { container, rerender } = render(
      <AgentCardNode
        data={{ ...baseCard, runtime: { kind: 'hermes', mode: 'delegate', profile: 'delegate' } }}
      />,
    );
    const card = container.firstElementChild as HTMLElement;
    expect(card.style.width).toBe('124px');
    expect(card.style.minHeight).toBe('90px');
    expect(card.dataset.cardShape).toBe('rounded');
    expect(screen.queryByTestId('main-card-hexagon')).toBeNull();

    rerender(<AgentCardNode data={{
      ...baseCard,
      title: 'Main',
      runtime: { kind: 'hermes', mode: 'main', profile: 'main' },
    }} />);
    expect(card.style.width).toBe('124px');
    expect(card.style.minHeight).toBe('90px');
    expect(card.dataset.cardShape).toBe('rounded');
    expect(screen.queryByTestId('main-card-hexagon')).toBeNull();
    expect(screen.getByLabelText('Main orchestrator connector')).not.toBeNull();
  });

  it('keeps ordinary Cards rounded and never enables Magnetic orange output', () => {
    const { container, rerender } = render(<AgentCardNode data={{
      ...baseCard,
      runtime: { kind: 'hermes', mode: 'delegate', profile: 'signal' },
    }} />);
    expect((container.firstElementChild as HTMLElement).dataset.cardShape).toBe('rounded');
    expect(screen.queryByLabelText('Test Agent orchestrator connector')).toBeNull();

    rerender(<AgentCardNode data={{
      ...baseCard,
      title: 'Magnetic',
      runtime: { kind: 'hermes', mode: 'magentic_one', profile: 'card_magentic' },
    }} />);
    expect(screen.queryByLabelText('Magnetic orchestrator connector')).toBeNull();
  });

  it('shows only the live numeric agent count beside the Card name', () => {
    render(
      <AgentCardNode
        data={{
          ...baseCard,
          runtime: { kind: 'hermes', mode: 'delegate', profile: 'test-agent' },
          activeAgentCount: 3,
          isRuntimeActive: true,
        }}
      />,
    );

    const badge = screen.getByTestId('active-agent-count');
    expect(badge.textContent).toBe('3');
    expect(screen.getByText('Test Agent').parentElement?.contains(badge)).toBe(true);
    expect(screen.queryByTestId('task-board-card-run-status')).toBeNull();
    expect(document.body.textContent).not.toContain('Root');
    expect(document.body.textContent).not.toContain('tasks');
    expect(document.body.textContent).not.toContain('Tokens');
    expect(document.body.textContent).not.toContain('STATUS');
  });

  it('shows no badge when dormant or finished and preserves the existing runtime glow', () => {
    const { container, rerender } = render(
      <AgentCardNode
        data={{
          ...baseCard,
          runtime: { kind: 'hermes', mode: 'delegate', profile: 'delegate' },
          activeAgentCount: 1,
          isRuntimeActive: true,
        }}
      />,
    );
    const card = container.firstElementChild as HTMLElement;
    const activeShadow = card.style.boxShadow;
    expect(screen.getByTestId('active-agent-count').textContent).toBe('1');
    expect(activeShadow).toContain('rgba(55,173,170');
    expect(activeShadow).not.toContain('221, 167, 125');

    rerender(
      <AgentCardNode
        data={{
          ...baseCard,
          runtime: { kind: 'hermes', mode: 'delegate', profile: 'delegate' },
          activeAgentCount: 0,
          isRuntimeActive: false,
        }}
      />,
    );
    expect(screen.queryByTestId('active-agent-count')).toBeNull();
    expect(card.style.boxShadow).not.toBe(activeShadow);
  });

  it('does not project historical learning counts as live Card activity', () => {
    render(
      <AgentCardNode
        data={{
          ...baseCard,
          runtime: { kind: 'hermes', mode: 'delegate', profile: 'delegate' },
        }}
      />,
    );
    expect(screen.queryByTestId('card-learning-indicator')).toBeNull();
    expect(screen.queryByTestId('active-agent-count')).toBeNull();
  });
});
