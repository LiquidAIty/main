# Annual capital-efficiency research

December 1, 2025 through November 30, 2026. The snapshot contains all 309 saved native original accounts and 84 completed opening-strategy accounts.
SPY, GLD and USO each started with $100,000 per strategy and paid 5 basis points per execution.
The pooled rows sum net realized profit and dollar-days across three independent accounts.

| Strategy | Configuration | Annual marked P&L | Net / $1,000-day | Trades | Mean hours | Worst account drawdown |
|---|---|---:|---:|---:|---:|---:|
| katsanos_fve_divergence | Original bot | $33,713.45 | $6.595 | 2 | 1,247.50 | 3.94% |
| weinstein_weekly_breakout | Original bot | $16,408.97 | $2.490 | 1 | 3,695.00 | 19.58% |
| trix_signal | Original bot | $58,249.85 | $2.037 | 19 | 611.37 | 9.39% |
| negative_volume_regime | Original bot | $22,471.82 | $1.999 | 5 | 1,387.00 | 23.54% |
| kaufman_gap_momentum | Original bot | $52,317.94 | $1.980 | 40 | 259.18 | 11.70% |
| adx_trend | Original bot | $29,670.76 | $1.845 | 8 | 908.88 | 12.14% |
| CountTrader | trail075 | $2,073.59 | $43.904 | 12 | 1.35 | 0.98% |
| CountTrader | orb30 | $2,158.40 | $30.973 | 10 | 2.52 | 2.44% |
| CountTrader | baseline | $2,306.31 | $27.639 | 12 | 2.12 | 0.98% |
| CountTrader | trail150 | $1,713.67 | $20.040 | 12 | 2.20 | 1.29% |
| CountTrader | trail200 | $1,576.44 | $18.191 | 12 | 2.27 | 1.66% |
| opening_gap_fade | native-day-opening_gap_fade | $4,643.72 | $11.982 | 55 | 1.67 | 5.62% |
| Ascendro | public-orb-ascendro-source-directions | $166.26 | $7.999 | 2 | 2.50 | 0.48% |
| opening_gap_continuation | native-day-opening_gap_continuation | $-11,107.20 | $-2.005 | 215 | 6.28 | 18.82% |
| Bateman | public-orb-bateman-long-only | $-1,289.24 | $-7.967 | 334 | 2.44 | 0.89% |
| Bateman | public-orb-bateman-all-in-long-only | $-26,098.69 | $-8.119 | 334 | 2.44 | 16.98% |
| Pderer | public-orb-pderer-all-in-long-only | $-24,171.38 | $-8.766 | 350 | 2.00 | 12.98% |
| ORB-Reference | reference-all-in-60min | $-6,407.76 | $-9.938 | 113 | 1.40 | 5.82% |
| Bateman | public-orb-bateman-source-directions | $-2,762.64 | $-10.200 | 581 | 2.35 | 1.66% |
| CountTrader | orb15 | $-653.66 | $-11.424 | 9 | 1.91 | 1.39% |
| Brusco | public-orb-brusco-all-in-long-only | $-32,200.58 | $-13.516 | 374 | 1.64 | 19.33% |
| noise_area_momentum | native-day-noise_area_momentum | $-33,563.18 | $-13.943 | 333 | 1.85 | 16.49% |
| ORB-Reference | reference-all-in-30min | $-13,580.75 | $-19.406 | 127 | 1.38 | 7.75% |
| ORB-Reference | reference | $-16,704.75 | $-21.108 | 132 | 1.50 | 8.39% |
| ORB-Reference | reference-all-in | $-16,704.75 | $-21.108 | 132 | 1.50 | 8.39% |
| ORB-Reference | reference-all-in-15min | $-17,232.69 | $-25.448 | 124 | 1.36 | 9.73% |
| vwap_trend | native-day-vwap_trend | $-181,774.31 | $-27.696 | 2924 | 0.85 | 67.65% |
| Saarva | public-orb-saarva-long-only | $-11,338.63 | $-34.479 | 156 | 0.52 | 6.01% |
| Saarva | public-orb-saarva-all-in-long-only | $-11,700.57 | $-35.504 | 156 | 0.52 | 6.02% |
| Saarva | public-orb-saarva-source-directions | $-25,119.27 | $-36.637 | 329 | 0.53 | 10.66% |
| opening_session_momentum | native-day-opening_session_momentum | $-34,384.30 | $-52.010 | 404 | 0.42 | 13.42% |
| opening_gap_reversal | native-day-opening_gap_reversal | $-1,495.97 | $-154.128 | 14 | 0.17 | 2.33% |
| Ascendro | public-orb-ascendro-all-in-long-only | $0.00 | — | 0 | — | 0.00% |
| Ascendro | public-orb-ascendro-long-only | $0.00 | — | 0 | — | 0.00% |

Open positions contribute to marked P&L and total exposure. The realized efficiency ratio uses only closed quantities.
Daily native timestamps describe session-level resolution. A five-minute same-bar round trip has zero recorded elapsed time.
The holding-and-risk table moves strategies with either long average holds or high observed drawdown toward the bottom.
Count agreement comparisons hold observed fills fixed. They can estimate avoided losses and sacrificed winners for these trades.
The three independently funded accounts can overlap. The pooled results describe comparative historical simulations.
