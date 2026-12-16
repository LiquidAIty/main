# LiquidAIty • Quant and Optimizer verification

15 December 2026 · Trading project · Historical simulations only

## Conclusions

The 14-stock campaign, the full annual Swing comparison and the five-minute study are different populations. The comparison query counts each original ticker–strategy result once. The five-minute records have unequal historical coverage. These comparisons are between independent accounts. There is no common funded portfolio.

| Population | Period | Results | Profitable by ending mark | Evidence |
|---|---|---:|---:|---|
| Specific campaign `cb22b7e4-f75b-51d8-bbae-3feb15d70296` | 15 Dec 2025 – 11 Dec 2026 | 14 × 100 = 1,400 | 692 | Exact campaign filter |
| Annual Swing | Same | 18 × 104 = 1,872 | 951 | 38 completed source studies, 200 duplicate rows excluded, 250 sessions each |
| Intraday, earlier historical controls | Same nominal dates | 18 × 20 = 360 | 65 | 220 results with 250 sessions, 140 with 199–249 |

The campaign is part of the broader comparison. Adding 1,400 and 1,872 would double-count results. The Swing universe has 100 active daily defaults. The historical research selection also includes archived controls and the Options Studio underlying stock signal. The 104 historical identities do not imply permission to activate every one today.

[Historical pair ledger](checked-backtests.csv) · [Study inventory](study-inventory.csv) · [Forecast coverage](forecast-coverage.csv) · [IRDM intraday comparison](IRDM-intraday-parity.csv)

## Evidence and migration status

| Work item | Evidence | Scope of the conclusion |
|---|---|---|
| Git and source discovery | Git `d6212e117` introduced `quant_pine.py` and the Node bridge. `bd2d266c3` followed with the landscape work. This session observed the checkout advance from `c06246629` to `307086f70`. | A commit identifies source. The served build and loaded tool process require separate checks. |
| Codebase Memory | The canonical CLI traced `run_batch`, `study_action`, `campaign_members`, `saved_view`, `quant_result`, `strategy_for`, `NativeAccount`, `session_results`, `QuantOptimization`, `useNativeTrials` and `useCandidates`. Direct source checks resolved stale or missing hits. | Current application code takes precedence over similarly named archived client copies. |
| Native daily engine | `quant_count_studies.plan` now prepares one supported daily original through the same screen plan as a batch. The pre-existing `quant_study_runner` runs the prepared strategy through `quant_pine.run_batch`. | Fixed originals are the tested case. Old saved results have their original execution provenance. |
| Workbench | The Python Workbench uses the same preparation, order lanes and reconciliation for supported daily, single-symbol, long-only inputs. The calling route retains the actual engine name. Forecast vetoes are evaluated in cutoff order. | The specialized portfolio, short, Count, quote and protection paths still require separate parity proof. The migration is incomplete. |
| Five-minute studies | `session_controls.NativeAccount` keeps the original strategy callbacks and LumiBot order objects. The existing PineWASM bridge runs an explicit Pine fill-and-balance calculation for each requested order and returns the resulting inventory before the next decision. | This path uses a Pine calculation for the session matching rules. It is distinct from the daily compiled strategy broker. Earlier stored runs still say LumiBot. |
| Study discovery | `trading.get_backtest` now supports campaign filtering and exact study/solution retrieval with paginated fills, including losing and zero-trade results. Study ranking omits unneeded order and decision arrays and reuses the campaign map. | The saved Card and project checks remain. A direct Python invocation proves implementation only. |
| Selection | Both views consume the same saved result IDs. Optimizer narrows its ticker and bot choices to the selected population and can open an exact chosen result. | The selection in the spreadsheet is browser-scoped. A saved selection does not constitute a broker instruction. |
| Controls and rights | Trader owns `trading.open_paper_order` in the saved grants. Quant owns research and qualification. The local Hermes filters diverge from those grants. | No paper-order retries, permission changes or broker submissions were made during this research. |

## Performance and correctness

### Three daily IRDM controls

Both evaluators used the same 937 recorded input bars, 250 evaluated sessions, $100,000 starting balance, 5 basis points per side, original settings and zero additional slippage. The comparison executed in the same local environment, reference first. The repeated call reused Python preparation in the same process. The Node bridge started for each batch. These figures are sequential measurements and do not isolate a machine-wide cold start.

| Pass | Reference | PineWASM | Speed ratio | Throughput, reference → Pine | Sampled peak process tree, reference → Pine |
|---|---:|---:|---:|---:|---:|
| First | 14.945 s | 2.160 s | 6.92× | 0.20 → 1.39 bots/s | 244.7 → 347.3 MiB |
| Repeat | 6.366 s | 0.746 s | 8.53× | 0.47 → 4.02 bots/s | 250.7 → 347.3 MiB |

All 28 fills agreed for session, timestamp, side, quantity, price and fee within numerical tolerance. Both passes also checked closed trades, fees, realized and open P&L, marked profit, gross losses, maximum drawdown, peak commitment, open status and ending equity. Shared module and input initialization took 2.25 seconds before these evaluations. The benchmark excludes durable study submission, persistence and chart paint. It does not support a claim of 100× acceleration. Memory use was higher for the Pine batch in this measurement.

| IRDM rule | Fills | Closed trades | Realized after costs | Open mark | Maximum closing drawdown | Peak principal |
|---|---:|---:|---:|---:|---:|---:|
| Channel 20/10 | 15 | 6 | $61,611.63 | $0.00 | 17.28% | $81,989.62 |
| Supertrend long | 12 | 6 | $335.93 | $0.00 | 0.97% | $1,682.28 |
| Buy and hold | 1 | 0 | $0.00 | $2,376.06 | 1.17% | $1,642.96 |

The Channel 20/10 study is `cd03d417-48f5-5bbc-afe6-f4ac0509a1e2`. Its exact solution is `d546aeb0de7afa79334d2483b2bfde13dd7619f905b7a3b60938c4349fd3e00c`. Repeated purchases totaled $282,488.20. Fees totaled $313.45. Those two amounts measure different things from the largest simultaneous commitment.

### Separate Workbench parity check

Four independently replayed IRDM histories used the Workbench’s prior 249-decision anchor convention. Their 30 fills agreed in timestamp, side, quantity, price and fees. Recorded computation times in seconds were 4.966 → 2.829 for Channel 20/10, 3.763 → 2.833 for Supertrend, 7.070 → 2.098 for RSI and 0.545 → 0.937 for Buy and Hold. The single Buy and Hold replay was slower. The exit-day mark on 19 November differed for Channel 20/10. The previous statistics series reported $161,174.91 for that date before closing the 1,255-share position. The new closing account was $161,611.63. This accounts for a drawdown change from 17.50% to 17.28%. The verified annual closing-equity series also reports 17.28%. The historical Workbench route now passes the preceding anchor to include the first selected session.

### Five-minute controls and stored results

Across all 20 IRDM policies on 226 complete sessions, the replay matched the saved fill count, trade count, fees and realized result per bot, including 3,488 fills in total. The comparison was against saved outputs. It did not prove every intraday timestamp or establish a session speedup. The first comparison found an early Saarva limit at 10:25 on 14 January. The requested price was 19.299999999999997 and the candle low was 19.30. Carrying the strict source comparison into Pine restored the recorded 10:50 purchase and 11:30 sale. The other 19 aggregate checks came from the first run.

The original 2,232 stored results reconciled fees, ending equity, realized plus unrealized P&L, reported drawdown and session order. Among Swing results 250 had no closed trades, 132 had no fills and 561 ended open. In the intraday set 38 had no fills. BEP had 199 complete sessions, IRDM 226, EQIX 229, GDS 244, CWEN 245, and USO and LUNR 249. These counts must be qualified before ranking across tickers. Two separate failed studies in the original inventory remain recorded, one SPY session-input mismatch and one NEE historical cash-reconciliation failure. No historical record was deleted. Paused studies were not resumed. Unused search budget is not evidence of missing work.

### Saved result lookup

The same five-row Pareto page from the 1,400-result campaign took 27.295 seconds before narrowing. The first change still varied between 14.405 and 27.061 seconds. The final scalar projection took 2.863 seconds and retained the same complete serialized response hash, `3dc9c212d59d823cae64cd63a9e5d28a8c29b89394fbc741b9f8f3b3e81109c3`. The separate full-comparison read varied considerably with machine load. The exact IRDM receipt returned its 15 fills by count and $61,611.63 realized in 0.366 seconds. These are local operation timings.

### Forecast and research limits

The retained SPY, GLD and USO premarket sources span 1 December 2025 through 30 November 2026. The archived daily observation table contained 21,022 records. The opening-direction files include five-minute decision slots for 50 held-out sessions in September–November. Their publication time, fitness and horizon have to match the decision being evaluated. A daily Count cannot stand in for an intraday Count. No additional inference ran in the checks reported above.

The supplied SMB Range Break / Opening Range Break rules and the requested staged Count controls require independent validation. The earlier small concentrated Swing Reversion result does not establish a robust edge. No live or paper deployment follows from these historical results.
