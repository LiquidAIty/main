# Offline discovery — measured snapshot

Generated 20261116T182551Z. Development results only; not a trading-edge claim.

2352 receipts; 63 candidates with successful outputs; 20 timeframe/date windows.

Different symbols, methods and seeds on one market period are not independent experiments. Four-date Stage A cells do not receive a reliability interval.

All previously inspected windows remain development. True untouched later-period confirmation is not available in this frozen dataset.

## barrier

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-barrier-shape-pooled | 1Hour | 1/1 | 0.75046 | 0.883721 | -0.133261 |
| analogue-barrier-shape-pooled | 1Week | 1/1 | 0.750783 | 0.396971 | 0.353812 |
| kronos-small-barrier-sample_distribution-zero_shot | 1Hour | 1/1 | 0.75046 | 2 | -1.24954 |
| kronos-small-barrier-sample_distribution-zero_shot | 1Week | 1/1 | 0.750783 | 1.64844 | -0.897654 |
| logistic-barrier-candle-pooled | 1Day | 24/24 | 0.689792 | 0.718625 | -0.0288331 |
| logistic-barrier-candle-pooled | 1Hour | 24/24 | 0.626641 | 0.593722 | 0.0329189 |
| logistic-barrier-candle-pooled | 1Week | 24/24 | 0.684977 | 0.722163 | -0.037186 |
| logistic-barrier-candle-pooled | 2Hour | 24/24 | 0.685429 | 0.637337 | 0.0480913 |
| logistic-barrier-candle-pooled | 4Hour | 24/24 | 0.676088 | 0.700087 | -0.0239997 |
| mlp-barrier-candle-pooled | 1Hour | 1/1 | 0.75046 | 0.881469 | -0.131009 |
| mlp-barrier-candle-pooled | 1Week | 1/1 | 0.750783 | 1.17555 | -0.424764 |

## breakout

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| logistic-breakout-candle-pooled | 1Day | 3/24 | 0.324479 | 0.134481 | 0.218642 |
| logistic-breakout-candle-pooled | 1Hour | 4/24 | 0.345389 | 0.456795 | -0.111406 |
| logistic-breakout-candle-pooled | 1Week | 0/24 | — | — | — |
| logistic-breakout-candle-pooled | 2Hour | 3/24 | 0.604627 | 0.134972 | 0.448759 |
| logistic-breakout-candle-pooled | 4Hour | 2/24 | 0.39637 | 0.115643 | 0.280727 |

## direction

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-direction-shape-single | 1Hour | 1/1 | 0.472941 | 0.468361 | 0.00457985 |
| analogue-direction-shape-single | 1Week | 1/1 | 0.379294 | 0.506667 | -0.127373 |
| change_logistic-direction-market-pooled | 1Hour | 1/1 | 0.472941 | 0.342584 | 0.130357 |
| change_logistic-direction-market-pooled | 1Week | 1/1 | 0.379294 | 0.53699 | -0.157696 |
| frozen_inversion-direction-oos_predictions-pooled | 1Hour | 0/1 | — | — | — |
| frozen_inversion-direction-oos_predictions-pooled | 1Week | 0/1 | — | — | — |
| hmm-direction-returns-single | 1Hour | 1/1 | 0.472941 | 0.492696 | -0.0197554 |
| hmm-direction-returns-single | 1Week | 1/1 | 0.379294 | 0.229386 | 0.149907 |
| kronos-small-direction-sample_distribution-zero_shot | 1Hour | 1/1 | 0.472941 | 1.52 | -1.04706 |
| kronos-small-direction-sample_distribution-zero_shot | 1Week | 1/1 | 0.379294 | 0.867188 | -0.487894 |
| lightgbm-direction-market-pooled | 1Hour | 0/24 | — | — | — |
| lightgbm-direction-market-pooled | 2Hour | 0/24 | — | — | — |
| logistic-direction-market-pooled | 1Day | 24/24 | 0.656127 | 0.671244 | -0.0151176 |
| logistic-direction-market-pooled | 1Hour | 24/24 | 0.687749 | 0.641535 | 0.0462143 |
| logistic-direction-market-pooled | 1Week | 24/24 | 0.612429 | 0.711572 | -0.0991433 |
| logistic-direction-market-pooled | 2Hour | 24/24 | 0.647745 | 0.613639 | 0.0341054 |
| logistic-direction-market-pooled | 4Hour | 24/24 | 0.685584 | 0.718286 | -0.0327021 |
| logistic-direction-returns-single | 1Day | 24/24 | 0.656127 | 0.743929 | -0.0878022 |
| logistic-direction-returns-single | 1Hour | 24/24 | 0.687749 | 0.722051 | -0.0343021 |
| logistic-direction-returns-single | 1Week | 24/24 | 0.612429 | 0.63934 | -0.0269119 |
| logistic-direction-returns-single | 2Hour | 24/24 | 0.647745 | 0.673877 | -0.0261322 |
| logistic-direction-returns-single | 4Hour | 24/24 | 0.685584 | 0.705344 | -0.0197597 |
| mlp-direction-market-pooled | 1Hour | 1/1 | 0.472941 | 0.802038 | -0.329097 |
| mlp-direction-market-pooled | 1Week | 1/1 | 0.379294 | 0.743937 | -0.364643 |
| mlp-direction-returns-pooled | 1Hour | 1/1 | 0.472941 | 0.348743 | 0.124198 |
| mlp-direction-returns-pooled | 1Week | 1/1 | 0.379294 | 1.05044 | -0.671145 |

## excess

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-excess-market-pooled | 1Hour | 1/1 | 0 | 0.00230881 | -0.00230881 |
| analogue-excess-market-pooled | 1Week | 1/1 | 0 | 0.0269921 | -0.0269921 |
| kronos-small-excess-ohlcv-zero_shot | 1Hour | 1/1 | 0 | 0 | 0 |
| kronos-small-excess-ohlcv-zero_shot | 1Week | 1/1 | 0 | 0 | 0 |
| mlp-excess-market-pooled | 1Hour | 1/1 | 0 | 0.00547906 | -0.00547906 |
| mlp-excess-market-pooled | 1Week | 1/1 | 0 | 0.0479088 | -0.0479088 |
| ridge-excess-market-pooled | 1Day | 24/24 | 0.0592492 | 0.0612319 | -0.00198268 |
| ridge-excess-market-pooled | 1Hour | 24/24 | 0.0138992 | 0.0130466 | 0.000852618 |
| ridge-excess-market-pooled | 1Week | 24/24 | 0.0621771 | 0.0693412 | -0.00716412 |
| ridge-excess-market-pooled | 2Hour | 24/24 | 0.0225727 | 0.0219392 | 0.000633485 |
| ridge-excess-market-pooled | 4Hour | 24/24 | 0.041452 | 0.0423996 | -0.000947614 |

## mae

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| ridge-mae-candle-pooled | 1Day | 24/24 | 0.0427237 | 0.0455258 | -0.00280211 |
| ridge-mae-candle-pooled | 1Hour | 24/24 | 0.00947818 | 0.00747328 | 0.0020049 |
| ridge-mae-candle-pooled | 1Week | 24/24 | 0.0519299 | 0.0629774 | -0.0110475 |
| ridge-mae-candle-pooled | 2Hour | 24/24 | 0.0158255 | 0.0131378 | 0.00268776 |
| ridge-mae-candle-pooled | 4Hour | 24/24 | 0.0354578 | 0.0359151 | -0.000457283 |

## mfe

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| kronos-small-mfe-sample_distribution-zero_shot | 1Hour | 1/1 | 0.00357357 | 0.0017123 | 0.00186127 |
| kronos-small-mfe-sample_distribution-zero_shot | 1Week | 1/1 | 0.0198463 | 0.00207659 | 0.0177697 |
| ridge-mfe-candle-pooled | 1Day | 24/24 | 0.0475787 | 0.0548451 | -0.00726647 |
| ridge-mfe-candle-pooled | 1Hour | 24/24 | 0.010943 | 0.00969612 | 0.00124692 |
| ridge-mfe-candle-pooled | 1Week | 24/24 | 0.0440457 | 0.0504083 | -0.00636254 |
| ridge-mfe-candle-pooled | 2Hour | 24/24 | 0.0112331 | 0.0125972 | -0.00136411 |
| ridge-mfe-candle-pooled | 4Hour | 24/24 | 0.0388252 | 0.039893 | -0.00106778 |

## quantiles

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-quantiles-shape-single | 1Hour | 1/1 | 0.00119225 | 0.000998899 | 0.000193353 |
| analogue-quantiles-shape-single | 1Week | 1/1 | 0.00435167 | 0.00668545 | -0.00233379 |
| bolt-quantiles-levels-zero_shot | 1Hour | 1/1 | 0.00119225 | 0.000870476 | 0.000321776 |
| bolt-quantiles-levels-zero_shot | 1Week | 1/1 | 0.00435167 | 0.00624197 | -0.00189031 |
| empirical-quantiles-returns-single | 1Hour | 1/1 | 0.00119225 | 0.00119225 | 0 |
| empirical-quantiles-returns-single | 1Week | 1/1 | 0.00435167 | 0.00435167 | 0 |
| quantile-quantiles-returns-pooled | 1Hour | 24/24 | 0.00517419 | 0.00526781 | -9.3614e-05 |
| quantile-quantiles-returns-pooled | 2Hour | 18/18 | 0.00785452 | 0.0077668 | 8.77209e-05 |

## range

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| lightgbm-range-candle-pooled | 1Hour | 1/1 | 0.00296172 | 0.00621494 | -0.00325321 |
| lightgbm-range-candle-pooled | 1Week | 1/1 | 0.0177824 | 0.0201741 | -0.00239171 |
| ridge-range-candle-pooled | 1Day | 24/24 | 0.0286777 | 0.0842838 | -0.0556061 |
| ridge-range-candle-pooled | 1Hour | 24/24 | 0.0116318 | 0.0123057 | -0.000673885 |
| ridge-range-candle-pooled | 1Week | 24/24 | 0.050759 | 0.502452 | -0.451693 |
| ridge-range-candle-pooled | 2Hour | 24/24 | 0.0197099 | 0.0123747 | 0.00733526 |
| ridge-range-candle-pooled | 4Hour | 24/24 | 0.0284776 | 0.0395305 | -0.0110529 |

## return

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-return-market-pooled | 1Hour | 1/1 | 0.00132777 | 0.000113704 | 0.00121407 |
| analogue-return-market-pooled | 1Week | 1/1 | 0.0106355 | 0.0819336 | -0.0712981 |
| ar-return-returns-single | 1Day | 24/24 | 0.058901 | 0.0609205 | -0.00201954 |
| ar-return-returns-single | 1Hour | 24/24 | 0.0136818 | 0.0147914 | -0.00110961 |
| ar-return-returns-single | 1Week | 24/24 | 0.0640347 | 0.0674543 | -0.00341954 |
| ar-return-returns-single | 2Hour | 24/24 | 0.0242943 | 0.0243471 | -5.2728e-05 |
| ar-return-returns-single | 4Hour | 24/24 | 0.0431658 | 0.0427157 | 0.000450119 |
| arima-return-levels-single | 1Day | 24/24 | 0.058901 | 0.0606486 | -0.00174756 |
| arima-return-levels-single | 1Hour | 21/24 | 0.0136136 | 0.0146283 | -0.0011688 |
| arima-return-levels-single | 1Week | 22/24 | 0.0666182 | 0.0650778 | 0.00150407 |
| arima-return-levels-single | 2Hour | 19/24 | 0.0223553 | 0.0224264 | -1.78507e-05 |
| arima-return-levels-single | 4Hour | 19/24 | 0.0405419 | 0.0402797 | 0.000756883 |
| bias-return-oos_predictions-single | 1Hour | 0/1 | — | — | — |
| bias-return-oos_predictions-single | 1Week | 0/1 | — | — | — |
| bolt-return-levels-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00131941 | 8.35994e-06 |
| bolt-return-levels-zero_shot | 1Week | 1/1 | 0.0106355 | 0.0144852 | -0.00384966 |
| bolt-return-returns-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00214259 | -0.00081482 |
| bolt-return-returns-zero_shot | 1Week | 1/1 | 0.0106355 | 0.00547156 | 0.00516398 |
| bolt-return-scaled_returns-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00134819 | -2.04184e-05 |
| bolt-return-scaled_returns-zero_shot | 1Week | 1/1 | 0.0106355 | 0.00487056 | 0.00576497 |
| change_ridge-return-returns-pooled | 1Hour | 1/1 | 0.00132777 | 0.000853856 | 0.000473914 |
| change_ridge-return-returns-pooled | 1Week | 1/1 | 0.0106355 | 0.0020632 | 0.00857233 |
| chronos2-return-levels-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00154035 | -0.00021258 |
| chronos2-return-levels-zero_shot | 1Week | 1/1 | 0.0106355 | 0.0201218 | -0.00948627 |
| chronos2-return-market-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00163352 | -0.000305749 |
| chronos2-return-market-zero_shot | 1Week | 1/1 | 0.0106355 | 0.0183695 | -0.00773399 |
| chronos2-return-returns-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00267267 | -0.0013449 |
| chronos2-return-returns-zero_shot | 1Week | 1/1 | 0.0106355 | 0.000349338 | 0.0102862 |
| elasticnet-return-market-pooled | 1Day | 24/24 | 0.058901 | 0.061075 | -0.00217405 |
| elasticnet-return-market-pooled | 1Hour | 24/24 | 0.0136818 | 0.0130365 | 0.000645282 |
| elasticnet-return-market-pooled | 1Week | 24/24 | 0.0640347 | 0.0851072 | -0.0210725 |
| elasticnet-return-market-pooled | 2Hour | 24/24 | 0.0242943 | 0.024528 | -0.000233656 |
| elasticnet-return-market-pooled | 4Hour | 24/24 | 0.0431658 | 0.0427446 | 0.000421259 |
| elasticnet-return-returns-single | 1Day | 24/24 | 0.058901 | 0.0654257 | -0.00652468 |
| elasticnet-return-returns-single | 1Hour | 24/24 | 0.0136818 | 0.0152734 | -0.00159164 |
| elasticnet-return-returns-single | 1Week | 24/24 | 0.0640347 | 0.0625797 | 0.00145509 |
| elasticnet-return-returns-single | 2Hour | 24/24 | 0.0242943 | 0.0225997 | 0.00169467 |
| elasticnet-return-returns-single | 4Hour | 24/24 | 0.0431658 | 0.0390231 | 0.00414275 |
| equal-return-oos_predictions-pooled | 1Hour | 0/1 | — | — | — |
| equal-return-oos_predictions-pooled | 1Week | 0/1 | — | — | — |
| ets-return-levels-single | 1Day | 24/24 | 0.058901 | 0.059499 | -0.000597978 |
| ets-return-levels-single | 1Hour | 24/24 | 0.0136818 | 0.0136702 | 1.16163e-05 |
| ets-return-levels-single | 1Week | 24/24 | 0.0640347 | 0.0660166 | -0.00198187 |
| ets-return-levels-single | 2Hour | 24/24 | 0.0242943 | 0.0236226 | 0.000671746 |
| ets-return-levels-single | 4Hour | 24/24 | 0.0431658 | 0.0417836 | 0.00138221 |
| kronos-mini-return-ohlcv-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00338613 | -0.00205836 |
| kronos-mini-return-ohlcv-zero_shot | 1Week | 1/1 | 0.0106355 | 0.00717046 | 0.00346507 |
| kronos-small-return-ohlcv-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00277666 | -0.00144889 |
| kronos-small-return-ohlcv-zero_shot | 1Week | 1/1 | 0.0106355 | 0.0113391 | -0.000703609 |
| locallevel-return-levels-single | 1Hour | 1/1 | 0.00132777 | 0.00321912 | -0.00189135 |
| locallevel-return-levels-single | 1Week | 1/1 | 0.0106355 | 0.0166596 | -0.00602408 |
| localtrend-return-levels-single | 1Hour | 1/1 | 0.00132777 | 0.00311232 | -0.00178455 |
| localtrend-return-levels-single | 1Week | 1/1 | 0.0106355 | 0.00375977 | 0.00687576 |
| markov-return-returns-single | 1Hour | 1/1 | 0.00132777 | 0.00237129 | -0.00104352 |
| markov-return-returns-single | 1Week | 1/1 | 0.0106355 | 0.00167252 | 0.00896302 |
| matrixprofile-return-shape-single | 1Hour | 1/1 | 0.00132777 | 0.000183923 | 0.00114385 |
| matrixprofile-return-shape-single | 1Week | 1/1 | 0.0106355 | 0.0593012 | -0.0486657 |
| mlp-return-returns-pooled | 1Hour | 1/1 | 0.00132777 | 0.00518242 | -0.00385465 |
| mlp-return-returns-pooled | 1Week | 1/1 | 0.0106355 | 0.00575235 | 0.00488319 |
| regime_combo-return-oos_predictions-pooled | 1Hour | 0/1 | — | — | — |
| regime_combo-return-oos_predictions-pooled | 1Week | 0/1 | — | — | — |
| ridge-return-returns-pooled | 1Day | 24/24 | 0.058901 | 0.0621089 | -0.00320788 |
| ridge-return-returns-pooled | 1Hour | 24/24 | 0.0136818 | 0.0135559 | 0.000125935 |
| ridge-return-returns-pooled | 1Week | 24/24 | 0.0640347 | 0.0706113 | -0.00657658 |
| ridge-return-returns-pooled | 2Hour | 24/24 | 0.0242943 | 0.0242658 | 2.84974e-05 |
| ridge-return-returns-pooled | 4Hour | 24/24 | 0.0431658 | 0.0421596 | 0.0010062 |
| ridge-return-returns-single | 1Day | 24/24 | 0.058901 | 0.0654593 | -0.00655834 |
| ridge-return-returns-single | 1Hour | 0/24 | — | — | — |
| ridge-return-returns-single | 1Week | 24/24 | 0.0640347 | 0.0627733 | 0.00126141 |
| ridge-return-returns-single | 2Hour | 6/24 | 0.024444 | 0.0228919 | 0.00155206 |
| ridge-return-returns-single | 4Hour | 24/24 | 0.0431658 | 0.0389455 | 0.00422033 |
| shrinkage-return-oos_predictions-pooled | 1Hour | 0/1 | — | — | — |
| shrinkage-return-oos_predictions-pooled | 1Week | 0/1 | — | — | — |
| stack-return-oos_predictions-pooled | 1Hour | 0/1 | — | — | — |
| stack-return-oos_predictions-pooled | 1Week | 0/1 | — | — | — |
| timesfm-return-levels-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00160393 | -0.000276162 |
| timesfm-return-levels-zero_shot | 1Week | 1/1 | 0.0106355 | 0.0238315 | -0.013196 |
| timesfm-return-returns-zero_shot | 1Hour | 1/1 | 0.00132777 | 0.00256406 | -0.00123629 |
| timesfm-return-returns-zero_shot | 1Week | 1/1 | 0.0106355 | 0.000243178 | 0.0103924 |

## reversal

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| logistic-reversal-candle-pooled | 1Day | 24/24 | 0.470356 | 0.46039 | 0.00996637 |
| logistic-reversal-candle-pooled | 1Hour | 24/24 | 0.438718 | 0.417388 | 0.0213303 |
| logistic-reversal-candle-pooled | 1Week | 24/24 | 0.532744 | 0.552857 | -0.0201127 |
| logistic-reversal-candle-pooled | 2Hour | 24/24 | 0.54256 | 0.499413 | 0.043147 |
| logistic-reversal-candle-pooled | 4Hour | 24/24 | 0.410212 | 0.381169 | 0.029043 |
| matrixprofile-reversal-shape-single | 1Hour | 1/1 | 0.741197 | 0.599773 | 0.141424 |
| matrixprofile-reversal-shape-single | 1Week | 1/1 | 0.414923 | 0.5 | -0.0850769 |

## tail

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| logistic-tail-market-pooled | 1Day | 24/24 | 0.161874 | 0.18421 | -0.0223364 |
| logistic-tail-market-pooled | 1Hour | 24/24 | 0.223561 | 0.206596 | 0.0169653 |
| logistic-tail-market-pooled | 1Week | 24/24 | 0.284809 | 0.377454 | -0.0926453 |
| logistic-tail-market-pooled | 2Hour | 24/24 | 0.281117 | 0.266929 | 0.014188 |
| logistic-tail-market-pooled | 4Hour | 24/24 | 0.0911502 | 0.0912961 | -0.000145947 |
| mlp-tail-market-pooled | 1Hour | 1/1 | 0.0451331 | 0.169888 | -0.124755 |
| mlp-tail-market-pooled | 1Week | 1/1 | 0.0394305 | 0.00532173 | 0.0341087 |
| student_t-tail-returns-single | 1Hour | 1/1 | 0.0451331 | 0.102605 | -0.0574714 |
| student_t-tail-returns-single | 1Week | 1/1 | 0.0394305 | 0.046818 | -0.00738753 |

## time_event

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| analogue-time_event-shape-single | 1Hour | 1/1 | 0.0765706 | 0.099375 | -0.0228044 |
| analogue-time_event-shape-single | 1Week | 1/1 | 0.606269 | 0.655556 | -0.0492868 |

## variance

| Candidate | TF | Available/scheduled | Baseline loss | Model loss | Paired improvement |
|---|---|---:|---:|---:|---:|
| egarch-variance-returns-single | 1Hour | 0/1 | — | — | — |
| egarch-variance-returns-single | 1Week | 1/1 | -6.26778 | -5.41324 | -0.854543 |
| ewma-variance-returns-single | 1Hour | 1/1 | -10.1016 | -9.82242 | -0.279155 |
| ewma-variance-returns-single | 1Week | 1/1 | -6.26778 | -5.7381 | -0.529684 |
| garch-variance-returns-single | 1Hour | 1/1 | -10.1016 | -9.91034 | -0.191241 |
| garch-variance-returns-single | 1Week | 1/1 | -6.26778 | -6.07752 | -0.19026 |
| gjr-variance-returns-single | 1Hour | 1/1 | -10.1016 | -9.84426 | -0.257323 |
| gjr-variance-returns-single | 1Week | 1/1 | -6.26778 | -5.56103 | -0.706753 |
| har_rv-variance-realized_variance-single | 1Hour | 0/1 | — | — | — |
| har_rv-variance-realized_variance-single | 1Week | 0/1 | — | — | — |
| historical-variance-returns-single | 1Hour | 1/1 | -10.1016 | -9.8031 | -0.298473 |
| historical-variance-returns-single | 1Week | 1/1 | -6.26778 | -5.80964 | -0.458137 |
| markov-variance-returns-single | 1Hour | 1/1 | -10.1016 | -9.98717 | -0.114413 |
| markov-variance-returns-single | 1Week | 1/1 | -6.26778 | -6.0447 | -0.223075 |
| ridge-variance-candle-pooled | 1Day | 24/24 | -7.11859 | -7.07451 | -0.0440789 |
| ridge-variance-candle-pooled | 1Hour | 24/24 | -9.26864 | -9.19932 | -0.0693201 |
| ridge-variance-candle-pooled | 1Week | 24/24 | -4.99596 | -4.61592 | -0.380041 |
| ridge-variance-candle-pooled | 2Hour | 24/24 | -8.86633 | -8.93447 | 0.0681447 |
| ridge-variance-candle-pooled | 4Hour | 24/24 | -7.47987 | -7.51079 | 0.0309181 |
