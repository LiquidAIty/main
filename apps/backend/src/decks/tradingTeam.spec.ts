// Entity: Projects
// Relationship: Verifies independent starter and Trading Team seeds and protects their canonical readback and private configuration boundary.
// Entity: Trading
// Relationship: Checks the reusable Trading research roster, role grants, zero paper budget and exclusion of execution authority.
// Entity: Card Topology
// Relationship: Checks the Main and Builder flows and one blue membership per specialist with independently allocated wires.

import { describe, expect, it } from 'vitest';
import { createDefaultProjectDeck, isDefaultProjectDeckReadback } from './defaultProjectDeck';
import { createTradingTeamDeck } from './tradingTeam';

describe('Trading Team', () => {
  it('preserves the six core roles and adds exactly the specialist roster without changing the default deck', () => {
    const original = createDefaultProjectDeck();
    const deck = createTradingTeamDeck();
    expect(deck.nodes.slice(0,6).map(({position,...card}) => card))
      .toEqual(original.nodes.map(({position,...card}) => card));
    expect(deck.nodes.slice(6).map(c=>[c.title,c.runtime.profile])).toEqual([
      ['Trader','trading'], ['WorldView','worldview'], ['Analyst','signal-analyst'],
      ['Quant','quant-analyst'], ['Hedger','bear'], ['Designer','agent-gjt2ed'], ['Learner','agent-xvhztm'],
    ]);
    expect(new Set(deck.nodes.map(n=>n.id)).size).toBe(13);
    expect(new Set(deck.nodes.map(n=>n.runtime.profile)).size).toBe(13);
    expect(new Set(deck.nodes.map(n=>JSON.stringify(n.position))).size).toBe(13);
    const direct = deck.edges.filter(e=>e.edgeType==='flow');
    expect(direct.filter(e=>e.source==='card_main_chat').map(e=>e.target))
      .toEqual(['builder','card_thinkgraph','card_knowgraph','card_magentic']);
    expect(direct.filter(e=>e.source==='builder').map(e=>e.target)).toEqual(['card_team']);
    const members = deck.edges.filter(e=>e.edgeType==='magentic_option');
    expect(members.map(e=>e.source)).toEqual(deck.nodes.slice(6).map(n=>n.id));
    expect(members.every(e=>e.target==='card_magentic')).toBe(true);
    expect(new Set(members.map(e=>e.targetHandle)).size).toBe(7);
    expect(deck.edges).toHaveLength(12);
    expect(createDefaultProjectDeck()).toEqual(original);
  });

  it('uses only reviewed defaults and starts with no account or order authority', () => {
    const {nodes} = createTradingTeamDeck();
    for (const card of nodes) {
      expect(card.runtimeOptions).toMatchObject({provider:'openrouter',accessMode:'openrouter-api'});
      expect(card.runtimeOptions?.script).toBeUndefined();
      expect(card.runtimeOptions?.mcpConnectionIds).toBeUndefined();
      expect(card._cardRevisionId).toBeUndefined();
    }
    for (const card of nodes.slice(6)) {
      expect(card.runtime.mode).toBe('delegate');
      expect(card.prompt).toContain('# CARD_PROMPT_V1');
      expect(card.prompt).toContain(card.title);
      const tools = card.runtimeOptions?.tools ?? [];
      expect(tools).toContain('project.retrieve');
      expect(new Set(tools).size).toBe(tools.length);
      expect(tools.filter(t=>['trading.open_paper_order','trading.close_execution','trading.add_bot_execution',
        'trading.manage_bot_contract','trading.advance_ticker','trading.request_ticker_exit',
        'get_paper_account_readiness'].includes(t))).toEqual([]);
      expect(card.runtimeOptions?.toolsets).not.toContain('terminal');
      if (card.title !== 'Trader') expect(card.runtimeOptions?.configuration).toBeUndefined();
    }
    const trader = nodes.find(c=>c.id==='card_trading_workbench')!;
    expect(trader.runtimeOptions?.tools).toContain('trading.get_state');
    expect(trader.runtimeOptions?.configuration).toMatchObject({schemaVersion:'trading.card.v1',
      trading:{paperOnly:true,executionApproved:false,paperBudgetUsd:0,allocationPerJobPercent:0,maxOpenPositions:0}});
    expect(nodes.find(c=>c.title==='Quant')?.runtimeOptions?.tools).toContain('trading.backtest');
    expect(nodes.find(c=>c.title==='Quant')?.runtimeOptions?.tools).toContain('trading.define_bot');
    expect(nodes.find(c=>c.title==='Quant')?.runtimeOptions?.tools).toContain('trading.options_backtest');
    expect(nodes.find(c=>c.title==='Trader')?.runtimeOptions?.tools)
      .toEqual(expect.arrayContaining(['trading.options_backtest','trading.get_backtest']));
    expect(nodes.find(c=>c.title==='Analyst')?.runtimeOptions?.tools)
      .toEqual(expect.arrayContaining(['trading.discover_stocks','trading.pick_stocks']));
    expect(nodes.find(c=>c.title==='WorldView')?.runtimeOptions?.tools)
      .toEqual(expect.arrayContaining(['get_market_snapshot','get_historical_bars']));
    expect(nodes.find(c=>c.title==='WorldView')?.runtimeOptions?.toolsets).toContain('web');
    expect(nodes.find(c=>c.title==='Magnetic')?.runtimeOptions?.toolsets).toContain('web');
    expect(nodes.find(c=>c.title==='Trader')?.runtimeOptions?.tools).toContain('trading.order_history');
    expect(nodes.find(c=>c.title==='Hedger')?.runtimeOptions?.tools).toContain('trading.pick_stocks');
    for (const title of ['Quant', 'Trader', 'Analyst', 'Designer']) {
      expect(nodes.find(card => card.title === title)?.runtimeOptions?.tools)
        .toEqual(expect.arrayContaining(['trading.chart_inspect', 'trading.chart_candles', 'trading.chart_image']));
    }
    for (const title of ['WorldView', 'Hedger', 'Learner']) {
      expect(nodes.find(card => card.title === title)?.runtimeOptions?.tools)
        .not.toEqual(expect.arrayContaining(['trading.chart_inspect']));
    }
    expect(nodes.find(c=>c.title==='Learner')?.runtimeOptions?.tools).toEqual([
      'project.retrieve','agentgraph.inspect','trading.read_closed_trade','trading.read_evidence',
      'agentgraph.publish','agentgraph.submit_work','worker.read','worker.write',
    ]);
    expect(nodes.filter(card => card.runtimeOptions?.toolsets?.includes('learner-learning')).map(card => card.title))
      .toEqual(['Learner']);
    expect(nodes.find(card => card.title === 'Learner')?.runtimeOptions?.toolsets)
      .toContain('session_search');
  });

  it('isolates nested edits and accepts only the wire set created for this request', () => {
    const one = createTradingTeamDeck(), two = createTradingTeamDeck();
    const saved = structuredClone(one);
    expect(isDefaultProjectDeckReadback(saved, one)).toBe(true);
    expect(isDefaultProjectDeckReadback(two, one)).toBe(false);
    expect(new Set([...one.edges,...two.edges].map(e=>e.id)).size).toBe(24);
    one.nodes[6].runtimeOptions!.tools!.push('unexpected.tool');
    one.nodes[6].runtimeOptions!.configuration!.trading = {};
    one.nodes[7].position.x = -5000;
    expect(two.nodes).toEqual(saved.nodes);
    expect(isDefaultProjectDeckReadback(one, saved)).toBe(false);
  });
});
