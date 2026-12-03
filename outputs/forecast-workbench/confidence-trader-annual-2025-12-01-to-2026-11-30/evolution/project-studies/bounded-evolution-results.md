# Bounded FrogTrader evolutionary demonstration

## Outcome

All three Project studies completed. There were 24 training evaluations, 12 frozen validation evaluations, six saved generations and no evaluation failures. Each candidate used an independent $100,000 simulated account. All used existing daily forecast evidence. The demonstration issued no historical forecasts or broker orders.

The annual 3,600-comparison benchmark remains intact. The separate exhaustive dimension and entry-sizing jobs were checkpointed and stopped. Reconciled receipts show 1,554 completed dimension evaluations of 13,440 planned and 882 completed entry-sizing evaluations of 1,080 planned (SPY 360, GLD 360, USO 162). The checkpoint retains the last coordinator counters as well as the later reconciliation. [Stop checkpoint](../../optimization/exhaustive-stop.json)

## Design

The base assembly was EMA crossover with its original entry sizing and stops. Permitted alternatives included its original exit, a Donchian exit, EMA lengths 24 and 32, original or raw Count adds, and a directional target or volatility multiplier. The 25 directional and three volatility models remained in the reference roster. There was no ablation.

Each market received a budget of 12 evaluations. Four candidates seeded generation one, four distinct candidates entered generation two, and four slots were reserved for validation. Population 4, crossover probability 0.8, per-variable mutation probability 0.45, tournament size 2, patience 2, seed 443, one CPU core per study. Markets ran sequentially. No winner from the full annual ranking was used to seed its earlier training period.

Training ran December 1, 2025 through January 30, 2026 (42 sessions). Each family finalist was frozen before February 2–27, 2026 (19 sessions). Each holdout replay started flat. The objectives were highest net account P&L, lowest peak open principal at cost, and lowest maximum closing-equity drawdown. Principal is accumulated from executed lots. Appreciation can change marked market exposure without changing committed principal.

## Results

| Market | Training frontier size, generation 1 → 2 | Original bot holdout | Original + Count | Composed | Composed + Count |
|---|---:|---:|---:|---:|---:|
| SPY | 3 → 7 | $0.00 | $0.00 | $0.00 | −$902.95 |
| GLD | 4 → 8 | $0.00 | $0.00 | $0.00 | $0.00 |
| USO | 4 → 8 | $0.00 | $0.00 | $0.00 | $0.00 |

The eleven zero-dollar validation results had zero committed capital. Only the SPY composed-with-Count candidate entered: EMA 12/32, 10-session Donchian exit, raw directional pyramiding. It had two fills including one pyramid fill, $99,668.80 peak committed principal, $49.83 fees, 0.903% maximum drawdown and no closed trade. The loss is an end-of-window mark. The best SPY training net P&L was $1,705.91. The USO original and raw Count training cases earned $4,555.22 and $4,733.31 respectively; neither frozen case opened a February position.

SPY's set of nondominated objective vectors changed. GLD and USO acquired additional tied candidates without changing their frontier vectors. A larger frontier headcount alone does not establish improvement. None of these results warrants promotion to paper trading. This is internal chronological evidence from a previously examined year.

## Reopening and reproduction

Each linked study directory contains the submitted definition, per-generation genomes, parent IDs, objectives, frozen family representatives, source receipt IDs and validation results.

- [SPY](0b7f02d5-296d-4305-8941-6b02ddcbf660/validation.json)
- [GLD](4dd4f894-a615-45b1-9fd0-3fac990268d3/validation.json)
- [USO](338b81ed-2481-4414-93b5-08851c753e42/validation.json)

Use Quant → Optimization → Open study. Training and validation are separate cohorts. The authenticated browser reopened eight SPY training choices and four holdout choices and saved an exact frozen configuration. The SPY run also accepted a stop, checkpointed before its first evaluation and resumed under its original ID. The result is a reusable research configuration; paper qualification is separate.

The master SQLite trial inventory contains the losing, winning and zero-fill attempts. Deflated Sharpe uses the existing same-market/same-calendar trial methodology. In the 19-session SPY holdout only one of four trials was estimable. No GLD or USO holdout trial had a fill. Missing statistics are meaningful here. The notebook reads these records and the workbook has separate generation and validation sheets.

## Compute and next useful comparisons

Recorded replay time across the 36 short evaluations was 2.17 seconds median and 4.18 seconds at the 90th percentile, excluding setup and publication. Across the 1,554 saved full-period dimension runs with positive recorded duration, the corresponding values were 19.76 and 105.11 seconds. A short replay is a useful engineering check; it is not an annual runtime estimate.

For targeted work, compare raw versus adaptive pyramid authorization on the same strategy, then volatility off versus normalized or additive sizing with the same entries and exits. Use resolved pre-decision economic observations and report missing authorization separately from a losing add. For calibration, compare the 30-observation reference with a predeclared seasonal or annual alternative on later sessions. The annual aggregate may suggest which hypotheses to examine; it cannot qualify a strategy selected from that same year.

For evolutionary work, keep the original bots as competing whole assemblies. Open only the component dimensions relevant to the question. Inspect turnover, neighboring training outcomes, distinct return paths, out-of-sample fills and capital exposure alongside the frontier. Do not infer a global optimum from two generations or select a zero-fill configuration as a profitable winner.

## Application readback

Quant’s signed-in inspector reopened the SPY loss and both of its fills. It reported annualized Sharpe −5.16 and an unavailable Deflated Sharpe probability because only one of the four same-calendar holdout trials was estimable. Two recorded single-parameter training neighbors had median training P&L −$51.09 and worst drawdown 1.49%. The updated study editor recognized the previously completed definition and offered to reopen it. The workbook archive passed integrity checks with 40 worksheets, six evolutionary generation rows and twelve validation rows. [Signed-in solution inspector](quant-evolution.png)

The GLD saved-result test through the actual Quant Card returned Rate of Change, long, additive raw, $14,213.37 and 1,200 simulations. This was an annual benchmark lookup. It is distinct from the zero-fill GLD evolutionary holdout above. The shared gateway was drained and restarted once with owner approval after the configured local MCP server was restored.

Quant then published and reopened the dated finding in Project Work record `5e4f2076-ada4-4b2a-96e5-df5107864959`. Main received just the record ID and returned the ticker, configuration, numerical result, account basis, period and source simulation reference. Both agents correctly distinguished the historical simulation from a broker fill. The compact response used for that conversation omitted the fee breakdown; the underlying simulation row directly records $1,131.24 in fees and ending equity $114,213.37. The ticker reader now includes recorded fees and the P&L basis.

In signed-in Candles, the loaded standalone choices were Kronos Mini, Chronos-Bolt and Chronos-2, alongside the separate full 28-model action. The fresh-inference check was skipped because the data reader returned the previous day's candle. No missing historical prediction was regenerated. The Backtests primary table showed 1,680 completed Count rows plus 120 original rows. The Optimization explorer includes the other published comparison groups. Trader loaded its paper-account capital and two matched positions. One inspected open receipt had 16 shares and no observed working broker-linked stop. The Options expiration payoff rendered. No broker order was submitted.

Focused verification passed 73 Python tests and 33 UI/route tests. The client built successfully. The final repository-wide typecheck still reported an unrelated `false | KnowledgeGraphAgent` type error in `client/src/components/knowledge/KnowledgeAuthorityGraphSurface.tsx`. A broader optional forecast test invocation was interrupted and is not counted as passing. No changes were made to that graph component.

The study editor separates parametric choices, constraints, search objectives and evolutionary controls. Changing the visible axes does not recalculate model forecasts. This adapts the workflow of the [original jEPlus+EA runner](https://www.jeplus.org/wiki/doku.php?id=docs:jeplus_ea:run), [version 2 guide](https://www.jeplus.org/wiki/doku.php?id=docs:jeplus_ea:v2:quick_start) and [version 2 features](https://www.jeplus.org/wiki/doku.php?id=docs:jeplus_ea:v2:features).
