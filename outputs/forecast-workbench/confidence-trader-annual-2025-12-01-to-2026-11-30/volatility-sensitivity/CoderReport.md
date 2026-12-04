# Annual Count, volatility and exit research

December 1, 2025 through November 30, 2026. The archive covers 251 daily sessions on SPY, GLD and USO. The account replays are long-only and start with $100,000 per configuration, 5 basis points in transaction fees, and zero configured slippage. Each account carries its fills, cash and positions through the year.

## Decision

The strongest tested simplification on USO Awesome Oscillator was **raw Count pyramiding with the original bot exits**. It returned **$105,845.10** of net P&L, or **$0.574 per dollar of peak committed principal**, compared with the original bot's **$49,225.32**. The two volatility stops lowered the raw-plus-original-exits result by about $40,000 each, with closing-equity drawdown changing by less than 0.08 percentage points. Better variance classification alone does not establish a better exit rule.

There is an exit research candidate. A first-candle price-path group gave fewer, more precise bearish warnings in the later portion of the year. Chronos-2 caught more large declines. Logistic Reversal ranked reversal risk best among its group. These diagnostics do not establish a profitable exit from an actual open position. Raw Count pyramiding with original exits is the reference for any subsequent exit replay.

## 1. Original trades and matched cases

The original archive contained 624 closed positions. Ranking uses after-fee dollars and takes one representative per ticker and opening date within each sign. The complete position includes the opening and all add, reduce and closing fills. The course of a trade played no part in any historical order decision.

| Original bot | Market | Position, open fill → close fill | Dates | Net | Net / principal |
|---|---|---|---|---:|---:|
| TRIX | USO | bt_3, 5 → 7 | Dec 31–Apr 2 | $48,758.44 | 98.24% |
| Awesome Oscillator | USO | bt_1, 1 → 3 | Jan 12–Jun 1 | $43,867.94 | 91.05% |
| Aroon | USO | bt_1, 1 → 3 | Jan 14–Jun 1 | $40,461.32 | 82.55% |
| Percent B Money Flow | GLD | bt_3, 5 → 7 | Aug 7–Nov 23 | −$8,615.75 | −15.51% |
| Aroon | USO | bt_7, 13 → 15 | Oct 22–Nov 10 | −$7,158.82 | −15.17% |
| Turtle 20/10 | USO | bt_32, 63 → 74 | Oct 19–Nov 2 | −$5,959.91 | −4.70% |

- TRIX's largest winner opened with $49,631.40 and exited at $139.27. The candle-based protective arm sold the same signal's position at $67.44 on January 7, for a $1,997.15 loss. Its January 6 closing evidence set the extra stop. The annual account moved from $50,178.70 to −$539.34.
- Aroon's large winning position sold at $71.39 for −$1,942.26 in the protective arm. Its original exit at $135.67 earned $40,461.32. The later losing trade improved from −$7,158.82 to −$2,047.65 under the same rule. Its order filled at $153.22 through a $153.31 stop. Earlier portfolio changes also reduced that opening investment, so the full gap is an account-path comparison.
- The GLD Percent B Money Flow loss improved from −$8,615.75 to −$2,804.28 at the same $55,543.71 opening principal. A September 25 close produced a $384.58 stop and the September 28 fill was $379.81. Its protective variants turned an annual loss into $1,088.72, while the original lost $4,722.75. It remained a price-only case in this study.
- The most frequent loss group was GLD Internal Bar Strength, with 14 losses in 23 closed positions and $19,690.74 in losing-position P&L. SPY Volume Trend had 13 in 17 and $13,571.47 of losses. These frequency counts are strategy observations and can share the same underlying market moves.

## 2. Executed policy

The candle score uses the mean true range of 20 completed sessions divided by the last close. The reference is the median of the preceding 20 such fractions. The research input is the base-two log of reference/current, clipped to [−1, +1]. Positive means contracting volatility. The saved forecast alternative is the separate weighted Markov, GARCH and GJR-GARCH variance score on the same candle cutoff. Those two inputs use different measurements.

- **Opening:** planned original investment × 2^v, requesting one-half to double before the existing ceiling and whole-share sizing. Signals remain the original bot signals. Among the five case scopes, all 18 requested increases were capped at the original investment or lower. Turtle improved by $85.57, Aroon lost $634.08, Awesome Oscillator lost $923.16, and TRIX and Percent B Money Flow tied their originals.
- **Exit:** optional distance = opening stop distance in dollars × 2^(w × v). Expansion tightens this additional price stop. The trailing variant uses completed closes and ratchets in the protective direction. The existing tighter stop still wins and an already-due exit takes precedence over an add. An actual fill can gap through the computed stop. Replays covered response weights 0.5 and 1.0.
- **Add:** a positive immediate signed Count authorizes the raw rule in these K3 replays. Its investment target uses the same signed next-candle sum plus separately fitness-weighted and depreciated later Kronos contributions at distances 2 through 7. The target is the unadjusted planned opening principal times the sizing Count. It deducts executed principal and pending adds. The active test scope uses zero adaptive economic exit or pyramid threshold observations and zero volatility multiplier on additions.
- The original Turtle comparison retains its original adds. Its raw/Count-off replacement pair disables those original add opportunities in both arms, isolating the Count additions. The original and replacement-control returns remain individually visible.

I chose chronological response selection from equity through May 29, followed by a continuous June–November comparison without resetting capital. Both finalists, USO Awesome Oscillator and USO Turtle, selected the 0.5 protective option and tied their originals on the selection period. Those ties make the weights candidates for transfer rather than evidence of optimized exit sensitivity. No combined opening/exit arm met the predeclared isolation condition.

## 3. Full-year economics

| Configuration | Net P&L | Closing-equity drawdown | Peak principal | Net per dollar of peak principal | Count adds |
|---|---:|---:|---:|---:|---:|
| USO Awesome original | $49,225.32 | See Replays | $48,181.84 | $1.02 | 0 |
| USO Awesome raw adds, original exits | $105,845.10 | 20.20% | $184,260.13 | $0.574 | 4 |
| USO Awesome raw adds, candle-volatility stop | $66,082.79 | 20.18% | $184,260.13 | $0.359 | 4 |
| USO Awesome raw adds, saved-forecast-volatility stop | $66,183.82 | 20.13% | $184,260.13 | $0.359 | 4 |
| USO Awesome candle stop with 50% vote gate | $67,599.20 | 20.39% | $186,405.49 | $0.363 | 3 |
| USO Awesome candle stop with excess-over-50% weights | $50,046.14 | 18.52% | $106,016.36 | $0.472 | 6 |
| USO Awesome candle stop with three top scorers | $64,367.38 | 15.31% | $88,099.02 | $0.731 | 8 |
| USO Turtle candle stop, adds-disabled control | $29,905.04 | See Replays | $48,181.84 | $0.620 | 0 |
| USO Turtle candle stop with raw adds | $35,189.37 | See Replays | $145,851.76 | $0.241 | 10 |

The original-exit raw USO Awesome arm earned $421.69 per evaluation session and $55,089.10 from added lots. Its principal exceeded starting equity through reinvested gains. Peak net cash funding was $99,989.73, and cash never went below $10.27. The candle and forecast stop variants used the same peak principal. Most of the account P&L divergence was after May 29. The original exits arm earned $30,299.63 during that later interval. The candle-stop arm lost $9,462.68.

For the full-roster January 12–June 1 winner, the same original opening produced $43,867.94 before adding. Three add fills totaling $51,757.92 raised position P&L to $84,429.21. Dropping either Jev or Luna, both together, or Luna and DLinear produced $84,289.75 on that same trade. Removing Luna and PatchTST produced $84,473.97 on the trade and $65,514.81 for the full account, below the $66,082.79 all-model control. The 50% gate produced $86,597.55 on this winner and $67,599.20 for the full account. The gate also increased peak capital use and drawdown. All five static removal tests lost annual P&L versus their exact all-model comparison.

The final diagnostic kept Chronos-2, Jev and MLP because each exceeded both 50% and matched always-up, with 100 or more binary grades. This is a retrospective roster comparison. Its average absolute Count fell from 2.939 to 0.834. Net profit on the largest winner fell from $84,429.21 to $71,596.28, while the July 20–August 5 loss improved from −$18,346.42 to −$7,228.90. It added $34,174.82 on the loss, versus $138,589.00 for all 25. Luna alone reduced the winner by $139.46 and increased the loss by $235.72. The four reversal models made zero nonzero Count contributions across the 96 held decisions in that winner and the 12 in that loss. The workbook also records the largest archived raw Count positions across all bots. The restricted roster is sizing research. The required reference includes Kronos.

The saved Volatility Count was unavailable at the first three decision cutoffs on SPY and the first two on GLD and USO. These rows had raw model evidence but insufficient nonzero measured vote weight. The tested saved-volatility USO arms needed it on no affected held decision. Their comparisons stayed complete. Wind-down used actual price fills and ordinary fees, not surrogate volatility values.

## 4. Accuracy, weight and runtime findings

The recomputation matched 20,113 archived directional or reversal grades, 20,176 directional Fit Factors, 753 Count sums, and 2,259 volatility target grades and weights. The 21,084 unique model/ticker/origin forecast records included 21,022 completions. The 62 failures were 39 ARIMA and 23 Local Level optimizer convergence errors. Later Kronos candles have separate coverage and weights. The workbook and model-audit evidence retain each lead, ticker, model identity, resolved count, provider timing and monthly weights.

The pooled close-to-close directional losers versus 50% were Luna, DLinear, TimesFM, PatchTST, Chronos-Bolt, N-HiTS and Kronos Mini lead 1. Each recorded some rolling windows above 50%. Chronos-2, Jev, HMM, MLP and N-BEATS were above 50% on all three tickers on comparable binary calls. Every binary model also had some windows below 50%. Chronos-2 and MLP each beat the same-coverage always-up benchmark on two markets. None beat that benchmark on all three.

Luna resolved to openai/gpt-6-luna and Jev to typesafe/jev-1.13-20260917. The Jev market adapter supplies up to 65 completed OHLC bars, divides each price by the last close, and submits those ratios plus the horizon through its remote decision interface. Its reply is the up, flat or down class for each requested candle. Their recorded forecast-call median times were 15.626 and 12.914 seconds, with P90 values of 31.499 and 28.803. MLP and Quantile Regression recorded longer median runtimes of 28.139 and 27.710 seconds. These are per-record wall times in the archive.

The 50% gate uses the past 30 resolved comparable binary forecasts, with the existing 15-observation decay and no future labels. One arm retained the model's ordinary Fit Factor when eligible. The other multiplied signed votes by the bounded excess-over-chance weight max(0, 2 × accuracy − 1). Reversal target scores were left outside this experiment. Stronger shrinkage lowered the average absolute full Count from 2.939 to 1.027, explaining much of the smaller deployment. No economic decision thresholds were trained in either replay.

## 5. Agreement, exits and volatility models

- The three volatility models agreed on 593 of 747 eligible origins. This included 225 unanimous stable calls. On the 746 origins with a usable ensemble and shared actual variance label, all three weighted together achieved 395/746, or 52.95%. The single GJR-GARCH chosen on the early segment got 439/746, or 58.85%. On the later segment GJR-GARCH led 57.74% to 48.56%. The ensemble caught more expansions, 71.5% versus 60.0%, with lower expansion precision, 37.9% versus 43.2%. A separate single-volatility-model account replay remains untested.
- Native volatility accuracy was GJR-GARCH 441/753, GARCH 420/753 and Markov Switching 398/753. GARCH led USO's native scores. GJR-GARCH led SPY and GLD. When the three-model score forecast increasing volatility, the next close was lower 183/377 times, or 48.5%. This is weak evidence for direction and is one reason a volatility increase is better treated as risk evidence.
- On 348 matched later-session price-path cases, weighted paths and returns had bearish precision of 57.6% and detected 11 of 36 declines of at least one prior ATR. Chronos-2 detected 13 and its bearish precision was 53.4%. The actual down base rate was 49.7%. Over the whole year the path group caught 15 of 63 large declines. Direct direction and quantile groups caught fewer and neither established exit P&L.
- The quantile group agreed on 435/747 comparable decisions. All six direct-direction models agreed on 72/667 and all thirteen price path and return models agreed on 2/684. Agreement measures identity of forecast votes, not correctness. The workbook preserves pairwise results and the full set of model outputs from this comparison.
- All four reversal models returned 753 valid probabilities. The realized reversal label occurred on 294/753 candles. Random Forest never exceeded 49.86%, Extra Trees peaked at 44.95%, and CatBoost crossed 50% exactly once and missed. Logistic crossed 27 times and got 12 right. Its later-segment AUC was 0.585 and it caught 9 of the 159 reversals. The probabilities reconcile with the adapter and timestamps. The recorded behavior arises from the positive-class vote rule and modest predictive separation, with no observed adapter failure in these four outputs.

A negative Count indicates opposition to the held side. A raw negative exit, a bot-specific fixed exit level, or existing price weakness with negative Count all remain distinct rules requiring account evidence. The best forecast-only exit candidate to carry into comparison is first-candle price-path opposition, with Chronos-2 as its low-cost single-model control and Logistic Reversal probability as a separate corroborating candidate. The application also registers lower-tail forecasts, adverse price barriers, and time-to-event. Those directly ask about loss severity, stop touches, or timing, and were outside this annual 28-model roster. A protective trigger tied to those quantities could be evaluated against original bot exits without training an adaptive economic exit threshold.

## 6. Reproduction, verification and limits

- Source inputs are the annual study's market JSONs, forecast JSONL, original benchmark JSONs, saved annual decision histories and three-model volatility ledgers.
- The bounded run completed 48 new account replays and reused two exact controls. It executed zero provider forecasts and zero broker orders. Measured account replay time totaled 361.49 seconds, summed across arms. In parallel batches, worker startup/evidence loading took approximately 14.58–33.80 seconds before the first replay. These elapsed stages are distinct from recorded forecast inference time.
- Account cash, end equity, and fees reconciled for all 50 reported receipts. All five originals matched the saved annual P&L. The check covered 22 opening factor receipts and 3,048 recorded stop distances. The focused Python test run passed 115 tests. The study covers simulated long positions and a previously examined annual archive, with no independent paper or live qualification.
- The installed Codebase Memory CLI was queried. Its index reported stale or missing coverage for the current research owners and its refresh timed out. Direct source reads supplied the ownership and execution evidence.

Study IDs and full receipts are in jobs.json and results.json. The primary USO Awesome transfer study is 944f9d11-58a4-516b-a81a-81243d0e0b93. USO Turtle transfer is 7cc8e4a8-ad66-5312-ae2e-08338998ebc7. Model removals are bf415e52-331e-5034-a2c2-db0932bb51a0. The original-exit control is c91b9663-9433-5c97-94fd-25a8255e4158. Both accuracy rules were run through the same evaluator and persisted with fills in accuracy-replays.json. The research folder contains the replay, accuracy, group agreement, reversal and reconciliation scripts.

Retain the full directional ensemble in this configuration and use raw pyramiding with the bot's original exits as the next performance reference. The blanket volatility stop did not earn a default. Test a forecast-assisted protective rule against the actual profits it preserves and the drawdowns it avoids before treating it as an exit signal.
