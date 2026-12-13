# December 2026 late-start paper study

The fixed study window opens at 09:30 Eastern on Friday, December 11 and ends at 16:00 Eastern on Friday, December 18. The six regular sessions are December 11, 14, 15, 16, 17 and 18. December 18 is the standard equity/ETF and equity-index option expiry and U.S. quarterly equity-index futures expiration. The study covers SPY, GLD and bearish-only USO. Futures are deferred. [Cboe expiration calendar](https://cdn.cboe.com/resources/options/Cboe2026OPTIONSCalendar.pdf) · [CME expiration and roll dates](https://www.cmegroup.com/trading/equity-index/rolldates.html)

### Paper capital for this study

| Saved Trader setting | Approved limit |
| --- | ---: |
| Main paper account for stock and options | $100,000 |
| Separate paper account for opening scalps | $10,000 |
| Maximum planned loss on an assignment | 2% of that assignment's authorized budget |

For example, a $10,000 assignment has a $200 planned-loss allowance. Buying power, assignment budget, principal actually filled and cash pledged to a short put are separate quantities. A stop can execute beyond its planned price in a gap.

For a new long ticker, the research Card submits its dated thesis and evidence. Quant qualifies the one-share starter with an explicit assignment budget and supported execution costs. Trader checks the executable price, funding and loss allowance before submitting the order. A starter awaiting a budget remains visible as `awaiting_budget`. New swing and option assignments receive their own budgets.

One standard equity option contract ordinarily represents 100 shares. Holding 100 shares can cover one written call. A purchased call uses its premium. A cash-secured put requires cash for assignment at the strike. For example, selling one $45 put for $1 per share requires $4,500 available for assignment and has $4,400 of downside to zero before fees. The example exceeds a $200 loss allowance even when all $4,500 of collateral is available. Adjusted contracts use their actual deliverable. [Options Industry Council — cash-secured put](https://www.optionseducation.org/strategies/all-strategies/cash-secured-put)

In the app, use **Quant → Candles → Backtests → Quarterly paper study** to compare each ticker's historical reference, forward benchmark and broker paper results. **Trading → Portfolio** displays held shares, reserved cash and actual assignments. A blank paper result means the study has no measured return to display.

`manifest.json` records admission at 00:17:31 Eastern on December 11, the previous 64 completed exchange sessions, instrument directions, the inventory source checksum and the ranking window. The source universe ranks the same 20 NYSE sessions through December 9 by the arithmetic mean of daily raw SIP close times consolidated share volume. Missing comparable volumes have no rank. Every additional symbol carries a research-coverage or unsupported status.

`admission.json` preserves the first pre-open baseline captured by the refreshed report. It keeps its original market coverage and observation time when subsequent data arrive. `report.json` contains three separate measurements.

* `historicalReference` describes the observed pre-study price move and its actual dates. `warmupObserved` and `missingWarmupSessions` show how much of the 64-session window can be verified.
* `benchmark` uses one reference share, beginning at the first planned session's observed open and marking through the latest completed regular-session close. USO uses the negative of the underlying price change as a bearish comparison. The benchmark is gross, with no option premium, borrow fee or trading-cost estimate. Profit per invested dollar divides the signed price change by the entry price. Capital time is initial reference principal times elapsed calendar days. The benchmark stays pending when the first session's bar is missing.
* `paper` reads exact current ticker and broker-reconciled assignment identities from the scoped project and deck. It uses the application's performance calculation for actual costs and occupied capital. A missing fee, unmeasured margin, incomplete settlement or missing fill-time denominator can leave a return unavailable. `observedPaperAccounts` accepts actual main and scalp account marks. Net account P&L requires two distinct observations of the same account and a measured change in cumulative external transfers. A change in equity alone remains visible separately.

From the repository root, run the same evidence capture and marking operation used by the application scheduler.

```powershell
.\apps\python-models\.venv\Scripts\python.exe outputs/reports/late-start-quarterly-20261211/mark.py --refresh
```

The trusted owner is `apps/python-models/app/python_models/quarterly_paper_study.py`. The research command imports that owner. On admission and after each of the six completed NYSE sessions, `refresh_quarterly_paper_study(project)` uses Alpaca's read-only SIP five-minute bars and the existing paper account observers. It checks every expected bar start against the exchange calendar. `market/<symbol>/<date>.5Min.json` retains the source bars, exact request interval and checksum. The daily aggregate uses the first open, maximum high, minimum low, final close and sum of volume. A completed date is reused. Incomplete observations can retry after 15 minutes, with at most a two-hour automatic recovery window after final expiry. Process and PostgreSQL advisory locks prevent overlapping captures.

For a new mark using exclusively retained observations, run the command without `--refresh`. It opens the application database in a repeatable-read, read-only transaction and atomically replaces the report. Additional compatible archives can be supplied with `--market-root DIR` using `<symbol>/market.json`. `--archive-only` explicitly omits the database read. `--as-of` with `--output` creates a historical comparison. Conflicting prices are recorded and excluded.

`quarterly_study_view(project, deck)` serves the manifest, frozen admission and latest report for the registered Project and deck. The existing ticker scheduler owns forecasting and paper execution. Captures persist account equity, cash and buying power in `account-observations.json`, with an account fingerprint and masked ending. The source receipt ID is a checksum of the timestamped balance readback. The broker balance endpoint does not establish cumulative external transfers, so the captured transfer field remains unknown. An existing authoritative observation export can also be supplied with `--account-receipts PATH`. Its records use `role` (`main` or `scalp`), `paperOnly`, `accountId`, `currency` (`USD`), `sourceReceiptId`, timezone-aware `observedAt`, `equityUsd` and, when verified, `cumulativeExternalNetTransfersUsd`. Keep the original pre-open baseline in that history. The study submits no orders.
