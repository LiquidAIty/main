# Trend Reversion Scalper | Findings for discussion

**Status**  Exploratory, long only, simulated. No trading was activated. No forecasting, Confidence Count or model allocation was used.

## Question

Can a short-term long purchase inside the measured trading range improve an already-executed swing position after costs, without concealing losses or consuming the parent’s buying power? What happens when the apparent dip is the beginning of a move the other way?

**Finding**  In the matched September 22–December 11, 2026 evaluation, the range entries made a small additional profit when closed or protected the same session. Holding failed range trades materially worsened the result. The upper target looked good on paper, yet none of the 13 primary trades reached it. The clearest lead for a new test is a confirmed turn inside the range with an independent protective exit. No tested rule is ready to deploy.

## What was measured

- The saved year contains 1,872 independent swing backtests, 104 bots on 18 tickers, and 360 independent day controls, 20 bots on the same tickers. The original studies were preserved. The main swing hosts were selected solely from development results through September 21. The 58-session evaluation has been examined previously and is no longer a clean holdout.
- The 18 primary hosts are profitable in development, come from reviewed trend and momentum families and have positive development directional lift with at least 30 labeled observations and a closed trade. The seven additional Channel 20/10 parents met the same screen and had rules that permitted adds. They are a separate comparison, never an extra seven accounts in the primary totals.
- Original swing capital is $100,000 per independent parent. Each variant has the same $10,000 reserve, idle in the parent-only control. One allocation test capped use of that reserve at $5,000 and left the balance idle. There is one additional lot at a time. Orders reserve cash once, an entry consumes it, and only selling or an actual replacement of an authorized add can release it. No money moves across tickers.
- Swing fills, overnight positions and parent stops were reconstructed from saved transactions, decisions and actual bar observations. The additional long cannot open before a parent fill. Parent exits, original share targets, and original fees remain in force. A parent’s direction establishes context, not permission to buy unlimited shares.
- Scalp entries use price-limited next-bar orders. A price move through a trailing stop can cause a losing exit. New scalp results include five basis points in fees and two basis points of adverse execution per side. A nominal 2% stop is used for sizing and protection. The unprotected recovery experiments can lose more. Marks are recorded at actual closes. Intrabar timing and full bid/ask execution are not known.

## The range rule

Use the measured upper and lower liquidity regions and a Harvest buffer of exactly 25% of ATR on each inner edge. Freeze the range using only data available at the first completed regular-session five-minute candle. Exclude missing or overlapping zones. A long requires an executed, still-valid parent. Test a downward move into the lower third of the clear trade zone. Require the dip, confirmation, observed entry quote and adverse fill to be inside the allowed area. A low through the floor disqualifies the setup before entry.

To avoid counting every bar of a continuous dip as a new test, price must regain the midpoint before another test can begin. Only the first two distinct tests in a parent position qualify. A rejected setup consumes a test. This is an explicit research interpretation, not a proven market law. Test number resets on a fresh parent position. A missed sequence of bars blocks further attempts in that position. Only measured ranges can produce a counted contact.

The primary entry requires a bullish completed five-minute candle closing above the preceding high, with room to recover after costs. The faster version requires a positive close above the preceding close. Additional variants require the last completed hourly MACD histogram to be positive, or five-minute RSI to rise from below 50. The parent establishes the trend in all variants. The midpoint or upper interior edge sets the tested recovery level.

## Results against swing alone

The 18 original swing accounts lost **$24,350.12** on a marked basis over the evaluation period. The table shows incremental dollars across those separately funded accounts for one alternative at a time. Positive values reduced the original loss. The two limits are alternative policy runs on the same history.

| Range rule | $5,000 limit | $10,000 limit | What happened at the larger limit |
|---|---:|---:|---|
| Early turn, midpoint target, same-day protection | +$149.11 | +$143.27 | 13 entries, eight profitable exits |
| Confirmed, midpoint target, same-day protection | +$173.31 | +$183.67 | 13 entries, five actual target exits, seven scheduled closes and one stop |
| Confirmed, midpoint trigger, same-day trailing | +$70.39 | +$63.26 | Four trailing exits, one gap, one hard stop and seven scheduled closes |
| Confirmed, upper edge, same-day protection | +$329.04 | +$337.11 | Zero target exits. Twelve scheduled closes and a stop. RKLB supplied $284.09 |
| Confirmed with hourly MACD, midpoint target | +$176.60 | +$219.66 | Eight entries, six profitable. The earlier development result was negative |
| Confirmed with RSI, midpoint target | +$97.38 | +$70.63 | Nine entries |
| Retain, trail and follow parent invalidation | −$618.49 | −$1,338.43 | 11 entries, eight profitable exits, three invalidations |
| Retain, continue recovery after parent invalidation | −$1,350.55 | −$2,443.06 | All eight closed lots won. Three outstanding losses erased those gains |

**The same trailing rule produced +$63.26 with same-day protection and −$1,338.43 with retention through parent invalidation.** The latter result includes large losses on QQQ and XOM. The unrestricted recovery version booked +$315.47 but left $22,041.68 of capital in three losing positions with −$2,758.53 of open loss. The marked loss was −$2,443.06. Holding earlier lots also prevented two later entries. An apparent 100% closed win rate gives the wrong answer.

The larger midpoint target control had seven first-touch and six second-touch entries. Seven third-test opportunities were blocked. Only 85 of the 307 primary supported account sessions checked for range coverage had a usable range before the touch limit was exhausted. Another 59 had no qualified two-sided measurement, and 163 were already beyond the touch limit. The performance of a hypothetical third-touch entry was never credited. This does not prove that third tests predict breakouts.

### Stability

The $10,000 midpoint target made −$222.58 in development and +$183.67 in evaluation, finishing the continuous annual replay at −$38.91. The MACD filter made −$315.82 in development, +$219.66 in evaluation and −$96.15 over the year. The $5,000 early-turn midpoint rule made +$63.11 in development, +$149.11 in evaluation and +$211.70 in the annual replay. That last rule deserves a later, frozen test. The first two periods are components of the year and are not independent replications.

The second parent cohort supplied only two or three trades for most range methods. The $10,000 midpoint control added $35.51 there, whereas following invalidation lost $69.45. No eligible Channel 20/10 setup passed the additional MACD screen in the evaluation interval.

### What came before the range restriction

Earlier unrestricted hourly recovery with retention booked +$2,779.45 but left eight lots with −$8,967.25 of open losses. Its marked contribution was −$6,187.79. A separate earlier method using a development-selected day signal plus five-minute confirmation and a parent exit added $665.31 with no open lots, but lost $185.27 in the second cohort. These are earlier controls. They do not establish compliance with the subsequent range restrictions.

### Independent day bots and original day bots hosted by the swing trade

The additional execution comparison used all 20 fixed day-trading implementations on 18 tickers from the same $10,000 starting allocation per alternative for the 58-session period. The host-only version admits a day entry only on a day with a confirmed, valid primary swing holding. The day bot still owns its timing, quantity, orders and exits. Eligible complete sessions only. In total, 7,157 standalone closes became 2,156 hosted closes. The entry restriction improved 209 of 360 matched comparisons, worsened 68 and left 83 tied. Only 49 hosted combinations made money. These are alternative experiments, not a deployable portfolio.

| Day bot | Standalone net | Hosted increment | Hosted after 2 bp sensitivity per side | Hosted trades |
|---|---:|---:|---:|---:|
| Opening Gap Fade | +$124.08 | +$317.64 | +$265.74 | 13 |
| Session Volume Surge | −$1,051.16 | +$163.11 | −$4.63 | 42 |
| Bateman | +$79.94 | +$44.92 | +$24.56 | 117 |
| Opening breakout | −$3,517.50 | −$1,828.69 | −$2,009.27 | 46 |
| Opening breakout with Market Memory | −$3,301.13 | −$1,828.63 | −$2,009.38 | 46 |

The day bot sensitivity holds the actual replayed quantities fixed and charges against turnover. It is not a second order simulation. USO supplied $315.68 of the $317.64 hosted gap-fade result. Bateman had more opportunities but also a small advantage. Ascendro and the Bollinger scalper produced no hosted closes. Lack of opportunities is distinct from a failed implementation.

On the opening breakout, the independent Market Memory adjustment was +$216.37. The interaction with the parent restriction was −$216.31. The additional value once hosted was only about six cents. The exact four-way decomposition is in orb-memory-interaction.csv.

### Transfer and disposition

None of the primary hosts issued an eligible add. The additional Channel 20/10 cases had 29 actual scheduled adds in the year, including seven during evaluation. No eligible retained lot could replace one in the earlier control runs. A price drop does not itself authorize pyramiding. Only an observed, already-authorized add can accept an existing lot. Shares must replace part of the scheduled buy and preserve original cost, fees and identity. No transfer is a sale. I verified zero transfers across all 3,810 evaluation histories. There is no positive evidence of a transfer advantage here.

### Account reconciliation and candidate selection

The primary host-only accounts realized −$18,523.74. Their total marked result was −$24,350.12 after the change in open marks. These figures cover separately capitalized accounts and include the same unused cash reserve. The session-close drawdown was 1.4690%. With $10,000 authorized, the midpoint protected target finished at −$24,166.45 and 1.4686% drawdown. The parent-invalidation retention rule finished at −$25,688.55 and 1.5367%, while separate recovery finished at −$26,793.18 and 1.5948%. The two retention policies occupied $311,697.72 and $752,381.52 of basis summed over 46 and 104 account-session closes respectively. This amount measures duration-weighted capital use, not a simultaneous cash requirement.

| Open lot under continued recovery | Basis | Market value | Unrealized P&L | Hours since retention |
|---|---:|---:|---:|---:|
| QQQ | $9,483.90 | $8,327.41 | −$1,156.49 | 1,393.6 |
| XOM | $9,895.92 | $8,847.90 | −$1,048.02 | 677.9 |
| LUNR | $2,661.86 | $2,107.84 | −$554.02 | 603.0 |

The existing Optimizer non-dominated sorting functions compared development scenarios per ticker and experiment family, maximizing marked profit and minimizing both drawdown and maximum added basis. This is a finite comparison of measured configurations, not a new evolutionary campaign. Of 419 frontier alternatives, 107 added marked value in validation, 73 reduced it and the remaining 239 were flat. The range-specific subset contained 221 alternatives, 76 positive and 28 negative. These are correlated alternatives, often sharing entries. They are not independent votes. Full original day rules have no matched development replay at the smaller reserve, so their validation performance is not used to put them on the development frontier.

### What to open

Open Quant - Hosted strategies.html for the interactive validation chart. Start with range_mid and C · Protective target. Compare the same account under D · Follow parent exit and D · Retain and trail. Choose a row in the spreadsheet to focus that account and use the marked versus realized switch. In Contribution, session, week and month use dated changes. Trade uses realized exit events. Ticker and strategy compare individual alternatives side by side. The white mark is the signed net of each stack. Use the time handles to change the range.

The attached data package contains all comparison rows, including no-trade and losing configurations. The original annual controls, the earlier scalper runs, indicator-touch experiments and direct range experiments are separate. Missing bars are flagged, no quotes were invented, closing drawdown does not measure intraday risk, and gap prices can defeat a profitable trailing threshold.

### Questions worth discussing before more testing

1. Does defining each range from the most recent completed hourly evidence improve relevance over fixing the same range at 09:35?
2. Would rejecting persistent lower lows reduce large losses enough to justify missing fast rebounds? Test against the same entry pool rather than selecting individual winning days.
3. Is resetting after a newly measured range more meaningful than resetting only on a new parent position? Freeze that definition before testing it.
4. Can a genuinely add-capable parent accept a lot without displacing its next scheduled order or changing its exit? This needs actual overlapping permissions.

Keep all controls and losing cases. The main concern is the magnitude and duration of failed reversions. The available evaluation period has already been examined repeatedly. No result here supports automatic deployment.
