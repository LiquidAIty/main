# Standardized Confidence Count evidence

## 1. Frozen roster

The input manifest uses the 16 exact directional IDs and two separate GARCH IDs in the completed [quantile-free study audit](../profit16-quantile-free-fitness/input-audit.json). The original 1,144 replay receipts, dated forecasts and trade identities remain the reference.

## 2. Seven resolved next-candle outcomes

Each market starts with the same seven target sessions for all directional models. The expected initialization is 112 one-candle requests per ticker. The saved evidence supplied 109 matched answers on SPY, 108 on GLD and 111 on USO. A model with a missing answer begins contributing fitted weight after seven eligible answers resolve. It retains its latest seven once initialized. A resolved answer is deduplicated by target and must be available by the decision cutoff, before the order for the next open.

The replay preserves the prior 15-observation decay half-life, normalized recency weights, correctness definitions and neutral votes. It uses the existing weighting function. Fitness OFF takes each available original signed vote at full magnitude. [Shared targets, missing answers and first readiness](initialization-audit.json)

## 3. One immediate vote and one extended path

An ordinary model supplies one future candle. A Kronos request uses the existing configurable `countPathHorizon` and supplies its next-candle vote plus later-candle sizing terms. The tested setting is seven candles in one request. The immediate vote includes Kronos once. Each later term uses the existing consecutive-candle direction and factor of `2^(1−lead)`.

The pinned tokenizer and forecast checkpoint reproduced the same first-candle vote from a one- and seven-candle request at the first annual origin for each ticker. Matching projected closes were within $0.0001 and the number of valid first-candle samples agreed. The three pairs used local checkpoints and saved inputs. The fresh projected price differed from the old saved price on SPY and USO, although the archived first vote still agreed in all three cases. The replays use the original archive values and keep missing per-lead data as missing. The first-candle check covers the pinned 40-candle input and the tested one- and seven-candle horizons. [Paired local diagnostic results](kronos-prefix.json)

All 753 annual origins had saved seven-candle paths. No additional paths were required for the study. Some individual leads were malformed or remained unresolved at the study cutoff. The accuracy table reports a denominator per lead. Initialization needs seven single-candle Kronos requests, yielding seven projected candles instead of 49 during initialization. The standardized scalar factor also removes the six earlier path requests previously budgeted to grade every lead separately.

## 4. Volatility agreement

Both arms use the same saved GARCH and GJR-GARCH votes. The existing doubler checks whether both have eligible positive forecasts. Dropping the adaptive Fit Factor check changed zero actual multiplier decisions across the tested dates. Six dates changed from unavailable to a negative agreement decision. Both results left the multiplier off. This equivalence is evidence from the archive. The two estimators still require their historical input candles, and other markets may contain different startup or coverage conditions. [Multiplier audit](volatility-audit.json)

## 5. Conditional forecast correctness

Every eligible ticker and origin occurs once per horizon and fitness setting. Agreement compares the original Kronos first-candle sign with the sign of the other 15 weighted forecasts. Missing direction evidence has its own state. Lead 1 grades movement from the origin. Later leads in the primary table grade consecutive predicted closes against the consecutive realized closes. A second table basis measures each forecast close relative to its origin, which answers a different question.

Conditional lift compares agreeing accuracy with all resolved forecasts at the same lead. The 95% lift intervals use 2,000 resamples of circular seven-session blocks. The pooled intervals resample the same dates across markets to retain joint market moves. The intervals are per lead and do not adjust for comparing several horizons. The strength check splits agreeable origins by the absolute other-model Count within each ticker and fitness setting. Stronger agreement produced no consistent monotonic improvement. [Accuracy and uncertainty](conditional-accuracy.csv) · [Agreement strength](agreement-strength.csv) · [Individual origins](agreement-origins.csv)

## 6. Exact sizing comparison

A uses immediate Count for both authorization and sizing. B also adds all available decayed later Kronos terms. C adds those later terms only on immediate agreement. A single Kronos Fit Factor applies to its immediate and later directions. The immediate authorization remains identical across the three arms within each fitness setting. The original evaluator still requires a positive immediate position-relative Count before adding.

Each of the 753 annual OFF-B input rows exactly matched its existing full-vote unconditional receipt inputs. Those account results are reusable. The earlier seven-outcome receipts remain a comparator for the change from per-lead fitting to one factor and the standardized initialization. The new replays use the original entries, exits, pyramiding mechanics, fees, capital, volatility agreement and risk constraints.
