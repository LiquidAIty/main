# Fitness comparison on the named quantile-free roster

December 1, 2025 through November 30, 2026. All accounts are separate $100,000 simulations. The market totals add their results for comparison. Drawdown uses their aligned sum of daily equity.

The no-fitness arm takes each available directional vote at −1, 0, or +1 before existing Kronos lead decay. The 7-, 15-, and 30-outcome arms weight the same forecasts by the saved causal fitness method. All four keep the same saved GARCH and GJR-GARCH records and pyramid agreement rule.

## SPY

| Mode | Net P&L | Change vs original | Additional peak principal | Profit per peak dollar | Max drawdown | Winners closed at a loss | Count adds | Added principal | Closed losses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original bot | $34,739 | 0.00% | $0 | 0.39% | 4.50% | 0 | 0 | $0 | 414 |
| No fitness, full votes | $124,023 | 257.02% | $732,538 | 1.28% | 5.10% | 11 | 473 | $7,312,691 | 425 |
| 7 outcomes | $139,626 | 301.93% | $743,603 | 1.44% | 5.07% | 12 | 495 | $7,199,555 | 426 |
| 15 outcomes | $120,748 | 247.59% | $696,114 | 1.26% | 5.07% | 13 | 490 | $7,198,846 | 427 |
| 30 outcomes | $108,739 | 213.02% | $685,968 | 1.13% | 5.07% | 13 | 524 | $7,154,345 | 427 |

Among the 87 accounts with peak principal within 1% across all four arms, switching from full votes to 7 outcomes changed net P&L by $14,036. The direction check compares the sign of immediate Count with the next close-to-close direction on dates with a nonzero call in all four arms. These diagnostics can distinguish exposure from directional skill without establishing a causal attribution for the profit difference.

## GLD

| Mode | Net P&L | Change vs original | Additional peak principal | Profit per peak dollar | Max drawdown | Winners closed at a loss | Count adds | Added principal | Closed losses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original bot | −$86,734 | 0.00% | $0 | -1.52% | 8.21% | 0 | 0 | $0 | 347 |
| No fitness, full votes | −$303,676 | -250.12% | $4,209,070 | -3.07% | 13.52% | 10 | 664 | $25,700,402 | 335 |
| 7 outcomes | −$346,086 | -299.02% | $4,138,562 | -3.52% | 13.76% | 12 | 699 | $24,410,424 | 341 |
| 15 outcomes | −$347,691 | -300.87% | $4,138,346 | -3.53% | 13.77% | 11 | 700 | $24,442,504 | 342 |
| 30 outcomes | −$327,587 | -277.69% | $4,146,171 | -3.33% | 13.59% | 10 | 691 | $24,381,383 | 340 |

Among the 72 accounts with peak principal within 1% across all four arms, switching from full votes to 7 outcomes changed net P&L by −$8,831. The direction check compares the sign of immediate Count with the next close-to-close direction on dates with a nonzero call in all four arms. These diagnostics can distinguish exposure from directional skill without establishing a causal attribution for the profit difference.

## USO

| Mode | Net P&L | Change vs original | Additional peak principal | Profit per peak dollar | Max drawdown | Winners closed at a loss | Count adds | Added principal | Closed losses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original bot | $1,738,875 | 0.00% | $0 | 41.24% | 6.07% | 0 | 0 | $0 | 248 |
| No fitness, full votes | $3,718,333 | 113.84% | $8,680,586 | 28.83% | 14.13% | 24 | 920 | $42,745,815 | 256 |
| 7 outcomes | $3,564,407 | 104.98% | $8,421,382 | 28.20% | 13.80% | 30 | 953 | $38,483,276 | 270 |
| 15 outcomes | $3,486,204 | 100.49% | $8,369,769 | 27.70% | 13.89% | 34 | 932 | $38,573,968 | 272 |
| 30 outcomes | $3,337,063 | 91.91% | $8,198,375 | 26.88% | 14.32% | 31 | 972 | $37,981,764 | 270 |

Among the 32 accounts with peak principal within 1% across all four arms, switching from full votes to 7 outcomes changed net P&L by −$5,746. The direction check compares the sign of immediate Count with the next close-to-close direction on dates with a nonzero call in all four arms. These diagnostics can distinguish exposure from directional skill without establishing a causal attribution for the profit difference.

Percentage change uses the absolute original P&L as the denominator, so improving a loss appears positive. Additional peak principal compares the sums of each account’s own peak, even when their peak dates differ. Profit includes recorded costs and year-end marks. The winner file contains the same original trade keys in each arm.

[Per-market numbers](per-market.csv) · [Direction check](direction-check.csv) · [Saved vote coverage](forecast-coverage.csv) · [Full trade and budget report](results.md)
