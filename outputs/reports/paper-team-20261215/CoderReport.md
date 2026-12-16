# LiquidAIty · Trading operations CoderReport

**Trading Project · December 15, 2026 · Eastern time**

## Decision and broker evidence

Quant created and reopened one real, persisted **CWEN** paper assignment, `c7fb17e5-c85d-596a-abc5-087e22c5d216`, under `ehlers_center_gravity`. It is awaiting Trader approval. The initial placeholder was withdrawn without a trade. Trader’s live Portfolio displayed **1 assigned, 0 filled, 0 open**. Nothing in this state will submit a buy when the exchange opens.

The proposed $2,000 assignment budget gives a $40 modeled maximum under the saved 2% rule. This was my proposal for review. It is neither a $2,000 purchase nor a guarantee of execution at any price. Qualification binds one share, models full principal at risk and round-trip trading costs, and requires a valid regular-session entry. The saved stock study charges five basis points each way with zero modeled slippage. Trading authority remains with Trader.

At 22:39:29 ET the [paper trading API](https://docs.alpaca.markets/us/docs/paper-trading) reported the exchange closed and the next regular open on December 16 at 09:30 ET. Cash was $95,247.86, account equity $100,398.45, and broker buying power $395,413.09. Buying power includes leverage and does not set the assignment budget. The two held symbols had $5,150.59 in combined market value. Prices changed between observations.

| Holding | Shares | Broker average cost | Market value | Unrealized P&L |
|---|---:|---:|---:|---:|
| FSLR | 16 | $143.914375 | $2,228.80 | −$73.83 |
| RKLB | 51 | $48.029216 | $2,921.79 | +$472.30 |

No open orders were returned. The recent closed-order query returned zero for the seven-day interval. No broker order ID, acknowledgment or fill exists for this pilot. Existing positions were left under their previous ownership. No real-money trade, option order, manual substitute, initiated transfer or forecast order was placed.

## 1. Production state and repairs

- Codebase Memory and direct source traced the existing Optimizer, ticker lifecycle, paper broker, profile filters, scheduler and graph. The repository remained on `307086f70eb51d997e877679fcf31053ad4458c4` with scoped working-tree edits. No commit, push or rollback was performed.
- The paper observer checked the configured Project, paper flag and exact broker host. Two existing running paper records and one failed record were present before this pilot. No ticker mandate was present at the initial read. Broker state and stored lifecycle status are separate.
- The connected plugin returned a timeout for a read-only Hedger request, including the idempotent retry. The native Trading Project's Main conversation then returned the actual specialist answers through the existing Hermes workflow. The plugin's research connection and the native account-authorized Cards have different permissions.
- A saved grant alone was insufficient. Trader lacked seven saved tools in its active profile, Quant lacked five and had an incorrect inclusion for paper order submission, and Analyst lacked three. I aligned only those filters to the authorized Card grants. I then used the built-in one-time profile tool refresh and verified the live tool names. The old session had returned `not_found` for the ticker tools.
- I published updated role instructions for Main, Hedger, Analyst, WorldView, Quant, Trader and Designer with revision checking. The other roles already matched their responsibilities. Readback preserved all 13 identities, provider and model settings, tool grants and 12 connections. The profile utility warned that its local inspection process did not have Holographic enabled. Memory settings were left unchanged.

## 2. Responsibilities and verified handoffs

| Existing role | Inputs and output | Tools and evidence |
|---|---|---|
| Main | Owner instructions, current subject, saved worker addresses → assignments and returned decisions | Native Main conversation delivered and displayed actual specialist results. |
| Hedger | Project ticker history, movers, activity, issuer facts → opportunity book, contrary case and concentration risks | `trading.discover_stocks` and `trading.pick_stocks` completed. Saved Jev book `f9bc9544-8935-4ce5-a28c-f256d5f150c9`. |
| Analyst | Selected candidates, filings, company news and dated catalyst evidence → issuer research and Catalyst Associator | Returned sourced findings for CWEN, NEE and BEP. No new persistent Catalyst Associator write was verified. |
| WorldView | Physical and geopolitical data → dated public observations and navigable study references | Five completed `worldview.read` calls on the follow-up. Returned 64 tanker calls for December 11, EIA commercial crude and 12 Gulf Coast radar scenes. |
| KnowGraph | Primary evidence, source, time, entity and geometry → cited facts | Existing Graphiti and site evidence contracts retained. The new study did not create a second graph writer. A new end-to-end Know write and revisit is unverified. |
| ThinkGraph | Observations and actual trade outcomes → hypotheses and lessons | Existing Engraphis reads and writes appeared in tool telemetry. No completed pilot trade exists to review. |
| Quant | Market conditions and actual saved receipts → exact validated native bot, one-share qualification and sizing | `trading.get_backtest`, `trading.ticker_status`, `trading.add_ticker`, `trading.advance_ticker` and a second status read completed. The assignment was also verified in persistent storage. |
| Trader | Capital, risk, broker state and Quant assignment → allocation review, broker acknowledgment and ongoing reconciliation | Returned the original allocation blocker. Its current inventory includes `trading.open_paper_order` and `trading.advance_ticker`. No approval or fill has been observed. |
| Designer | Dated listed options, pricing and downside → structures and payoff analysis | Existing options tools and profile retained. No options request was needed for this equity pilot. |
| Builder | Explicit implementation scope → supported Card and application changes | Existing Builder and its grants were preserved. No new Builder runtime test was sent to the Trading Project. |

## 3. Discovery and decision list

The [combined screen](hedger-market-and-groups.json) measured 150 out of 201 candidates using completed December 15 daily bars. The watch universe contained 20 distinct studied symbols including the SPY benchmark. All were covered. The initial wider screen was provisional and used the prior completed day. The corrected scan admits the day's extended-hours bar only after its cutoff. The universe comes from the public movers/most-actives responses and authorized Project study tickers. It is a bounded screen, not every listed stock.

The added measurements use IEX observations, matched New York 30-minute windows, daily dollar volume, a 14-session mean true range ending before the measured day, current movement in ATR units and observed spread timestamps. Gaps in premarket participation and missing float are unknown. The screen does not treat stale spreads as quotes for orders. The existing issuer ranking was retained without new production weights. [Warrior Trading’s stock-selection material](https://cdn.warriortrading.com/warriortrading.com/assets/Warrior%20Trading%20-%20Stock%20Selection.pdf) and [SMB’s training material](https://www.smbtraining.com/blog/how-to-day-trade) informed the research checks. Some supplied videos were inaccessible, and there is no claim of an exact reproduction. Small-cap momentum thresholds were not imposed on ETFs or utility names.

| Symbol | Jev result | 20-session excess vs SPY | vs XLU | Regular RVOL | Next decision |
|---|---|---:|---:|---:|---|
| CWEN | Complete | +3.23 pp | +1.37 pp | 0.57× | One share awaiting separate approval. It had the broadest trade sample of the six profitable holdout configurations. |
| NEE | Shortlist | −0.25 pp | −2.11 pp | 0.80× | Retain for issuer and signal review. One validation close, exit signal active. |
| BEP | Shortlist | +23.19 pp | +21.32 pp | 0.96× | Strongest relative return among the four. Recheck liquidity and structure after the corporate action. One validation close. |
| CEG | Needs data | −5.78 pp | −7.65 pp | 2.09× | Elevated participation. Resolve the incomplete fundamental screen first. |
| IRDM | Research watch | +13.84 pp | — | 8.07× | Check the cause of the move. No qualifying profitable frozen receipt was identified for this pilot. |

[Matched peer and sector table](utility-comparison.csv) · [Underlying screen](hedger-market-and-groups.json). The fundamental book and the market screen have different dates. The additional broad-market issuer candidates were discovery leads only. The chosen peer group already had complete annual controls. I did not launch an indiscriminate new study across the broader market.

Analyst’s evidence included [Clearway’s November 9 results](https://investor.clearwayenergy.com/node/17526/html) reporting $173 million cash available for distribution, [NextEra’s December 8 South Carolina settlement](https://www.investor.nexteraenergy.com/news-and-events/news-releases/2026/12-08-2026-144620282), and [Brookfield Renewable’s December 9 announcement](https://bep.brookfield.com/press-releases/bep/brookfield-renewable-announces-closing-date-simplification) describing a conditional December 22 closing. No evidence established that tanker calls or individual radar acquisitions predict these stocks' next-session performance. Company disclosures, news, geopolitical events, physical observations and overnight or intraday technical measurements remain distinguishable.

## 4. Annual research and eligible bots

The [control ledger](annual-controls-and-holdouts.csv) joins 1,872 original daily outcomes to their stored gross losses, study terms and available validation evidence. All use SIP, December 15, 2025 through December 11, 2026, 250 sessions, five basis points per side and zero modeled share slippage. Of these, 951 were positive on ending mark, 944 on realized P&L. The older 1,400-result campaign is included within the comparison.

For each of 18 tickers, 104 historical configurations were compared. The highest annual return alone does not qualify a strategy. The saved native Optimizer retained 31 validation receipts with actual trades. Ten positive records reduced to six distinct positive ticker and bot pairs after eliminating repeat studies. Their final training date was September 21. Held-out evaluation ran September 22 through December 11. These dates overlap the annual controls. They are not six additional independent annual trials.

| Symbol | Annual leader by ending mark | Positive frozen bot | Annual realized | Annual gross losses | Peak principal deployed at once | Annual max DD | Holdout P&L | Holdout closes |
|---|---|---|---:|---:|---:|---:|---:|---:|
| CWEN | Ehlers Voss Cross | Ehlers Center of Gravity | $15,307.40 | $4,893.48 | $43,714.44 | 3.42% | $2,285.61 | 5 |
| NEE | Turn of Month | Supertrend Long | $179.90 | $0.00 | $1,588.10 | 0.20% | $68.68 | 1 |
| BEP | Awesome Saucer | Ehlers Trendflex Cross | $12,084.66 | $96.69 | $40,025.91 | 5.20% | $952.23 | 1 |
| CEG | Preholiday Exposure | Preholiday Exposure | $3,793.01 | $1,367.11 | $29,540.16 | 1.42% | $214.45 | 1 |
| PL | Elder Impulse | Bollinger RSI Reversion | $422.79 | $0.00 | $1,718.42 | 0.65% | $313.48 | 1 |
| QQQ | ADX Trend | Bollinger RSI Reversion | $94.38 | $0.00 | $1,316.70 | 0.16% | $12.90 | 1 |

Annual columns refer to the named frozen bot's historical control. The original study position sizes differ from the pilot. No positive validation profit is a forecast for one share. The [native signal check](native-conditions.json) compared December 11 overlap against new completed SIP data through December 15. All six original series agreed on OHLC at the join. All six returned false for entry. No placeholder or alternate bot was substituted.

The CWEN assignment is bound to study `c25ec53d-d9ff-5af8-b996-5b6ef80ba9bc`, solution `a69784038a283a509266d93944992e8b07264d4922bd4a80cf2cf8e583da5d55`. The [retained validation rows](frozen-validation.json) include losing alternatives. I added evaluation clocks, feed, publication date, frozen membership and cost terms to the exact receipt response in source. The separate service refresh is pending.

## 5. Execution controls

The original block path rounded a quantity to multiples of 100 before and after risk sizing. The new native single-share route is separate from block authorization within the same ticker lifecycle. It binds the exact selection, checks the long-only registered strategy and positive frozen evidence, rejects conflicting open or pending shares and checks the saved Trader identity. Unapproved selections stay inactive. The broker observer checks exchange hours, latest usable price, budget and full-loss capacity. It reserves cash and the original order identity before transmission and looks up that identity during recovery. The single-share lot is not converted into a permanent core reserve on native exit. Reassessment is possible only after completion. A live entry, exit, slippage and duplicate-order recovery have not occurred for this pilot.

## 6. Count research

Automatic forecast preparation and ticker Count launches were removed from the shared scheduler while leaving existing paper monitoring and reconciliation in place. The one-share native route does not call a forecast or Count model. Prior forecast research and contracts remain readable. Explicit legacy tools still exist, so this is not a claim that every possible old tool invocation was exercised.

The [November comparison](count-november.csv) contains 298 matched training variants and 281 distinct original receipt IDs. Matching used the same study, ticker, phase, strategy configuration, interval, clock and initial state. Only 39 variant comparisons had profitable original baselines. These are repeated parameter comparisons, not 39 independent strategies.

| Ticker | Comparisons with positive baseline | Improved | Median profit change | Median gross losses prevented | Median profit retained | Median drawdown change | Median peak capital change |
|---|---:|---:|---:|---:|---:|---:|---:|
| SPY | 32 | 20 | +$5.25 | $0 | 100.40% | 0 pp | +$13,878.46 |
| GLD | 6 | 2 | $0 | $0 | 100% | 0 pp | $0 |
| USO | 1 | 0 | −$840.23 | −$1,887.92 | −104.41% | +1.89 pp | +$67,858.80 |

The short period runs November 2–30. SPY’s small median gain came with much greater capital usage. USO’s single comparison reversed a profitable control into a loss. Three held-out individual receipts contained only baseline outcomes. A matched, independent Count advantage remains unproven. No Count promotion is warranted by these results.

## 7. Day and reversion research

The retained day controls contained 360 results, 65 profitable. There were 220 results with all 250 sessions and 140 with shorter coverage. [Prior study inventory and receipts](../2026-12-15-graph-and-optimizer/CoderReport.md) and [hosted day comparisons](../../forecast-workbench/annual-research-queue/trend-reversion-scalper/day-policy-summary.csv) remain separate from newly compiled session paths.

The [strict touch audit](touch-validation.csv) checked 68 closed-lot and four open-lot records across policy variants at two basis points of modeled slippage. All used touch one or two and filled inside the recorded zone bounds. These are overlapping policy rows. The best primary hourly EMA20 distance-trail setting improved marked results by $117.32 across just two active tickers. The EMA plus RSI variant produced the same result. Evidence was insufficient to establish the complete requested Gamma and Donchian configuration on those same trades.

The [broader reversion replay](reversion-validation.csv) is a separate experiment. Day signal plus five-minute confirmation with parent invalidation added $665.31 to the primary family but lost $185.27 against the second family. The fixed-distance trail added $945.35 in the primary trial and lost $1,834.08 in the second. The primary parent-only result was −$24,350.12. A different hourly retention variant realized +$2,779.45 and carried −$8,967.25 on eight remaining lots, resulting in −$6,187.79 marked. Transfers and open losses are not wins. The existing independent opening-gap fade earned $124.08 and the parent-gated version earned $317.64, but removing the best contributor left only $1.96. No hosted day bot was enabled.

## 8. WorldView

[WorldView recovery and US oil report](../worldview-us-oil/CoderReport.md) · [Weekly comparisons](../worldview-us-oil/weekly-descriptive.csv). The existing WorldView agent returned the US tanker count of 64 for December 11, the latest EIA stock figure of 424.555 million barrels for December 4 and 12 radar scene records. It identified the December 12–16 UTC missing interval. I independently verified the UI and the public data readers. No cargo or tank-level inference was made from incomplete imagery. The current backend uses the December image only. The standalone map and old frontend remained stopped.

## 9. Recurring operating plan

The existing Hermes scheduler showed a heartbeat on each inspected specialist. The old Trader forecast-refresh check was disabled. Proposed weekday times are Eastern. WorldView at 08:15, Hedger at 08:30 and 12:30, Analyst at 08:43, Quant at 08:55 and 20:30, Trader at 09:10 and 16:20, and ThinkGraph at 20:45. These are eight local research, review and reconciliation jobs with no requested order authority. Automatic approval review blocked their creation because they run unattended, use model capacity and can lead to retained graph research. The schedule remains inactive. This is separate from the existing three-second paper position monitor and the public oil observations.

## 10. Paper evaluation and promotion

**Proposed evaluation standard for owner review.** Start the clock only with the first confirmed paper fill. Review after at least 60 regular sessions and 30 closed lots across at least five tickers, extending the observation period if needed. Fix selection criteria and assumptions before observing results. Do not count a parameter sweep as multiple independent trials.

- Require exact reconciliation of all order IDs, fills and share balances, zero duplicate orders and zero risk-limit breaches. Stop considering promotion on any unexplained discrepancy.
- Measure each lot's fill prices, fees, estimated versus observed costs, maximum adverse mark, occupied capital, end-of-session equity and drawdown. Keep external deposits and existing unrelated holdings separate.
- Compare time-matched paper and frozen native returns at actual pilot sizing. Require positive marked P&L after observable costs and after excluding the largest winning ticker. Treat missing cost evidence as unresolved. Do not infer zero fees.
- Compare actual drawdown and losses with the saved risk budget and matched validation path. Investigate any excess drawdown or missed exit before requesting review.
- Require a separate explicit decision before real-money connectivity or execution. No automatic graduation.

## 11. UI and verification

The live Trading tab loaded `index-RkYDcoxe.js`. The existing Slides drawer now uses the three actual report covers. Choosing report three showed slides 11–13. Choosing report one showed 1–4. All reports restored all 13. The selector uses brief numbers and saved titles because the frames do not contain verified publication dates. I verified the selector in Preview. A separate click on every canvas image was not verified.

The existing Trader Portfolio displayed both held symbols, the waiting CWEN bot and the withdrawn initializer. After an agent changes a mandate, use Refresh portfolio or switch back to Portfolio for a fresh read. The visible table was stale until reopened. The existing graph layout, chat, camera, research records and Parametric terrain were preserved.

The scoped run passed 113 Python tests including the disposable PostgreSQL lifecycle, broker fixtures, PineWASM, WorldView, tool registry and startup contracts. The client passed 34 tests and typechecking. The backend built and two production provider tests passed. Simulated test fills are excluded from all broker results.

## 12. Outstanding approvals and limitations

Automatic approval review blocked three actions. It treated the earlier one-share authorization as JOBY-only and prevented sending Trader a CWEN activation request. It also blocked unattended scheduled jobs and the shared app-group restart. The restart would briefly interrupt backend, Python rails, KnowGraph, MCP, tunnel and WorldView. The application currently exposes 113 tools. The nine Codebase Memory operations omitted at startup are still absent from the running app. The repository CLI worked separately. Source now uses the provider’s regular request budget at startup and exposes exact study versus holdout dates. Loading and proving these two changes is pending.

The present state is a persisted, unapproved paper candidate and a broker-reconciled account. A fully autonomous trading team and live execution acceptance have not been established.
