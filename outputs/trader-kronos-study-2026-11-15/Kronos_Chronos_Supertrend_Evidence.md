# From forecasts to a testable trading system

## Kronos, Chronos-Bolt, Supertrend and the proposed Turtle baseline with instrument switching

Research date: November 16, 2026. Frozen primary market-data cutoff: November 14, 2026, 01:00 UTC.

## Executive conclusion

**A predictive trading edge has not been demonstrated. That is the main result—not a reason to hide the failures or polish them into apparent success.**

The work has produced something reusable: frozen market windows, real saved model outputs, two different pretrained forecasting families, a fast pattern comparator, an independent volatility benchmark, and tests that distinguish price fit from reversal-warning skill. The original research and working settings have not been replaced by a lucky result.

The owner’s latest objective is not to optimize one attractive chart. It is to identify which variables materially affect behavior, establish an operating envelope, and retain a simple baseline unless an added component demonstrates incremental value. The final requested concept is **Turtle as the base system, with evidence-supported jumps into other instruments or strategies, including calls**. A jump is not merely an earlier entry, and it is not automatically authorized by two models agreeing.

The current evidence supports further comparison, not live deployment or a claim that either model predicts stocks with a proven edge. This paper separates completed experiments from designs and checks still in progress. The exact execution inventory is in [coverage.json](coverage.json), which is a timestamped snapshot, not a live completion counter.

## 1. What the system is trying to achieve

LiquidAIty is a project-scoped agent application with persistent specialist Cards, shared forecasting tools, trading analysis, and separate reasoning, sourced-knowledge and code graphs. Trader should own trading decisions; Quant should own numerical investigations; Main should coordinate and explain. A forecasting experiment must not create another agent runtime, independent credentials per Card, or an alternative owner of trades and saved state.

For this application, a forecast is useful only if it improves a decision under explicit risk and execution rules. The following are different claims:

1. The model executed correctly.
2. Its candles are internally coherent.
3. Its historical price curve is close to the observed curve.
4. Its terminal direction is correct.
5. Its predicted candles warn of a Supertrend reversal.
6. A rule using that warning improves net trading results.
7. Switching to an option or another market improves results relative to remaining with the baseline.

Passing one does not establish the next. In particular, a good mean-price fit can miss a Supertrend flip, and a correct stock-direction call can lose money as an option.

## 2. Experimental design and boundaries

The fixed market screen uses RDW, SPY, AAPL, JPM, XOM and JNJ at 1H, 2H, 4H, 1D and 1W. Fifteen-minute UI selection remains outside this pass.

Each timeframe has twenty frozen, non-overlapping target windows: ten development windows and ten separate confirmation windows. Previously inspected sensitivity windows are excluded. The same timestamps are shared across symbols. This is retrospective evaluation, not a record of forecasts made at those past dates. Symbols at the same time are correlated; paths and seeds are not independent market events.

The initial fixed-development screen completed 400 Kronos executions: 300 Small cases across all six symbols and 100 paired Mini controls on RDW/SPY. The owner subsequently capped the effort at approximately 400 existing plus 600 additional distinct Kronos executions, **1,000 total**. The original full matrix would exceed that cap, so complete ten-window Kronos confirmation in every cell must not be claimed if the cap prevents it. Confirmation scheduling is round-robin across markets/timeframes rather than consuming the budget in the first cell.

The parameter design includes context, temperature, top-p, top-k, sample count, seed and fixed mixed combinations. All results remain, including malformed samples, unfavorable forecasts and explicit unavailability. There is no outcome-selected winner promoted into live settings.

| Frame | Primary context | Horizon | Temperature | Top-p | Samples |
|---|---:|---:|---:|---:|---:|
| 1H | 80 | 12 | 0.6 | 0.9 | 10 |
| 2H | 60 | 12 | 0.6 | 0.9 | 10 |
| 4H | 90 | 18 | 0.6 | 0.9 | 10 |
| 1D | 40 | 12 | 0.6 | 0.9 | 10 |
| 1W | 48 | 5 | 0.5 | 0.75 | 16 |

Top-k is zero and seed443 in the fixed screen. The hourly/daily recipe follows the paper’s price-task settings. Weekly is the retained custom experiment, **not a paper-prescribed weekly recipe**. Mini is a paired implementation/model control, not the paper’s primary benchmark. The original working weekly Mini configuration remains separate from the new Small comparison.

## 3. What Kronos claims—and what it does not

Kronos is a generative financial time-series model that produces OHLCV-like sequences. Its paper evaluates several predictive tasks and an investment procedure; it does not establish that every ticker/timeframe supports a profitable standalone signal or that an individual forecast is reliable. Price correlation, directional hit rate, candle integrity and trading return are not interchangeable metrics. The paper’s investment experiment is not our proposed Supertrend or options-switching strategy. [Kronos paper](https://arxiv.org/abs/2508.02739), [official implementation](https://github.com/shiyu-coder/Kronos).

Our Kronos close line is an arithmetic ensemble mean across actual generated closes—not the midpoint between open and close. Raw aggregation and aggregation after rejecting objectively malformed complete paths are measured separately. Valid extreme outcomes are retained. An ensemble mean is not necessarily a typical sampled path, and applying a nonlinear indicator to mean OHLC can behave differently from applying it to each scenario.

Chronos-Bolt Tiny is a separate pretrained, close-only comparator. It predicts marginal quantiles directly. Its native0.5 quantile is a **median**, even though one upstream convenience API names a returned variable `mean`. The comparison therefore labels it “Chronos median close.” Its quantiles are not sampled trajectories, OHLC candles or calibrated stock-market probabilities. No Chronos highs/lows or Supertrend are fabricated. [Pinned model](https://huggingface.co/amazon/chronos-bolt-tiny/blob/a0e552de83495b5c28c14c71c374f3e33280b340/config.json), [release implementation](https://github.com/amazon-science/chronos-forecasting/blob/v2.3.2/src/chronos/chronos_bolt.py).

## 4. Fixed-development results: Kronos Small

There are298 non-flat terminal outcomes among300 cases. The trend baseline continues the sign of the precedingH-bar close change, computed before the cutoff.

| Frame | Raw-mean direction hits | Trend baseline hits | Quality-qualified hits / available |
|---|---:|---:|---:|
| 1H | 28/59 | 30/59 | 20/39 |
| 2H | 27/59 | 25/59 | 16/31 |
| 4H | 25/60 | 30/60 | 14/32 |
| 1D | 34/60 | 29/60 | 22/40 |
| 1W | 32/60 | 31/60 | 32/60 |
| Total | **146/298,49.0%** | **145/298,48.7%** | **104/202,51.5%** |

Quality-qualified means the unchanged existing requirement of at least75% coherent complete sampled paths. It is not the stricter historical fit gate. Coverage is202/298,67.8%; correct usable predictions are104/298,34.9% of all scheduled moving outcomes. Quoting51.5% alone would hide abstention and output-quality failures.

The raw model is already close to the simple trend baseline. Validity filtering is therefore not the sole explanation for weak results. Filtering changed18 terminal signs. Average per-window raw MAE divided by unchanged-price MAE was1.074; values below1 would be better.

### Does the mean erase useful direction?

It dampens magnitude: the median absolute valid-mean terminal move was27.9% of the actual terminal move. However, majority direction among the same retained paths scored127/291, versus146/291 for the valid-cohort mean. There were25 majority ties. Replacing the mean with majority voting would not have improved this development sample.

### Does trending versus sideways history explain it?

Pre-cutoff efficiency ratio was computed as absoluteH-bar net movement divided by total absolute step movement. Fixed buckets were below0.3,0.3–0.6, and above0.6. These are diagnostic definitions, not learned regime probabilities.

| Prior-history bucket | Raw Kronos hits | Baseline hits |
|---|---:|---:|
| Choppy | 87/177 | 86/177 |
| Intermediate | 41/89 | 41/89 |
| Directional | 18/32 | 18/32 |

No broad advantage emerges from this simple regime split. Daily directional cases scored8/10 raw versus5/10 baseline, but this is a small development subset; quality filtering leaves only six usable cases. It is a hypothesis, not permission to create a “trending daily markets work” rule.

### Ticker dependence is real, but ten windows are weak evidence

Under the same custom weekly Small recipe, SPY supplied8/10 usable directional hits, XOM7/10, JPM7/10, AAPL6/10, RDW3/10 and JNJ1/10. All weekly cohorts were quality-available. This contradicts any universal claim that weekly always works or that RDW’s one favorable weekly case generalizes.

## 5. Two real adjacent windows: fit is not reversal skill

The following JPM1H cases use identical Small80/H12/T0.6/p0.9/k0/N10/seed443 settings.

| Measure | Earlier failure | Later useful price/direction fit |
|---|---:|---:|
| Target span, UTC | Oct2–Oct5,2026 | Oct5–Oct7,2026 |
| Actual terminal return | +0.38808% | −1.23045% |
| Valid-cohort mean return | −0.32389% | −0.81855% |
| Curve correlation | −0.72186 | +0.83836 |
| MAE / unchanged-price MAE | 1.5607 | 0.5614 |
| Coherent paths | 9/10 | 8/10 |
| Current strict fit rule | Fails | Passes |

The later case still **missed the actual Supertrend down flip at target step9**. Good price/direction agreement did not establish early-warning usefulness. Both inputs were in the pre-cutoff “choppy” bucket.

Cases: `6a558d3c011cd6680b2fad0e390a305364003d986e160de93197af3149bac695` and `79b729669d692a73a861092441f3f1bc70de7b2a724318ce918ae5d8efb9c81c`. They are illustrations selected after inspection, not representative accuracy claims.

![All JPM hourly development windows](figures/JPM-1Hour.png)

The figure includes all ten fixed-development windows, not only the favorable one. Actual candles are green/red. Faint predicted candles are blue/amber. White is Kronos’s mean; dotted pale blue is Chronos’s median. Actual Supertrend is solid, Kronos continuation dashed. Rejected research cases remain visible as research, not accepted live outputs.

## 6. Other models actually executed

Chronos-Bolt Tiny was installed as `chronos-forecasting2.3.2` with `accelerate1.15.0`. Existing Torch/Transformers dependencies were not replaced. The model revision is pinned and CPU float32 is used. All600 scheduled comparator forecasts completed with finite positive prices. Warm per-case runtimes were generally fractions of a second; these are host measurements, not a production latency guarantee.

| Frame | Chronos development hits | Chronos fixed-confirmation hits | Confirmation MAE / flat |
|---|---:|---:|---:|
| 1H | 22/59 | 32/60 | 1.101 |
| 2H | 32/59 | 25/60 | 1.049 |
| 4H | 25/60 | 28/60 | 1.118 |
| 1D | 29/60 | 36/60 | 1.306 |
| 1W | 31/60 | 31/60 | 1.216 |
| Total | **139/298** | **152/300** | All timeframe averages exceed1 |

Daily confirmation direction60% is not proof of a profitable or repeatable daily strategy. Its price error remained worse than unchanged price, and the cell contains only ten shared dates across six correlated stocks. The model’s training-set overlap with these historical data has not been independently established.

An installed GaussianNB classifier also ran on normalized20-close patterns with labels completed before each query began. Development results were153/298 overall, including36/59 hourly. Its outputs are directions and uncalibrated class scores, not prices or OHLC. Confirmation execution was started separately; do not treat the development result as confirmed.

The owner’s current product focus remains **Kronos + Chronos + Supertrend**. The classifier is a research comparator, not another proposed chart overlay.

## 7. GARCH: a separate risk question

GARCH was benchmarked at the same cutoffs and target timestamps. The primary target is squared observed percent-log-return residual around the pre-cutoff fitted mean. The comparator is constant sample variance from the same pre-cutoff returns. Forecast variance is per timestep, never cumulative.

Of600 windows,578 had the required valid history. Four weekly development cases lacked sufficient returns; eighteen4H development cases had calendar gaps in the longer GARCH history. This does not contradict the absence of gaps in the shorter Kronos contexts.

| Confirmation frame | Available | Mean QLIKE difference, GARCH minus constant |
|---|---:|---:|
| 1H | 60 | −0.03251 |
| 2H | 60 | +0.02622 |
| 4H | 60 | −0.02525 |
| 1D | 60 | −0.02514 |
| 1W | 60 | −0.02763 |

Lower is better. These modest loss differences support evaluating a risk-sizing role, not a directional claim. Weekly uses actual weekly-return fitting, not daily variance relabeled weekly. Lower-timeframe squared increments are also retained, but their complete intermediate-calendar coverage has not yet been certified; they must not be promoted to a complete realized-variance benchmark. No GARCH evaluation uses containment inside a Kronos-centered display band.

## 8. What was wrong in our procedure

The audit found and corrected bookkeeping hazards: selection could proceed on incomplete candidate coverage; resume identity was insufficiently checked; error tie-breaks overweighted windows with more surviving seeds; and unavailable forecasts could vanish from scheduled denominators. Nine new deterministic study tests passed. These findings do not imply that all previously reported numbers were wrong: the initial audited development cases had complete outcomes, and raw saved model outputs were not rewritten.

The latest owner instruction removed best-configuration selection altogether. The design now characterizes fixed factors rather than promoting an optimized recipe. A frozen comparison record and execution budget preserve that distinction.

Two production-file hashes changed during the work. Removing exactly the added study-read branch and saved-replay cutoff recheck **in memory** reproduced the original hashes byte-for-byte. The numerical inference and study-scoring code were not silently replaced. A prospective method revision now checks source, checkpoint, frozen windows and source snapshots. It does not pretend this function-level provenance existed before earlier runs.

The biggest process error was reactive scope expansion: adding controls, fit gates and visual representations before establishing basic predictive usefulness. The correction is not another appearance change. It is to retain falsifying evidence and require each added component to improve a specified decision.

## 9. A confirmed upstream implementation defect—and limits on that finding

The exact pinned Kronos source has an S2 cross-attention rotary-position inconsistency. In single-query inference, rotary tables are built from query length1 and broadcast onto the full key sequence. The operation therefore leaves query and keys unrotated, unlike full-sequence training. Earlier layers still carry positional information; the whole model is not position-blind.

A weight-free reproduction using seed443 confirmed the discrepancy. Proposed indexing from upstream PR425 changed single-query/key rotations, while equal-length training/self-attention behavior remained bit-exact. **No corrected-checkpoint performance result has yet been measured here, and no vendor repair was silently mixed into the frozen study.** The upstream issue author reported only a small average forecast effect in a different daily cohort. [Issue423](https://github.com/shiyu-coder/Kronos/issues/423), [open PR425](https://github.com/shiyu-coder/Kronos/pull/425).

Other candidate explanations were tested rather than asserted. Across300 fixed development contexts, there were no missing scheduled input bars, zero-volume/range bars, or jumps above the paper’s stated curation thresholds. No OHLC cells hit upstream clipping;17 volume and15 estimated-amount cells did. The OHLC4×volume amount fallback is upstream behavior, not an invented local calculation. Strong normalization-induced mean reversion was not universal in our shorter contexts. Released-checkpoint pretraining leakage remains unproved. [Related upstream report](https://github.com/shiyu-coder/Kronos/issues/422).

## 10. Turtle baseline with instrument switching: design, not a proven bot

The original Turtle system is a complete breakout/risk-management system, not Supertrend under another name. Its published rules include20/55-day entries, volatility-based sizing, stops, position limits and10/20-day channel exits. Those are daily rules; applying the same bar counts to hourly candles changes the strategy. This project must choose and freeze an exact stock-market adaptation before claiming a Turtle comparison. [Original Turtle rules, primary document](https://www.pipsafe.com/Forex-E-Books/turtlerules.pdf).

The proposed hierarchy is:

1. **Baseline:** continue the specified Turtle rule set.
2. **Candidate:** forecasts suggest an alternative market or instrument.
3. **Evidence:** test the candidate against staying with Turtle on the same dates, capital and risk budget.
4. **Decision:** switch only within a bounded research/paper policy supported by incremental results; otherwise retain the baseline.
5. **Exit:** apply predeclared exit and loss rules, not a fresh explanation after the outcome.

Kronos contributes OHLC scenarios and an ensemble mean. Chronos contributes an independently generated median-close forecast. Supertrend translates actual/Kronos OHLC into a separate trend-state hypothesis. GARCH changes exposure according to conditional variance. Volume-profile POC and current/higher extrema describe observed price structure; they are not guaranteed caps or floors.

An options call requires a second valuation/execution question. Forecasting the stock upward does not establish that the call is favorably priced. Premium, strike, expiry, implied volatility, dividends, time decay and spread affect the result. Historical contract selection and quotes must exist as of the decision date. Today’s option chain cannot be used to select yesterday’s contracts. Stock candles cannot supply historical option P&L. [OIC price-behavior reference](https://www.optionseducation.org/referencelibrary/faq/option-price-behavior), [Alpaca historical-options documentation](https://docs.alpaca.markets/us/docs/historical-option-data).

### Durable agent workflow

Use the existing saved Quant/Trader authority rather than creating a new scheduler or trading runtime. Quant returns a compact evidence packet: market/cutoff, data availability, model revisions, forecast summaries, output quality, recent comparable-test results and uncertainty. Trader compares baseline versus candidate instrument, applies the paper-risk policy, and records the reason. Main explains the result. Missing option quotes or conflicting forecasts must remain visible. No new live order authority or per-profile MCP credentials are implied.

This is a **design specification**. An autonomous Turtle/instrument-switching bot has not been deployed. No broker orders were placed.

## 11. Component backtest and what it cannot prove

An offline component experiment was implemented and launched using frozen chart-context reads. It compares always-long, observed Supertrend, Kronos-only, Chronos-only, model agreement, projected-Supertrend agreement, POC/SR filters and per-step GARCH sizing. It is long/flat, unlevered, with delayed observed-bar prices and zero/10/25bps per-leg cost scenarios. Ten bps or one tick, whichever is larger, is an assumption rather than a measured spread. Intrabar stop ordering is not invented.

This is **not** the classic Turtle system and **not** an options-switching backtest. These component results can reveal whether layers help or simply reduce trade coverage. They cannot certify the final bot. Complete trade records, once generated, belong in `paper-trades.csv`; protocol and summaries belong in `paper-protocol.json` and `paper-backtest.json`. Results must be checked before being reported as completed or reliable.

## 12. What “a1% edge” would mean

A one-percentage-point improvement in directional accuracy, a1% average return, and a1% improvement over a baseline are different objectives. The useful target is incremental net expectancy at comparable risk, with coverage and drawdown reported. A1,000-run parameter study does not contain1,000 independent market outcomes. Even1,000 independent binary outcomes near50% would have an approximate95% sampling margin of about3.1percentage points; clustering and selection make this study less decisive than that simple illustration.

The evidence does not support selling a claim of a proven edge. Honest visualization is still valuable: it can expose disagreement, invalid output, magnitude damping and missed reversals. Making a chart look successful would defeat the system’s stated purpose.

## 13. What compounds from this work

- Frozen inputs and raw outputs can be rescored without rerunning models.
- Chronos-Bolt is installed and has completed600 matched comparisons.
- GARCH has an aligned independent benchmark rather than a decorative band-containment score.
- The difference between a good price fit and a useful reversal warning is now measurable.
- A real upstream inference defect has a reproducible mechanism and a bounded future A/B test, not an assumed cure.
- The sensitivity matrix preserves unsuccessful cases and separates independent events from repeated seeds.
- The final product concept now has a baseline and a measurable hurdle: an instrument switch must beat remaining with Turtle after costs and risk constraints.

What does **not** yet compound into a justified product claim: a proven trading edge, a validated options strategy, a completed corrected-RoPE performance comparison, or a continuously operating autonomous trading bot.

## Evidence index

- [Detailed generated report](StudyReport.md)
- [Execution coverage snapshot](coverage.json)
- [Fixed model/market/timeframe cells](cells.csv)
- [Per-trial settings and results](trials.csv)
- [Paired factor effects](factor-effects.csv)
- [Malformed-path reasons and bar indices](path-rejections.csv)
- [Supertrend events](supertrend-events.csv)
- [GARCH benchmark](garch-benchmark.csv)
- [Other-model results](comparators.csv)
- [Visual comparisons](VisualComparisons.md)
- Immutable raw forecasts: `trials/<case>.json`; model comparators: `bolt/`, `pattern/`; volatility outputs: `garch/`.
- Frozen definitions: `manifest.json`, `windows.json`, `parameter-matrix.json`, `method-revision.json`, `comparison-lock.json` and the execution-budget file when the capped stage starts.

No Git operations were performed. No Windows security or kernel policy was changed. The loaded-app verification remains incomplete: the normal launcher exceeded Hermes’s60-second readiness deadline, and dependent services shut down. Static and model-execution evidence are not presented as loaded application acceptance.
