# Completed annual bot configuration comparison

2025-12-01 through 2026-11-30, 251 daily sessions. Each strategy and ticker has its own $100,000 starting account. All 120 accounts are represented in each configuration. Dollar figures are after fees and include open positions marked at the final close. Repeated baseline rows from the three result files count once.

## All 30 completed configurations

The difference is measured against the same original bot in the same market. An absolute difference of half a cent or less is a tie. Return on gross deployed capital uses the sum of the recorded entry and add principal. Median drawdown describes the independent accounts.

| Configuration | Net P&L across accounts | Mean account return | Difference vs original | Return on gross deployed | Median P&L difference | Improved / worse / tied | Median drawdown | Pyramid fills | Count exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| additive raw | $1,507,118.05 | 12.56% | $721,305.92 | 2.43% | $920.09 | 72 / 45 / 3 | 11.45% | 831 | 0 |
| k1 volatility adds | $1,491,843.02 | 12.43% | $706,030.89 | 2.46% | $749.05 | 73 / 44 / 3 | 11.47% | 752 | 0 |
| Raw Count pyramiding | $1,485,069.37 | 12.38% | $699,257.24 | 2.38% | $1,336.26 | 74 / 43 / 3 | 11.47% | 846 | 0 |
| k1 volatility adds exits | $1,476,199.49 | 12.30% | $690,387.36 | 2.44% | $665.69 | 70 / 47 / 3 | 11.65% | 745 | 12 |
| additive raw directional exits | $1,474,967.37 | 12.29% | $689,155.24 | 2.38% | $458.91 | 65 / 52 / 3 | 11.63% | 813 | 27 |
| additive raw additive exits | $1,471,324.03 | 12.26% | $685,511.90 | 2.38% | $458.91 | 65 / 52 / 3 | 11.49% | 820 | 21 |
| Raw Count pyramiding + volatility-assisted exits | $1,468,147.08 | 12.23% | $682,334.95 | 2.36% | $1,243.85 | 72 / 45 / 3 | 11.47% | 845 | 2 |
| Raw Count pyramiding + adaptive exits | $1,456,235.65 | 12.14% | $670,423.52 | 2.34% | $744.15 | 67 / 50 / 3 | 11.60% | 840 | 27 |
| Volatility-adjusted raw pyramiding | $1,447,814.27 | 12.07% | $662,002.14 | 2.40% | $772.01 | 73 / 44 / 3 | 11.47% | 765 | 0 |
| k3 volatility adds | $1,447,814.27 | 12.07% | $662,002.14 | 2.40% | $772.01 | 73 / 44 / 3 | 11.47% | 765 | 0 |
| raw adds additive exits | $1,446,768.05 | 12.06% | $660,955.92 | 2.33% | $584.30 | 67 / 50 / 3 | 11.43% | 845 | 21 |
| k3 volatility adds exits | $1,433,212.48 | 11.94% | $647,400.35 | 2.38% | $586.33 | 70 / 47 / 3 | 11.65% | 756 | 12 |
| Volatility-sized raw pyramiding + volatility-assisted exits | $1,430,939.30 | 11.92% | $645,127.17 | 2.37% | $660.07 | 71 / 46 / 3 | 11.47% | 765 | 2 |
| Volatility-adjusted raw pyramiding + adaptive exits | $1,414,603.18 | 11.79% | $628,791.05 | 2.35% | $385.32 | 66 / 51 / 3 | 11.62% | 755 | 27 |
| Original bot | $785,812.13 | 6.55% | $0.00 | 2.04% | $0.00 | 0 / 0 / 120 | 6.48% | 16 | 0 |
| Volatility-assisted exits only | $774,866.11 | 6.46% | −$10,946.02 | 2.02% | $0.00 | 0 / 2 / 118 | 6.55% | 16 | 2 |
| Volatility-adjusted adaptive pyramiding | $767,441.82 | 6.40% | −$18,370.31 | 1.73% | $0.00 | 14 / 32 / 74 | 9.28% | 165 | 0 |
| additive exits only | $763,032.22 | 6.36% | −$22,779.91 | 1.98% | $0.00 | 4 / 8 / 108 | 6.48% | 16 | 21 |
| Volatility-sized adaptive pyramiding + volatility-assisted exits | $756,508.07 | 6.30% | −$29,304.06 | 1.71% | $0.00 | 14 / 32 / 74 | 9.28% | 164 | 2 |
| additive adaptive | $747,215.16 | 6.23% | −$38,596.97 | 1.66% | $0.00 | 14 / 34 / 72 | 9.53% | 184 | 0 |
| Adaptive Count pyramiding | $746,192.05 | 6.22% | −$39,620.07 | 1.66% | $0.00 | 14 / 34 / 72 | 9.53% | 179 | 0 |
| Adaptive Count pyramiding + volatility-assisted exits | $735,266.16 | 6.13% | −$50,545.97 | 1.63% | $0.00 | 14 / 34 / 72 | 9.53% | 179 | 2 |
| Volatility-adjusted adaptive pyramiding + adaptive exits | $732,157.77 | 6.10% | −$53,654.36 | 1.65% | $0.00 | 18 / 34 / 68 | 9.61% | 159 | 27 |
| Adaptive Count pyramiding + adaptive exits | $716,961.06 | 5.97% | −$68,851.06 | 1.59% | $0.00 | 17 / 36 / 67 | 9.78% | 169 | 27 |
| Adaptive exits only | $716,803.57 | 5.97% | −$69,008.56 | 1.86% | $0.00 | 5 / 12 / 103 | 6.48% | 15 | 29 |
| additive adaptive directional exits | $713,608.92 | 5.95% | −$72,203.21 | 1.58% | $0.00 | 17 / 36 / 67 | 9.78% | 174 | 27 |
| additive adaptive additive exits | $712,670.74 | 5.94% | −$73,141.39 | 1.58% | $0.00 | 17 / 35 / 68 | 9.78% | 184 | 21 |
| adaptive adds additive exits | $711,629.34 | 5.93% | −$74,182.79 | 1.58% | $0.00 | 17 / 35 / 68 | 9.78% | 179 | 21 |
| additive volatility entry only | $706,520.10 | 5.89% | −$79,292.03 | 2.69% | $12.11 | 60 / 47 / 13 | 5.83% | 14 | 0 |
| normalized volatility entry only | $679,597.16 | 5.66% | −$106,214.97 | 2.56% | $0.00 | 58 / 49 / 13 | 5.63% | 16 | 0 |

## Individual bot and market results

Each row compares the original bot with its most profitable completed alternative on the same year. The selected alternative is retrospective. The tie count includes all alternatives whose net P&L matches the best within half a cent.

### SPY

| Strategy | Original P&L | Highest alternative P&L | Difference | Representative configuration | Return on gross deployed | Drawdown | Closed trades | Tied alternatives |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| supertrend_long | $62.26 | $796.25 | $733.98 | k1 volatility adds | 1.23% | 0.90% | 4 | 2 |
| channel_20_10 | $2,769.84 | $4,255.53 | $1,485.69 | additive volatility entry only | 1.06% | 4.45% | 5 | 1 |
| buy_and_hold | $105.96 | $1,867.77 | $1,761.81 | Volatility-adjusted raw pyramiding | 7.00% | 3.32% | 0 | 5 |
| ema_crossover | $3,135.28 | $4,823.92 | $1,688.64 | additive volatility entry only | 1.42% | 3.23% | 4 | 2 |
| sma_crossover | $2,591.54 | $3,268.61 | $677.07 | additive volatility entry only | 3.28% | 5.88% | 1 | 2 |
| rsi_mean_reversion | $2,354.78 | $4,447.31 | $2,092.53 | additive raw | 2.21% | 4.01% | 1 | 3 |
| macd_trend | $318.18 | $9,568.98 | $9,250.80 | additive volatility entry only | 1.66% | 2.89% | 7 | 1 |
| bollinger_reversion | $2,840.74 | $2,840.74 | $0.00 | Adaptive exits only | 0.43% | 9.87% | 6 | 13 |
| donchian_breakout | $1,701.91 | $3,115.27 | $1,413.36 | Raw Count pyramiding | 0.62% | 4.45% | 5 | 4 |
| volume_trend | −$5,232.81 | $1,728.18 | $6,960.98 | additive volatility entry only | 0.22% | 6.34% | 10 | 1 |
| internal_bar_strength | $300.44 | $300.44 | $0.00 | Adaptive exits only | 0.02% | 7.71% | 21 | 3 |
| connors_rsi2 | $4,601.56 | $4,701.93 | $100.37 | Volatility-adjusted raw pyramiding | 0.88% | 0.30% | 6 | 7 |
| connors_rsi | −$457.02 | $0.00 | $457.02 | additive volatility entry only | — | -0.00% | 0 | 2 |
| keltner_breakout | $4,734.71 | $6,366.20 | $1,631.49 | Raw Count pyramiding | 6.41% | 5.87% | 1 | 4 |
| adx_trend | $4,758.50 | $6,613.82 | $1,855.32 | Raw Count pyramiding | 3.20% | 3.87% | 2 | 4 |
| aroon_trend | $5,311.63 | $7,337.48 | $2,025.85 | Raw Count pyramiding | 1.78% | 4.89% | 4 | 4 |
| ichimoku_cloud | $8,642.53 | $11,571.01 | $2,928.48 | Raw Count pyramiding | 2.27% | 4.46% | 5 | 4 |
| parabolic_sar | −$7,195.08 | −$1,332.81 | $5,862.28 | additive volatility entry only | -0.48% | 3.34% | 3 | 2 |
| rate_of_change | $3,547.53 | $8,678.79 | $5,131.26 | additive volatility entry only | 1.74% | 3.62% | 7 | 1 |
| williams_r | $5,778.28 | $8,273.62 | $2,495.34 | Volatility-adjusted adaptive pyramiding | 1.03% | 10.93% | 7 | 2 |
| stochastic_reversion | $5,731.25 | $9,685.89 | $3,954.64 | Raw Count pyramiding | 4.71% | 5.06% | 1 | 7 |
| cci_reversion | $1,131.52 | $4,061.70 | $2,930.18 | additive volatility entry only | 1.58% | 8.74% | 2 | 2 |
| zscore_reentry | −$3,449.34 | $1,565.76 | $5,015.09 | additive volatility entry only | 1.57% | 0.01% | 1 | 2 |
| bollinger_squeeze | $250.45 | $250.45 | $0.00 | Adaptive exits only | 0.32% | 1.33% | 1 | 13 |
| chaikin_money_flow | −$5,140.51 | $2,558.44 | $7,698.94 | additive volatility entry only | 0.88% | 4.16% | 5 | 1 |
| money_flow_index | $1,227.10 | $3,090.59 | $1,863.49 | Raw Count pyramiding | 3.11% | -0.00% | 0 | 7 |
| time_series_momentum | $6,039.79 | $7,625.60 | $1,585.81 | Raw Count pyramiding | 7.63% | 11.34% | 0 | 4 |
| turn_of_month | $7,617.21 | $8,498.66 | $881.45 | Raw Count pyramiding | 0.73% | 2.50% | 11 | 4 |
| heikin_ashi_reversal | $11,149.02 | $11,149.02 | $0.00 | Adaptive exits only | 0.72% | 7.63% | 15 | 3 |
| awesome_saucer | $3,692.42 | $4,251.32 | $558.90 | Raw Count pyramiding | 2.14% | 4.47% | 2 | 14 |
| awesome_zero | $694.62 | $2,714.55 | $2,019.94 | Adaptive Count pyramiding | 0.35% | 8.48% | 8 | 4 |
| vortex_trend | −$8,519.88 | $1,666.70 | $10,186.57 | additive volatility entry only | 0.23% | 7.20% | 8 | 1 |
| tsi_centerline | $2,140.51 | $5,188.46 | $3,047.95 | additive volatility entry only | 2.21% | 3.23% | 3 | 2 |
| trix_signal | $3,323.26 | $6,768.40 | $3,445.14 | additive volatility entry only | 1.36% | 2.91% | 6 | 1 |
| ppo_signal | $568.77 | $9,768.37 | $9,199.60 | additive volatility entry only | 1.69% | 2.80% | 7 | 1 |
| sma200_trend | $6,067.56 | $8,975.83 | $2,908.28 | Raw Count pyramiding | 9.04% | 6.24% | 1 | 4 |
| bollinger_breakout | −$308.98 | $227.46 | $536.44 | Raw Count pyramiding | 0.07% | 8.20% | 3 | 7 |
| chande_reversion | $0.00 | $0.00 | $0.00 | Raw Count pyramiding | — | -0.00% | 0 | 29 |
| chaikin_oscillator | −$6,071.13 | −$658.35 | $5,412.78 | normalized volatility entry only | -0.14% | 3.28% | 7 | 1 |
| percent_b_money_flow | $4,272.81 | $5,496.34 | $1,223.53 | Raw Count pyramiding | 5.50% | 6.27% | 1 | 7 |

### GLD

| Strategy | Original P&L | Highest alternative P&L | Difference | Representative configuration | Return on gross deployed | Drawdown | Closed trades | Tied alternatives |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| supertrend_long | −$157.86 | −$157.86 | $0.00 | Adaptive exits only | -1.83% | 0.42% | 6 | 3 |
| channel_20_10 | $6,170.62 | $6,170.62 | $0.00 | Adaptive exits only | 2.48% | 17.07% | 3 | 13 |
| buy_and_hold | −$234.22 | −$234.22 | $0.00 | Adaptive exits only | -14.99% | 0.69% | 0 | 15 |
| ema_crossover | −$145.29 | $0.00 | $145.29 | additive volatility entry only | — | -0.00% | 0 | 2 |
| sma_crossover | −$2,872.76 | $0.00 | $2,872.76 | additive volatility entry only | — | -0.00% | 0 | 2 |
| rsi_mean_reversion | −$578.08 | −$578.08 | $0.00 | Adaptive exits only | -0.72% | 6.42% | 1 | 13 |
| macd_trend | $2,168.10 | $2,168.10 | $0.00 | Adaptive exits only | 0.62% | 11.01% | 7 | 3 |
| bollinger_reversion | −$1,468.75 | $3,554.73 | $5,023.47 | additive volatility entry only | 1.02% | 6.57% | 3 | 1 |
| donchian_breakout | $3,669.35 | $3,927.87 | $258.52 | Volatility-adjusted raw pyramiding | 1.27% | 19.10% | 3 | 8 |
| volume_trend | $4,384.16 | $11,385.76 | $7,001.60 | additive raw directional exits | 1.00% | 19.80% | 16 | 1 |
| internal_bar_strength | −$3,530.51 | −$3,530.51 | $0.00 | Adaptive exits only | -0.31% | 11.72% | 23 | 3 |
| connors_rsi2 | −$2,390.30 | −$2,390.30 | $0.00 | Adaptive exits only | -1.85% | 3.29% | 3 | 15 |
| connors_rsi | −$1,570.59 | −$1,570.59 | $0.00 | Adaptive exits only | -2.18% | 7.10% | 2 | 13 |
| keltner_breakout | $3,948.72 | $3,948.72 | $0.00 | Adaptive exits only | 3.33% | 11.78% | 2 | 13 |
| adx_trend | $8,119.80 | $11,996.35 | $3,876.54 | additive volatility entry only | 11.45% | 13.73% | 2 | 1 |
| aroon_trend | −$4,738.57 | −$4,714.35 | $24.23 | additive volatility entry only | -2.58% | 8.65% | 3 | 1 |
| ichimoku_cloud | $5,637.51 | $5,637.51 | $0.00 | Adaptive exits only | 2.77% | 9.47% | 4 | 3 |
| parabolic_sar | −$6,228.66 | −$4,039.53 | $2,189.13 | Adaptive exits only | -0.92% | 13.91% | 9 | 2 |
| rate_of_change | $7,013.67 | $14,213.37 | $7,199.70 | additive raw | 1.27% | 13.73% | 14 | 3 |
| williams_r | −$1,678.23 | $9,743.96 | $11,422.19 | Raw Count pyramiding + adaptive exits | 1.33% | 12.51% | 7 | 2 |
| stochastic_reversion | −$9,419.56 | −$9,419.56 | $0.00 | Adaptive exits only | -7.14% | 13.05% | 2 | 13 |
| cci_reversion | −$12,082.92 | −$4,677.18 | $7,405.74 | Adaptive exits only | -2.08% | 10.99% | 4 | 7 |
| zscore_reentry | −$467.55 | $5,970.54 | $6,438.09 | Raw Count pyramiding | 1.17% | 10.77% | 4 | 4 |
| bollinger_squeeze | $0.00 | $0.00 | $0.00 | Raw Count pyramiding | — | -0.00% | 0 | 29 |
| chaikin_money_flow | −$10,113.97 | −$7,847.14 | $2,266.83 | additive volatility entry only | -3.62% | 8.08% | 4 | 1 |
| money_flow_index | −$1,140.20 | −$423.92 | $716.28 | additive volatility entry only | -3.36% | 2.34% | 1 | 1 |
| time_series_momentum | −$4,646.96 | −$4,646.96 | $0.00 | Adaptive exits only | -7.48% | 19.06% | 1 | 15 |
| turn_of_month | $4,966.29 | $12,263.45 | $7,297.17 | Raw Count pyramiding | 1.05% | 6.76% | 11 | 4 |
| heikin_ashi_reversal | −$10,192.77 | −$8,252.71 | $1,940.06 | additive volatility entry only | -1.49% | 10.92% | 8 | 1 |
| awesome_saucer | −$507.90 | −$507.90 | $0.00 | Adaptive exits only | -0.41% | 16.75% | 2 | 13 |
| awesome_zero | −$1,589.37 | −$1,589.37 | $0.00 | Adaptive exits only | -1.13% | 4.43% | 3 | 13 |
| vortex_trend | −$1,064.45 | $1,843.37 | $2,907.82 | additive volatility entry only | 0.60% | 6.10% | 7 | 1 |
| tsi_centerline | $282.57 | $539.25 | $256.68 | additive volatility entry only | 0.54% | 8.45% | 1 | 2 |
| trix_signal | $4,747.89 | $8,227.67 | $3,479.78 | additive volatility entry only | 2.83% | 8.55% | 4 | 1 |
| ppo_signal | −$1,095.96 | −$1,095.96 | $0.00 | Adaptive exits only | -0.31% | 11.65% | 7 | 3 |
| sma200_trend | −$354.93 | −$354.93 | $0.00 | Adaptive exits only | -0.66% | 2.65% | 1 | 15 |
| bollinger_breakout | $507.75 | $2,343.65 | $1,835.91 | additive volatility entry only | 2.35% | 15.22% | 1 | 2 |
| chande_reversion | $963.52 | $2,917.19 | $1,953.67 | Raw Count pyramiding | 2.93% | 18.09% | 1 | 12 |
| chaikin_oscillator | −$2,321.42 | −$2,239.15 | $82.27 | normalized volatility entry only | -0.58% | 7.83% | 8 | 1 |
| percent_b_money_flow | −$4,722.75 | −$4,722.75 | $0.00 | Adaptive exits only | -3.74% | 20.56% | 2 | 13 |

### USO

| Strategy | Original P&L | Highest alternative P&L | Difference | Representative configuration | Return on gross deployed | Drawdown | Closed trades | Tied alternatives |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| supertrend_long | $936.40 | $4,063.72 | $3,127.32 | Raw Count pyramiding | 6.71% | 3.31% | 6 | 4 |
| channel_20_10 | $21,792.01 | $48,325.30 | $26,533.28 | Adaptive Count pyramiding | 9.28% | 21.15% | 5 | 10 |
| buy_and_hold | $1,537.20 | $13,766.41 | $12,229.21 | Volatility-adjusted raw pyramiding | 62.67% | 9.15% | 0 | 5 |
| ema_crossover | $37,364.97 | $60,570.84 | $23,205.87 | k1 volatility adds | 21.67% | 27.42% | 2 | 2 |
| sma_crossover | $30,933.34 | $82,831.27 | $51,897.93 | k1 volatility adds | 32.29% | 24.72% | 2 | 2 |
| rsi_mean_reversion | $2,531.15 | $6,725.57 | $4,194.42 | Raw Count pyramiding | 14.19% | 1.71% | 1 | 4 |
| macd_trend | $5,947.11 | $9,481.56 | $3,534.45 | Raw Count pyramiding | 1.10% | 17.01% | 10 | 4 |
| bollinger_reversion | $2,544.96 | $4,107.52 | $1,562.56 | Raw Count pyramiding | 1.58% | 8.70% | 2 | 4 |
| donchian_breakout | $30,741.78 | $45,052.03 | $14,310.24 | Raw Count pyramiding | 8.54% | 25.85% | 4 | 4 |
| volume_trend | $24,343.08 | $60,598.12 | $36,255.04 | additive volatility entry only | 9.10% | 10.41% | 14 | 1 |
| internal_bar_strength | $9,973.45 | $22,692.05 | $12,718.60 | k1 volatility adds | 2.10% | 7.49% | 18 | 2 |
| connors_rsi2 | $301.11 | $2,829.00 | $2,527.89 | Raw Count pyramiding | 1.22% | 4.59% | 3 | 4 |
| connors_rsi | $615.45 | $5,243.24 | $4,627.80 | Raw Count pyramiding | 5.25% | 26.02% | 1 | 4 |
| keltner_breakout | $31,807.63 | $68,835.00 | $37,027.37 | k1 volatility adds | 26.82% | 36.04% | 2 | 2 |
| adx_trend | $16,792.45 | $35,064.30 | $18,271.85 | additive raw | 6.85% | 27.78% | 4 | 3 |
| aroon_trend | $36,318.27 | $60,132.91 | $23,814.64 | additive raw | 9.29% | 26.14% | 4 | 3 |
| ichimoku_cloud | $24,668.59 | $48,673.14 | $24,004.56 | Raw Count pyramiding | 6.91% | 24.79% | 5 | 4 |
| parabolic_sar | $30,219.70 | $84,676.59 | $54,456.89 | additive raw | 7.36% | 15.95% | 9 | 2 |
| rate_of_change | $17,647.38 | $31,515.07 | $13,867.69 | additive raw | 3.24% | 20.17% | 13 | 3 |
| williams_r | $4,252.55 | $8,885.07 | $4,632.53 | additive volatility entry only | 4.32% | 6.81% | 4 | 1 |
| stochastic_reversion | $2,563.54 | $6,068.54 | $3,505.00 | additive volatility entry only | 2.82% | 6.62% | 4 | 1 |
| cci_reversion | $3,574.94 | $11,188.62 | $7,613.68 | additive volatility entry only | 5.22% | 5.40% | 4 | 1 |
| zscore_reentry | $1,513.92 | $2,996.03 | $1,482.11 | Raw Count pyramiding | 1.22% | 8.70% | 2 | 4 |
| bollinger_squeeze | $0.00 | $0.00 | $0.00 | Raw Count pyramiding | — | -0.00% | 0 | 29 |
| chaikin_money_flow | $31,846.26 | $82,794.38 | $50,948.12 | Volatility-adjusted raw pyramiding | 12.68% | 26.18% | 5 | 5 |
| money_flow_index | $3,860.32 | $8,320.38 | $4,460.07 | k1 volatility adds | 8.33% | 7.80% | 1 | 2 |
| time_series_momentum | $35,121.26 | $81,067.39 | $45,946.13 | Raw Count pyramiding | 81.11% | 32.49% | 0 | 12 |
| turn_of_month | −$2,963.13 | $11,633.44 | $14,596.57 | additive volatility entry only | 2.52% | 8.38% | 8 | 1 |
| heikin_ashi_reversal | $3,079.14 | $19,505.63 | $16,426.49 | k1 volatility adds | 1.51% | 22.71% | 13 | 2 |
| awesome_saucer | $38,680.55 | $98,629.05 | $59,948.50 | k1 volatility adds | 35.43% | 19.72% | 2 | 2 |
| awesome_zero | $49,225.32 | $108,301.19 | $59,075.87 | additive raw | 37.81% | 20.27% | 2 | 3 |
| vortex_trend | $42,233.55 | $85,378.62 | $43,145.07 | k1 volatility adds | 9.53% | 20.17% | 7 | 2 |
| tsi_centerline | $37,364.97 | $60,570.84 | $23,205.87 | k1 volatility adds | 21.67% | 27.42% | 2 | 2 |
| trix_signal | $50,178.70 | $102,646.01 | $52,467.31 | k1 volatility adds | 11.57% | 17.59% | 7 | 2 |
| ppo_signal | $2,501.45 | $4,054.18 | $1,552.73 | additive volatility entry only | 1.16% | 9.06% | 9 | 1 |
| sma200_trend | $38,260.03 | $84,147.54 | $45,887.51 | k1 volatility adds | 57.03% | 32.48% | 1 | 2 |
| bollinger_breakout | $31,451.21 | $69,867.39 | $38,416.18 | additive raw | 27.36% | 31.70% | 2 | 3 |
| chande_reversion | $2,528.79 | $7,287.50 | $4,758.70 | Raw Count pyramiding | 7.29% | 7.80% | 1 | 4 |
| chaikin_oscillator | $35,762.25 | $81,678.18 | $45,915.93 | Volatility-adjusted raw pyramiding | 6.55% | 21.64% | 9 | 5 |
| percent_b_money_flow | $9,407.83 | $21,828.78 | $12,420.95 | Raw Count pyramiding | 10.25% | 37.47% | 1 | 4 |

The saved source tables are [primary](annual-rankings.json), [additive volatility](additive-volatility-rankings.json), and [Kronos controls](kronos-comparison-rankings.json). Strategy-component evolution and partially saved opening-size comparisons are tracked as separate experiments.
