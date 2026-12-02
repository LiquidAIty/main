# Confidence Count and FrogTrader annual research

The frozen interval covers 251 US regular trading sessions from December 1, 2025 through November 30, 2026. SPY, GLD and USO each have 40 original strategy accounts. Each simulated account begins with $100,000. The reference charges five basis points per side and uses LumiBot's daily execution, cash, order and stop rules.

## Start here

| File | What it contains |
|---|---|
| `confidence-trader-research.xlsx` | Filterable snapshot. Start with **Weight Comparisons**, **Count First Matrix**, **Count First Bot Results**, **Market Leaders** and **Trade Audit**. The study overview records the snapshot time. |
| `annual-research.sqlite` | Queryable index of forecasts, model outcomes, contributions, strategies, fills, thresholds through their decision receipts, annual and monthly results, policy trials and validation. The `source` or `ledger` fields locate the underlying evidence. |
| `annual-research.ipynb` | Read-only Python analysis. Set a ticker, strategy and mode in the first code cell. Open and execute it from the repository or this directory. |
| `scope.json` and `optimization-manifest.json` | Dataset identity, original parameters, executable configurations and search budgets. |
| `calibration/fitness-review.json` | November forecast-fitness results and paired comparisons. Per-market compressed files retain each predicted fitness, actual correctness and training sample count. |
| `annual-rankings.json` and `annual-leaders-and-trade-audit.json` | Primary results and separate highest total, largest benefit and largest deterioration. Selected closed trades are reconstructed from their actual fills and fees. |
| `count-first/` | Twenty comparable entry, add and exit configurations per bot and market. Nine additional rows per pair use volatility-adjusted opening size. The other eleven link to existing computations. |
| `optimization/` and `evolution/` | Economic training evidence, replay receipts, candidate configurations, frozen selections, local neighborhoods, walk-forward evaluations and ticker profiles as they finish. |

## Questions and tests in order

1. **Does fitness predict correctness?** Use each model's own target. In the common November 2026 review, the last training cutoff is October 30, 2026 at the regular close. Compare estimated fitness with subsequent binary correctness. Brier error is the mean squared difference between them. Compare methods on matched outcomes within a model and lead, then weight ticker-models equally. A negative paired Brier difference favors the tested method. The economic experiment separately measures its value to a position.
2. **When does acting on Count help?** The historical working comparison uses the bot's original opening size, raw pyramiding and adaptive exits. Keep an original bot without Count as an independent benchmark. Compare adaptive against raw pyramid authorization and original against adaptive exits. Train on resolved added-lot or whole-position economics. Store cutoff, maturity, candidate count and independent-position support. Unsupported calibration gives no additional Count authorization.
3. **Where does volatility help?** Each of Markov Switching, GARCH and GJR-GARCH casts a signed vote for contraction, stability or expansion, weighted by its own fitness. The raw sum and normalized weighted average are separate experimental inputs. The normalized opening multiplier `1 + V` can reduce or increase the bot's intended investment. In the Count-first matrix openings use the original size or this normalized multiplier. Independent adds use the original unmultiplied base and subtract committed and pending additions. Positive directional support is still required. An additive exit test uses `C + sV`; for negative exit evidence a positive coefficient strengthens the warning when V is negative. High or low variance levels have their own past-only boundaries and correctness labels.
4. **Which settings travel across strategies?** Compare the earlier-session improvement for each configuration against its matched original account. Record both total P&L and efficiency per dollar invested, drawdown, open versus realized P&L, adds and fees. The common raw and adaptive finalists form a small menu for all 40 strategies. Favorable trades and costly mistakes are both diagnostic cases. The 120 accounts share market events and do not constitute 120 independent market histories.
5. **Which bot or combination should FrogTrader use for each ticker?** Seed the bounded search with the original strategies, their shortlisted Count policies, the prior Donchian-based Frog settings and compatible rule combinations. Mutate actual indicator lengths, protection parameters and allocation choices. Keep the full forecasting roster during optimization. Compare fixed original, Count-enhanced original, composed, and Count-enhanced composed families. A stable existing strategy can win.

## Time, weights and missing data

The default Fit Factor uses up to 30 resolved outcomes and weights observations by `2^(-age/15)`. The newest resolved observation has age zero. The canonical annual reference starts with zero extra forecast-initialization dates. Raw earlier price bars supply model inputs. Each Kronos lead retains its own fitness and the original lead weights from 1 down to 0.015625. The maximum total is 1.984375. The unified directional score is shared by adds and exits. The historical pyramid-only bonus is a named research control.

The repair audit identifies all 224 original exceptions. The corrected candle-level projection recovered all 162 Kronos records previously classified as unavailable, using the saved individual samples. Another 153 records retained accepted close paths without their original individual samples. The 39 ARIMA and 23 Local Level optimizations failed again at the pinned settings. The ledger therefore holds 21,084 records and 21,022 usable forecasts. Missing evidence contributes no vote or correctness observation.

| History | November 2026 comparison |
|---|---|
| Reference | Up to 30 earlier resolved predictions per model and lead. |
| Recent | October 2026. |
| Seasonal | November 2025. |
| Trailing year | November 2025 through October 2026, using compatible saved receipts. |
| Recent and seasonal | Equal mass to the two disjoint windows. Compare decay and uniform weights within each window. |
| Recent, seasonal and annual | Equal mass to the recent month, seasonal month, and the remaining annual history. A receipt enters one stratum. |
| Recent plus anniversary day | Include the previous month and any resolved observation on the exact prior-year calendar date. Each record enters once. A holiday supplies no substitute date. |

The forecast-calibration review freezes training throughout the November evaluation. Economic training additionally requires completed, attributable trading outcomes under the compatible position policy. A full calendar of candles may contain few independent completed positions. Coverage of missing historical windows and unsupported thresholds matters when interpreting zero fills. Frozen settings and forward-updating fitness are separately identified by each experiment's cutoff and configuration.

## Selection statistics and validation

Daily returns include idle cash sessions and changes in open-position value. The research risk-free rate is zero, consistent with the saved simulation. Conventional Sharpe is shown daily and annualized with `sqrt(252)`. PSR and DSR take the daily statistic, sample length, skewness and non-excess kurtosis. DSR uses the published expected maximum null Sharpe and the cross-trial dispersion. Sensitivities use the number of attempted distinct configurations, the observed distinct return paths, and an estimate using mean trial correlation. Short dependent samples limit those estimates. Five-lag Bartlett HAC uncertainty and lag-one correlation are separate diagnostics. Zero-fill and constant-return accounts have explicit undefined statistics. [Bailey and López de Prado](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)

The two internal walk-forward folds train through May 29 or August 31, 2026, then test June–August or September–November. Save the selected settings before evaluating subsequent outcomes. Selection uses a Pareto frontier for return, capital efficiency, drawdown and monthly consistency. Test numerical neighbors on the training side before freezing a candidate. The generation log preserves the seed, parents, genes, actual receipts and stopping reason. The year has already been examined during development. Subsequent timestamped paper operation is the prospective test.

Delayed and block-permuted signals are timing controls. Capital matching uses a training-period exposure ratio, subject to actual buying power, and reports the achieved exposure difference. Fill stress is a separate retrospective execution assumption. Research profiles require owner review and a compatible verified paper endpoint through Trader. Basic Perfect remains the separate discipline embodied in verified original controls. Model ablation is suspended until the owner reviews the optimization and selects the relevant trades.

## Reproduction and publication

### Handoff to the single paper account

The study compares independent $100,000 accounts to keep each strategy and ticker comparable. The target paper portfolio uses **one shared $100,000 account**. A Pareto candidate can be an existing bot, an existing bot with Count, or a composed bot. Quant uses the backtest and validation results to pick the setup, pin its settings and initiate the entry through the existing Trader paper execution path.

After entry, Trader automatically manages pyramiding, protective orders and exits for the pinned position. Trader can also act as a market-aware portfolio manager across the account's other holdings and strategies. Portfolio decisions can use market context, aggregate exposure, available buying power, working orders and position-level Counts together. Study rankings compare candidate setups; they do not measure the performance of the combined paper portfolio. The existing paper execution safeguards apply. Signal and selection timestamps must precede the fill opportunity. December 1 has no saved pre-open 28-model batch in this study, so a later reconstruction of that session is retrospective. The separate paper stage requires a fresh eligible market decision and owner approval.

The [completed 30-configuration comparison](completed-30-configuration-comparison.md) gives the aggregate and individual bot-market results from the three finished result tables. The annual pyramid-window diagnostic in `pyramid-history/` tests whether changing only the economic sample from 30 resolved opportunities to all year-to-date resolved opportunities changes add authorization. The 15-opportunity half-life stays fixed. A year's end-date training state can initialize a subsequent decision.

From the repo root, the offline Python interpreter is `apps/python-models/.venv/Scripts/python.exe`. Use `annual_research.py` to rebuild the index from saved receipts or `run_optimization.py --publish-only` to refresh the workbook as well. The workbook builder uses the bundled Node distribution with `@oai/artifact-tool`. The research notebook opens SQLite read-only. The existing annual, Count-first and wider optimization manifests describe their separate phases and progress locations. Reading the results performs no forecast inference. Source, market inputs, results and learning state remain in this directory for Git tracking. No automatic Git checkpoint is created.
