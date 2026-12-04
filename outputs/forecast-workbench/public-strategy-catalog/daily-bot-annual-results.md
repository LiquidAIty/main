# Continuous annual daily bot comparison

December 1, 2025 through November 30, 2026. SPY, GLD and USO. Each bot–ticker account starts at $100,000. Recorded fee is 5 bp. P&L includes the year-end value of open positions. Each cell shows net P&L and the number of recorded fills. The classification uses original entry and exit rules before Confidence Count.

The original 40 results come from the matching saved annual baseline files. Later additions use the continuous annual study receipt for the same ticker. The table excludes mutated offspring and counts each original bot once per ticker. Pending results remain blank until their evaluation resolves.

## Profitability review

| Market | Positive | Zero fills | Traded without positive P&L | Best original net P&L |
|---|---:|---:|---:|---|
| SPY | 57 | 6 | 40 | Kaufman gap momentum · $11,303.32 |
| GLD | 40 | 6 | 57 | Dual Thrust closing breakout · $11,978.04 |
| USO | 91 | 4 | 8 | Trix Signal · $50,178.70 |

**Default pool across the three tested markets** includes 100 of 103 strategies with positive annual net P&L in at least one market.

The following strategies had no positive annual outcome in the tested markets.

- November to May exposure
- Radge pullback at the open
- Volatility contraction breakout

## November Profit 16 comparisons

The November comparisons ran from November 2 through November 30, 2026, starting each account flat. Each used the frozen Profit 16 forecasts and original bot entry and exit signals. The matching comparison at the original opening size isolates the Count change. The 50% opening-size variant also changes the initial allocation.

| SPY Stochastic Reversion | Net P&L | Realized P&L | Fills | Maximum capital committed |
|---|---:|---:|---:|---:|
| Original bot | $1,227.10 | $0.00 | 1 | $52,923.32 |
| Profit 16 at original opening size | $3,090.59 | $0.00 | 3 | $99,356.53 |
| Profit 16 at half opening size | $3,528.55 | $0.00 | 2 | $98,187.04 |

All three SPY runs ended with open positions. GLD had one profitable original in its six-candidate comparison, and Count did not improve it. USO’s six recent-entry candidates had fills, and each original finished at zero or a loss. None advanced into Count. The earlier USO shortlist recorded zero fills after starting flat.

[SPY November comparison](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=cfa73114-3a02-55dd-a625-fde80ad8c0ad) · [GLD November comparison](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=6f23838c-f922-5eb8-a8a4-913deeda33a7) · [USO November comparison](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=47b0c13c-c968-5f37-bb98-f0724cddf610)

The expanded comparison includes all 188 market-specific profitable originals in the flat-start condition. Eighty-eight of those also had an open position at the end of October and enter the carried-position condition. The continuing replay executes the original rules from December 1, 2025. Count starts on November 2, 2026. Monthly P&L is measured from the October 30 closing equity, with the same preceding orders, fills, cash and inventory in both arms.

| Market | Flat-start candidates | Carried-position candidates |
|---|---:|---:|
| SPY | [57](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=4aedc3e4-5705-5539-a8f3-03974be7ab10) | [28](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=85ef91b1-a71a-506a-ac68-67a0d3715132) |
| GLD | [40](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=aedfa277-045f-56e1-ad51-50d7e0963098) | [3](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=9f1bda1e-5bd4-5b89-ae07-0c14c23b7a03) |
| USO | [91](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=e575d7cb-7058-556a-84f8-d84afd33f7c4) | [57](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=bdb3a62d-33b5-508a-b63d-e85129922dc6) |

All six expanded studies finished. The saved results contain 276 original controls and 288 matched Count evaluations. Every evaluation completed, and all carried comparisons matched the starting cash, positions and prior fills. The original and Count replays reused the saved annual forecasts.

| Market and starting condition | Original controls | Matched Count evaluations | Largest improvement over a profitable control |
|---|---:|---:|---|
| SPY, flat | 57 | 61 | +$1,863.49, from $1,227.10 to $3,090.59. Multiple configurations tied. |
| SPY, carried | 28 | 32 | +$5.25, Turn of Month. |
| GLD, flat | 40 | 40 | No improvement qualified for validation. |
| GLD, carried | 3 | 7 | +$1,705.57, Turn of Month, from $3,809.14 to $5,514.71. |
| USO, flat | 91 | 91 | No improvement qualified for validation. |
| USO, carried | 57 | 57 | No improvement qualified for validation. |

November was used for configuration selection. The separate shared-account portfolio experiment produced no candidate eligible for paper activation.

## All annual results

| Market | Quant annual extension | Reconciled originals |
|---|---|---:|
| SPY | [Open study](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=321699d8-3310-4881-8bd3-296b4faa204b) · completed | 103 / 103 |
| GLD | [Open study](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=97a765d8-7021-4a21-9cb8-179d666f77e1) · completed | 103 / 103 |
| USO | [Open study](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=e2f98094-0421-40d1-9937-4de984582380) · completed | 103 / 103 |

| Strategy | Registry ID | SPY | GLD | USO | Result across tested markets |
|---|---|---:|---:|---:|---|
| Adx Trend | `adx_trend` | $4,758.50 · 4 fills | $8,119.80 · 4 fills | $16,792.45 · 8 fills | Positive in 3 of 3 |
| Alvarez low-volatility trend | `alvarez_low_hv_trend` | $-1,743.64 · 4 fills | $1,246.35 · 4 fills | $22,027.50 · 5 fills | Positive in 2 of 3 |
| Alvarez RSI pullback at the open | `alvarez_pullback_open` | $2,487.50 · 34 fills | $-1,846.90 · 8 fills | $20.41 · 16 fills | Positive in 2 of 3 |
| Anchored volume-weighted price reclaim | `anchored_volume_reclaim` | $3,098.17 · 31 fills | $-2,813.36 · 34 fills | $25,187.84 · 26 fills | Positive in 2 of 3 |
| Aroon Trend | `aroon_trend` | $5,311.63 · 8 fills | $-4,738.57 · 8 fills | $36,318.27 · 8 fills | Positive in 2 of 3 |
| AutoLength CCI | `ehlers_autolength_cci` | $-1,203.04 · 20 fills | $5,182.72 · 15 fills | $20,802.62 · 15 fills | Positive in 2 of 3 |
| Awesome Saucer | `awesome_saucer` | $3,692.42 · 4 fills | $-507.90 · 4 fills | $38,680.55 · 4 fills | Positive in 2 of 3 |
| Awesome Zero | `awesome_zero` | $694.62 · 16 fills | $-1,589.37 · 6 fills | $49,225.32 · 4 fills | Positive in 2 of 3 |
| Bollinger Breakout | `bollinger_breakout` | $-308.98 · 6 fills | $507.75 · 4 fills | $31,451.21 · 4 fills | Positive in 2 of 3 |
| Bollinger mean reversion | `bollinger_reversion` | $2,840.74 · 13 fills | $-1,468.75 · 9 fills | $2,544.96 · 5 fills | Positive in 2 of 3 |
| Bollinger Squeeze | `bollinger_squeeze` | $250.45 · 2 fills | $0.00 · 0 fills | $0.00 · 0 fills | Positive in 1 of 3 |
| Buy and hold | `buy_and_hold` | $105.96 · 1 fills | $-234.22 · 1 fills | $1,537.20 · 1 fills | Positive in 2 of 3 |
| Cci Reversion | `cci_reversion` | $1,131.52 · 11 fills | $-12,082.92 · 5 fills | $3,574.94 · 9 fills | Positive in 2 of 3 |
| CCI trend correction | `ta4j_cci_correction` | $-497.43 · 1 fills | $-9,323.41 · 1 fills | $31,305.61 · 1 fills | Positive in 1 of 3 |
| Center of Gravity turn | `ehlers_center_gravity` | $-10,666.73 · 53 fills | $-2,175.22 · 47 fills | $20,433.24 · 45 fills | Positive in 1 of 3 |
| Chaikin Money Flow | `chaikin_money_flow` | $-5,140.51 · 16 fills | $-10,113.97 · 10 fills | $31,846.26 · 10 fills | Positive in 1 of 3 |
| Chaikin Oscillator | `chaikin_oscillator` | $-6,071.13 · 24 fills | $-2,321.42 · 22 fills | $35,762.25 · 19 fills | Positive in 1 of 3 |
| Chande Reversion | `chande_reversion` | $0.00 · 0 fills | $963.52 · 2 fills | $2,528.79 · 2 fills | Positive in 2 of 3 |
| Chandelier close flip | `chandelier_close_flip` | $854.52 · 6 fills | $5,212.23 · 8 fills | $27,382.09 · 6 fills | Positive in 3 of 3 |
| Compressed channel breakout | `compressed_channel_break` | $-3,125.58 · 8 fills | $5,440.03 · 4 fills | $0.00 · 0 fills | Positive in 1 of 3 |
| Confirmed Hikkake | `confirmed_hikkake` | $-3,394.78 · 4 fills | $-10,699.30 · 1 fills | $1,373.10 · 2 fills | Positive in 1 of 3 |
| Confirmed RSI pivot divergence | `rsi_pivot_divergence` | $6,187.25 · 1 fills | $0.00 · 0 fills | $0.00 · 0 fills | Positive in 1 of 3 |
| Connors Rsi | `connors_rsi` | $-457.02 · 2 fills | $-1,570.59 · 4 fills | $615.45 · 2 fills | Positive in 1 of 3 |
| Connors Rsi2 | `connors_rsi2` | $4,601.56 · 12 fills | $-2,390.30 · 6 fills | $301.11 · 6 fills | Positive in 2 of 3 |
| Correlation trend | `ehlers_correlation_trend` | $-3,031.84 · 10 fills | $-11,840.77 · 6 fills | $33,369.75 · 4 fills | Positive in 1 of 3 |
| Cyber Cycle turn | `ehlers_cyber_cycle` | $-2,673.18 · 55 fills | $-2,911.83 · 53 fills | $20,986.80 · 53 fills | Positive in 1 of 3 |
| Daily and weekly RSI agreement | `daily_weekly_rsi_agreement` | $0.00 · 0 fills | $5,236.20 · 2 fills | $-1,070.29 · 4 fills | Positive in 1 of 3 |
| Darvas closing box | `darvas_closing_box` | $-3,359.01 · 6 fills | $-5,270.41 · 2 fills | $9,173.46 · 4 fills | Positive in 1 of 3 |
| Decycler oscillator zero crossing | `ehlers_decycler_cross` | $2,169.04 · 10 fills | $7,704.04 · 8 fills | $38,467.25 · 8 fills | Positive in 3 of 3 |
| Displaced moving-average ribbon | `displaced_ma_ribbon` | $-2,642.02 · 5 fills | $-2,638.22 · 4 fills | $10,354.93 · 3 fills | Positive in 1 of 3 |
| Donchian breakout | `donchian_breakout` | $1,701.91 · 10 fills | $3,669.35 · 6 fills | $30,741.78 · 8 fills | Positive in 3 of 3 |
| Double Seven pullback | `double_seven_pullback` | $3,301.66 · 27 fills | $1,664.22 · 14 fills | $3,083.59 · 19 fills | Positive in 3 of 3 |
| Dual Thrust closing breakout | `dual_thrust_close` | $-7,103.84 · 14 fills | $11,978.04 · 9 fills | $22,151.53 · 8 fills | Positive in 2 of 3 |
| Ease of Movement zero crossing | `ease_of_movement_zero` | $-12,263.25 · 38 fills | $10,043.12 · 16 fills | $29,808.70 · 16 fills | Positive in 2 of 3 |
| Elder Impulse | `elder_impulse` | $-5,246.54 · 20 fills | $3,773.64 · 12 fills | $39,778.86 · 8 fills | Positive in 2 of 3 |
| EMA crossover | `ema_crossover` | $3,135.28 · 10 fills | $-145.29 · 2 fills | $37,364.97 · 4 fills | Positive in 2 of 3 |
| Finite Volume Elements divergence | `katsanos_fve_divergence` | $0.00 · 0 fills | $3,405.15 · 2 fills | $30,308.30 · 2 fills | Positive in 2 of 3 |
| Fisherized deviation oscillator | `ehlers_fisher_deviation` | $9,679.03 · 2 fills | $0.00 · 0 fills | $878.60 · 2 fills | Positive in 2 of 3 |
| Fourier Series Cycle | `ehlers_fourier_cycle` | $-276.38 · 47 fills | $1,695.43 · 51 fills | $12,735.25 · 65 fills | Positive in 2 of 3 |
| Full-gap persistence | `full_gap_persistence` | $-4,560.20 · 25 fills | $3,083.72 · 35 fills | $13,184.11 · 39 fills | Positive in 2 of 3 |
| Heikin Ashi Reversal | `heikin_ashi_reversal` | $11,149.02 · 31 fills | $-10,192.77 · 21 fills | $3,079.14 · 26 fills | Positive in 2 of 3 |
| Ichimoku Cloud | `ichimoku_cloud` | $8,642.53 · 10 fills | $5,637.51 · 8 fills | $24,668.59 · 10 fills | Positive in 3 of 3 |
| Instantaneous Trendline crossover | `ehlers_instantaneous_trendline` | $-6,186.68 · 26 fills | $744.71 · 14 fills | $30,769.16 · 16 fills | Positive in 2 of 3 |
| Internal Bar Strength | `internal_bar_strength` | $300.44 · 42 fills | $-3,530.51 · 46 fills | $9,973.45 · 36 fills | Positive in 2 of 3 |
| Kaufman gap momentum | `kaufman_gap_momentum` | $11,303.32 · 35 fills | $6,365.80 · 28 fills | $34,648.82 · 18 fills | Positive in 3 of 3 |
| Kaufman island reversal | `kaufman_island_reversal` | $6,427.31 · 1 fills | $-4,373.43 · 2 fills | $-2,206.85 · 2 fills | Positive in 1 of 3 |
| Kaufman key reversal | `kaufman_key_reversal` | $865.81 · 8 fills | $273.58 · 6 fills | $27,976.08 · 6 fills | Positive in 3 of 3 |
| Kaufman range compression breakout | `kaufman_range_compression` | $-373.39 · 13 fills | $4,151.63 · 10 fills | $7,000.27 · 11 fills | Positive in 2 of 3 |
| Kaufman wide range outside day | `kaufman_wide_range` | $9,767.73 · 2 fills | $579.86 · 2 fills | $0.00 · 0 fills | Positive in 2 of 3 |
| Keltner Breakout | `keltner_breakout` | $4,734.71 · 2 fills | $3,948.72 · 4 fills | $31,807.63 · 4 fills | Positive in 3 of 3 |
| Kestrel Williams recovery | `kestrel_williams_recovery` | $3,646.94 · 20 fills | $-11,443.18 · 19 fills | $-274.62 · 12 fills | Positive in 1 of 3 |
| Laguerre filter crossover | `ehlers_laguerre_filter_cross` | $-2,253.20 · 24 fills | $40.42 · 10 fills | $32,178.64 · 14 fills | Positive in 2 of 3 |
| Leavitt convolution acceleration | `leavitt_convolution_acceleration` | $2,355.83 · 10 fills | $-1,106.89 · 16 fills | $25,041.58 · 14 fills | Positive in 2 of 3 |
| MACD crossover | `macd_trend` | $318.18 · 20 fills | $2,168.10 · 14 fills | $5,947.11 · 20 fills | Positive in 3 of 3 |
| MACD-V momentum state | `ta4j_macdv_momentum` | $-4,059.58 · 8 fills | $1,450.27 · 4 fills | $12,991.72 · 12 fills | Positive in 2 of 3 |
| Mass Index reversal | `mass_index_reversal` | $6,794.32 · 1 fills | $0.00 · 0 fills | $30,891.42 · 1 fills | Positive in 2 of 3 |
| MESA adaptive moving-average crossover | `ehlers_mama_fama` | $900.51 · 12 fills | $-3,651.36 · 6 fills | $41,244.12 · 12 fills | Positive in 2 of 3 |
| Money Flow Index | `money_flow_index` | $1,227.10 · 1 fills | $-1,140.20 · 2 fills | $3,860.32 · 2 fills | Positive in 2 of 3 |
| Month-end moving-average timing | `monthly_sma_timing` | $-1,687.25 · 3 fills | $-3,142.78 · 2 fills | $35,121.26 · 1 fills | Positive in 1 of 3 |
| Moving Momentum | `ta4j_moving_momentum` | $0.00 · 0 fills | $-9,046.97 · 1 fills | $3,594.18 · 1 fills | Positive in 1 of 3 |
| Multiple Days Down | `connors_multiple_days_down` | $468.59 · 32 fills | $-6,176.65 · 10 fills | $3,284.58 · 14 fills | Positive in 2 of 3 |
| Negative Volume Index regime | `negative_volume_regime` | $6,039.79 · 1 fills | $-9,310.29 · 1 fills | $25,742.33 · 11 fills | Positive in 2 of 3 |
| November to May exposure | `november_may_seasonal` | $-3,631.28 · 1 fills | $-4,691.16 · 1 fills | $-4,446.07 · 1 fills | No positive P&L |
| Parabolic Sar | `parabolic_sar` | $-7,195.08 · 24 fills | $-6,228.66 · 18 fills | $30,219.70 · 18 fills | Positive in 1 of 3 |
| Pendergast moving-average channel | `pendergast_high_low_channel` | $-7,511.94 · 34 fills | $-605.28 · 20 fills | $16,699.15 · 26 fills | Positive in 1 of 3 |
| Percent B Money Flow | `percent_b_money_flow` | $4,272.81 · 2 fills | $-4,722.75 · 4 fills | $9,407.83 · 3 fills | Positive in 2 of 3 |
| Percentage reversal filter | `percentage_reversal_filter` | $-486.74 · 21 fills | $4,066.83 · 41 fills | $21,207.66 · 69 fills | Positive in 2 of 3 |
| Ppo Signal | `ppo_signal` | $568.77 · 20 fills | $-1,095.96 · 14 fills | $2,501.45 · 20 fills | Positive in 2 of 3 |
| Preholiday session exposure | `preholiday_exposure` | $177.91 · 20 fills | $4,183.76 · 20 fills | $-926.37 · 20 fills | Positive in 2 of 3 |
| Quotient trend onset | `ehlers_quotient_onset` | $7,993.99 · 4 fills | $-4,428.50 · 2 fills | $5,995.61 · 2 fills | Positive in 2 of 3 |
| R3 pullback | `connors_r3` | $3,196.79 · 18 fills | $-2,267.47 · 6 fills | $2,188.95 · 8 fills | Positive in 2 of 3 |
| Radge pullback at the open | `radge_pullback_open` | $-1,661.99 · 14 fills | $-2,676.86 · 6 fills | $-384.53 · 10 fills | No positive P&L |
| Rate Of Change | `rate_of_change` | $3,547.53 · 30 fills | $7,013.67 · 28 fills | $17,647.38 · 26 fills | Positive in 3 of 3 |
| Reflex zero crossing | `ehlers_reflex_turn` | $-5,453.26 · 22 fills | $-2,558.80 · 22 fills | $17,790.80 · 21 fills | Positive in 1 of 3 |
| Relative Vigor crossover | `ehlers_relative_vigor` | $-4,000.63 · 45 fills | $-11,241.03 · 39 fills | $13,783.92 · 46 fills | Positive in 1 of 3 |
| Reverse EMA trend and cycle | `ehlers_reverse_ema` | $-9,987.22 · 20 fills | $6,909.53 · 4 fills | $24,623.10 · 10 fills | Positive in 2 of 3 |
| Rich simple trend channel | `rich_simple_trend_channel` | $-13,086.34 · 32 fills | $3,719.39 · 8 fills | $16,490.52 · 16 fills | Positive in 2 of 3 |
| Ron Black SwingLine | `black_swingline` | $-8,663.88 · 41 fills | $349.47 · 44 fills | $23,965.45 · 43 fills | Positive in 2 of 3 |
| RSI mean reversion | `rsi_mean_reversion` | $2,354.78 · 3 fills | $-578.08 · 3 fills | $2,531.15 · 2 fills | Positive in 2 of 3 |
| SMA crossover | `sma_crossover` | $2,591.54 · 2 fills | $-2,872.76 · 2 fills | $30,933.34 · 4 fills | Positive in 2 of 3 |
| SMA percent band | `sma_percent_band` | $439.64 · 2 fills | $2,940.04 · 4 fills | $44,964.15 · 4 fills | Positive in 3 of 3 |
| Sma200 Trend | `sma200_trend` | $6,067.56 · 2 fills | $-354.93 · 2 fills | $38,260.03 · 3 fills | Positive in 2 of 3 |
| Stochastic Reversion | `stochastic_reversion` | $5,731.25 · 3 fills | $-9,419.56 · 5 fills | $2,563.54 · 9 fills | Positive in 2 of 3 |
| Super Passband recovery | `ehlers_super_passband` | $1,192.54 · 2 fills | $-4,838.95 · 8 fills | $3,634.58 · 4 fills | Positive in 2 of 3 |
| Supertrend · long/flat | `supertrend_long` | $62.26 · 8 fills | $-157.86 · 12 fills | $936.40 · 12 fills | Positive in 2 of 3 |
| Synthetic volatility recovery | `synthetic_volatility_recovery` | $511.33 · 6 fills | $1,772.60 · 4 fills | $2,194.49 · 17 fills | Positive in 3 of 3 |
| Three-Day High/Low | `connors_three_day_high_low` | $-3,213.81 · 12 fills | $-7,632.72 · 6 fills | $987.11 · 12 fills | Positive in 1 of 3 |
| Time Series Momentum | `time_series_momentum` | $6,039.79 · 1 fills | $-4,646.96 · 2 fills | $35,121.26 · 1 fills | Positive in 2 of 3 |
| TrendFlex crossover | `ehlers_trendflex_cross` | $-986.66 · 21 fills | $-3,305.91 · 14 fills | $14,878.17 · 19 fills | Positive in 1 of 3 |
| Trix Signal | `trix_signal` | $3,323.26 · 12 fills | $4,747.89 · 12 fills | $50,178.70 · 14 fills | Positive in 3 of 3 |
| Tsi Centerline | `tsi_centerline` | $2,140.51 · 10 fills | $282.57 · 2 fills | $37,364.97 · 4 fills | Positive in 3 of 3 |
| Turn Of Month | `turn_of_month` | $7,617.21 · 23 fills | $4,966.29 · 23 fills | $-2,963.13 · 23 fills | Positive in 2 of 3 |
| Turtle | `channel_20_10` | $2,769.84 · 13 fills | $6,170.62 · 8 fills | $21,792.01 · 27 fills | Positive in 3 of 3 |
| Two-day false-break reversal | `two_day_false_break` | $2,466.35 · 13 fills | $-4,014.12 · 30 fills | $5,339.37 · 20 fills | Positive in 2 of 3 |
| Volatility contraction breakout | `vcp_closing_breakout` | $0.00 · 0 fills | $0.00 · 0 fills | $-436.11 · 1 fills | No positive P&L |
| Volume trend | `volume_trend` | $-5,232.81 · 34 fills | $4,384.16 · 30 fills | $24,343.08 · 30 fills | Positive in 2 of 3 |
| Volume-weighted versus simple moving average | `calhoun_vwma_cross` | $221.90 · 8 fills | $-4,936.79 · 2 fills | $22,273.73 · 3 fills | Positive in 2 of 3 |
| Vortex Trend | `vortex_trend` | $-8,519.88 · 30 fills | $-1,064.45 · 16 fills | $42,233.55 · 14 fills | Positive in 1 of 3 |
| Voss predictive filter crossover | `ehlers_voss_cross` | $-2,159.26 · 35 fills | $-6,473.54 · 35 fills | $13,529.71 · 38 fills | Positive in 1 of 3 |
| WaveTrend oscillator turn | `wave_trend_turn` | $3,001.09 · 7 fills | $-7,138.12 · 3 fills | $5,640.26 · 5 fills | Positive in 2 of 3 |
| Weinstein weekly breakout | `weinstein_weekly_breakout` | $0.00 · 0 fills | $0.00 · 0 fills | $16,408.97 · 2 fills | Positive in 1 of 3 |
| Williams R | `williams_r` | $5,778.28 · 15 fills | $-1,678.23 · 11 fills | $4,252.55 · 11 fills | Positive in 2 of 3 |
| Zscore Reentry | `zscore_reentry` | $-3,449.34 · 11 fills | $-467.55 · 9 fills | $1,513.92 · 5 fills | Positive in 1 of 3 |

## Expanded November outcomes

A profitable matched improvement requires positive net P&L above its matched original and satisfaction of the study constraints. The flat and carried portfolios are separate selection evidence. No forecast was regenerated.

| Market | Start | Original controls | Originals with no fills | Matched Count evaluations | Bots with a qualifying improvement | Generations |
|---|---|---:|---:|---:|---:|---:|
| SPY | [Flat](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=4aedc3e4-5705-5539-a8f3-03974be7ab10) | 57 | 34 | 61 | 5 | 2 |
| SPY | [Carried](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=85ef91b1-a71a-506a-ac68-67a0d3715132) | 28 | 9 | 32 | 2 | 2 |
| GLD | [Flat](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=aedfa277-045f-56e1-ad51-50d7e0963098) | 40 | 23 | 40 | 0 | 1 |
| GLD | [Carried](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=9f1bda1e-5bd4-5b89-ae07-0c14c23b7a03) | 3 | 0 | 7 | 1 | 2 |
| USO | [Flat](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=e575d7cb-7058-556a-84f8-d84afd33f7c4) | 91 | 54 | 91 | 0 | 1 |
| USO | [Carried](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=USO&quantStudy=bdb3a62d-33b5-508a-b63d-e85129922dc6) | 57 | 12 | 57 | 0 | 1 |

### Best matched results

- **SPY flat** · [Money Flow Index](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=4aedc3e4-5705-5539-a8f3-03974be7ab10&receipt=169497f8562e365cf608bb8a005b6837d344e3590729d4f8ef2b37d7cab4f84d) · $1,227.10 original, $3,090.59 with Count, $1,863.49 improvement. Realized P&L change $0.00. Maximum capital committed $99,356.53.
- **SPY carried** · [Turn Of Month](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=SPY&quantStudy=85ef91b1-a71a-506a-ac68-67a0d3715132&receipt=229deb0cc270f542a98ee80dee4ae0ab411b8be145aa61985937fbe66d14a2b8) · $1,298.74 original, $1,303.99 with Count, $5.25 improvement. Realized P&L change $467.64. Maximum capital committed $106,591.28.
- **GLD carried** · [Turn Of Month](http://127.0.0.1:9120/agentbuilder?projectId=cc1deb71-d059-46b8-975d-e2473dacf132&workspace=quant&quantView=optimization&market=GLD&quantStudy=9f1bda1e-5bd4-5b89-ae07-0c14c23b7a03&receipt=0f3846afd22c2981219cb93ae72eda80379fc86495b94639699788d654309e5e) · $3,809.14 original, $5,514.71 with Count, $1,705.57 improvement. Realized P&L change $4,419.90. Maximum capital committed $101,959.08.

