# Exit Count CoderReport

## 1. Implemented experiment

Five complete Quant studies replayed December 1, 2025 through November 30, 2026, with 251 sessions, $100,000 starting equity per case, the original entry investment, the full 25-model raw pyramiding roster, the K3 allocation of immediate and later Kronos evidence, and the original strategy exits and stops. The saved original Count-off baselines all reconciled to positive after-fee profit. The fresh controls kept raw pyramiding enabled in every account.

The opt-in Exit Count goes through the existing Quant planner, durable runner, and optimization reader. The existing solution detail includes filled exit evidence and component votes. I used the sixth slot for the requested quantile-only comparison. The six arms were the raw pyramid control, two-of-three, R+Q, R+V, Q+V, and quantile-only.

## 2. Frozen rule definitions

- **R, reversal against the held position.** The saved Logistic Reversal event is a material move against the prior eight-session trend. A vote requires that trend to match the held side and forecast probability at or above 0.3551123286007191. The cutoff maximized balanced accuracy on the 126 resolved December–January forecasts. There were 46 actual events. Balanced accuracy was 58.9% in calibration and 53.4% on the later market forecasts. Later precision was 42.1%. A reversal from an existing downtrend does not vote against a long, with the corresponding inverse for shorts.
- **Q, adverse closing quantile.** Chronos-2’s saved q10 absolute closing price is used for a long and q90 for a short. The adverse distance from the decision close must meet the bot’s existing stopN setting times Wilder ATR at its existing atrLength, measured using completed candles. This expressed tolerance is a research line and the actual protective order remains separate. The forecasts describe the next closing price.
- **V, expansion agreement.** Both GARCH and GJR-GARCH must vote for expansion, making one Exit Count point. For each model, forecast variance replaces the oldest value in its 20-session rolling mean. It votes expansion when that increase exceeds the median absolute difference between paired observations in the prior two 20-session windows, divided by 20. GARCH uses demeaned squared log returns. GJR-GARCH uses squared log returns. Positive normalized Volatility Count denotes contraction.
- **Validity and execution.** All three votes must be known for two-of-three or a named pair. The explicit quantile-only arm requires Q. The exit condition is evaluated after the January 30 closing calibration cutoff, and any order uses the next available execution price. The engine retains its original order handling and protections.

This was a fixed decision rule using cached forecasts. There were zero new forecast jobs and zero broker orders.

## 3. Matched economic result

Dollar totals sum five independent accounts. Mean drawdown is the unweighted mean of their maximum closing-equity drawdowns. Efficiency divides total after-fee profit by the sum of the individual account peaks in committed principal. Capital peaks can occur on different dates.

| Rule | Net P&L | Change | Mean max drawdown | Sum of peak principal | Sum of peak funding | Minimum cash across cases | P&L / peak principal | Filled exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original exits, raw pyramiding | $276,974.08 | $0.00 | 16.50% | $820,454.26 | $499,891.10 | $3.96 | 33.76% | 0 |
| Two of three | −$2,796.80 | −$279,770.89 | 14.87% | $533,631.42 | $499,664.89 | $0.83 | −0.52% | 14 |
| Reversal + quantile | $25,933.75 | −$251,040.33 | 14.80% | $554,292.21 | $499,759.83 | $2.73 | 4.68% | 3 |
| Reversal + expansion | −$2,796.80 | −$279,770.89 | 14.87% | $533,631.42 | $499,664.89 | $0.83 | −0.52% | 14 |
| Quantile + expansion | $25,933.75 | −$251,040.33 | 14.80% | $554,292.21 | $499,759.83 | $2.73 | 4.68% | 3 |
| Quantile only | $25,933.75 | −$251,040.33 | 14.80% | $554,292.21 | $499,759.83 | $2.73 | 4.68% | 3 |

| Case | Native Count-off P&L | Matched raw control | Two of three | Change | Quantile only |
|---|---:|---:|---:|---:|---:|
| USO TRIX | $50,178.70 | $96,854.32 | $5,136.57 | −$91,717.75 | $6,852.82 |
| USO Awesome Oscillator | $49,225.32 | $105,845.10 | $2,588.56 | −$103,256.54 | $15,050.47 |
| USO Aroon | $36,318.27 | $59,343.15 | −$16,562.08 | −$75,905.23 | −$10,901.05 |
| GLD ADX Trend | $8,119.80 | $8,327.69 | $7,603.58 | −$724.11 | $8,327.69 |
| SPY Rate of Change | $3,547.53 | $6,603.82 | −$1,563.43 | −$8,167.25 | $6,603.82 |

The original raw controls all matched the prior completed annual P&L. Every arm preserved the control’s fills and equity through January 30. The five controls earned $27,954.10 before eligibility and $249,019.98 afterward. In the evaluation interval, the five two-of-three arms lost $30,750.90 and the quantile-only arms lost $2,020.35. No alternative strictly improved its matched account.

## 4. Pair attribution and the top 20% trade audit

All 14 primary fills satisfied reversal plus expansion. Three also satisfied Q. Reversal+expansion gave the same account paths as the primary rule. The three Q fills all occurred on February 2, so quantile-only, reversal+quantile and quantile+expansion generated the same outcomes. These were shared USO market events across three accounts.

On January 30 the USO close was $79.535. Chronos-2 q10 was $75.66, below the $76.01 closing-risk line. The Logistic Reversal estimate was 36.92%, just above its 35.51% cutoff, and both GARCH models forecast expansion. The Awesome Oscillator arm sold 722 shares on February 2 at $75.50, paying $27.26. Its matched position would have continued to June 1 and earned $84,429.21. The early position earned $3,083.04.

The control had 30 closed trades, split evenly between winners and losers. The diagnostic selection takes the top three winners and the worst three losers by their dollar P&L after fees. The three USO winners earned $258,226.23 under the control and $10,575.63 under either additional exit policy. The full replays retained all trades and account transitions.

Aroon’s July 23 position closed on July 30 under two-of-three and lost $7,903.55, versus $8,853.18 on its August 19 raw-control exit. A different Aroon loss ended on the same date in both arms with different invested capital, so that P&L difference includes changed sizing. GLD and SPY quantile-only had zero additional exits and matched the full original control accounts.

On matched opening shares, the primary rule saved $2,734.23 of exit-timing loss and gave up $142,051.69 through earlier execution. These isolate the opening-share exit timing. The complete account P&L also includes different adds, investment and re-entry. There were 12 observed re-entries after primary Exit Count liquidations, with $274.33 of fees on those opens. Total account fees were $780.12 lower. Quantile-only had three re-entries with $36.21 of fees.

## 5. Evidence coverage and forecast inventory

The primary arms recorded 267 held decision rows. The calibration prefix accounts for 107. All 160 later rows had the required evidence. The quantile-only arm had 340 eligible held decisions. The pair and combined policies disable the experimental exit if any required group is missing. Quantile-only is an expressly chosen rule with its own Q requirement.

All five quantile-capable sources have 753 eligible annual records each. Median and P90 recorded seconds per forecast were Chronos-Bolt 2.35/4.20, Chronos-2 2.84/5.38, TimesFM 4.68/8.10, TCN 12.98/25.63, and Quantile Regression 27.71/63.60. The old directional vote consumed a scalar signal, including the median for Quantile Regression and TCN. It did not evaluate the adverse closing quantile as an exit rule. Chronos-2 was the only quantile source in this matched test; the other four remain inspectable in the existing exit-model coverage audit.

The present quantile forecast and reversal label can trigger together and still miss the economic decision. A separate study would need adverse excursion or position-conditioned reversal targets and genuinely later account evaluation. The selected annual cohort comes from an already examined archive.

## 6. Persistence, runtime and verification

| Bot | Saved Quant study ID |
|---|---|
| USO TRIX | 4c843178-8d01-50bb-bbe7-72adb39231dc |
| USO Awesome Oscillator | ee213b20-68f4-582f-91d1-4524171703a5 |
| USO Aroon | 64e63e97-c6e9-5914-afb4-099f6729f387 |
| GLD ADX Trend | a98cf016-c039-5c5e-a30c-c9fcdddf1be7 |
| SPY Rate of Change | 22f7f811-2220-5d75-a621-e14ae86aee97 |

The saved study manifest records original forecast input identities, executable policy hashes, calibration, strategy, and complete parameters. The adjacent project receipts contain the held-decision ledger, source forecast records, probabilities, quantiles, risk tolerance, variance readings, valid votes, native-exit precedence, orders, fills and equity. The summary contains each bot and period, after-fee comparison, costs, and the complete six-trade diagnostic.

Thirty account configurations were submitted and completed, with zero receipt-cache hits under the current evaluator fingerprint. Forecast inputs and native baseline checks reused the archive. SPY’s presubmit comparable-runtime samples had a 19.76-second median and 104.66-second P90; the USO and GLD previews had no comparable estimate. The measured median replay was 17.25 seconds, with 512.82 seconds summed across the 30 replays. Concurrent wall time from first submission to final completion was approximately 2 minutes 39 seconds.

- **Source and deterministic proof:** 119 focused Python tests passed. Client typecheck passed. Three existing Quant inspector tests passed. The coverage tests include all eight Boolean combinations, missing evidence, both position orientations, the raw-control comparator and ties.
- **Economic proof:** The receipts reconcile fees, cash, ending equity and the normalized annual session sequence. Filled Exit Count exit sessions had no recorded simultaneous pyramid fill. The native strategy and protective execution paths stayed active. The control prefixes match every alternative through the calibration boundary.
- **Durable proof:** All five studied primary solutions reopened through the existing Quant optimization reader using their real saved Project and Card scope. Each showed six settled receipts, zero forecast jobs and its actual Exit Count evidence.
- **Codebase Memory:** Native MCP confirmed the canonical checkout and the November 9 index generation. The affected source paths are missing from that generation. The requested native refresh timed out after 120 seconds. Current source, focused tests and saved runtime receipts supplied the implementation and verification evidence.
- **Loaded and visual proof:** Fresh Quant workers used the changed Python rails. The local CLI verified the real saved-study reader. No running Python service reload or browser visual check occurred. A Python rails reload is required for an already-running service to serve the new inspector response.

The matched original exits remain the stronger reference for these five accounts. None of the experimental exits meets the strict improvement gate.
