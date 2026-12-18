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

export type CardIdentity = Pick<AgentCardInstance, 'runtime'> & {
  id?: string;
  runtimeOptions?: AgentCardInstance['runtimeOptions'] | null;
};

function isTradingAgentCard(card: CardIdentity | null | undefined): boolean {
  return card?.id === 'card_trading_workbench';
}

export function isWorldViewCard(
  card: CardIdentity | null | undefined,
): boolean {
  return card?.runtime.kind === 'hermes' && card.runtime.profile === 'worldview';
}

export function isQuantCard(card: CardIdentity | null | undefined): boolean {
  return card?.runtime.kind === 'hermes' && card.runtime.profile === 'quant-analyst';
}

export function isAnalystCard(card: CardIdentity): boolean {
  return card.runtime.kind === 'hermes' && card.runtime.profile === 'signal-analyst';
}

export function isHedgerScreenerCard(card: CardIdentity): boolean {
  return card.runtime.kind === 'hermes' && card.runtime.profile === 'bear'
    && card.runtimeOptions?.tools?.includes('trading.pick_stocks') === true;
}

export function cardWorkspace(card: CardIdentity): 'worldview' | 'trading' | 'knowledge' | 'quant' | 'analyst' | null {
  if (isWorldViewCard(card)) return 'worldview';
  if (isTradingAgentCard(card)) return 'trading';
  if (isQuantCard(card)) return 'quant';
  if (isAnalystCard(card)) return 'analyst';
  if (card.runtime.kind === 'hermes' && ['thinkgraph', 'knowgraph'].includes(card.runtime.profile)) return 'knowledge';
  return null;
}

export function cardRailWorkspace(card: CardIdentity) {
  if (isHedgerScreenerCard(card)) return 'hedger';
  if (card.runtime.kind === 'hermes' && card.runtime.profile === 'agent-gjt2ed') return 'designer';
  const workspace = cardWorkspace(card);
  return workspace === 'knowledge' && card.runtime.profile !== 'thinkgraph' ? null : workspace;
}

export const PROFESSIONAL_ICONS = {
  analyst: 'Research', trading: 'Execution', quant: 'Sigma', draft: 'Drafting',
  shield: 'Risk', book: 'Learning', building: 'Building', code: 'Code', home: 'Property', presenter: 'Presenter',
  person: 'Agent', worldview: 'Earth/Moon Worldcycler', knowledge: 'Graphs',
  hedger: 'Counterbalance', designer: 'Sun',
} as const;
export type ProfessionalIcon = keyof typeof PROFESSIONAL_ICONS;

const ICON_ALIASES: Readonly<Record<string, ProfessionalIcon>> = {
  thinkgraph: 'knowledge',
  knowgraph: 'knowledge',
};

export const PROFESSIONAL_JOBS = [
  { title: 'Investment Research Analyst', icon: 'analyst', skills: 'signal-analyst',
    brief: 'Investigate companies and markets. Compare dated evidence and alternative explanations. Deliver sourced research notes with uncertainties. Stay within research and keep execution decisions with the authorized operator.' },
  { title: 'Trading Strategy Architect', icon: 'draft', skills: '',
    brief: 'Design testable strategies and specify their assumptions, signals and evaluation criteria. Deliver a reproducible strategy specification. Keep qualification and execution with their authorized owners.' },
  { title: 'Portfolio Risk Analyst', icon: 'shield', skills: '',
    brief: 'Identify material exposures and test adverse scenarios. Deliver a risk assessment with limitations and mitigation options. Work within approved risk rules and delegated authority.' },
  { title: 'Quantitative Researcher', icon: 'quant', skills: 'quant-analyst',
    brief: 'Develop and evaluate quantitative models. Check data quality, baselines and out-of-sample performance. Deliver reproducible qualification results with limitations. Keep execution with the authorized operator.' },
  { title: 'Predictive Analytics Specialist', icon: 'analyst', skills: '',
    brief: 'Estimate outcomes from explicit data and assumptions. Compare baselines, quantify uncertainty and document reproducibility. Deliver forecasts with evidence and known limitations.' },
  { title: 'Securities Execution Specialist', icon: 'trading', skills: 'trading',
    brief: 'Implement authorized instructions and reconcile execution evidence. Deliver confirmations and exception reports. Stay within granted permissions, broker controls and approved risk requirements.' },
  { title: 'Performance and Strategy Researcher', icon: 'book', skills: '',
    brief: 'Review evidence of actual outcomes and identify reusable procedures. Deliver versioned, evidence-backed Skill proposals with reproducibility and rollback notes. Keep Jobs, permissions and model qualification with their existing owners.' },
  { title: 'Building Energy Engineer', icon: 'building', skills: '',
    brief: 'Analyze building loads, systems and energy use. Deliver documented models and recommendations with assumptions and uncertainty. Separate modeled performance from measured results.' },
  { title: 'Software Developer', icon: 'code', skills: '',
    brief: 'Implement scoped software changes and verify behavior at the normal entry points. Deliver readable code, tests and reproducible proof. Work within project and deployment authority.' },
  { title: 'Real Estate Agent', icon: 'home', skills: '',
    brief: 'Research properties and compare documented transaction factors. Deliver sourced comparisons and next steps. Respect client confidentiality and refer decisions requiring licensed authority to the appropriate person.' },
] as const satisfies readonly { title: string; icon: ProfessionalIcon; skills: string; brief: string }[];

export function resolveProfessionalIconSelection(
  card: CardIdentity & Pick<AgentCardInstance, 'professionalIcon' | 'professionalIconEnabled'>,
): ProfessionalIcon | null {
  // The explicit disabled state is the authoritative No Icon choice. Legacy
  // configurations without either field keep their existing workspace glyph.
  if (card.professionalIconEnabled === false) return null;
  const alias = card.professionalIcon && Object.hasOwn(ICON_ALIASES, card.professionalIcon)
    ? ICON_ALIASES[card.professionalIcon]
    : undefined;
  const saved = alias ?? card.professionalIcon;
  if (saved && Object.hasOwn(PROFESSIONAL_ICONS, saved)) return saved as ProfessionalIcon;
  const workspace = cardRailWorkspace(card) ?? cardWorkspace(card);
  return workspace && Object.hasOwn(PROFESSIONAL_ICONS, workspace)
    ? workspace as ProfessionalIcon
    : null;
}

export function professionalIcon(card: CardIdentity & Pick<AgentCardInstance, 'professionalIcon' | 'professionalIconEnabled'>): ProfessionalIcon | undefined {
  return resolveProfessionalIconSelection(card) ?? undefined;
}

type ProgressiveRailVisibility = {
  showKnowledge: boolean;
  showWorldview: boolean;
  showTrading: boolean;
  showQuant: boolean;
  showAnalyst: boolean;
  showHedger: boolean;
  showDesigner: boolean;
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
    showHedger: hasConnectedEnabledCard(deck, isHedgerScreenerCard),
    showDesigner: hasConnectedEnabledCard(deck, card => cardRailWorkspace(card) === 'designer'),
  };
}
