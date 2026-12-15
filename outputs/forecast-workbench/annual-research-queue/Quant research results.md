# Quant research results

**December 15, 2025 through December 11, 2026**  
Development ended September 21, 2026. The later evaluation starts September 22. Historical research only.

## Decision

Swing direction warrants a further test as context for a pullback. It did not turn the day strategies profitable in aggregate. Capital allocation remains unqualified. No reversion strategy, new forecast run, paper activation or trading order was created.

## Completed evidence

| Group | Configurations per ticker | Profitable | Loss | Flat | Total |
|---|---:|---:|---:|---:|---:|
| Annual stock strategies and controls | 104 | 951 | 789 | 132 | 1,872 |
| Day trading | 9 | 42 | 113 | 7 | 162 |
| Opening range including paired protection | 7 | 12 | 95 | 19 | 126 |
| Scalping | 4 | 11 | 49 | 12 | 72 |

Each row in the two backtest files has a study ID and an individual result ID. A working strategy remains in the results regardless of profit. These are separate simulations with overlapping opportunities. Adding their net profits would not measure a shared account.

The 1,872 saved stock results were reused. The 360 five-minute results were reconciled to the archived trades, ending equity, fees and flat session cutoffs. There were 32,472 closed intraday trades. The opening SPY submission stopped before its first calculation because of a settings comparison. Its failed receipt remains separate. The corrected study and the other 17 studies each have exactly 20 results.

The intraday worker used actual SIP observations, fixed long-only rules, independent $100,000 cash ledgers, LumiBot pricing and transaction-cost routines, and five basis points per side. It used the historical session clock and cash ledger without the full LumiBot event loop. Spreads, market impact and incremental slippage were not simulated. Closed-equity drawdown can miss intraday excursions. A five-minute bar does not establish within-bar event order. The stop has priority on simultaneous touches. The 1,482 same-bar trades have uncertain duration. In the 122 affected results, exposure-time metrics that would imply false precision are blank.

A complete annual interval contains 250 exchange sessions. Of 4,500 possible ticker-sessions, 4,391 were complete. Missing bars excluded 51 BEP, 5 CWEN, 21 EQIX, 6 GDS, 24 IRDM, 1 LUNR and 1 USO sessions. No prices were filled in. Both opening-range controls used the same eligible sessions for each ticker. The daily and five-minute clocks differ. Treat the combined plot as exploration, especially when coverage or position sizing differs.

## Deployment screen

The saved initial selection used unchanged identities and settings with net profit and peak commitment as objectives. The 36 development selections returned 7 positive, 22 negative and 7 no-fill observations on the later interval. One positive observation was a marked buy-and-hold position. Of the other six, five had one closed trade each. CWEN with Ehlers Center of Gravity recorded five closed trades and $2,285.61 net. One interval is insufficient to establish durable profitability.

## Direction and day trading

For each earlier swing decision, the timestamp must precede the next exchange open. A pending entry or add, or an existing long position with no pending exit, provides positive context. Absence of that context does not signal a short. Forward labels stop at each period boundary. A removed long signal followed by a positive five-session outcome is a false-reversal proxy.

I screened for at least 30 development observations with a full five-session outcome and a positive difference against that ticker's unconditional up rate. I chose the largest such difference per ticker, excluding buy and hold. Profit played no role. The threshold, ranking and five-session horizon are exploratory choices. In the later period, 6 selections beat their ticker baseline, 6 lagged, 1 tied and 5 had no eligible observations. Overall, 209 of 444 marked sessions closed above the open. Of 421 complete five-session windows, 190 finished higher. Overlapping windows and multiple comparisons limit the evidence.

Across the 7,226 later intraday trades, 3,235 had swing support and 3,991 did not. Net profit per $10,000 of gross entry principal was −$9.63 with support and −$15.16 without. For 171 matched bot and ticker pairs with trades under both conditions, the equal-weight mean was −$13.33 versus −$22.52. Alignment improved 94 pairs. These are partitions of actual historical trades. A change in execution, sizing, skipped trades or capital reuse would require a fresh causal simulation.

The opening-range control with the existing 25% ATR Harvest protection improved 7 tickers, tied 5 and worsened 6. Neither version was profitable on any ticker. Market Memory was read at the opening cutoff, and incomplete measurement windows could not trigger a new protective exit. This is insufficient evidence to change the original exit policy.

## Swing reversion observations

I used the session open as a provisional reference. The first completed hourly observation below it is the deviation. Measurement begins with the next observed five-minute bar, stopping at the first high reaching the reference or the end of session five, counting the initial session. An eligible window requires complete tapes. This tests a price touch. There is no assumed fill or profit at the target.

- Among 277 supported ticker-days, 140 recovered that day, 89 on a later session and 48 remained below target through the observation horizon. Six later recoveries happened after the swing context had already been lost.
- Of the 229 recoveries, median trading time to the end of the first touching bar was 95 minutes. The median low relative to the observation price across all supported cases was −0.69%. The worst low was −30.72% on ASTS on November 2, 2026. The long context remained active. The five-minute low may follow a touch inside the same bar.
- Comparing only the 206 supported deviations with same-ticker, same-hour observations outside the long context gives 164 recoveries (79.61%) versus a weighted comparison rate of 72.39%. Each supported observation gives one weight to the corresponding outside-context rate. Twelve tickers contribute and eight show a positive difference. This is descriptive and cannot establish causality.
- For supported dips with a rising previous completed week, 98 of 124 recovered (79.03%). With a flat or falling previous week, 131 of 153 recovered (85.62%). Requiring weekly agreement was not supported by this sample.
- Hourly observations overlap. The per-day table retains one event. The full series retains all 3,242 overlapping development and evaluation observations with swing support. On the distinct daily-close test, 109 of 220 adverse closes recovered at a later close through session five. A daily closing recovery and a five-minute touch are different outcomes.

The next economic test would need independent loss limits, a maximum holding period, actual funding across overnight positions, causal swing invalidation and fees. A missed target cannot automatically become a larger swing position. No capital efficiency is claimed for the prospective strategy.

## Coverage and limitations

The inventory spans 179 registered and archived definitions or controls. Of these, 124 have stock or session results across 18 tickers. The 55 others include 42 options definitions and 13 strategies with forecast, account, scanner, multi-asset or other missing requirements. Source review is bounded to the recorded candidates. Licensing and execution parity are incomplete. Adapted public controls must be distinguished from exact upstream implementations.

Options research identified 183 underlying Bollinger and RSI observations, including 39 in the later interval. The historical contract sample returned daily bars for 15 of 18 symbols. The sampled historical OPRA quotes request returned HTTP 404. No complete contemporaneous chain with executable prices, required Greeks, expirations, terms and liquidity was established. Actual options profitability remains untested. No stock result was reclassified as an option trade.

## Tables

- **baseline-annual-results.csv** and **session-backtests.csv** contain backtest measurements and identifiers. **deployment-holdout.csv** contains the selections and their later performance.
- **swing-direction.csv** contains all 1,872 direction evaluations. **swing-context-selection.csv** holds the development choices. **swing-reversion-summary.csv** summarizes the comparison by ticker.
- **reversion-timeframes.csv** contains the daily, weekly and hourly timestamps. **swing-pullback-observations.csv** holds overlapping observations.
- **swing-alignment-trades.csv**, **swing-alignment.csv** and **swing-alignment-pairs.csv** separate individual trades, groups and matched pairs. **opening-range-comparison.csv** pairs the two protection policies.
- **strategy-coverage.csv**, **strategy-source-comparison.csv**, **options-underlying-signals.csv**, **options-coverage-probe-18.csv** and **session-coverage.json** document the inventory, source candidates and data limits.
