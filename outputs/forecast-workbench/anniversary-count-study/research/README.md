# 61-session Confidence Count reference

The original daily study ran on SPY, GLD, and USO from December 1, 2025 through February 27, 2026. Each of the ten strategies started with a separate $100,000 account for each ticker. The simulation used the saved Alpaca SIP candles, five basis points per side, and the original cash limits. [The study scope](../scope.json) pins the 25 directional models, bot roster, candle dates, and settings.

| Historical mode | Net P&L across 30 accounts |
| --- | ---: |
| Original bots | $66,776.98 |
| Original entries with raw Count pyramiding | $114,061.66 |
| Original entries with raw Count pyramiding and adaptive exits | $102,766.75 |

The [original evidence archive](61-session-original-evidence.zip) preserves the six exact funded Count reports and their summaries, the original research source, and the volatility ledgers and ablation results. All six funded reports match the SHA-256 values in the original ten-bot manifest inside the archive. The original-bot reports, raw directional forecasts, candles, and aggregate 61-session results are tracked in the parent study directory.

## Configuration to carry forward

- Use the original bot settings and base investment, including the saved 1/60 allocation for Buy and Hold and Supertrend. The profitable raw-pyramid comparisons did not use Count-adjusted entries. The raw sizing target multiplies the original base investment by the sizing Count and subtracts committed and pending principal before sizing the add.
- Use the chronological model-specific Fit Factors with 30 resolved observations and a 15-observation exponential half-life. The immediate signed Count can authorize an exit only when resolved economic evidence supports an adaptive threshold. Future Kronos contributions are for sizing.
- Use Markov Switching, GARCH, and GJR-GARCH for the separate optional Volatility Count. Their normalized, fitness-weighted votes produce a sizing multiplier of `1 + VolatilityCount`. The tested volatility options apply that multiplier to base entry investment, the existing Count pyramid target, or both. Exit authorization remains directional in those configurations. Keep the unadjusted sizing comparison.

## Restoration checks

- [Trade replay](restored-trade-check.json) compares three original modes for GLD Turtle, GLD Donchian, and SPY Volume Trend. Canonical fill, order, and decision records exclude generated order identifiers. The GLD windows end December 15 and report positions marked to that close. The SPY window ends January 30 and includes completed Count exits.
- [Directional Count reconstruction](restored-directional-fit-check.json) reads the saved raw forecasts and recomputes fitness and contributions with checkpoint `73a64ed3e`. All 25 models remain in the roster. GLD had 22 models with measured votes. SPY and USO had 21 each. CatBoost, Extra Trees, and Random Forest lacked enough issued reversal votes to reach measured fitness across these windows. Logistic Regression had measured fitness on GLD only. A forecast of no reversal abstains under the reference scoring rule.
- [Volatility Count reconstruction](restored-roster-check.json) checks the same candle targets and the exact saved values for all 363 rows. Eight warm-up rows lacked sufficient fitness to produce a Count. Every evaluation row had a value.
- [Volatility sizing replay](restored-volatility-trade-check.json) verifies the original research overlay on GLD FrogTrader with the three approved models. Entry only, pyramiding only, and both independently reproduce the saved fills. The archive retains the overlay as research source. The application code is the restored checkpoint.

These are historical simulations with saved forecasts. They provide a regression reference for the year-long extension and do not estimate performance on the missing sessions.
