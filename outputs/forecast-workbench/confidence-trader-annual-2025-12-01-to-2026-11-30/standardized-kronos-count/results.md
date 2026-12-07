# Standardized fitness and conditional Kronos pyramiding

Each ticker below uses 100 separate $100,000 historical accounts. The table adds their P&L solely for comparison. Drawdown uses each market’s aligned sum of daily account equity. The archived 16-model roster, two volatility forecasts, native entries, exits, risk controls, capital and costs were fixed.

OFF uses full signed votes. Fitness 7 uses one next-candle Fit Factor per model. A uses immediate Count. B includes all valid decayed later Kronos votes. C includes those votes only when Kronos agrees with the other 15 models.

| Market | Arm | Original net P&L | Net P&L | Extra peak principal | P&L per peak dollar | Drawdown | Count adds | Added principal | Closed losses | Winners closed at a loss |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SPY | off-A | $34,738.78 | $124,114.89 | $730,493.74 | 1.29% | 5.10% | 470 | $7,378,774.71 | 425 | 11 |
| SPY | off-B | $34,738.78 | $124,023.45 | $732,537.68 | 1.28% | 5.10% | 473 | $7,312,691.20 | 425 | 11 |
| SPY | off-C | $34,738.78 | $123,725.49 | $730,544.87 | 1.28% | 5.10% | 472 | $7,378,410.02 | 425 | 11 |
| SPY | 7-A | $34,738.78 | $140,769.84 | $742,443.93 | 1.46% | 5.07% | 485 | $7,224,422.15 | 426 | 12 |
| SPY | 7-B | $34,738.78 | $140,852.87 | $744,530.50 | 1.46% | 5.07% | 478 | $7,226,339.87 | 426 | 12 |
| SPY | 7-C | $34,738.78 | $140,519.45 | $743,881.28 | 1.45% | 5.07% | 476 | $7,240,411.87 | 426 | 12 |
| GLD | off-A | $-86,733.96 | $-303,829.82 | $4,204,107.69 | -3.07% | 13.51% | 649 | $25,681,887.64 | 334 | 10 |
| GLD | off-B | $-86,733.96 | $-303,676.24 | $4,209,070.39 | -3.07% | 13.52% | 664 | $25,700,402.29 | 335 | 10 |
| GLD | off-C | $-86,733.96 | $-305,101.87 | $4,208,106.43 | -3.08% | 13.53% | 652 | $25,699,412.92 | 335 | 10 |
| GLD | 7-A | $-86,733.96 | $-341,808.89 | $4,139,616.00 | -3.47% | 13.74% | 693 | $24,495,102.87 | 341 | 12 |
| GLD | 7-B | $-86,733.96 | $-343,077.73 | $4,141,960.89 | -3.49% | 13.75% | 690 | $24,408,451.01 | 341 | 12 |
| GLD | 7-C | $-86,733.96 | $-345,755.34 | $4,141,322.45 | -3.51% | 13.78% | 681 | $24,419,222.31 | 341 | 12 |
| USO | off-A | $1,738,874.73 | $3,814,672.66 | $8,787,534.30 | 29.33% | 14.12% | 909 | $43,027,498.86 | 261 | 28 |
| USO | off-B | $1,738,874.73 | $3,718,333.17 | $8,680,586.08 | 28.83% | 14.13% | 920 | $42,745,815.27 | 256 | 24 |
| USO | off-C | $1,738,874.73 | $3,642,940.09 | $8,637,561.48 | 28.34% | 14.23% | 906 | $42,287,496.70 | 261 | 28 |
| USO | 7-A | $1,738,874.73 | $3,672,187.54 | $8,509,728.77 | 28.85% | 13.79% | 966 | $38,743,245.45 | 271 | 33 |
| USO | 7-B | $1,738,874.73 | $3,639,543.79 | $8,484,885.62 | 28.65% | 13.74% | 920 | $38,716,266.22 | 268 | 30 |
| USO | 7-C | $1,738,874.73 | $3,653,922.86 | $8,492,570.56 | 28.75% | 13.79% | 970 | $39,046,866.54 | 267 | 30 |

Full-vote B reused exact saved receipts wherever its decision inputs matched byte for byte. Earlier 7-outcome receipts are available in the winner comparison. Economic comparisons keep the same capital limits and also report a matched subset whose peak principal differs by no more than 1%.

No population, production, or account setting was changed. The historical study was used to compare candidates. A separate, untouched chronological window is required to qualify one for use.

[By-market account and winner aggregates](summary.csv) · [Winning trades](original-winning-trades.csv) · [Entire original trade cohort](full-trade-cohort.csv) · [Equivalent-capital winners](winners-with-equal-peak.csv) · [Conditional Kronos correctness](conditional-accuracy.csv) · [Forecast budget](forecast-budget.csv) · [Historical profitability gate](historical-profitability-gate.csv) · [Original losing trades](original-loser-cohort.csv)
