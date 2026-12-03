# Quant study execution and Trader evidence

## Acceptance case

Study `4d392d21-21d9-4fc6-8a27-e4730d3e1e4a` was submitted through the signed-in Quant interface. It used the original SPY EMA crossover bot, its original opening allocation and protections, a $100,000 simulated account, daily sessions from December 1 through 5, 2025, and a budget of two. The two policies used raw Count pyramiding. K1 used the first Kronos lead. K2 used the discounted leads. Forecast evidence was reused. The study preview reported two distinct candidates, zero reusable simulation results and two new evaluations. Both completed without an evaluation failure.

| Measure | K1 | K2 |
|---|---:|---:|
| Opening fill, December 1 | 114 shares | 114 shares |
| Pyramid fill, December 3 | 11 shares | 11 shares |
| Pyramid fill, December 4 | 22 shares | 22 shares |
| Realized P&L | $0.00 | $0.00 |
| Open P&L at the final mark | $794.51 | $794.51 |
| Net account return after costs | 0.795% | 0.795% |
| Fees | $49.97 | $49.97 |
| Elapsed-time average open principal | $87,045.57 | $87,045.57 |
| Peak net cash funding | $99,996.04 | $99,996.04 |
| Peak closing market exposure | $100,790.55 | $100,790.55 |
| Maximum closing-equity drawdown | 0.00% | 0.00% |

Equal fills explain the equal P&L. There were no closed trades. This small test establishes execution and persistence; its outcome does not decide which Kronos setting is economically preferable.

## Implementation and proof

| Task | Implementation | Proof |
|---|---|---|
| Study identity and locks | The planner retains the submitted grid and derives executable policy IDs. Original strategy settings and risk controls are locked. Incompatible crossover can be rejected. | Focused tests covered inactive sensitivities, changes to active leads, locked mutation and crossover, and rejection of an incompatible donor. Four submitted combinations collapsed to three executable candidates in the planning check. |
| Durable Quant study | The existing PostgreSQL workbench lifecycle holds the scoped definition, fixed strategy, data and code hashes, costs, alternatives, budget, objectives, constraints, per-candidate receipts and status. A deterministic grid has no random seed. | A fresh authenticated browser reopened the saved study, selected a candidate and displayed its three actual simulated fills. Browser-local exploration preferences are stored separately. |
| Evaluation | The bounded process calls the existing annual replay evaluator with saved forecast evidence. Process isolation contains the evaluator's temporary simulation-function changes. | Two candidates completed. The final marked equity reconciled to net P&L. The broader research processes continued. |
| Capital objectives | New studies can maximize net account return and minimize elapsed-time average open principal and equity drawdown. Principal is integrated from FIFO lots between recorded simulated fill times. Net funding includes fees. Closing market exposure and gross deployed return remain distinct metrics. | Hand-calculated buy/add/sell and zero-fill tests passed. The saved acceptance case reports average principal, funding, exposure, fees and final equity independently. |
| Historical charts | Quant opens the attached Project's saved daily reference when no market has been selected. It can show 60 recorded preceding candles before the full dated forecast receipt arrives. | The authenticated candle view loaded SPY, a November 27, 2026 forecast cutoff and the November 30 outcome. The model catalog returned 41 entries; 28 forecast records were available for that study date. [Quant candles](quant-saved-candles.png) |
| Ranking and inspection | Quant and Trader share a read-only ticker lookup. The initial chart ranks ten distinct bots; the table includes all 40. Each row can be compared to its original. Research results never enter the broker portfolio totals. | Each of SPY, GLD and USO returned 1,200 reference simulations. Trader rendered the USO ranking. The selected USO Awesome Zero/additive raw record has 12 months of equity and nine fills. [Trader rankings](trader-bot-rankings.png) |
| Fast and slow operations | Quant's existing `trading.get_backtest` accepts a ticker for saved results. `trading.backtest` retains ordinary historical backtesting and accepts a bounded study plan or submission. | The registered ticker handler returned the leading bot for each of the three markets. The UI executed the bounded study. A direct live conversational tool-call receipt from the saved Quant model remains unverified. |

The 3,600 annual comparisons span 251 daily sessions. Each bot and market used its own $100,000 simulated account. Ranking the best recorded configuration per bot is a retrospective comparison. Shared-account portfolio qualification and forward paper trading are separate.

## Trader tab checks

- The authenticated Portfolio request returned an available paper connection, two positions, no working orders and 90 equity observations. Journal rendered a saved Markdown article. The Forecast tab reported that no managed position had a pinned forecast to review during the check.
- The original SPY options-chain request exceeded the reader's three pages of 500 contracts and discarded the partial response. The interactive chain now uses Alpaca's documented 10,000-contract page capacity, retaining bounded pagination, range filters and quote validation. The authenticated UI returned 16 expirations. Switching from December 2 to December 3, 2026 loaded 100 contracts for each expiration; the second response had 100 asks and the expiration P&L graphic rendered. These are indicative quotes. [Trader Options](trader-options.png) · [Alpaca contract pagination](https://docs.alpaca.markets/us/reference/get-options-contracts).
- The signed-in bot chart opened the selected USO result and displayed its realized/open P&L, fees, monthly equity and fills. The annual Backtests listing used published comparison summaries and returned 1,800 primary rows in 0.30 seconds in the measured reader call. The Optimization explorer includes all 3,600 comparisons across the three published comparison groups.
- The Catalog showed 41 model choices once its request completed. While loading it now says so. A catalog error is visible and retryable even during replay. The archived replay locks the settings for the next run; close the replay to change them.

## Open items

Opening a paper investment still uses Quant's existing `trading.open_paper_order` operation. A qualified forecast-backed entry can pin its qualification run; an ordinary recorded bot backtest stays historical evidence until a separate trade decision. Trader reads and manages the resulting execution. Its manual paper close uses the existing authenticated `/paper-orders/executions/close` route and the broker book's current request ID. Opening the study, switching tabs and refreshing receipts do not submit that close.

Authenticated acceptance found two broker-matched position buttons in Trader. Opening one showed an open paper receipt and the quantity and limit-price controls. Submit was disabled with empty terms. No order was submitted from the acceptance browser. The focused suite passed all 33 UI/transport tests and 22 Python study/Options/paper-order tests. [Paper position management](trader-paper-management.png)

- Following the owner's request to refactor paper management, Trader preserves the trade's pinned configuration and uses its actual paper-execution receipt for management. When that receipt supplies a close request ID, the user can enter a whole-share quantity and limit price and explicitly submit a paper close. Reading the trade or changing research settings sends no order. A submitted order and a broker-confirmed fill are displayed separately. The test for invented in-position model switches was replaced with coverage of pinned membership, invalid quantities, explicit submission and suppression of a second close while an order is pending.
- The production client build and the final workspace typecheck passed for both client and backend.
- The annual simulation list, model catalog, durable study, portfolio state, journal, options chain, payoff and ranking were verified separately. Broker submission and forward trade qualification were outside this verification.
