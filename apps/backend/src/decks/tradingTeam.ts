/**
 * Entity: Projects
 * Relationship: Builds the optional fresh Trading Team from reviewed role definitions and the six source-default Cards without consulting another Project.
 * Entity: Trading
 * Relationship: Assigns the seven specialist profiles their research capabilities and an unapproved, zero-budget paper configuration.
 * Entity: Card Topology
 * Relationship: Preserves the starter flows and adds Main's direct connections and seven Magnetic specialists with fresh wire IDs.
 */

import { randomUUID } from 'node:crypto';
import type { DeckCard, DeckDocument } from '../types';
import { createDefaultProjectDeck, DEFAULT_SUBAGENT_MODEL, readDefaultCardPrompt } from './defaultProjectDeck';

const sources = ['graphiti.search_knows', 'graphiti.get_entity_knows', 'graphiti.get_know'];
const documents = ['documents.search', 'documents.get_passage'];
const prices = ['get_market_snapshot', 'get_historical_bars'];
const options = ['trading.options_get_chain', 'trading.options_get_strikes', 'trading.options_get_greeks',
  'trading.options_evaluate_market', 'trading.options_calculate_multileg_price'];
const records = ['project.retrieve', 'agentgraph.read'];
const charts = ['trading.chart_inspect', 'trading.chart_candles', 'trading.chart_image'];

// These pairs are the stable Card/profile bindings used by the actual Trading
// workspaces and storage owners. Each Project receives its own revisions and AGE vertices.
const specialists = [
  {
    id: 'card_trading_workbench', profile: 'trading', title: 'Trader', subtitle: 'Portfolio review',
    position: { x: 255, y: 497 }, socket: 'bus-out-6', skills: ['trading', 'hermes-agent'],
    tools: [...prices, ...records, ...charts, 'trading.get_state', 'trading.read_evidence', 'trading.read_bot_contracts',
      'trading.list_bots', 'trading.get_backtest', 'trading.options_backtest', 'trading.options_candidates',
      'trading.ticker_status', 'trading.order_history',
      'agentgraph.publish', 'agentgraph.submit_work'],
  },
  {
    id: 'card_713f345e67ce4fbf', profile: 'worldview', title: 'WorldView', subtitle: 'External events',
    position: { x: 453, y: 235 }, socket: 'bus-out-3', skills: ['worldview', 'hermes-agent'],
    tools: [...records, ...prices, 'worldview.read', 'worldview.action', 'graphiti.get_know',
      'worker.read', 'worker.write', 'agentgraph.publish', 'agentgraph.submit_work'],
  },
  {
    id: 'card_13fba035c83b4823', profile: 'signal-analyst', title: 'Analyst', subtitle: 'Investment research',
    position: { x: 472, y: 114 }, socket: 'bus-out-1', skills: ['signal-analyst', 'hermes-agent'],
    tools: [...records, ...sources, ...documents, ...prices, ...charts, 'engraphis_get_memory', 'worldview.read',
      'trading.list_bots', 'trading.read_evidence', 'trading.event_markets', 'trading.options_candidates',
      'trading.ticker_status', 'trading.discover_stocks', 'trading.pick_stocks',
      'agentgraph.publish', 'agentgraph.submit_work'],
  },
  {
    id: 'card_da2591b04e8e41e7', profile: 'quant-analyst', title: 'Quant', subtitle: 'Models and backtests',
    position: { x: 405, y: 375 }, socket: 'bus-out-5', skills: ['quant-analyst', 'hermes-agent'],
    tools: [...records, ...prices, ...options, ...charts, 'calculator', 'trading.list_bots', 'trading.backtest', 'trading.options_backtest',
      'trading.get_backtest', 'trading.compare_proposals', 'trading.read_evidence', 'trading.calibrain_evaluate',
      'portfolio.risk_distribution', 'backtest_market_bars', 'trading.forecast_candles', 'trading.forecast_price_path',
      'trading.forecast_return', 'trading.forecast_direction', 'trading.forecast_volatility',
      'trading.forecast_return_distribution', 'trading.market_quote', 'trading.market_last_price',
      'trading.market_historical_prices', 'trading.define_bot', 'agentgraph.publish', 'agentgraph.submit_work',
      'trading.read_bot_contracts', 'engraphis_get_memory',
      'graphiti.get_know', 'trading.jev_market_direction_sequence', 'trading.options_candidates', 'trading.ticker_status'],
  },
  {
    id: 'card_bear_f4262e1a', profile: 'bear', title: 'Hedger', subtitle: 'Screens and alternatives',
    position: { x: 267, y: 298 }, socket: 'bus-out-4',
    tools: [...records, ...sources, ...prices, 'engraphis_get_memory', 'trading.market_quote',
      'trading.options_get_chain', 'trading.technical_setup', 'trading.discover_stocks', 'trading.pick_stocks',
      'trading.read_evidence', 'trading.options_candidates', 'trading.ticker_status', 'trading.list_bots'],
  },
  {
    id: 'card_assist_gjt2ed', profile: 'agent-gjt2ed', title: 'Designer', subtitle: 'Strategy design',
    position: { x: 278, y: 132 }, socket: 'bus-out-2',
    tools: [...records, ...sources, ...prices, ...options, ...documents, ...charts, 'trading.market_quote',
      'trading.market_last_price', 'trading.market_historical_prices', 'trading.read_evidence',
      'current_datetime', 'calculator'],
  },
  {
    id: 'card_assist_xvhztm', profile: 'agent-xvhztm', title: 'Learner', subtitle: 'Outcome review',
    position: { x: -68, y: 357 }, socket: 'bus-in-4',
    additionalToolsets: ['session_search', 'learner-learning'],
    tools: ['project.retrieve', 'agentgraph.inspect', 'trading.read_closed_trade', 'trading.read_evidence',
      'agentgraph.publish', 'agentgraph.submit_work', 'worker.read', 'worker.write'],
  },
];

const corePositions: Record<string, DeckCard['position']> = {
  card_main_chat: { x: 74, y: -93 }, builder: { x: -72, y: -268 }, card_thinkgraph: { x: -256, y: 27 },
  card_magentic: { x: 140, y: 120 }, card_team: { x: -295, y: -187 }, card_knowgraph: { x: -319, y: -87 },
};

const paperSettings = {
  schemaVersion: 'trading.card.v1',
  trading: {
    paperOnly: true, executionApproved: false, paperBudgetUsd: 0, allocationPerJobPercent: 0,
    maxConcurrentJobs: 3, maxOpenPositions: 0, maxPlanLossPercent: 0, maxDailyLossPercent: 0,
    minimumConfidencePercent: 70, minimumRiskReward: 2, evaluationCadenceSeconds: 60, staleDataSeconds: 90,
  },
};

export function createTradingTeamDeck(): DeckDocument {
  const deck = createDefaultProjectDeck();
  for (const card of deck.nodes) card.position = { ...corePositions[card.id] };
  deck.edges = deck.edges.map(edge => ({ ...edge, id: randomUUID(), sourceHandle: 'card-control' }));
  for (const target of ['card_thinkgraph', 'card_knowgraph', 'card_magentic']) {
    deck.edges.push({ id: randomUUID(), source: 'card_main_chat', sourceHandle: 'card-control', target, edgeType: 'flow' });
  }
  for (const role of specialists) {
    const trader = role.profile === 'trading';
    const prompt = readDefaultCardPrompt(role.title.toLowerCase() + '.md');
    deck.nodes.push({
      id: role.id, kind: 'agent', templateId: trader ? 'template_trading_workbench' : 'template_assist',
      title: role.title, subtitle: role.subtitle, position: { ...role.position }, parentGraphId: null, prompt,
      runtime: { kind: 'hermes', mode: 'delegate', profile: role.profile },
      runtimeOptions: {
        ...DEFAULT_SUBAGENT_MODEL, subagentModel: { ...DEFAULT_SUBAGENT_MODEL }, subagentType: 'none',
        tools: [...role.tools], skills: [...(role.skills ?? [])],
        toolsets: ['skills', 'memory', ...(['signal-analyst', 'worldview', 'card_magentic'].includes(role.profile) ? ['web'] : []),
          ...(role.additionalToolsets ?? [])],
        ...(trader ? { configuration: structuredClone(paperSettings) } : {}),
      },
    });
    deck.edges.push({
      id: randomUUID(), source: role.id, target: 'card_magentic', targetHandle: role.socket, edgeType: 'magentic_option',
    });
  }
  return deck;
}
