/**
 * Entity: Agent Builder
 * Relationship: Identifies saved Cards' associated workspaces and derives optional rail visibility from enabled identities and wires without changing execution authority.
 * Entity: Saved Cards
 * Relationship: Shows optional rail icons for enabled, connected Cards whose workspace is checked; ThinkGraph owns the combined Graphs icon.
 */

import type {
  AgentCardInstance,
  DeckDocument,
} from '../../../types/agentgraph';

function isTradingAgentCard(card: AgentCardInstance | null | undefined): boolean {
  return card?.id === 'card_trading_workbench';
}

export function isWorldViewCard(
  card: AgentCardInstance | null | undefined,
): boolean {
  return card?.runtime.kind === 'hermes' && card.runtime.profile === 'worldview';
}

export function isQuantCard(card: AgentCardInstance | null | undefined): boolean {
  return card?.runtime.kind === 'hermes' && card.runtime.profile === 'quant-analyst';
}

export function isAnalystCard(card: AgentCardInstance): boolean {
  return card.runtime.kind === 'hermes' && card.runtime.profile === 'signal-analyst';
}

export function cardWorkspace(card: AgentCardInstance): 'worldview' | 'trading' | 'knowledge' | 'quant' | 'analyst' | null {
  if (isWorldViewCard(card)) return 'worldview';
  if (isTradingAgentCard(card)) return 'trading';
  if (isQuantCard(card)) return 'quant';
  if (isAnalystCard(card)) return 'analyst';
  if (card.runtime.kind === 'hermes' && ['thinkgraph', 'knowgraph'].includes(card.runtime.profile)) return 'knowledge';
  return null;
}

export function cardRailWorkspace(card: AgentCardInstance) {
  const workspace = cardWorkspace(card);
  return workspace === 'knowledge' && card.runtime.profile !== 'thinkgraph' ? null : workspace;
}

type ProgressiveRailVisibility = {
  showKnowledge: boolean;
  showWorldview: boolean;
  showTrading: boolean;
  showQuant: boolean;
  showAnalyst: boolean;
};

function hasConnectedEnabledCard(
  deck: Pick<DeckDocument, 'nodes' | 'edges'>,
  predicate: (card: AgentCardInstance) => boolean,
): boolean {
  return deck.nodes.some((node) => (
    node.enabled !== false
    && node.workspaceEnabled !== false
    && predicate(node)
    && deck.edges.some((edge) => (
      edge.enabled !== false
      && edge.edgeType !== 'invalid'
      && (edge.source === node.id || edge.target === node.id)
      && deck.nodes.some(other => other.id !== node.id && other.enabled !== false
        && other.id === (edge.source === node.id ? edge.target : edge.source))
    ))
  ));
}

export function deriveVisibleRailItems({
  deck,
}: {
  deck: Pick<DeckDocument, 'nodes' | 'edges'>;
}): ProgressiveRailVisibility {
  return {
    showKnowledge: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'knowledge'),
    showWorldview: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'worldview'),
    showTrading: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'trading'),
    showQuant: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'quant'),
    showAnalyst: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'analyst'),
  };
}
