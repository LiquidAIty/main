# Confidence Count mathematics and one-year study plan

## Opening investment

The bot decides whether there is an entry. Its original sizing supplies the base investment `B`. The benchmark uses 1/60 of account equity for Buy and Hold and Supertrend, subject to existing caps. Turtle and the indicator presets continue to use their existing risk and ATR sizing. The reference accounts start at $100,000 each.

| Opening size | Requested dollars | Full-year use |
| --- | --- | --- |
| Original bot | `B` | Every comparison arm |
| Earlier Directional Count adjustment | `B × max(0, 1 + S)` | Disabled |
| Volatility entry diagnostic | `B × (1 + V)` | Disabled |
| Applying both overlays | `B × max(0, 1 + S) × (1 + V)` | Disabled |

`S` is the position-relative sizing Count. Positive `S` can be several units, so the earlier opening multiplier can consume most of the account immediately. `V` is the separately normalized Volatility Count. Its multiplier is bounded from zero to two, but zero can still skip an otherwise valid trade and two can still increase initial exposure. For a $10,000 base and `S = 4`, the earlier Count requested $50,000. With `V = +0.25`, the volatility-only diagnostic requests $12,500 and the two overlays together would request $62,500. The full-year opening request in every arm remains $10,000 in this example, before the original execution caps.

## Directional forecast and fitness

The pinned 25-model population is listed below. All use the observed history visible at the forecast cutoff. The immediate vote refers to one daily candle. The price scale, output format, and native target differ across models.

| Forecast output | Models | Position vote and grading |
| --- | --- | --- |
| Price or return path | Kronos Mini, Chronos-Bolt, Chronos-2, TimesFM | Use the first candle's projected movement and grade against its actual movement. Kronos also retains the six subsequent close-to-close movements. |
| Point return | PatchTST, N-BEATS, N-HiTS, DLinear, NLinear, ARIMA, ETS, Local Level, Local Trend | Convert the signed next-candle return to −1, 0, or +1 and compare with realized close-to-close movement. |
| Return quantiles | TCN, Quantile Regression | Use the middle quantile's sign for Position Count. Grade its signed answer against actual movement. The interval remains available on the forecast. |
| Direction | MLP, Gaussian HMM, Gaussian Naive Bayes, Historical Analogue | Map the chosen down, flat, or up class to −1, 0, or +1. Use the model's matching realized class. Gaussian Naive Bayes uses its one-tick target. |
| Direction sequence | Jev, Independent LLM | Use their next-candle signed answer. Verify the signed answer at the matching resolution. |
| Reversal | CatBoost, Random Forest, Extra Trees, Logistic Regression, Matrix Profile | A predicted reversal votes opposite the preceding eight-bar direction. Grade whether the next return reversed that direction beyond the model's realized threshold. A no-reversal prediction abstains. |

For a model and forecast lead, sort resolved answers by their target time and use the latest 30. A correct answer contributes one and an incorrect answer contributes zero to the weighted numerator. An answer `age` resolutions back has weight `2^(-age/15)`. The Fit Factor is the weighted numerator divided by total weight. The restored implementation reports insufficient evidence until two answers resolve. No 50% cutoff applies. Unresolved predictions have no effect. Short positions invert signed votes and contributions while retaining identical fitness.

`ImmediatePositionCount = Σ(vote × model fitness)`. The seven Kronos leads use independent fitness and distance weights of `1, 0.5, 0.25, 0.125, 0.0625, 0.03125, 0.015625`. The first lead appears once in the immediate Count. The other six are added to it to produce `S` for sizing. They cannot change an immediate exit decision.

The saved raw forecasts reproduced all 363 directional Count records. GLD had 22 models that produced measured votes and SPY and USO had 21 each. The complete population remains pinned. Several reversal classifiers issued too few reversal votes for measured fitness on these saved periods.

## Separate Volatility Count

Markov Switching forecasts variance from two regimes and their probabilities. Gaussian GARCH(1,1) forecasts mean-adjusted conditional variance using the previous squared shock and variance. GJR-GARCH adds a separate effect for negative shocks. Each model forecasts the next variance in its own compatible units. Its vote asks whether that forecast would contract, stabilize, or expand the completed 20-session rolling variance measure. The change from replacing the oldest observation is compared with the historical tolerance from paired observations in the prior and current 20-session windows. The matching realized variance produces the realized vote and updates that individual model's Fit Factor.

Contraction votes +1, stability votes 0, expansion votes −1. `V = Σ(volatility vote × fitness) / Σ(volatility fitness)`. The neutral votes remain in the denominator. If the three-model total is unavailable, the investment multiplier is 1. All 363 saved volatility entries reproduced exactly, including eight unavailable warm-up values and a valid value at every scored cutoff.

Turtle's ATR and this volatility forecast can respond to related price movement. ATR uses observed high-low ranges and gaps to size the original investment. The optional overlay uses forecast changes in conditional variance to adjust a proposed addition. The study leaves ATR alone and measures the incremental economic effect on the same bot settings. Volatility has no direction and never requests a sale.

## Pyramiding, exits, and execution

An independent raw Count add requires a positive immediate Position Count and positive sizing Count. Its unadjusted target is `B × S`. With volatility pyramiding enabled, it is `B × S × (1 + V)`. The additional request is `max(0, target − executed purchase principal − pending additions)`. The original base remains fixed for the position. Existing buying power, exposure and unit restrictions, and final whole-share precision still apply. A smaller target can decline another add, with held shares left in place.

The separate original Turtle add opportunity is preserved. When it applies, the existing implementation can size that one bot-rule add with `1 + S` and does not also place an independent Count add at that decision. The new volatility factor scales the independent Count target. It leaves the original Turtle add logic untouched. The research explicitly saves both paths so this distinction is visible.

Adaptive exits compare the economic outcome of an executable early exit with the actual later strategy liquidation, on a completed reference position. Cash flows include fees and applicable protective stops. Divide the difference by original base investment. Exported training records retain the decision date and when the position closed. The selector uses only resolved negative-Count decisions available by the cutoff. It evaluates up to 30 recent decision steps with a 15-result half-life, one first eligible exit per position for a candidate threshold, and positive support after removing the strongest contributing position. The score must be positive and involve at least two positions. With no supported threshold, only the original exit rules and protections can close. Otherwise the current immediate Count can authorize an exit at or below the threshold. There is no extra confirmation bar, rounding rule, fixed fallback, or adaptive authorization threshold for raw additions.

| Original bot | Signal used in the reference |
| --- | --- |
| Supertrend | Up/down state of the ATR-based Supertrend, length 10 and multiplier 3. |
| Turtle | Completed-close breakout above the prior 20-session high and exit below the prior 10-session low for the benchmark configuration. Uses Wilder-style `N`, its existing stop, and original add opportunities. |
| Buy and Hold | Open and hold with the benchmark allocation. Original baseline has no discretionary add. |
| EMA crossover | 12-session exponential average crossing the 26-session average. |
| SMA crossover | 20-session simple average crossing the 50-session average. |
| RSI mean reversion | 14-session RSI under 30 for entry and above 55 for exit. |
| MACD trend | MACD 12/26 crossing its 9-session signal. |
| Bollinger mean reversion | Close below the 20-session lower band at two standard deviations. Exit above the 20-session average. |
| Donchian breakout | Close above the prior 20-session high, exit below the prior 10-session low. |
| Volume Trend | On-Balance Volume crossing its 20-session simple average. |

LumiBot uses completed bars for decisions and the original regular-session execution for fills. The study uses five basis points per side, no slippage override, and the unleveraged cash cap at the actual fill price including fees. It never manufactures fills from a requested order. Each bot, market, and mode has a separate account. These are the ten saved long configurations. The short-inversion math was checked, but the year plan does not add short entries to long-only bots.

## Historical comparison of the three largest closed winners by market

A uses raw Count pyramiding and adaptive exits with original entry. B adds the volatility factor at entry only, C at pyramiding only, and D at both. Each A case reproduced the original fill records exactly after excluding generated order identifiers. The numbers below are after fees, isolated to each selected closed position.

| Closed position | A | B | C | D |
| --- | ---: | ---: | ---: | ---: |
| GLD Volume Trend, Dec 11 to Feb 18 | $15,969.44 | $16,864.99 | $15,969.44 | $16,931.39 |
| SPY Bollinger, Jan 21 to Jan 23 | $1,148.97 | $0.00 | $1,148.97 | $0.00 |
| USO MACD, Dec 24 to Jan 13 | $3,673.83 | $3,668.11 | $3,673.83 | $3,668.11 |

GLD A bought 177 shares at $388.99, added 75 at $399.155, and sold 252 at $455.81. GLD D opened 255 shares at $388.99 and sold them at the same $455.81. Its $961.95 larger realized gain came from committing most of the capital earlier. It made no add on that position. The realized return on gross purchase principal was 16.17% in A and 17.07% in D. This comparison does not establish a better pyramid mechanism. For the SPY trade, `V = −1` made the diagnostic opening multiplier zero and the bot opened nothing. The original-entry arms bought 147 shares and retained the winner. The volatility entry setting is therefore an experimental control only.

Exact fills, additional orders, thresholds, recorded multipliers, and economic calculations are saved in [volatility-sizing-cases.json](volatility-sizing-cases.json). The selected winners are regression cases. They establish what changed mechanically and do not establish general profitability.

## Full-year design

The saved Alpaca SIP regular-session candles cover all 250 completed sessions from December 1, 2025 through November 27, 2026 for SPY, GLD, and USO. The November 30 session was still ahead when the data scope was checked. Run one continuous account history per original bot, market, and comparison mode. Opening sizes and bot settings are identical across modes. Reuse the compatible raw forecast evidence and calculate only the missing observations. Share each instrument's forecasts and resolved fitness across all ten strategies.

| Annual mode | Original entry | Raw Count adds | Adaptive Count exits | Volatility on Count add target |
| --- | --- | --- | --- | --- |
| Original bot | Yes | — | — | — |
| Raw pyramiding | Yes | Yes | — | — |
| Raw pyramiding and adaptive exits | Yes | Yes | Yes | — |
| Volatility-adjusted raw pyramiding | Yes | Yes | — | Yes |
| Adaptive exits and volatility-adjusted raw pyramiding | Yes | Yes | Yes | Yes |

Save monthly and cumulative realized P&L, marked open P&L, capital deployed, returns per invested dollar, drawdown, trade counts, fills, and costs. Compare the three pairs that isolate raw pyramiding, adaptive exits, and volatility on additions. Keep the 61-session originals as separate research evidence. The plan leaves entry overlays off and excludes a strategy selector, new model ablation, UI work, application startup, and broker orders. All research files are local. At report time, the full-year computation had not started.
