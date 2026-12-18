/**
 * Entity: Agent Builder
 * Relationship: Verifies optional rail icons follow workspace preferences and enabled connections.
 * Entity: Saved Cards
 * Relationship: Preserves stable Card identification and proves KnowGraph alone cannot enable Graphs.
 */
import { describe, expect, it } from 'vitest';
import type { AgentCardInstance, DeckDocument } from '../../../types/agentgraph';
import {
  cardRailWorkspace,
  deriveVisibleRailItems,
  isWorldViewCard,
  PROFESSIONAL_ICONS,
  professionalIcon,
  resolveProfessionalIconSelection,
} from './railVisibility';

const card = (id: string, profile: string): AgentCardInstance => ({
  id, title: profile, role: '', prompt: '', templateId: 'template_assist',
  runtime: { kind: 'hermes', mode: 'delegate', profile }, runtimeOptions: {}, position: { x: 0, y: 0 },
});
const main = card('card_main_chat', 'main');
const worldView = card('generated-worldview-id', 'worldview');
const worldSignals = card('card_worldsignals_agent', 'worldsignals');
const trading = card('card_trading_workbench', 'trading');
const quant = card('saved-quant-id', 'quant-analyst');
const analyst = card('saved-analyst-id', 'signal-analyst');
const think = card('card_thinkgraph', 'thinkgraph');
const know = card('card_knowgraph', 'knowgraph');
const nodes = [main, worldView, worldSignals, trading, quant, analyst, think, know];
const hidden = { showKnowledge: false, showWorldview: false, showTrading: false, showQuant:false, showAnalyst:false, showHedger:false, showDesigner:false };
const wire = (target: string, edgeType: 'flow' | 'magentic_option' = 'flow'): DeckDocument['edges'][number] =>
  ({ id: target, source: main.id, target, edgeType });

describe('product rail visibility', () => {
  it('exposes the connected Designer only while its workspace is enabled', () => {
    const designer = card('designer-id','agent-gjt2ed');
    const deck = { nodes: [main, designer], edges: [wire(designer.id)] };
    expect(deriveVisibleRailItems({ deck })).toEqual({ ...hidden, showDesigner: true });
    designer.workspaceEnabled = false;
    expect(deriveVisibleRailItems({ deck })).toEqual(hidden);
  });
  it('recognizes WorldView by its stable profile, not its Card id', () => {
    expect(isWorldViewCard(worldView)).toBe(true);
    expect(isWorldViewCard({ ...worldView, id: 'another-id' })).toBe(true);
    expect(isWorldViewCard(worldSignals)).toBe(false);
  });

  it('hides disconnected optional surfaces even while their Cards still exist', () => {
    expect(deriveVisibleRailItems({ deck: { nodes, edges: [] } })).toEqual(hidden);
  });

  it('defaults an assigned workspace on and respects an explicit opt-out on a connected Card', () => {
    expect(cardRailWorkspace(trading)).toBe('trading');
    expect(cardRailWorkspace(worldSignals)).toBeNull();
    const edges = [wire(trading.id), wire(quant.id), wire(worldSignals.id)];
    expect(deriveVisibleRailItems({ deck: { nodes, edges } })).toEqual({
      ...hidden, showTrading: true, showQuant: true,
    });
    const unchecked = nodes.map(node => node.id === trading.id ? { ...node, workspaceEnabled: false } : node);
    expect(deriveVisibleRailItems({ deck: { nodes: unchecked, edges } })).toEqual({ ...hidden, showQuant: true });
  });

  it.each(['flow', 'magentic_option'] as const)('accepts an enabled %s wire and reacts to disconnect/reconnect', edgeType => {
    const edges = [worldView, worldSignals, trading, quant, analyst, think].map(node => wire(node.id, edgeType));
    const deck = { nodes, edges };
    const shown = { ...hidden, showKnowledge: true, showWorldview: true, showTrading: true, showQuant:true, showAnalyst:true };
    expect(deriveVisibleRailItems({ deck })).toEqual(shown);
    expect(deriveVisibleRailItems({ deck: { ...deck, edges: [] } })).toEqual(hidden);
    expect(deriveVisibleRailItems({ deck })).toEqual(shown);
  });

  it('uses ThinkGraph alone for Graphs, independently of KnowGraph', () => {
    expect(deriveVisibleRailItems({ deck: { nodes, edges: [wire(know.id)] } }).showKnowledge).toBe(false);
    expect(deriveVisibleRailItems({ deck: { nodes, edges: [wire(think.id)] } }).showKnowledge).toBe(true);
  });

  it('ignores disabled Cards, disabled wires, dangling endpoints and self-wires', () => {
    for (const deck of [
      { nodes: nodes.map(node => ({ ...node, enabled: false })), edges: [wire(worldView.id)] },
      { nodes, edges: [{ ...wire(worldView.id), enabled: false }] },
      { nodes, edges: [{ ...wire(worldView.id), edgeType: 'invalid' as const }] },
      { nodes, edges: [{ ...wire(worldView.id), source: 'missing' }] },
      { nodes, edges: [{ ...wire(worldView.id), source: worldView.id }] },
      { nodes: nodes.map(node => node.id === main.id ? { ...node, enabled: false } : node), edges: [wire(worldView.id)] },
    ]) expect(deriveVisibleRailItems({ deck })).toEqual(hidden);
  });

  it('keeps an icon while another valid connection remains, regardless of edge direction', () => {
    expect(deriveVisibleRailItems({ deck: { nodes, edges: [
      { ...wire(worldView.id), enabled: false },
      { id: 'reverse', source: worldView.id, target: main.id, edgeType: 'flow' },
    ] } }).showWorldview).toBe(true);
  });

  it('resolves one selector-representable glyph for workspaces, legacy fields, aliases and No Icon', () => {
    const designer = card('designer-id', 'agent-gjt2ed');
    const hedger = card('hedger-id', 'bear');
    hedger.runtimeOptions = { tools: ['trading.pick_stocks'] };
    for (const [entry, expected] of [
      [think, 'knowledge'], [know, 'knowledge'], [designer, 'designer'],
      [hedger, 'hedger'], [worldView, 'worldview'], [analyst, 'analyst'],
      [quant, 'quant'], [trading, 'trading'], [main, null],
    ] as const) {
      const resolved = resolveProfessionalIconSelection(entry);
      expect(resolved).toBe(expected);
      if (resolved) expect(Object.hasOwn(PROFESSIONAL_ICONS, resolved)).toBe(true);
    }
    expect(resolveProfessionalIconSelection({ ...think, professionalIcon: 'book' })).toBe('book');
    expect(resolveProfessionalIconSelection({ ...know, professionalIcon: 'thinkgraph' })).toBe('knowledge');
    expect(professionalIcon({ ...designer, professionalIcon: 'presenter', professionalIconEnabled: true })).toBe('presenter');
    expect(professionalIcon({ ...designer, professionalIcon: 'presenter' })).toBe('presenter');
    expect(resolveProfessionalIconSelection({
      ...designer, professionalIcon: 'quant', professionalIconEnabled: false,
    })).toBeNull();
    expect(resolveProfessionalIconSelection({
      ...designer, professionalIconEnabled: false,
    })).toBeNull();
  });
});
