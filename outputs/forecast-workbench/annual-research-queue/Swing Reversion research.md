# Swing Reversion research

## Conclusion

Keep the hosted strategy in research. The day-signal version that held losing positions toward a halfway recovery target added $81.95 across 22 closed trades. Removing its largest contributing ticker changed the result to −$72.41. Its host accounts still lost money over the evaluation period. There is no deployment recommendation.

## Data and boundaries

The annual baseline covers December 15, 2025 through December 11, 2026. Development ended September 21, 2026. The subsequent 58 sessions run from September 22 through December 11. This interval was previously inspected during exploratory studies, so it is not an untouched confirmation period. A new period is needed before claiming persistent performance.

The analysis reused the 1,872 swing backtests and 360 intraday controls. Their recorded realized gains and losses include closing and opening costs. For each independent account, the sum of its recorded daily realized net profits equals its annual gross wins minus gross losses, within one cent. There were 561 stock accounts with separate open-position marks, and no such intraday accounts. No cross-bot profit sum was treated as a funded portfolio.

For the visual exploration, each dated point uses the recorded session, cumulative principal paid on purchases including additions and redeployments, and cumulative closed profit after costs. A closed loss reduces that last measurement immediately. There are 11,255 dated realizations across the swing controls and 19,678 session totals across the intraday controls. Opening or adding shares can produce another checkpoint with no change in realized profit. The visible surface interpolates arithmetic means within occupied date and capital bins. Individual coordinates remain available for inspection. Marked annual profit includes unrealized P&L separately.

## Which swing hosts were used?

I reviewed the fixed strategy descriptions and restricted the candidate list to 46 trend, momentum and breakout rules. I required positive development profit, at least one closed trade, at least 30 development observations with a complete five-session label and a higher five-session up rate than the ticker baseline. The leading candidate per symbol used the largest development difference, then sample count and bot ID as tie breakers. This produced 238 candidates and 18 selected hosts. Ten permitted long exposure in the later period. The remaining eight stayed flat. Eligibility is distinct from independent validation of a reliable signal.

The day-signal screen used completed development trades under the session open, after costs. Candidates required positive aggregate profit, at least five such trades and five prior market-order decisions. I ranked them by profit per $10,000 of entry principal. Sixteen tickers had an eligible signal source. Six supplied funded day-signal trades under the chosen swing hosts. Only signals known by the order timestamp were used. Each alternative was evaluated independently.

## Independent versus swing-aligned day strategies

Each saved independent day account served as its own control. The test started from the same pre-validation cash for each pair, suppressed entries when its development-selected swing strategy did not support a long position and recalculated subsequent fills and cash under the original rules. The stored daily decision had to precede the next exchange open. All accounts had to finish each eligible session flat. The 160 combinations without eligible sessions retained no exposure. The remaining 200 received gated replays.

| Comparison | Independent | Swing-aligned |
|---|---:|---:|
| Evaluated combinations | 360 | 360 |
| Closed trades | 7,226 | 2,171 |
| Positive combinations | 68 | 48 |
| Median net result per $10,000 starting cash among pairs with aligned trades | −$152.98 | −$59.82 |

Of the 360 pairs, 211 improved, 69 worsened and 80 tied within half a cent. Of those 211 improvements, 103 came from abstaining entirely. Only 35 improved and ended positive. Swing context reduced participation and losses, but did not establish broad profitability. These comparisons preserve the original day-bot exits and the control account's sizing rules. They are distinct from the following hosted-capital simulation.

## Hosted account experiment

The existing swing position, cash, cost basis, fees and marked equity stay in their original ticker account. The intraday sleeve can open only when that account has a supporting swing position and sufficient uncommitted cash. Its additional exposure was limited to the smallest of 10% of initial account capital, 25% of the current swing position's value and available cash. Intended risk was capped at 0.25% of initial capital including fees. Each account could carry one extra position at a time. These thresholds were research assumptions, not tuned parameters. They do not guarantee realized risk through a price gap.

Entries were attempted after completed observations below the regular-session open. The fixed alternatives were the first hourly deviation, an hourly deviation followed by a completed five-minute close above the preceding high, and an eligible signal from the independently selected day bot. The next bar's opening price had to satisfy a precomputed buy limit. The full recovery target was the opening reference. The halfway alternative used the midpoint of the signal close and that opening reference.

All arms applied five basis points of fees on each side. The same-day and retention controls used a 2% initial stop. Tight protection used 0.75%. Retention permitted a loss to carry overnight under the original basis and quantity, with no new trade or booked profit at transfer. The competing trailing version tightened its stop only on completed bars and after its trailing level exceeded round-trip cost. A host invalidation or capital recall takes precedence. Remaining positions are closed by the fifth session or marked at the study end. Closing decisions use a scheduled close or a limit-on-close at the round-trip cost. Intrabar ties are resolved stop-first. A gap can still cause a realized loss.

## Incremental net profit after costs

Each cell compares a single alternative against the same 18 separate host accounts. No alternative is combined with another. Positive amounts are improvements over the swing-only accounts.

| Timing | Close today | Tight protection | Retain | Retain and trail | Retain to halfway |
|---|---:|---:|---:|---:|---:|
| First hourly dip | −$2,920.10 | −$991.02 | −$1,642.06 | −$2,496.10 | −$1,571.93 |
| Momentum confirmation | −$2,926.00 | −$2,210.11 | −$2,528.26 | −$2,646.30 | −$2,296.86 |
| Selected day-bot signal | −$182.86 | −$167.05 | +$30.78 | −$180.08 | +$81.95 |

For the day-signal halfway policy, 17 of 22 closed positions were profitable, 8 went overnight and 4 of those 8 ultimately closed profitably. Gross losses were $480.74 and fees were $119.89. Median incremental net profit per $1,000 of peak extra entry principal was $7.15 across the six active accounts. The top contribution was $154.37 on QQQ. The swing-only aggregate was −$24,350.12, compared with −$24,268.17 under this alternative. Maximum drawdown measured on the combined closing-equity series was 1.603%, compared with 1.605% for the original hosts. These totals combine only separately capitalized ticker accounts within the same policy, with $1,942,454.71 in combined starting equity. They do not represent a shared cash pool.

There were zero open extra positions at the final cutoff in every arm. The transfer ledger preserves the original cost basis and outstanding mark at each handoff. All 262 transfers across the distinct scenarios reconciled to their original entry and final close. The worst transfer mark was −$181.96. The separate original swing accounts can carry open positions. Intraday drawdown, spread, market impact, queue priority and execution between observed bars are not established. Seven symbols have incomplete tapes during the annual study. One trade in each of the hourly and momentum arms overlapped an incomplete session. The selected day-bot arm had none.

## Interpretation

The entry source mattered more than the raw number of price recoveries. The selected day-bot sample is small and its apparent advantage depends on QQQ. Trailing protection under these rules reduced the selected day-signal result. Further evidence should come from a new chronological period with the hosts, entry sources and risk limits fixed. No forecasts, live orders or paper activation were used.
