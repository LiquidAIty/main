# Confidence Count fitness on the saved annual study

2025-12-01 through 2026-11-30. SPY, GLD, and USO. 300 independently simulated $100,000 accounts. Fees 5 bp per side. Slippage $0 per share. Zero new forecasts and zero broker orders.

The saved original comparison held 309 accounts. The current evaluator rejects 9 archived bot–ticker accounts before replay. Their original trade counts and identifiers are retained in the eligibility export.

## Fixed original winning trades

The saved original receipts contain 906 closed trades with positive net P&L. Their original net P&L totals $2,968,042.30. Each arm is matched to the same original opening session and side within the same bot and ticker.

| Directional fitness | Matched | Missed entries | Net P&L | Change vs original | Sum of peak principal | P&L / peak principal | Worst trade drawdown | Count adds | Added principal | Winners closed at a loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No fitness, 1.00 per vote | 905 | 1 | $6,007,810.16 | $3,039,767.86 | $88,779,134.20 | 6.77% | $65,468.07 | 1031 | $38,195,208.86 | 45 |
| 7 outcomes | 906 | 0 | $5,828,341.75 | $2,860,299.45 | $86,491,208.09 | 6.74% | $65,468.07 | 1125 | $36,031,840.70 | 54 |
| 15 outcomes | 906 | 0 | $5,735,120.28 | $2,767,077.98 | $86,174,896.01 | 6.66% | $65,468.07 | 1113 | $35,715,432.89 | 58 |
| 30 outcomes | 906 | 0 | $5,606,290.98 | $2,638,248.68 | $85,471,788.15 | 6.56% | $65,468.07 | 1168 | $35,068,921.10 | 54 |

Missed entries stay on the original list. They contribute no simulated profit for that arm and forgo the original winner’s profit. Positions still open at the annual cutoff are marked at the last saved close. The original winner list includes only trades with completed exits. The trade file retains changed exit dates, share counts, prices and quantities for every Count addition.

## Full original cohort

Original accounts earned $1,686,879.55. Their 1,009 closed losses totaled $-1,377,226.80. Each arm replays entire accounts chronologically, preserving capital and risk constraints throughout.

| Directional fitness | Net P&L | Sum of peak principal | P&L / peak principal | Drawdown on summed equity | Worst account drawdown | Closed losses | Closed loss P&L | Count adds | Added principal |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No fitness, 1.00 per vote | $3,538,680.38 | $32,457,449.07 | 10.90% | 6.58% | 39.41% | 1016 | $-2,778,531.22 | 2057 | $75,758,908.76 |
| 7 outcomes | $3,357,947.48 | $32,138,801.45 | 10.45% | 6.30% | 39.52% | 1037 | $-2,717,499.74 | 2147 | $70,093,254.93 |
| 15 outcomes | $3,259,262.19 | $32,039,483.77 | 10.17% | 6.29% | 39.52% | 1041 | $-2,747,542.64 | 2122 | $70,215,317.80 |
| 30 outcomes | $3,118,214.56 | $31,865,768.44 | 9.79% | 6.29% | 39.50% | 1037 | $-2,741,883.75 | 2187 | $69,517,492.31 |

Summed equity aligns independent accounts on each date. It measures the combined historical series of those accounts. The sum of peak principal adds each separate account’s peak, which may occur on a different date.

## Rankings

- Original winners by net profit — No fitness, 1.00 per vote → 7 outcomes → 15 outcomes → 30 outcomes
- Full cohort by net profit — No fitness, 1.00 per vote → 7 outcomes → 15 outcomes → 30 outcomes
- Full cohort by profit per peak dollar — No fitness, 1.00 per vote → 7 outcomes → 15 outcomes → 30 outcomes
- Full cohort by lower drawdown on summed equity — 30 outcomes → 15 outcomes → 7 outcomes → No fitness, 1.00 per vote
- 7 outcomes compared with fixed weights — $-180,732.91 full-cohort P&L change. 97 accounts improved, 142 declined, and 61 tied to the nearest cent. Median account change $0.00.
- 15 outcomes compared with fixed weights — $-279,418.20 full-cohort P&L change. 68 accounts improved, 153 declined, and 79 tied to the nearest cent. Median account change $-9.13.
- 30 outcomes compared with fixed weights — $-420,465.83 full-cohort P&L change. 52 accounts improved, 166 declined, and 82 tied to the nearest cent. Median account change $-51.05.
- Lowest forecast requirement — No fitness, 1.00 per vote → 7 outcomes → 15 outcomes → 30 outcomes

## Forecast requirements per new ticker

For 21 scored sessions. Directional initialization uses the arm’s own limit of 0, 7, 15 or 30 resolved outcomes per lead. Each adaptive arm budgets six earlier Kronos paths so seven-lead outcomes can resolve. The unchanged volatility policy has its own 30-outcome history for each of two GARCH models, shown separately as 60 cold volatility forecasts. Historical fitting candles are inputs and excluded from forecast counts. These figures assume continuous valid outcomes. Missing or unresolved outcomes can extend an initialization period.

| Arm | Scored slots | Directional initialization | Total with saved volatility fitness | Total starting cold | Est. cold serial minutes | Slots saved vs 30 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No fitness, 1.00 per vote | 378 | 0 | 378 | 438 | 27.7 | 486 |
| 7 outcomes | 378 | 118 | 496 | 556 | 36.7 | 368 |
| 15 outcomes | 378 | 246 | 624 | 684 | 45.9 | 240 |
| 30 outcomes | 378 | 486 | 864 | 924 | 63.2 | 0 |

Serial estimates use archived per-model median durations. They do not include study setup, execution replays, or machine pauses.

## Roster and method

Directional IDs — `hmm.direction`, `chronos2.sequence`, `jev.direction_sequence`, `ets.return`, `localtrend.return`, `locallevel.return`, `arima.return`, `gaussiannb.direction`, `analogue.direction`, `nbeats.return`, `nlinear.return`, `dlinear.return`, `nhits.return`, `bolt.sequence`, `timesfm.sequence`, `kronos-mini.ohlc`.

Volatility IDs — `garch.variance`, `gjr.variance`.

The test uses the 16 directional model IDs named by the owner in the December 3 roster. The saved market data, costs, volatility agreement and pyramiding policy come from the annual study. Each arm used the same raw pyramiding policy, executed opening basis, seven-lead Kronos path and geometric lead decay. The existing chronological fitter uses only resolved outcomes available by the observation cutoff and retains its 15-observation half-life. The no-fitness arm assigns multiplier 1 to every available directional vote. All four read the same saved volatility records and agreement rule.

These are retrospective results from a single annual period. Conditional performance on historical winners describes management of those opportunities. It supplies neither an entry-selection rule nor independent evidence of future returns.

[Trade matches for original winners](matched-winners.csv) · [All original trade matches](full-trade-cohort.csv) · [Account results](full-accounts.csv) · [By-market aggregates](summary.csv) · [Forecast budget](forecast-budget.csv)
