# Confidence Count and liquidity zones

The integrated add-and-harvest policy reduced median drawdown on SPY, GLD and USO. The saved Fitness 7 add-only policy earned more net profit per capital-candle and more median net profit on each ticker. Keep the integrated policy as historical research evidence. The separate chart work displays observed structural levels and estimated volume within those levels.

## Matched replay

The study covered December 1, 2025 through November 30, 2026. It ran 286 accounts with original fills and retained the evidence for 14 flat accounts. Original-bot and Fitness 7 add-only receipts served as controls. The integrated replay used 753 saved forecast origins, the exact archived 16-model directional roster, and the two GARCH forecasts. Each account started independently at $100,000. The run took 31 minutes and 7 seconds. [Run receipt](integrated-outer-zones-replays.json) · [Code and input fingerprints](integrated-outer-zones-manifest.json)

| Ticker | Profitable original accounts | Add-only median P&L change vs original | Integrated median P&L change vs original | Integrated median P&L change vs add-only | Median drawdown, add-only → integrated | Median Count P&L per $1,000 invested for one candle, add-only → integrated |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SPY | 57 | +$1,310.94 | +$96.67 | −$677.17 | $6,479.60 → $5,168.13 | $0.522 → $0.157 |
| GLD | 40 | +$172.44 | −$863.66 | −$936.18 | $20,699.88 → $17,261.95 | $0.148 → −$0.295 |
| USO | 91 | +$17,878.28 | +$10,047.83 | −$9,034.44 | $30,516.60 → $22,289.70 | $2.644 → $2.182 |

Each P&L column is the median of matched per-account differences. Capital-candles sum each session's peak Count-added principal. The efficiency column reports the median of the resulting per-account ratios. [Account results](integrated-outer-zones-accounts.csv) · [Candle-level results](integrated-outer-zones-candle-pnl.csv) · [Candle efficiency](integrated-outer-zones-candle-efficiency.csv)

| Ticker | Matched original winning trades | Became losses with add-only | Became losses with integrated harvesting | Median peak principal per matched trade, add-only → integrated | Profitable / losing complete harvest cycles |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPY | 302 | 12 | 3 | $100,860.75 → $100,640.76 | 462 / 324 |
| GLD | 224 | 12 | 18 | $102,392.35 → $101,566.02 | 211 / 201 |
| USO | 380 | 33 | 31 | $99,907.30 → $98,229.14 | 799 / 860 |

An original winning trade is a positive after-cost trade in the original bot with no Count. Its matched entry can close at a loss under Count because added shares have their own prices and costs. Winner conversions use all 906 original winning trades. The last two columns use the historically profitable original accounts. [Matched trades and risk](integrated-outer-zones-matched-trade-risk.csv) · [Cycle outcomes](integrated-outer-zones-count-cycles.csv)

The replay verified 4,181 filled full-target harvest orders. Every order targeted zero Count-added shares and retained the recorded native quantity at the fill. There were 2,015 after-cost losing release fills. A fill can differ from the result of the entire add-and-harvest cycle. In the USO Monthly SMA Timing example, the February 19 release realized $3,173.61 after costs. Holding those same shares through the November 30 mark would have had $42,787.50 of additional gross price movement in isolation. That figure leaves out reinvestment and subsequent execution costs. It belongs to that one hypothetical path. Released principal belongs to the capital ledger. [Actual fills](integrated-outer-zones-count-reduction-fills.csv) · [Separate continuation comparisons](integrated-outer-zones-harvest-continuation.csv)

## Tested policy and remaining validation

The add-only control used immediate Fitness 7 Count and the binary two-model volatility boost. The integrated arm started from the same immediate position-relative Count and applied separate aligned Kronos, boundary, and reciprocally scaled volatility factors. The target used actual opening principal. An expired or zero target, or a critical boundary rule, could release all Count-added shares. The replay used the end-of-candle band available to that decision. Retaining and evaluating a replaced boundary before promoting its successor needs its own matched test. Original stops and exits remained active.

The paper uses volume-weighted potential, local extrema and a separate statistical treatment of rejection and breakout. The integrated arm used a hybrid of those ideas with causal ATR bands. Earlier matched event evidence found 69 rejections at 146 volume-potential zone interactions versus 74 at the paired ordinary levels. The archived test observed only long decisions. Independent validation of a volume-derived dynamic boundary remains pending. [Paper](<C:/Users/jerem/Downloads/CM-8482+(5).pdf>) · [Matched boundary-event study](boundary-indicator-summary.csv)

## Per-decision findings

The three controls produced 6,009 trade records, 3,062 closed losses, and 97,030 trade-candle records. The forecast files deduplicate the shared 753 origins. Trade ID and policy identify a trade record. Ticker plus UTC forecast origin joins a candle to the independent vote and price evidence. [Trade ledger](integrated-outer-zones-all-trades-ledger.csv) · [Trade decisions](integrated-outer-zones-trade-decisions.csv) · [Forecast paths, zones and volatility](integrated-outer-zones-forecast-origins.csv) · [All model calls](integrated-outer-zones-model-votes.csv)

| Ticker | Original closed losses | Add-only closed losses | Integrated closed losses | Add-only original losses made worse | Integrated original losses made worse |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPY | 414 | 426 | 414 | 298 | 153 |
| GLD | 347 | 341 | 332 | 271 | 214 |
| USO | 248 | 271 | 269 | 197 | 179 |

Historical Analogue and HMM each made more wrong than correct immediate calls in both original winning trades and integrated losing trades on all three tickers. Conditioning on completed Count cycles changed that ranking. HMM made 49/108, 56/117 and 46/103 wrong calls during profitable Count cycles on SPY, GLD and USO respectively. Their losing-cycle wrong rates were 62/102, 92/133 and 61/96. These are unique origin counts within each group. The same origin may appear in different cohorts. [Model conditions and coverage](integrated-outer-zones-model-error-cohorts.csv) · [Saved decision removal screen](integrated-outer-zones-all-models-removal-decision-screen.csv)

The zone factor raised the requested target on 2,205 filled additions and reduced it on 1,361. Zone conditions alone matched 2,197 full harvest fills, including 1,199 positive and 998 negative after fees. The historical logic evaluated the refreshed band. The audit found 36 anchor updates where the old band was touched and the replacement lay away from the decision mark. A prior-boundary contact rule would require its own matched replay. [Execution reasons](integrated-outer-zones-count-sizing-and-harvest-fills.csv) · [Price errors near boundaries](integrated-outer-zones-price-error-near-boundaries.csv)

On GLD ADX Trend, the January 22 addition used two qualified contraction votes with Fit Factors 0.721 and 0.455. The reciprocal volatility calculation reached the 2× cap. The requested total principal rose from $98,187.42 to $196,374.84. Funding limits authorized about $30,172.96 of new principal at the decision mark, and the actual fill deployed $30,181.12. The SPY Aroon Trend June 8 addition used two qualified expansion votes with fits 0.611 and 0.740, applying 0.5×. Both expansion predictions were wrong. The full study contained both saved volatility forecasts at all 753 origins. [Worked volatility examples](integrated-outer-zones-volatility-worked-examples.csv)

The integrated policy skipped or reduced 1,350 old add-only lots. Their old realized P&L was positive for 671 and negative for 679. These lot outcomes use the old replay's prices and exits. They supply a matched opportunity comparison without assuming every old fill could have been taken alongside the integrated orders. [Missed or reduced old lots](integrated-outer-zones-add-only-pyramid-gaps.csv)

## Dependence on unusually large winners

| Ticker | Top 1% share of positive Count P&L, add-only → integrated | Top 5% share | Top 10% share | Profitable completed Count cycles |
| --- | ---: | ---: | ---: | ---: |
| SPY | 7.4% → 7.1% | 26.1% → 26.4% | 42.4% → 45.6% | 41.5% → 55.0% |
| GLD | 4.0% → 4.6% | 15.7% → 16.9% | 27.8% → 28.0% | 41.2% → 47.3% |
| USO | 4.8% → 4.6% | 21.8% → 18.3% | 38.3% → 33.5% | 58.7% → 47.4% |

The integrated policy lowered the contribution of the top 10% on USO. On SPY and GLD, the top 10% supplied a slightly larger share even though more cycles were profitable. Large winners remain in the primary results. The capital buckets divide peak executed principal by account equity immediately before entry. A ratio above 100% can reflect intra-trade equity changes. Order authorization uses the later account value and existing funding constraints at each decision. [Concentration by policy and profit source](integrated-outer-zones-winner-concentration.csv) · [Capital buckets](integrated-outer-zones-capital-commitment-buckets.csv) · [Consistency and peak risk](integrated-outer-zones-capital-efficiency-and-consistency.csv)

## Matched one-change replays

The 18 replays compare six individual changes on SPY Kaufman Gap Momentum, GLD Ehlers AutoLength CCI, and USO TRIX Signal. The cases came from original results before June. The comparison reused each bot's frozen integrated control, dates, forecast receipts, original entries and exits, transaction costs, and account rules. Figures below are the change from the corresponding integrated control in dollars.

| Change | SPY net P&L | GLD net P&L | USO net P&L |
| --- | ---: | ---: | ---: |
| Remove Historical Analogue from the historical roster | +$47.98 | −$1,632.66 | +$7.34 |
| Remove HMM | −$266.34 | +$738.07 | −$5,759.79 |
| Set the separate Kronos sizing factor to 1 | −$118.33 | −$130.86 | +$768.91 |
| Set the separate volatility sizing factor to 1 | −$200.75 | −$312.21 | +$516.41 |
| Set positive zone sizing factors to 1 | +$320.70 | +$4,127.76 | −$7,738.10 |
| Remove the direct critical-zone harvest reasons | +$706.49 | −$233.13 | +$727.27 |

The zone-sizing test retained critical harvest logic and zero-target conditions. The critical-harvest test retained blocked additions and other reasons to release Count capital. Removing the direct critical-zone harvest reasons increased GLD and USO drawdown by $2,800.68 and $4,916.26. Removing the Kronos size factor preserved its separate aligned-price-path input into boundary distance. Removing the volatility size factor changed the multiplier only. The market-specific responses favor testing defined conditions individually. None of these three-account comparisons establishes a general model or policy change. Historical Analogue's removal from the operating roster is a separate decision. [All 18 receipts and their controls](integrated-outer-zones-matched-attribution-replays.csv)

Requested positions, authorized quantities and pending capital appear when execution receipts recorded them. Original and add-only account receipts support actual fills and principal reconstruction. They offer less detail about unsubmitted orders. The per-position adverse figures use observed daily marks. [Decision ledger](integrated-outer-zones-trade-decisions.csv)

## Per-trade Count benchmark

The per-trade direction table compares the sign of the immediate position-relative C16 with the movement to the next completed close. The separate model table contains 96,144 trade-policy-model records. It measures correctness, opposing or supporting errors, and how removing one weighted vote would change immediate authorization with the other votes fixed. Those changes can be joined to actual addition dates. They measure a decision sensitivity. The 18 matched replays above provide the measured P&L counterfactuals. [Count correctness by trade](integrated-outer-zones-per-trade-count-direction.csv) · [Per-trade model impact](integrated-outer-zones-per-trade-model-impact.csv)

## Coarse indicator evidence

The updated chart uses five price bins per populated structural region when its width supports five. A possible inward extension occupies one bin. Each region's POC is the midpoint of its highest measured volume bin. The small inside ATR mark sits one quarter of the current ATR in from the current-timeframe extreme. It stays at the histogram boundary area.

The coarse calculation was inspected on the archived daily observations separately from trading performance. Of 849 available region observations, 105 qualified for a small inward extension and 287 had their highest-volume bin next to the inner edge. There were 152 origins with both regions. In each of those origins, the two extensions together preserved at least 80% of the original middle range. The result supports showing the observed volume shape directly. The earlier 286-account replay used the older ATR-sized research bands. [Coarse profile shadow measurements](coarse-outer-volume-shadow.csv)

The later ATR-edge display measures volume continuously from the inside ATR mark to the completed higher-timeframe extreme. The inside mark uses the smaller of one quarter ATR and 10% of the current-timeframe swing width per side. The two profiles share one scale computed only from their own measured volumes, with a separate POC for each side. An actionable inner boundary still needs the independent local concentration rule. In the ATR-edge shadow check, 447 origins had two measured POCs and 707 of 1,196 regions had their largest bin on the inside edge. [ATR-edge measurements](atr-edge-volume-shadow.csv)

## Donchian and volume-median candidate

The final Candles calculation for daily charts uses 30 completed daily bars and eight completed weekly bars for the Donchian references. A Wilder ATR14 projects inward from the two daily extremes using a coefficient of 1. The chart reports a collision if the end caps meet or cross. The median of measured inward volume supplies the candidate action price when at least three completed source candles contribute. Each entire side has a separate POC. The shared scale uses only the two edge volumes.

Three saved-forecast replays replaced the original integrated research bands with the exact same Donchian and volume-median calculation. The Count sizing factors, original bot protections and account limits stayed fixed.

| Ticker | Net P&L change | Maximum drawdown change | Peak principal change |
| --- | ---: | ---: | ---: |
| SPY | +$107.30 | +$40.67 | +$766.04 |
| GLD | +$602.21 | +$2,749.79 | +$2,829.72 |
| USO | +$5,263.95 | +$9,507.11 | +$10,076.46 |

All three cases earned more and had larger drawdowns and peak commitments. These matched cases support further historical comparisons. The current evidence does not qualify this configuration for an optimizer default. [Matched volume-median replay receipts](atr1-volume-median-ctf30-htf8-matched-results.csv)

The live SPY Candles Preview read 30 completed daily bars, eight completed weekly bars and 39 daily periods of lower-timeframe profile coverage. The daily Donchian high and low were $773.33 and $686.75. The weekly high and low were $779.38 and $686.75. ATR14 was $13.0034. The resistance and support caps were $760.3266 and $699.7534, the two POCs were $766.8283 and $693.2517, and the volume-median levels were $767.6331 and $693.7988. The two low references coincide at the measured price. Quant's Main companion composer hid the Think capture control.

The 20/20 comparison used 585 common origins with complete archived lower-timeframe coverage. Both sides had actionable candidates at 506 of those origins under 20 daily and 20 weekly periods, compared with 436 under 30 daily and eight weekly periods. On 20/20, the direct current-timeframe channel shifted inward through expiration 158 times and expanded on a confirmed close through the prior channel 96 times. Wick extensions remained a distinct case. The shadow evaluates touches against the prior channel, then records the update. Its same-origin next-candle outcomes compare current Donchian, inward volume median and the older ATR-band edge. [Nested-window event comparison](nested-donchian-window-shadow.csv)
