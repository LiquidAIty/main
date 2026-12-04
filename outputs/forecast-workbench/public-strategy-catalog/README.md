# Public strategy intake

[Source inventory](sources.csv) · [Pinned repository manifest](manifest.json) · [Collection procedure](collect.py)

The December 4 snapshot covers 23 public repository trees. Twenty-two contain files matching the documented source selectors. There are 5,384 source-file references and 5,341 distinct Git blobs. A unique blob identifies file contents; several implementations can still express the same mathematics. The catalog retains exact source URLs, revisions, source type, declared timeframe when available, publisher family, source audit flags and identical-file references.

All 909 strategy/model files identified in the pinned RoboticAutomations catalog are included. Its table supplies timeframe metadata for 884 entries and flags 125 for likely lookahead and 87 for further review. A clean static scan cannot rule out leakage or unrealistic fills. StockSharp supplies 3,811 catalog examples. Its pinned license is proprietary and these entries are indexed for discovery only. Alpha101 and the GTJA collections supply signals that still need a universe, portfolio construction and execution rules. Unidentified licenses remain unresolved. [StockSharp notice](https://github.com/StockSharp/AlgoTrading/blob/d841aed60dc90942783a452d8a505ee01219c418/LICENSE)

## Daily implementations admitted to LiquidAIty

These independent long/cash signal adaptations use the existing typed rule evaluator, original sizing, next-executable-session simulation and Quant planning. Configuration hashes distinguish the alternatives. The existing 40-bot annual evidence remains pinned to its original roster.

| Workbench ID | Family | Defaults and actual decision |
|---|---|---|
| `double_seven_pullback` | Mean reversion | Closing seven-session low above the 200-session SMA enters. A seven-session closing high exits. Ties with an exit take exit precedence. |
| `displaced_ma_ribbon` | Trend | Six SMA(15) readings, separated by five sessions, must be strictly ordered. The descending order exits. |
| `monthly_sma_timing` | Trend / seasonal timing | On the exchange's last trading day of a month, compare the close with the average of ten completed monthly closes. |
| `percentage_reversal_filter` | Price action | Two percent recovery from a running trough changes state to invested; two percent decline from the next running peak changes state to cash. |
| `wave_trend_turn` | Mean reversion | Smoothed typical-price oscillator, 10/21/4, enters on a bullish cross below -20 and exits on a bearish cross above +20. Protective orders from third-party variants are not part of this closing-signal adaptation. |
| `chandelier_close_flip` | Volatility / trend | Thirty-session closing extremes and 4.5 ATR form ratcheting bands. The prior bands determine the current state change. This version uses long/cash closing signals. |
| `compressed_channel_break` | Breakout | A close above the preceding 20-session high close enters only if that previous channel was within 5%. A close below its previous low exits. |
| `rsi_pivot_divergence` | Reversal | Enter on a lower confirmed price pivot paired with higher RSI. Exit on bearish divergence. A pivot is observed after the configured right-hand bars finish. |
| `negative_volume_regime` | Volume | Compound returns on declining-volume sessions. Compare the resulting index with its 255-session exponential average. |
| `ease_of_movement_zero` | Volume | Cross above or below zero in the smoothed, volume-adjusted movement of the daily price midpoint. |
| `two_day_false_break` | Price action | Confirm a failed downside break at a later close above the breakdown bar’s high. Exit on the symmetric failed upside break. |
| `confirmed_hikkake` | Price action | After an inside bar breaks one way, wait for a close through its opposite boundary inside the confirmation window. |
| `anchored_volume_reclaim` | Volume | Trade crossings of the daily volume-weighted typical price from the highest-volume bar in the lookback. Skip crossings across different anchors. |
| `full_gap_persistence` | Price action | Enter after a full bullish gap survives the session. Exit after a closing refill or a fixed holding window. |
| `daily_weekly_rsi_agreement` | Momentum | Compare daily RSI and the last completed exchange-week RSI with a bullish moving-average stack. |
| `preholiday_exposure` | Seasonality | Schedule exposure around the regular NYSE holiday calendar using next-open execution. |
| `november_may_seasonal` | Seasonality | Hold from the first regular November open to the first regular May open. |
| `mass_index_reversal` | Volatility | Wait for a high smoothed range ratio to contract and use the prevailing price trend to choose a reversal direction. |
| `synthetic_volatility_recovery` | Volatility | Buy the recovery through the trailing percentile after an underlying peak-to-low volatility spike and hold for five sessions. |

The registration in [daily strategy rules](../../../apps/python-models/app/python_models/daily_strategy_rules.py) retains a source link for each definition. Prefix-equivalence tests run every signal on both truncated and complete histories. The numerical test also checks entry and exit behavior for a percentage reversal by hand. Profitability is a separate empirical question for each ticker.

## What enters the review queue

| Logical group | Examples | Required evidence or decision |
|---|---|---|
| Daily and positional | Adaptive closing breakouts, abnormal volume, short-term reversal, confirmed daily patterns | Check original formula, chronological fills and distinct decisions relative to existing bots. Connors RSI2, IBS and the squeeze already exist in the annual set. |
| Intraday | ORM, ORB, Noise Band Momentum, opening-range failure, session VWAP and the original Dual Thrust | Regular-session bars at the declared interval; original Dual Thrust can reverse intraday and requires hit-order evidence. A close-confirmed daily adaptation would be a separate entry. |
| Multi-asset and portfolio | Relative momentum, distance pairs, sector rotation, regime allocation | Point-in-time universe, synchronized prices, both legs and one capital account. |
| Options | Single long calls/puts, debit and credit verticals, straddles/strangles, condors, collars and protective puts | Chain as of decision time, individual multipliers and leg quotes, entry and exit fills; avoid optimistic multi-leg execution. |
| Experimental or alternative data | Alpha101, GTJA, earnings drift, FreqAI, news and RL | Preserve feature publication times, model training cutoffs, target definitions and out-of-sample tests. |

Dynamic Breakout II is a candidate distinct from fixed Donchian because its lookback adapts with volatility and the published method uses breakout order levels. Qualification requires verifying how the source places orders and how ambiguous daily stop fills are handled. The Shooting Star example uses a later confirmation and a full-history average, so its reported earlier-close entry leaks future information.

### Known overlap

| External idea | Existing LiquidAIty reference | Disposition |
|---|---|---|
| Donchian and Turtle channel breakouts | `donchian_breakout`, `channel_20_10` | Compare window, sizing, add and exit policies before counting a separate strategy. |
| RSI2, Connors RSI and IBS | `connors_rsi2`, `connors_rsi`, `internal_bar_strength` | Already present in the annual source-backed presets. |
| Bollinger squeeze / volatility expansion | `bollinger_squeeze`, `bollinger_breakout`, `keltner_breakout` | Distinguish the compression precondition and the executable trigger. |
| OBV, Awesome Oscillator, MACD, SAR and Heikin-Ashi | `volume_trend`, `awesome_saucer`, `awesome_zero`, `macd_trend`, `parabolic_sar`, `heikin_ashi_reversal` | A second implementation or parameter setting alone supplies no new strategy count. |
| Daily relative reversal / short-term reversal rank | Cross-sectional daily research | Requires synchronized ranking and historical membership. A one-symbol RSI or IBS signal is a different experiment. |

## Refresh and admission

1. Run `python collect.py` from this directory to reuse indexed revisions and add missing sources. `--repository OWNER/NAME` updates a named source; `--git-tree` uses a temporary bare Git tree with no checkout. Root license detection is evidence to review, never a blanket license for every contributed file.
2. Review publisher declarations, exact-file matches, strategy logic, asset and timing requirements. Keep factor libraries, execution demos and variants distinguishable. Leave unknown timing unreviewed until inspected.
3. Express an admitted rule in the existing strategy definition. Verify causal prefixes and actual fills, then compare its signal and order trace with nearby strategies to identify semantic duplicates.
4. Let Quant screen an original first, with costs and actual funding. Only a profitable original advances to its matched Count experiment. A catalog entry supplies no order authorization.
