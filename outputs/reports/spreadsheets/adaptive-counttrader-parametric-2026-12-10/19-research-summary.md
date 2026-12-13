# Adaptive CountTrader component study

December 1, 2025 through November 30, 2026. SPY, GLD and USO used independent $100,000 accounts and retained five-minute observations.
42 native controls and 123 annual accounts reconciled to saved Quant receipts.
All annual comparisons are retrospective. The two chronological blocks test consistency.

## Executed native controls

| Strategy | Net annual P&L | Gross losses | Loss-adjusted utility | Closed episodes |
|---|---:|---:|---:|---:|
| Gap Fade | 4,643.72 | 20,239.03 | -15,595.31 | 55 |
| Existing CountTrader | 2,306.31 | 1,840.23 | 466.08 | 12 |
| Ascendro Break and Retest | 166.26 | 482.78 | -316.52 | 2 |
| VWAP Reclaim | -297.05 | 453.27 | -750.32 | 249 |
| Opening Gap Reversal | -1,495.97 | 3,260.11 | -4,756.08 | 14 |
| Bateman ORB | -2,762.64 | 9,408.23 | -12,170.86 | 581 |
| Gap Continuation | -11,107.20 | 100,653.71 | -111,760.90 | 215 |
| Stocks in Play | -16,704.75 | 32,490.31 | -49,195.05 | 132 |
| Pderer ORB | -24,171.38 | 84,832.07 | -109,003.45 | 350 |
| Saarva ORB | -25,119.27 | 66,162.19 | -91,281.46 | 329 |
| Brusco Opening Bias | -32,200.58 | 88,259.90 | -120,460.47 | 374 |
| Noise Area Momentum | -33,563.18 | 77,074.35 | -110,637.54 | 333 |
| Opening Session Momentum | -34,384.30 | 49,296.29 | -83,680.59 | 404 |
| VWAP Trend | -181,774.31 | 354,499.18 | -536,273.49 | 2924 |

## Evidence coverage

9 genuine matching Count-entry filter replays were recovered from the saved annual archive.
448 retained-episode screens passed both chronological blocks on gross-loss reduction and net P&L while retaining at least half of opportunities and ten episodes per block.
The directional, payoff-distance and episode tables retain actual observed prices and distinguish opportunity time from an actual fill.
Exposure and early-exit experiments on retained entry episodes use observed five-minute opening prices and proportional fees. They do not recreate unrelated new opportunities after skipped or shortened trades.
Signed-volume direction in the liquidity region uses candle-direction and OHLCV range allocation. The source archive contains five-minute observations. One-minute signals, signed individual prints and time spent at individual prices remain unmeasured.

## Proprietary and unsupported variants

- Opening Drive. No separate complete pinned Opening Drive execution rule was retained. The standardized opening candle is graded separately.
- Opening Range Failure. The standardized 15-minute range-failure feature is graded. A source-faithful native order and risk configuration has not been pinned.
- Opening Reversal. The pinned gap reversal has a completed baseline. A separately named generic reversal lacks a retained native definition.

## Proposed implementation scope

Retain the opening signal, the directional Count gate, native sizing, native stop and the configured exchange deadline as independently switchable research components. Keep the liquidity and volatility parameters provisional until a complete order-level comparison supports their promotion.
Trade pressure and forecasting mathematics remain separate. The forecast source and no-signal behavior appear in the exported settings.
The complete annual benchmark was previously inspected, so an unseen paper or later historical window is required before validating selected policies.

## Quantitative findings

33 new executed Count policy receipts are included as of this package.

### Forecast and opening direction

- chronos2.sequence had 54.2% balanced close-to-close accuracy across 753 observations.
- mlp.direction had 53.5% balanced close-to-close accuracy across 753 observations.
- ets.return had 52.1% balanced close-to-close accuracy across 753 observations.
- nlinear.return had 51.8% balanced close-to-close accuracy across 753 observations.
- quantile.quantiles had 51.5% balanced close-to-close accuracy across 753 observations.
- Gap Fade had 65.2% balanced accuracy at 60 minutes across 73 distinct ticker sessions.
- Brusco Opening Bias had 52.2% balanced accuracy at 60 minutes across 749 distinct ticker sessions.
- Pderer ORB had 52.2% balanced accuracy at 60 minutes across 749 distinct ticker sessions.
- opening_5m had 52.2% balanced accuracy at 60 minutes across 749 distinct ticker sessions.
- hourly_5h had 51.6% balanced accuracy at 60 minutes across 744 distinct ticker sessions.

### Position and management comparisons

- Volatility screen V1 garch.variance improved gross losses and kept or improved net profit in 26 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V1 gjr.variance improved gross losses and kept or improved net profit in 28 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V1 markov.variance improved gross losses and kept or improved net profit in 21 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V2 garch.variance improved gross losses and kept or improved net profit in 29 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V2 gjr.variance improved gross losses and kept or improved net profit in 30 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V2 markov.variance improved gross losses and kept or improved net profit in 31 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V3 garch.variance improved gross losses and kept or improved net profit in 31 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V3 gjr.variance improved gross losses and kept or improved net profit in 30 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V3 markov.variance improved gross losses and kept or improved net profit in 29 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V4 garch.variance improved gross losses and kept or improved net profit in 29 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V4 gjr.variance improved gross losses and kept or improved net profit in 27 of 31 eligible annual strategy and ticker comparisons.
- Volatility screen V4 markov.variance improved gross losses and kept or improved net profit in 28 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen L1 improved gross losses and kept or improved net profit in 12 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen L2 improved gross losses and kept or improved net profit in 20 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen L3 improved gross losses and kept or improved net profit in 18 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen L4 improved gross losses and kept or improved net profit in 14 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen L5 improved gross losses and kept or improved net profit in 14 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen entry-L1 improved gross losses and kept or improved net profit in 22 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen entry-L2 improved gross losses and kept or improved net profit in 22 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen entry-L3 improved gross losses and kept or improved net profit in 18 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen entry-L4 improved gross losses and kept or improved net profit in 16 of 31 eligible annual strategy and ticker comparisons.
- Liquidity screen entry-L5 improved gross losses and kept or improved net profit in 13 of 31 eligible annual strategy and ticker comparisons.
- Holding screen T1 improved gross losses and kept or improved net profit in 22 of 31 eligible annual strategy and ticker comparisons.
- Holding screen T2 improved gross losses and kept or improved net profit in 14 of 31 eligible annual strategy and ticker comparisons.
- Holding screen T3 improved gross losses and kept or improved net profit in 12 of 31 eligible annual strategy and ticker comparisons.
- Holding screen T4 improved gross losses and kept or improved net profit in 12 of 31 eligible annual strategy and ticker comparisons.
- Holding screen T5 improved gross losses and kept or improved net profit in 21 of 31 eligible annual strategy and ticker comparisons.
- Trend screen ER improved gross losses and kept or improved net profit in 12 of 31 eligible annual strategy and ticker comparisons.

### Components to carry forward

448 paired screens passed the predeclared activity and chronological comparison checks.
1 new executed Count replays reduced gross losses, retained or improved net profit, finished profitable and had at least 20 episodes.
The approved choice set for a later optimizer is restricted to settings that survive a subsequent matched order-level comparison. Recorded screen results are prioritization evidence.
- VWAP Trend USO entry-L2 saved 48,872.68 in realized episode losses, with net P&L change +16,309.78.
- VWAP Trend USO entry-L1 saved 34,566.26 in realized episode losses, with net P&L change +6,998.78.
- VWAP Trend SPY V4 gjr.variance saved 34,204.69 in realized episode losses, with net P&L change +21,472.31.
- VWAP Trend SPY V4 garch.variance saved 32,790.63 in realized episode losses, with net P&L change +21,819.81.
- VWAP Trend USO T1 saved 32,336.47 in realized episode losses, with net P&L change +12,450.59.
- VWAP Trend SPY entry-L2 saved 30,567.60 in realized episode losses, with net P&L change +25,046.92.
- VWAP Trend USO V1 garch.variance saved 28,077.37 in realized episode losses, with net P&L change +10,456.61.
- VWAP Trend USO V1 gjr.variance saved 25,534.74 in realized episode losses, with net P&L change +7,809.79.
