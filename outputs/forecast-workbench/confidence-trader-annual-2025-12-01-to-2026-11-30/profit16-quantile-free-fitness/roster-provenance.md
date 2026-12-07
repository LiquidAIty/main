# Profit 16 roster evidence

## Roster tested here

The owner supplied the earlier December 3 quantile-free list for this replay. It resolves to `hmm.direction`, `chronos2.sequence`, `jev.direction_sequence`, `ets.return`, `localtrend.return`, `locallevel.return`, `arima.return`, `gaussiannb.direction`, `analogue.direction`, `nbeats.return`, `nlinear.return`, `dlinear.return`, `nhits.return`, `bolt.sequence`, `timesfm.sequence`, and `kronos-mini.ohlc`. The independent volatility models are `garch.variance` and `gjr.variance`.

Chronos-2, Chronos-Bolt and TimesFM use the saved sequence-to-direction decisions for this study. A model's ability to return a distribution does not enter the Count as an extra model or a quantile-based rule. Coverage is reported by market and exact ID. [Saved vote coverage](forecast-coverage.csv)

## Dated changes in the saved study

| Evidence | What it establishes |
| --- | --- |
| [December 3 single-model ablation specification](<C:/Users/jerem/Downloads/LiquidAIty_Three_Counts_Exit_Research_PromptSpec (2).txt:20>) | The contemporaneous Profit 17 draft included Quantile Regression and TCN, had already excluded DLinear and TimesFM, and targeted Historical Analogue for the next single-model ablation. The brief cites wrong down votes on winning adds as the reason to test Historical Analogue separately. |
| [December 3 shared-roster revision](<C:/Users/jerem/Downloads/LiquidAIty_Three_Counts_Exit_Research_PromptSpec (4).txt:4>) | It defined that historical Profit 16 branch as the exact Profit 17 roster with Historical Analogue removed from every bot. [Reproducible implementation](../volatility-sensitivity/pyramid_roster_study.py#L52) |
| `43b5c4f27`, December 4 at 3:15 a.m. Eastern | The committed [ablation manifest](../volatility-sensitivity/raw-pyramid-followup/pyramid-roster-study/d28672c097de5b9449bc2621/manifest.json) and [annual reference manifest](../volatility-sensitivity/profit16-annual-baseline/345980335f540706ef756ac7/manifest.json) preserve the fitted roster used by that branch. |
| `6bae78ff2`, December 4 at 10:21 a.m. Eastern | Git history first shows the explicit [active registry tuple](../../../../apps/python-models/app/python_models/forecast_components.py#L87) pinning the historical result. The [MVP acceptance draft](<C:/Users/jerem/.codex/attachments/175c2788-09e9-49a8-a898-dabe35bce7d9/Pasted text.txt:109>) lists the same members. |

Relative to the owner's named quantile-free list, the saved historical branch contains MLP Direction, Quantile Regression and TCN in the places occupied by Historical Analogue, DLinear and TimesFM. The stored Profit 17 to Profit 16 step is specifically the removal of Historical Analogue. The records reviewed establish that branch and its recorded rationale. They do not establish an earlier approval or an exact replacement time for every difference from the owner-supplied list. This replay freezes the owner's named list and preserves both the historical evidence and production settings.
