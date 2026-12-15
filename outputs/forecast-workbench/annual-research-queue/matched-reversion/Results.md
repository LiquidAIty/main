# Swing Reversion Trader | Matched retention study

**Keep in research.** The best observed policy added $81.95 after losses and fees to the swing-only accounts. Its result was −$72.41 without QQQ. The positive difference between holding overnight and exiting the same day is worth further testing. It does not establish that the combined strategy is profitable or that the original swing rules permitted the extra exposure.

## Study boundary

The inputs were 1,872 saved annual swing backtests and 360 saved day-trading controls for the same 18 tickers. The annual period ran from December 15, 2025 through December 11, 2026. Development ended September 21, 2026. These comparisons cover the same 58 sessions from September 22 through December 11, 2026. The evaluation period had already been examined. It is exploratory evidence.

The comparison held the 18 development-selected swing hosts fixed. In development, I checked the original day-trading screen again using only long entries below the session open that coincided with an approved market signal known at the entry timestamp. The same 16 signal sources qualified. Ten hosts supported a long position at some point during evaluation and six funded reversion trades. The other accounts remain in the results.

**Permission is the main limitation.** There were zero explicit ADD decisions from the 18 swing hosts during evaluation. A policy that requires a new ADD instruction at entry admits zero trades. The following results test the earlier hypothetical allocation rule, which permits an extra position when a host already holds shares, its prior decision still supports long exposure, and sufficient cash remains. Available cash alone does not establish permission under the original bot rules. No live or paper deployment was authorized.

## Matched comparisons

Each profit column below measures incremental net P&L against the same swing-only history. The difference compares two otherwise identical policies. All amounts are USD. Values are rounded independently.

| Recovery target | Trailing protection | Exit same day | Allow retention | Retention difference | Improved / worse / tied tickers |
|---|---|---:|---:|---:|---:|
| Session open | Off | −$182.86 | +$30.78 | +$213.63 | 2 / 2 / 14 |
| Halfway to open | Off | −$210.74 | +$81.95 | +$292.69 | 3 / 1 / 14 |
| Session open | On | −$286.14 | −$180.08 | +$106.06 | 2 / 2 / 14 |
| Halfway to open | On | −$242.77 | +$49.92 | +$292.69 | 3 / 1 / 14 |

At the halfway target without trailing, $182.40 of the difference came from the 22 entries shared by both policies. The remaining $110.29 came from two losing entries that occurred only in the same-day version. The retained capital was occupied, so those entries were skipped. Removing the largest contributor still left a $97.77 advantage over same-day exits. The absolute incremental result against swing alone was negative without QQQ. These answer different questions.

Trailing protection reduced incremental profit by $32.03 for the halfway target and by $210.85 for the full target. The full-target trailing version lost $180.08 against swing alone. Its $106.06 advantage over the matching same-day policy came entirely from the two skipped trades. The matched entries alone lost $4.23 relative to their same-day counterparts.

## Capital and risk

For the halfway target without trailing, 17 of 22 closed trades earned money. Eight positions transferred overnight. Four of those subsequently closed profitably. Each transfer retained the original quantity and cost basis and booked no sale, new purchase or realized gain. The largest unrealized loss at a transfer was $140.11. The largest single overnight basis was $9,954.99. Eight account-nights occupied $51,546.95 in total basis across those nights. This is a sum over time, not a simultaneous cash requirement. No additional positions remained open at the end.

Gross realized losses were $480.74 versus $526.75 for same-day liquidation. The retained policy's net amount includes $119.89 of fees. The median incremental net P&L per $1,000 of peak extra principal was $7.15 across the six active accounts. Closing-equity drawdown was 1.6028% including the overlay, 1.6049% on swing alone and 1.6134% for the matched same-day policy. Intraday drawdown is not established.

The original swing accounts lost $24,350.12, compared with a $24,268.17 loss after the extra trades. Both sums use the same 18 separately funded accounts with $1,942,454.71 in combined starting equity. No account borrowed from another and extra trade principal came from that ticker's remaining cash. The sums do not model a single shared account.

| Active ticker | Day signal | Closed | Transfers | Increment vs swing |
|---|---|---:|---:|---:|
| CEG | Volume surge | 1 | 0 | +$51.85 |
| DLR | Sweep and fair value gap | 4 | 2 | −$97.51 |
| LUNR | Money flow index divergence | 8 | 2 | +$72.03 |
| NEE | Sweep and fair value gap | 1 | 0 | +$19.19 |
| QQQ | Money flow index divergence | 3 | 2 | +$154.37 |
| RKLB | Opening session momentum | 5 | 2 | −$117.98 |

## Independent controls and execution

The 16 separate day accounts selected in development closed 105 trades for +$1,272.14. Applying the original swing-direction gate to those same controls produced 43 trades for −$2,483.31. The six funded reversion tickers account for 65 independent trades at −$2,984.10 and 42 gated trades at −$2,338.00. The full-size controls use different capital and exit rules from the small extra positions, so those totals cannot be subtracted from the overlay to estimate an advantage. The paired retention table isolates the overnight rule more directly.

The offline analysis used completed five-minute observations, the prior swing decision, a below-open signal and a price-limited next-bar entry. An extra position was capped by uncommitted host cash, 10% of initial capital, 25% of the host position's value and intended risk of 0.25% of initial capital. Stops started at approximately 2%, with 5 basis points in fees each way. A trailing stop became effective only after a completed bar and only above break-even. The same target and stop rules apply within each pair. Unrecovered positions in retention variants exit on host invalidation, capital recall, stop, recovery or the fifth session. Gaps can exceed intended risk. All host fill prices matched their recorded daily opens. Orders triggered inside a bar have an interval, not an observed tick time. The ledger identifies such exits as within_bar and records the end of that bar as the latest fill time.

Every daily balance reconciled against closed net P&L and outstanding marked positions. The audit included same-bar capital commitments, actual opening gaps and fees. No day-signal trade in these tests crossed an incomplete session. Some symbols have gaps outside the trades, so signal opportunities may still be missing. The analysis did not model order queue priority, market impact or additional spread costs. The small sample and prior use of this period limit generalization.

## Research decision

Retain all controls. Before treating the strategy as actionable, establish explicit host permission to increase exposure and evaluate fixed rules on genuinely later observations. The best result here remains sensitive to QQQ, the two skipped entries and execution costs. No forecasts or Confidence Count were used.

The accompanying archive includes the individual and paired results, source receipt IDs, development screen checks, trades, transfers, daily ledger and Python analysis source. The scripts use the existing local market archive and its original dependencies.
