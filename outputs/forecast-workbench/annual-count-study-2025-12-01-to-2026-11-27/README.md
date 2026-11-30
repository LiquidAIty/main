# Annual Confidence Count study

This offline study uses the 250 completed NYSE sessions from December 1, 2025 through November 27, 2026. It begins each replay with an independent $100,000 simulated account. The three markets are SPY, GLD, and USO. The ten original long bot configurations and the five comparison modes are pinned in [scope.json](scope.json).

The market files include raw regular-session Alpaca SIP observations for the three traded instruments and the original peer inputs used by pooled models. Historical inputs end at each decision candle. Every forecast in a first run is reconstructed fresh. A restart resumes this folder's own forecasts. The reconstruction timestamp and historical cutoff are separate, and the final close forecast is retained for later resolution. Market observations, asset settings, and provider/model recipes are pinned. Provider behavior may change across separate reconstructions.

From the repository root on Windows, run the following using the existing Python rails virtual environment. Provider credentials remain in the existing environment.

```powershell
& 'apps/python-models/.venv/Scripts/python.exe' -B 'outputs/forecast-workbench/annual-count-study-2025-12-01-to-2026-11-27/run.py'
```

`implementation.patch` records the applicable local Python changes against the baseline commit named in the scope. Verify the implementation hashes before reproducing from a different checkout.

| File | Contents |
| --- | --- |
| `scope.json` | Candle sessions, inputs and hashes, bot settings, model recipes, starting balance, costs, initialization and exact comparison modes. |
| `market/*.json` | Frozen market observations with timestamps and feed provenance. |
| `forecasts/*.jsonl` | Each actual forecast, separated by symbol and model, including unavailable observations. |
| `progress.json` | Live process ID, completed model jobs, errors and overall status. |
| `<symbol>-250-session-results.json` | Per-bot and per-mode simulations, daily equity, fills, economic training evidence, terminal portfolios and forward-learning state. |
| `250-session-summary.json` | Monthly and annual results by mode and forecast availability. |

Original entry sizing is used throughout. The four treatment arms independently select raw Count pyramiding, adaptive economic exits and the three-model volatility multiplier on Count pyramid targets. Equity and positions carry through month boundaries. Terminal holdings, resolved training, and pending forecast records are historical simulation output and have no broker authority. Quant's study reader can use the declared mode labels when the study is attached. The study does not run the application or attach itself to a workspace.

