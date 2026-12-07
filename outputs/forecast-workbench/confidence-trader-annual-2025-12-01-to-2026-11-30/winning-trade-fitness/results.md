# Confidence Count fitness on the saved annual study

2025-12-01 through 2026-11-30. SPY, GLD, and USO. 300 independently simulated $100,000 accounts. Fees 5 bp per side. Slippage $0 per share. Zero new forecasts and zero broker orders.

The saved original comparison held 309 accounts. The current evaluator rejects 9 archived bot–ticker accounts before replay. Their original trade counts and identifiers are retained in the eligibility export.

## Fixed original winning trades

The saved original receipts contain 906 closed trades with positive net P&L. Their original net P&L totals $2,968,042.30. Each arm is matched to the same original opening session and side within the same bot and ticker.

| Directional fitness | Matched | Missed entries | Net P&L | Change vs original | Sum of peak principal | P&L / peak principal | Worst trade drawdown | Count adds | Added principal | Winners closed at a loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed 0.50 | 906 | 0 | $6,078,616.78 | $3,110,574.48 | $88,467,605.49 | 6.87% | $65,468.07 | 1188 | $37,813,737.78 | 46 |
| 7 outcomes | 906 | 0 | $6,183,721.89 | $3,215,679.59 | $88,781,885.63 | 6.97% | $65,468.07 | 1147 | $38,163,074.28 | 45 |
| 15 outcomes | 906 | 0 | $6,073,410.33 | $3,105,368.03 | $88,213,780.67 | 6.88% | $64,897.51 | 1154 | $37,638,865.36 | 42 |
| 30 outcomes | 906 | 0 | $6,062,273.31 | $3,094,231.01 | $88,145,098.19 | 6.88% | $65,020.68 | 1169 | $37,514,445.69 | 43 |

Missed entries stay on the original list. They contribute no simulated profit for that arm and forgo the original winner’s profit. Positions still open at the annual cutoff are marked at the last saved close. The original winner list includes only trades with completed exits. The trade file retains changed exit dates, share counts, prices and quantities for every Count addition.

## Full original cohort

Original accounts earned $1,686,879.55. Their 1,009 closed losses totaled $-1,377,226.80. Each arm replays entire accounts chronologically, preserving capital and risk constraints throughout.

| Directional fitness | Net P&L | Sum of peak principal | P&L / peak principal | Drawdown on summed equity | Worst account drawdown | Closed losses | Closed loss P&L | Count adds | Added principal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed 0.50 | $3,592,117.61 | $32,314,361.06 | 11.12% | 6.50% | 39.45% | 1019 | $-2,742,596.81 | 2245 | $73,105,935.96 |
| 7 outcomes | $3,656,590.19 | $32,418,744.75 | 11.28% | 6.50% | 39.32% | 1024 | $-2,763,509.92 | 2194 | $73,876,239.70 |
| 15 outcomes | $3,553,441.87 | $32,301,496.19 | 11.00% | 6.46% | 39.28% | 1018 | $-2,762,139.49 | 2198 | $73,249,470.52 |
| 30 outcomes | $3,546,367.84 | $32,287,107.05 | 10.98% | 6.47% | 39.29% | 1018 | $-2,756,338.68 | 2226 | $72,992,291.63 |

Summed equity aligns independent accounts on each date. It measures the combined historical series of those accounts. The sum of peak principal adds each separate account’s peak, which may occur on a different date.

## Rankings

- Original winners by net profit — 7 outcomes → Fixed 0.50 → 15 outcomes → 30 outcomes
- Full cohort by net profit — 7 outcomes → Fixed 0.50 → 15 outcomes → 30 outcomes
- Full cohort by profit per peak dollar — 7 outcomes → Fixed 0.50 → 15 outcomes → 30 outcomes
- Full cohort by lower drawdown on summed equity — 15 outcomes → 30 outcomes → Fixed 0.50 → 7 outcomes
- 7 outcomes compared with fixed weights — $64,472.58 full-cohort P&L change. 123 accounts improved, 122 declined, and 55 tied to the nearest cent. Median account change $0.00.
- 15 outcomes compared with fixed weights — $-38,675.74 full-cohort P&L change. 105 accounts improved, 130 declined, and 65 tied to the nearest cent. Median account change $0.00.
- 30 outcomes compared with fixed weights — $-45,749.77 full-cohort P&L change. 107 accounts improved, 121 declined, and 72 tied to the nearest cent. Median account change $0.00.
- Lowest forecast requirement — Fixed 0.50 → 7 outcomes → 15 outcomes → 30 outcomes

## Forecast requirements per new ticker

For 21 scored sessions. Directional initialization uses the arm’s own limit of 0, 7, 15 or 30 resolved outcomes per lead. Each adaptive arm budgets six earlier Kronos paths so seven-lead outcomes can resolve. The unchanged volatility policy has its own 30-outcome history for each of two GARCH models, shown separately as 60 cold volatility forecasts. Historical fitting candles are inputs and excluded from forecast counts. These figures assume continuous valid outcomes. Missing or unresolved outcomes can extend an initialization period.

| Arm | Scored slots | Directional initialization | Total with saved volatility fitness | Total starting cold | Est. cold serial minutes | Slots saved vs 30 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed 0.50 | 336 | 0 | 336 | 396 | 33.3 | 426 |
| 7 outcomes | 336 | 104 | 440 | 500 | 44.1 | 322 |
| 15 outcomes | 336 | 216 | 552 | 612 | 55.5 | 210 |
| 30 outcomes | 336 | 426 | 762 | 822 | 76.8 | 0 |

Serial estimates use archived per-model median durations. They do not include study setup, execution replays, or machine pauses.

## Roster and method

Directional IDs — `chronos2.sequence`, `bolt.sequence`, `kronos-mini.ohlc`, `jev.direction_sequence`, `hmm.direction`, `mlp.direction`, `ets.return`, `localtrend.return`, `gaussiannb.direction`, `nbeats.return`, `locallevel.return`, `nlinear.return`, `arima.return`, `nhits.return`.

Volatility IDs — `garch.variance`, `gjr.variance`.

The archived Profit 16 roster still listed `quantile.quantiles` and `tcn.quantiles`. The comparison omitted both in every arm and kept the other 14 directional models. Each arm used the same raw pyramiding policy, executed opening basis, seven-lead Kronos path and geometric lead decay. The existing chronological fitter uses only resolved outcomes available by the observation cutoff and retains its 15-observation half-life. The fixed arm assigns 0.50 to every available directional vote. All four read the same saved volatility records and agreement rule.

These are retrospective results from a single annual period. Conditional performance on historical winners describes management of those opportunities. It supplies neither an entry-selection rule nor independent evidence of future returns.

[Trade matches for original winners](matched-winners.csv) · [All original trade matches](full-trade-cohort.csv) · [Account results](full-accounts.csv) · [By-market aggregates](summary.csv) · [Forecast budget](forecast-budget.csv)
