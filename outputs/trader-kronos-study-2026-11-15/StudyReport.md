# Kronos and comparator study

Evidence snapshot: 2026-11-16T10:20:04.257781+00:00

615 distinct completed Kronos executions retained. 400/400 fixed development and 0/400 fixed confirmation forecasts. This report is partial until the planned coverage and checks finish.

## A. Bottom line

No operating configuration or trading edge is declared from this parameter search. The owner changed the objective to bounded factor characterization. Failed and invalid outputs remain in the dataset. Seeds and paths are not independent market windows.

## B. Implementation and paper alignment

Kronos uses the pinned upstream model/tokenizer pair and authentic predict_batch samples. The mean is the arithmetic mean of samples; the valid-path display cohort is separately scored. The small checkpoint is the paper-aligned primary model; mini is a paired control, not the paper benchmark. Hourly/daily contexts and T0.6/p0.9/N10 follow the paper task settings. Weekly48/H5/T0.5/p0.75/N16 is a custom experiment.

The source audit reconstructed the initial owner SHA256 values after removing only the two reviewed study-read/saved-cutoff additions in memory. Original data are not rewritten. Calendar availability, window identity, checkpoint and complete input snapshots are checked before new stages.

Chronos-Bolt Tiny is a different model: its plotted point estimate is its native median, never mislabeled as a Kronos-style ensemble mean. GARCH is conditional variance, not direction. GaussianNB is a normalized-close pattern classifier with uncalibrated scores.

## C. Fixed-setting market results

| Split | Model | Market | Frame | Moving | Raw hits | Usable hits / coverage | Trend baseline hits | MAE / flat, usable |
|---|---|---|---|---:|---:|---:|---:|---:|
| development | small | AAPL | 1Day | 10 | 6 | 5 / 9 | 5 | 1.118 |
| development | small | AAPL | 1Hour | 10 | 6 | 4 / 8 | 4 | 0.968 |
| development | small | AAPL | 1Week | 10 | 6 | 6 / 10 | 4 | 0.964 |
| development | small | AAPL | 2Hour | 10 | 3 | 3 / 10 | 5 | 1.076 |
| development | small | AAPL | 4Hour | 10 | 6 | 4 / 7 | 6 | 1.096 |
| development | small | JNJ | 1Day | 10 | 7 | 4 / 5 | 4 | 1.067 |
| development | small | JNJ | 1Hour | 10 | 4 | 2 / 5 | 4 | 1.286 |
| development | small | JNJ | 1Week | 10 | 1 | 1 / 10 | 6 | 1.230 |
| development | small | JNJ | 2Hour | 10 | 6 | 3 / 4 | 5 | 0.963 |
| development | small | JNJ | 4Hour | 10 | 4 | 3 / 5 | 5 | 0.931 |
| development | small | JPM | 1Day | 10 | 5 | 3 / 6 | 3 | 1.044 |
| development | small | JPM | 1Hour | 10 | 5 | 5 / 10 | 6 | 1.130 |
| development | small | JPM | 1Week | 10 | 7 | 7 / 10 | 6 | 0.945 |
| development | small | JPM | 2Hour | 10 | 7 | 7 / 8 | 4 | 1.005 |
| development | small | JPM | 4Hour | 10 | 3 | 1 / 4 | 7 | 1.159 |
| development | mini | RDW | 1Day | 10 | 3 | 2 / 5 | 5 | 1.056 |
| development | small | RDW | 1Day | 10 | 3 | 2 / 7 | 5 | 1.330 |
| development | mini | RDW | 1Hour | 10 | 4 | 3 / 8 | 4 | 1.167 |
| development | small | RDW | 1Hour | 10 | 4 | 4 / 6 | 4 | 0.994 |
| development | mini | RDW | 1Week | 10 | 4 | 4 / 10 | 5 | 1.031 |
| development | small | RDW | 1Week | 10 | 3 | 3 / 10 | 5 | 0.973 |
| development | mini | RDW | 2Hour | 9 | 3 | 1 / 4 | 5 | 1.240 |
| development | small | RDW | 2Hour | 9 | 2 | 1 / 3 | 5 | 0.940 |
| development | mini | RDW | 4Hour | 10 | 5 | 3 / 7 | 3 | 1.002 |
| development | small | RDW | 4Hour | 10 | 5 | 3 / 7 | 3 | 1.093 |
| development | mini | SPY | 1Day | 10 | 5 | 4 / 4 | 5 | 0.844 |
| development | small | SPY | 1Day | 10 | 7 | 3 / 5 | 5 | 0.953 |
| development | mini | SPY | 1Hour | 9 | 6 | 3 / 4 | 5 | 1.188 |
| development | small | SPY | 1Hour | 9 | 5 | 3 / 5 | 5 | 0.973 |
| development | mini | SPY | 1Week | 10 | 8 | 8 / 10 | 6 | 1.001 |
| development | small | SPY | 1Week | 10 | 8 | 8 / 10 | 6 | 0.956 |
| development | mini | SPY | 2Hour | 10 | 2 | 1 / 5 | 3 | 1.165 |
| development | small | SPY | 2Hour | 10 | 3 | 1 / 4 | 3 | 1.532 |
| development | mini | SPY | 4Hour | 10 | 6 | 2 / 4 | 5 | 1.164 |
| development | small | SPY | 4Hour | 10 | 5 | 3 / 5 | 5 | 1.105 |
| development | small | XOM | 1Day | 10 | 6 | 5 / 8 | 7 | 1.039 |
| development | small | XOM | 1Hour | 10 | 4 | 2 / 5 | 7 | 0.995 |
| development | small | XOM | 1Week | 10 | 7 | 7 / 10 | 4 | 1.000 |
| development | small | XOM | 2Hour | 10 | 6 | 1 / 2 | 3 | 1.088 |
| development | small | XOM | 4Hour | 10 | 2 | 0 / 4 | 4 | 1.237 |

Usable coverage requires at least75% coherent complete paths under the unchanged existing rule. Raw direction does not establish valid OHLC for Supertrend. A ratio below1 beats the unchanged-price error baseline. Counts are small and paired across shared dates.

## D. Factors and bounds

Input context16–400; temperature0.3–1.5; top-p0.5–1; top-k0,1,2,5,10,50; sample counts1,4,8,10,16; seeds443–447. One-factor upper context probes are160/128/180/128/128 for1H/2H/4H/1D/1W. Context400 occurs in mixed cases with≤8 samples, not an isolated400-context test. Positive top-k replaces top-p; top-k1 is greedy, so repeated seeds are one effective configuration.

factor-effects.csv records exact baseline/changed values, terminal-return/bias/curve/wick/error deltas, validity and Supertrend changes. Mixed-case associations cannot be interpreted as isolated causal effects. No too-high→lower-X correction rule has been established.

## E. What works, fails and remains unknown

Real model execution, retained raw samples, aligned frozen targets and fixed-setting cross-market comparisons work. Some individual historical fits are good and others fail under identical settings. A passing mean-price fit is not equivalent to detecting a Supertrend reversal. supertrend-events.csv counts flips, missed and false events separately; no-reversal windows demonstrate continuation only.

GARCH primary benchmark: 578/600 available windows, squared percent log-return residuals, compared with constant pre-cutoff variance. Lower-source results currently mean observed-increment RV, not certified complete realized variance. No band-containment scoring is used.

## F. Conditional use and paper backtest

A proposed signal must earn its place against simpler baselines on separate windows. replay-gates.csv applies prior-window gates only to the next truly adjacent window; no gap is bridged and no current target decides its own admission. Gate hybrids are offline diagnostics, not a deployed fallback. The combined two-model/Supertrend/POC/SR/GARCH paper strategy is not yet executed. No broker orders were placed.

## G. Exact evidence and limitations

Raw immutable results: trials/<case>.json and trials.jsonl. Frozen source: data/, windows.json, manifest.json. Full source revision check: method-revision.json. Factor design: parameter-matrix.json. Complete export inventory: coverage.json. Other real-model outputs: bolt/, pattern/, garch/. The original study and protected records remain separate and must pass final hash/readback verification.

Remaining: complete run budget, independent confirmation coverage, tokenizer reconstruction diagnostics, lower-RV source coverage, final preservation readback, loaded selector screenshots and offline paper backtest. Runtime wall measurements include long pauses/host contention and are not clean latency benchmarks.

Sources: [Kronos paper](https://arxiv.org/abs/2508.02739), [Kronos upstream](https://github.com/shiyu-coder/Kronos), [Chronos-Bolt](https://huggingface.co/amazon/chronos-bolt-tiny), [Supertrend](https://www.tradingview.com/support/solutions/43000634738-supertrend/).
