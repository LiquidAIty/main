# Trend Reversion Scalper
## Research decision

Continue testing short-term confirmation with mandatory parent invalidation on a genuinely later period. Keep it out of deployment. The 18 primary swing accounts still lost money. Some overlays improved that outcome, but the most profitable marked variant made only 17 entries across six tickers and failed to generalize to a second parent family.

The cleanest candidate was the development-selected day signal followed by five-minute confirmation and a half-gain trailing exit that respects parent invalidation. It added $665.31 after costs across six contributing tickers. Each contributed positively, the largest contribution could be removed and leave $450.28, and no scalp lots remained open. The same rules lost $185.27 across the seven eligible Channel 20/10 hosts, with only two active. The dollar totals compare separately funded research accounts within a single variant. They are not a shared trading account.

## Why closed win rate is misleading

With hourly recovery and independent retention, 54 of 58 exits won. Closed trades added $2,779.45. The eight remaining positions had a basis of $60,679.66, market value of $51,712.41 and a loss of $8,967.25. The actual incremental marked result was **−$6,187.79**. Combined closing-equity drawdown rose from 1.469% to 1.801%. Two lots overlapped incomplete tape. The result fails even before making any optimistic assumptions about missing prices.

For the strongest marked primary result, the selected day signal with five-minute confirmation and a fixed-distance trail, all 16 closed trades were profitable. One of 17 entries remained open. Its 58 RKLB shares cost $3,289.74 including entry expenses, were worth $3,238.72 at the last close and carried a $51.02 loss. The lot entered December 10 at 15:35 Eastern and was retained at the close. Its exposure by the final close was 24 hours 25 minutes, including 24 hours after retention. Of 16 lots that entered retention, 15 ultimately closed at a profit. The median time from retention to a profitable exit was 23 hours. Total overnight occupation was $205,694.07 of basis summed across 33 account-session closes. That is a duration-weighted measure, not simultaneous capital. Ten post-exit account-sessions required the separate recovery allocation.

## Matched evaluation

The period was September 22–December 11, 2026, 58 sessions. Original swing accounts started the evaluation with $2,122,454.71 in aggregate equity including equal idle reserves. They realized −$18,523.74, had $4,839.11 of open mark at the end and finished −$24,350.12 on a marked basis. Opening unrealized gains were already part of starting equity. Changes in open marks, rather than ending marks alone, reconcile realized and marked returns. Gross realized losses were $31,346.24.

The independent day controls used the same 16 development-selected day bots for which a source qualified. They closed 105 trades for +$1,272.14 at recorded costs. A two-basis-point adverse-fill stress on each side of their recorded turnover changed that to −$3,156.28. The remaining two tickers had no qualifying day source. These controls deploy different sizes from a scalp lot. Their saved results and turnover sensitivity are comparisons of opportunities, not the incremental value of the overlay. Every one of the 360 independent day accounts is retained in day-controls.csv.

### Selected day signal followed by a five-minute recovery

Each hosted figure below uses a 5 bp fee and 2 bp adverse execution per side on additional trades. The original host's observed simulated fills and fees stay fixed. The last column measures peak-to-trough decline in the sum of daily closing equity across the same independently capitalized accounts, not intraday drawdown.

| Policy | Entries | Profitable / closed | Entered retention | Still open | Extra realized | Open mark | Extra marked | Hosted marked | Drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C_target | 18 | 9 / 18 | 0 | 0 | −$140.25 | $0.00 | −$140.25 | −$24,490.37 | 1.479% |
| C_trail | 18 | 9 / 18 | 0 | 0 | −$197.72 | $0.00 | −$197.72 | −$24,547.84 | 1.480% |
| D_distance | 17 | 16 / 16 | 16 | 1 | +$996.37 | −$51.02 | +$945.35 | −$23,404.78 | 1.461% |
| D_follow | 17 | 15 / 17 | 14 | 0 | +$665.31 | $0.00 | +$665.31 | −$23,684.81 | 1.443% |
| D_recover | 17 | 16 / 17 | 14 | 0 | +$707.91 | $0.00 | +$707.91 | −$23,642.21 | 1.467% |
| E_transfer | 17 | 15 / 17 | 14 | 0 | +$665.31 | $0.00 | +$665.31 | −$23,684.81 | 1.443% |

The distance-trail arm added $996.37 realized and $945.35 marked after costs. The original and hosted gross realized losses were both $31,346.24. The $94.29 of extra fees is already deducted. Five of six active tickers added value. Excluding LUNR, the largest contributor, left +$543.73. The parent-exit version added less profit but tied up less capital and left no outstanding lots. The protective counterpart lost $197.72. Differences across policies include later opportunities skipped while an earlier lot was still consuming cash.

### Incremental marked dollars by entry and exit

| Entry | Protective target | Protective trail | Retain and trail | Retain, follow parent | Retain, distance trail |
|---|---:|---:|---:|---:|---:|
| hourly_recovery | −$1,882.37 | −$1,945.65 | −$6,187.79 | −$3,797.55 | −$4,857.40 |
| hourly_dip | −$3,206.06 | −$3,171.41 | −$5,530.33 | −$2,673.63 | −$5,947.99 |
| atr_then_5m | −$3,062.99 | −$3,300.20 | −$7,150.04 | −$3,579.57 | −$6,336.94 |
| selected_day | −$256.76 | −$331.53 | +$405.93 | +$542.32 | +$453.31 |
| day_then_5m | −$140.25 | −$197.72 | +$707.91 | +$665.31 | +$945.35 |
| session_mfi_divergence | −$1,253.01 | −$1,319.48 | −$691.78 | +$517.33 | −$362.26 |
| scalp_bollinger_reversion | No fills | No fills | No fills | No fills | No fills |
| scalp_vwap_ema_pullback | −$23.44 | −$58.54 | −$87.93 | −$87.93 | +$127.19 |

### Period and parent sensitivity for confirmed day signals

| Cohort | Policy | Development, 2 bp | Evaluation, 0 bp | Evaluation, 2 bp | Continuous year, 2 bp |
|---|---|---:|---:|---:|---:|
| primary | D_follow | +$2,020.81 | +$698.48 | +$665.31 | +$2,686.12 |
| primary | D_recover | +$2,356.06 | +$740.58 | +$707.91 | +$3,063.97 |
| primary | D_distance | +$3,886.64 | +$983.17 | +$945.35 | +$4,831.98 |
| channel | D_follow | −$770.13 | −$179.33 | −$185.27 | −$955.41 |
| channel | D_recover | +$821.20 | −$1,881.04 | −$1,885.03 | −$1,063.83 |
| channel | D_distance | +$1,298.31 | −$1,828.07 | −$1,834.08 | −$535.77 |

The annual study runs December 15, 2025 through December 11, 2026. Development used the first 192 sessions. Validation started from the actual carried parent account with its existing position and no child. The annual replay runs through the boundary without resetting. Periods overlap and must not be added together. Parent and day sources were selected on development data. The evaluation interval was already examined during Swing Reversion research, so this is not untouched out-of-sample evidence. A strong development or annual result alone is insufficient.

## Mechanics and controls

- Each host owns its actual entry, adds, stops and liquidation. The engine reconciles opening fills and every daily equity checkpoint to the saved parent. A scalp order requires an already executed qualifying long. It cannot establish the parent trade. If a parent stop is triggered intraday, the first observed five-minute breach terminates permission. No future daily close is used as an entry signal.
- Each alternative starts with the same $100,000 original parent allocation plus $10,000 of cash set aside explicitly for research. A comparison without the overlay leaves that cash idle. Using only spare parent cash failed a funding check on CWEN on November 3 because its original add required that cash. The reserve protects the original capital schedule. This is a larger total allocation than the archived $100,000 control, and is charged equally to the compared accounts. No account borrows another account's cash.
- One lot at a time, no repeated entry on an occupied session. Size is limited by remaining reserve, 25% of opening parent shares valued at the signal close, and a $250 sizing budget against a nominal 2% stop including friction. This sizing limit does not cap losses on retained lots. An unfilled next-bar order expires. Pending principal is reserved once and released or replaced by the actual purchase basis.
- Signals use completed regular-session bars and the recorded long market-order decisions. Five-minute confirmation requires a later closed bar above the preceding high while still below the session open. The hourly recovery version requires a down hour, then a higher completed hourly close. The hourly dip control requires only a below-open completed hour. ATR confirmation requires a quarter of the prior 14-day average true range, followed by five-minute confirmation. Full hours contain 12 contiguous five-minute bars. A missing opening quote prevents new entries that day.
- The recovery trigger is halfway back toward the session open from the signal close. At the next observed open, a price cap of the smaller of 10 bp above that close and the fee-adjusted recovery threshold prevents chasing. Fills, gaps and fees are included. A fixed target is a control. Trailing protection only activates after a completed bar has reached the target above break-even and becomes effective on the next bar. A stop through a gap fills at the observed worse open, further adjusted for friction. An intrabar exit is reported at the end of the containing bar, not as an exact trade timestamp.
- C_target and C_trail use a 2% protective stop and scheduled daily liquidation. D_recover retains losing or failed reversions under separate capital even after parent exit and protects half the favorable move above break-even. D_follow applies the same recovery logic but invalidates with the parent. D_distance trails 1% of entry price behind the best observed high only when the resulting stop covers costs. Breakeven-or-better closing exits are modeled as scheduled limit-on-close instructions. A close below the preceding low before recovery or an unrecovered close marks retention. Retention counts can include same-session recoveries.
- E_transfer tests replacing part of a genuine recorded parent ADD purchase with the entire retained lot. Quantity and carried cost must fit the authorization, original basis is preserved, and the recorded parent target share count cannot increase. The later parent sale supplies the lot's exit. The primary host cohort had zero authorized adds. The Channel 20/10 cohort had 29 during the year, seven in validation. **None coincided with an eligible retained lot.** No actual transfer occurred. E therefore matched D_follow and cannot establish a transfer advantage.
- Neither a planned order nor a transfer counts as a realized scalp profit. The lot and event ledgers retain the original identity, fees, basis and reservation. The audit verifies entry and exit counts, cash, open marks, matching equity and the accounting identity at every close. Incomplete tapes and intrabar timing limit precision. No order book, exact queue placement or guarantee of execution is inferred. No forecasts, Confidence Count or trading activation were used.

## Reading the files

Open **Quant - Trend Reversion Scalper.html** for the interactive validation chart. Use the account row to switch ticker and parent. Compare marked and realized P&L, inspect dates, and use the right-edge drawer to isolate incremental profit. The chart is a local report using the same Quant component as the application. It carries only the two-basis-point validation scenarios.

The audit checked 1,872 annual swing records and 360 day controls. The primary cohort comprises 18 development-selected trend hosts. A separate cohort of seven profitable Channel 20/10 parents passed the same positive-direction and sample screen and supports add orders. Different cohorts are alternatives even where they include the same ticker. The study contains 7,200 scenario histories, not 7,200 independent samples. They arise from 25 parent cases, eight entry rules, six exit policies, two execution stresses and three overlapping periods.

- parents.csv provides the actual parent configurations, receipts, add counts, coverage and chosen day sources. day-methods.csv audits the 20 existing methods. day-controls.csv preserves each independent account by period.
- results.csv provides each scenario by bot and ticker. policy-summary.csv and paired-differences.csv compare matched outcomes, including results without the best contributor.
- closed-lots.csv, unrecovered.csv and account-events.csv distinguish fills, retention, recovery, cancellations and exits. Each combination has its own id. Several scenarios can include the same historical opportunity. Summing across variants would double count it.
- all-equity.jsonl.gz contains daily curves keyed by scenario. Each point stores date, parent marked, hosted marked, incremental marked, parent realized, hosted realized, incremental realized, open lot P&L, held basis, parent open P&L, open lot value, cash, parent quantity, lot quantity, transferred flag and remaining scalper funds. Trades marked within_bar may have completed earlier within that bar.
