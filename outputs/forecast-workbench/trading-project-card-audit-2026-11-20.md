# Trading Project Card audit

November 20, 2026. The active deck has 15 member Cards. This inventory uses their saved PostgreSQL revisions and repo-owned Hermes profile configurations. The loaded Canvas showed four Main flow connections and ten Magnetic team connections.

The observed SPY paper handoff exercised Main, Quant and Trader. Trader also completed a current five-bar forecast under its own Card, and its retry-safe WAIT decision produced one unfunded record. The seven read-only specialist deliveries below all settled. Saved tool grants and configured toolsets show what each Card can access. The observed calls cover the specific operations exercised.

| Specialist | Observed reply in the SPY exercise |
|---|---|
| Analyst | Asked for dated earnings, valuation and catalyst evidence before changing the decision. |
| Contrarian | Identified the possible directional edge and asked for a comparable opposing case and validation. |
| Designer | Identified the exact contract terms, timestamped quotes, liquidity and costs needed to compare options with shares and cash. |
| Predictor | Found no identified prediction-market contract tied to the supplied thesis. |
| Research | Asked for auditable market-data provenance and a matched out-of-sample benchmark. |
| WorldView | Found no location-specific exposure or event link in the supplied evidence. |
| Learner | Distinguished successful workflow verification from repeatable net performance and proposed a benchmark comparison. |

| Card | Job | Model | Memory configuration |
|---|---|---|---|
| Main | Persistent conversation front door | gpt-6.1-sol | holographic |
| Builder | Prompts, agents, apps, and supporting code | gpt-6-astra | holographic |
| ThinkGraph | Project memory | gpt-6.1-terra | holographic |
| Magnetic | Coordinate the saved team roster | gpt-6.1-sol | holographic |
| Team | Complete an assigned task with Hermes AutoTeam | gpt-5.6-terra | holographic |
| KnowGraph | Planning, memory, and KnowGraph research | gpt-6.1-terra | holographic |
| Trader | Portfolio decisions, capital and trade rules | gpt-6.1-sol | Built-in Hermes memory enabled |
| WorldView | One globe, source reads and scoped navigation | gpt-6-luna | holographic |
| Analyst | Company and industry investment research | gpt-6.1-terra | holographic |
| Quant | Forecasting, backtesting and quantitative review | gpt-6.1-terra | holographic |
| Contrarian | Independent thesis and timing challenger | gpt-6-luna | holographic |
| Predictor | Prediction-market evidence and event odds | gpt-6-luna | holographic |
| Designer | Options structure, pricing and risk research | gpt-6.1-terra | holographic |
| Research | Retrieve and assess sourced research | gpt-6.1-sol | holographic |
| Learner | Evaluate Card performance and draft reusable skills | gpt-6.1-terra | Built-in Hermes memory enabled |

## Findings

- Quant and Trader can each forecast and read evidence. Quant has the backtest grant. Trader has the paper-decision grant.
- Designer has the option-chain, strike, Greek, quote evaluation and multileg pricing tools. Predictor has Hermes web access. Learner has built-in Hermes memory, skills and delegation configured.
- Trader retains a saved `trading.accept_assignment` grant for a retired operation. The published tool catalogue excludes it. Its presence in the configuration does not create execution authority.
- Research and Learner have the generic Canvas subtitle “New Agent”. Their saved profiles and jobs are distinct.

## Per-Card configuration

### Main

Saved profile `main` · revision 47 · mode `main` · enabled.

Hermes CLI toolsets — skills, memory.

Automatically loaded skills — main, hermes-agent.

Saved application tool grants (6) — `canvas.inspect`, `engraphis_get_memory`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `worldview.set_capability`.

### Builder

Saved profile `builder` · revision 18 · mode `delegate` · enabled.

Hermes CLI toolsets — web, terminal, file, browser, vision, code_execution, skills, memory.

Automatically loaded skills — builder, agent-builder-inspection.

Saved application tool grants (31) — `canvas.inspect`, `canvas.upsert_wire`, `card.create`, `card.update_configuration`, `cbm.check_index_coverage`, `cbm.get_code_snippet`, `cbm.query_graph`, `cbm.search_code`, `cbm.search_graph`, `cbm.trace_path`, `codegraph.configure`, `engraphis_discover_actions`, `engraphis_execute_action`, `engraphis_execute_read`, `engraphis_get_memory`, `engraphis_recall_context`, `engraphis_retire`, `engraphis_retire_relationship`, `graphiti.build_communities`, `graphiti.clear_graph`, `graphiti.delete_entity_edge`, `graphiti.delete_episode`, `graphiti.get_entity_edge`, `graphiti.get_entity_knows`, `graphiti.get_episode_entities`, `graphiti.get_episodes`, `graphiti.get_know`, `graphiti.remove_know`, `graphiti.search_knows`, `graphiti.search_memory_facts`, `graphiti.search_nodes`.

### ThinkGraph

Saved profile `thinkgraph` · revision 57 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory, delegation.

Automatically loaded skills — thinkgraph, hermes-agent.

Saved application tool grants (8) — `engraphis_add_thinks`, `engraphis_correct`, `engraphis_discover_actions`, `engraphis_execute_read`, `engraphis_get_memory`, `engraphis_recall_context`, `engraphis_retire`, `engraphis_retire_relationship`.

### Magnetic

Saved profile `card_magentic` · revision 8 · mode `magentic_one` · enabled.

Hermes CLI toolsets — skills, memory, card-tools.

Automatically loaded skills — card_magentic, hermes-agent.

Saved application tool grants (0) — none selected.

### Team

Saved profile `team` · revision 6 · mode `delegate` · enabled.

Hermes CLI toolsets — web, terminal, file, browser, vision, code_execution, skills, memory, card-tools.

Automatically loaded skills — team, hermes-agent.

Saved application tool grants (6) — `canvas.inspect`, `engraphis_get_memory`, `engraphis_recall_context`, `graphiti.get_episodes`, `graphiti.search_memory_facts`, `graphiti.search_nodes`.

### KnowGraph

Saved profile `knowgraph` · revision 59 · mode `delegate` · enabled.

Hermes CLI toolsets — web, terminal, code_execution, skills, memory, delegation.

Automatically loaded skills — knowgraph, grounded-citations.

Saved application tool grants (12) — `engraphis_get_memory`, `engraphis_research`, `graphiti.add_know`, `graphiti.delete_entity_edge`, `graphiti.get_entity_edge`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.remove_know`, `graphiti.search_knows`, `graphiti.search_memory_facts`, `graphiti.search_nodes`, `graphiti.update_know`.

### Trader

Saved profile `trading` · revision 27 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory, file.

Automatically loaded skills — trading, hermes-agent.

Saved application tool grants (9) — `forecast_market_bars`, `get_historical_bars`, `get_market_snapshot`, `get_paper_account_readiness`, `trading.accept_assignment`, `trading.get_backtest`, `trading.get_state`, `trading.read_evidence`, `trading.record_decision`.

### WorldView

Saved profile `worldview` · revision 11 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory.

Automatically loaded skills — worldview, hermes-agent.

Saved application tool grants (2) — `worldview.action`, `worldview.read`.

### Analyst

Saved profile `signal-analyst` · revision 17 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory, web.

Automatically loaded skills — signal-analyst, hermes-agent.

Saved application tool grants (9) — `engraphis_get_memory`, `get_historical_bars`, `get_market_snapshot`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `trading.list_bots`, `trading.read_evidence`, `trading.record_assessment`.

### Quant

Saved profile `quant-analyst` · revision 24 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory.

Automatically loaded skills — quant-analyst, hermes-agent.

Saved application tool grants (14) — `calculator`, `engraphis_get_memory`, `forecast_market_bars`, `get_historical_bars`, `get_market_snapshot`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `trading.backtest`, `trading.compare_proposals`, `trading.get_backtest`, `trading.list_bots`, `trading.read_evidence`, `trading.record_assessment`.

### Contrarian

Saved profile `bear` · revision 7 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory, web.

Automatically loaded skills — none listed.

Saved application tool grants (10) — `engraphis_get_memory`, `get_historical_bars`, `get_market_snapshot`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `trading.invert_proposal`, `trading.list_bots`, `trading.read_evidence`, `trading.record_assessment`.

### Predictor

Saved profile `agent-ptook1` · revision 7 · mode `delegate` · enabled.

Hermes CLI toolsets — web, skills, terminal, code_execution, memory.

Automatically loaded skills — none listed.

Saved application tool grants (0) — none selected.

### Designer

Saved profile `agent-gjt2ed` · revision 17 · mode `delegate` · enabled.

Hermes CLI toolsets — web, skills, memory.

Automatically loaded skills — none listed.

Saved application tool grants (20) — `calculator`, `current_datetime`, `documents.get_passage`, `documents.search`, `get_historical_bars`, `get_market_snapshot`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `trading.market_historical_prices`, `trading.market_last_price`, `trading.market_quote`, `trading.options_calculate_multileg_price`, `trading.options_evaluate_market`, `trading.options_get_chain`, `trading.options_get_greeks`, `trading.options_get_strikes`, `trading.read_evidence`, `trading.record_assessment`, `trading.record_proposal`.

### Research

Saved profile `agent-ahwxjm` · revision 16 · mode `delegate` · enabled.

Hermes CLI toolsets — web, skills, memory, delegation.

Automatically loaded skills — none listed.

Saved application tool grants (12) — `current_datetime`, `documents.get_passage`, `documents.ingest`, `documents.search`, `find_recent_sec_filing_signals`, `graphiti.get_entity_knows`, `graphiti.get_know`, `graphiti.search_knows`, `graphiti.search_memory_facts`, `graphiti.search_nodes`, `trading.read_evidence`, `trading.record_assessment`.

### Learner

Saved profile `agent-xvhztm` · revision 11 · mode `delegate` · enabled.

Hermes CLI toolsets — skills, memory, delegation.

Automatically loaded skills — none listed.

Saved application tool grants (0) — none selected.
