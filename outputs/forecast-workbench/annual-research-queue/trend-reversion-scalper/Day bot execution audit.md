# Day-trading methods audited for the hosted comparison

These are the rules executed by the local research implementations. The precise source references and licensing notes are in day-methods.csv. SessionMarket and the existing historical order and cost functions were reused. Each test is a separate long-only account. A day bot receives $10,000 and recycles its own cash. The primary parent controls entry permission only. The 20 methods have no authority to start or modify the original swing. The new range rules do not change these bots. All day bots must be flat at the end of each eligible session.

## Entry, exit and risk rules

Unless otherwise noted, bars are five-minute regular-session observations, quantity is the largest whole-share purchase within available cash after fees and the exit left over at expiry is a market sale at the last tradable bar open. No leverage or short exposure was enabled. Session data is restricted to the complete tapes admitted by the existing implementation. Fees are five basis points per side. The stress column charges a further two basis points on each side's observed turnover without rewriting trade history.

| Method | Setup and execution | Exit and risk |
|---|---|---|
| Noise Area Momentum | Half-hour reassessment beyond the historical same-slot noise band and VWAP | Exit on loss of the directional mandate, repeated signals allowed |
| VWAP Trend | Prior completed close crosses session HLC3 VWAP | Reassess every bar, flatten on loss of side, repeated signals allowed |
| Opening Gap Reversal | First close above $10 and SMA100 after a drop of at least 1.2 ATR14 versus previous close | Next open entry, exit at 09:45 |
| Opening Gap Fade | Prior close above SMA200, prior range at least 1%, open at least 0.5% below previous low | Next five-minute open, 0.5% stop and 1.5% target relative to fill |
| Opening Gap Continuation | Open above previous high | First subsequent open to expiry |
| Opening Session Momentum | Positive first half-hour change versus prior close | Enter the final half hour, expire that session |
| VWAP and EMA Pullback | Rising EMA20 above VWAP, pullback, bullish recovery and later break of recovery high | Stop at pullback low, 1.5R target |
| ORB VWAP Retest | Break 15-minute high then retest VWAP and close above VWAP and EMA9 | ATR stop and 1.5R target |
| Bollinger Reversion | Close below EMA50 and below 98.5% of lower band with source volume gate | Reversion to midpoint, ATR stop and 1.5R bracket |
| MACD Band Momentum | Positive MACD above signal, increasing upper band, RSI7 above 70 through 80 | Exit on RSI above 80 or MACD deterioration, ATR stop and 1.5R bracket |
| Sweep and FVG | Thirty-minute sweep of prior low and confirmed inversion of a recent three-bar gap | Stop five basis points beyond the sweep and target twice risk |
| Volume Surge | Candle volume at least three times prior six-bar average with a positive 30 bp body | 30 minutes or scheduled late-session exit |
| MFI Divergence | Lower low versus prior 12 bars with stronger MFI14 in oversold zone | MFI midpoint, 30 minutes or scheduled late-session exit |
| Bateman | Published five-minute opening breakout signal with next-open entry | $200 risk budget, no more than 5% of account or $50,000. Source bracket shifted to fill and breakeven-plus-one-cent protection after sufficient progress |
| Saarva | Fifteen-minute confirmation and pending limit up to 11:40 | 1% risk budget, stop and 1.5R target, protection on next 15-minute interval |
| Ascendro | Published break-and-retest scanner, stop entry, repeated entries allowed | 10% risk budget, source bracket, refuse an already-passed target |
| Pderer | Positive opening candle, $5 floor, average volume at least 1M, ATR14 at least $0.50, buy-stop at high | Stop at 10% of prior ATR from actual fill |
| Brusco | Positive first candle and second open above opposite extreme | Opening-low stop and ten times initial risk target |
| Opening-range reference | Positive first candle with the price, volume and ATR gates, stop entry at high | 1% risk budget, 0.1 ATR stop, capped by available cash |
| Opening-range reference with Market Memory | Same opening order and sizing | Prior completed bar tests confirmed profitable Harvest contact, original stop takes priority |

The four morning scalpers use the existing 30–60 minute execution window, the existing time mandate of six bars or window end, and the original stop-first handling. R denotes the initial per-share risk. None of the momentum, gap or opening controls was relabeled as a dip strategy simply because it made money. No-fill controls remain visible.

## Scope and exclusions

All 360 completed day controls were reused in the original annual review. Matching the dedicated smaller reserve required 360 separate standalone replays for the evaluation window. Hosted accounts reused unchanged signal and management rules with a gate on confirmed primary swing ownership. If no session was authorized the hosted result was zero exposure. The primary parents had only opening market executions, so there was no unobserved intraday swing exit in those 360 hosted alternatives. Secondary Channel 20/10 parents can stop intraday and were tested with the dedicated event-aware scalper. The day-only parent gate was not applied to them because authorizing the whole day would be unsafe after an intraday stop. Unimplemented public ideas, signal-only observations and sources requiring incompatible inputs were not treated as completed bots.

No portfolio combination, forecasting signal, short selling, options execution, or trading activation is included in these results. Available instruments and trade-time eligibility remain those of the saved annual universe.
