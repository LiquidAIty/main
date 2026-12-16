# WorldView · CoderReport

## Globe recovery

The Git search covered all available local refs, branches and tags including deleted WorldSignals, satellite and imagery paths. The search returned 100 relevant revisions and 115 deletions across those paths. The original native globe work is in `ac1f2a734`, `93d65cebd` and `6e0722035`. Git’s `9f3b89584` added a packaging guard that left the local Joomla client without the credentials the earlier native renderer required. The workstation policy also excluded tile requests and the local satellite origin.

The controlled God’s Eye mount now asks the workstation provider for Cesium ion asset 2275207. The provider validates the Google 3D root and preserves attribution. The local ion credential stays on the server. The workstation proxy permits that fixed descriptor, the tile hosts and the native earthquake feed. No site reinstall, map replacement or database reset was performed. The standard app supervisor refresh interrupted its dependent processes. The first launch failed on an incorrect log path. The retry used the verified build directory. The proxy command timed out during graceful reload and the live hash and tile response were checked independently.

The original Preview tab loaded `index-B5P5mclh.js` and `directApplication-D8Cs0fCn.js`. Its Google 3D selection, photographic North America, markers and 801-satellite source count were directly observed. The markers were the existing project’s CelesTrak layer. The place labels came from the other active native layers. This evidence preceded the WorldSignals overlay build.

## Shadowbroker and WorldSignals

The removed Python client and command contracts were inspected in `20f687dde^` and `01c0158c5^`. The earlier Compose digest ending `15c61` returned “not found” at the registry. After checking the old installation, I pulled the [current official source build](https://github.com/BigBodyCobain/Shadowbroker/commit/888acd3e2fd4e118326227731959958cb37921bd) from GHCR. The CLI uses only `sha256:3ba124e59463fed4296fbd872d65dd3cce432911264950fb3fc8a3d144e608b5` built on December 16 at 01:05 UTC. Docker identifies its version as main. The [published desktop release](https://github.com/BigBodyCobain/Shadowbroker/releases/tag/v0.9.86) is a separate distribution. Docker lists this backend at 3.41 GB on disk. The previous backend and frontend stayed stopped and their existing 79.35 MB data volume was preserved. The CLI uses the new readers in one-shot containers. Each runs as UID 1001 with a read-only filesystem, no host volume, no inbound port, dropped capabilities and bounded memory. The old data volume stays untouched. No frontend, peer services or separate WorldSignals Card started.

The existing WorldView Card keeps its existing `worldview.read` and `worldview.action` grants. The Data drawer requests the same bounded data through an owner-checked Project route with internal authentication. Location selection is explicit. The overlay can be cleared without changing native layer settings. Retrieved geometry has the following limits.

| Source | Verified read | Meaning |
| --- | --- | --- |
| USGS | 44 reported events | Shadowbroker’s 2.5+ window is capped at 50, distinct from the native all-day layer |
| NOAA/NWS | 44 and then 43 alerts with polygons | Rectangles delimit bounds, not exact polygons or site impacts |
| Smithsonian GVP | 1,209 volcanoes | Holocene reference catalog. Display and agent results are bounded to 50 per read |
| ASF | 12 radar scenes | Metadata for a 45 km Houston area over 30 days, with no pixel or storage inference |

The CLI keeps raw command, Docker and URL selection outside model input. From `apps/python-models` use the installed virtual environment and the following command forms.

```powershell
.\.venv\Scripts\python.exe -m app.python_models.worldsignals_client weather_alerts --limit 5
.\.venv\Scripts\python.exe -m app.python_models.worldsignals_client radar_scenes --latitude 29.73 --longitude -95.13 --radius-km 45
```

## US oil research

- **Shipping.** [IMF PortWatch](https://portwatch.imf.org/pages/faqs) national [daily aggregates](https://services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/Daily_Ports_Data/FeatureServer/layers) returned 1,076 days, January 1, 2024 through December 11, 2026. December 12–16 UTC were marked missing at capture. Recorded calls and estimated inbound and outbound metric tons are different fields. These tanker totals can include other goods. Neither vessel-level cargo quantities nor separate departure counts are established. AISStream returned HTTP 503 with no configured key. No individual tracks were collected.
- **Seasonality.** [The monthly table](tanker-seasonality.csv) reports mean daily calls alongside coverage. November averaged 68.47 in 2024, 66.70 in 2025 and 68.57 in 2026. Three Novembers are too few to establish a stable seasonal signal.
- **Inventories.** The [EIA weekly release](https://www.eia.gov/petroleum/supply/weekly/) provided 314 stock observations. The December 9 vintage reported 424.555 million barrels of commercial crude excluding SPR for December 4. [The balance sheet](https://www.eia.gov/petroleum/supply/weekly/archive/2026/2026_12_09/download/psw01.2.csv) reconciles production, net imports, transfers, adjustment and refinery input to a total stock decline of 146,000 barrels per day. Total stocks include SPR. Commercial crude alone increased 2.361 million barrels during that week.
- **Imagery.** [Earth Search](https://earth-search.aws.element84.com/v1) supplied Sentinel-2 acquisition times, catalog creation and update times, and scene-wide cloud percentages. Four actual JPEG previews were downloaded and hash-verified. The same area overlaps different tiles. Selected regional previews do not establish the height of any external floating roof. No tank contents, volume, aggregate fill change or quantitative uncertainty interval were inferred. No tasking or paid imagery was ordered.
- **Validation.** [The matched weekly table](weekly-descriptive.csv) includes 152 complete Saturday-to-Friday weeks. The same-week Pearson correlation of tanker calls and changes in commercial stocks was −0.0516. All source files were acquired after the historical outcomes. This statistic is descriptive. There are zero eligible earlier vintages for a leakage-free predictive comparison against the prior report. No market returns or price reactions were included.
- **Repeats.** Observation dates and original publication metadata, where present, are distinct from the UTC retrieval time. Files are retained by retrieval timestamp. Eligibility starts conservatively at retrieval. Checks on the existing observation scheduler use Eastern time. PortWatch is checked Tuesday at 10:15, EIA on Wednesday and Thursday at 13:15 to cover [release exceptions](https://www.eia.gov/petroleum/supply/weekly/schedule.php), and imagery daily at 18:15. Checks require the running app scheduler and initialized study. A future scheduled run has not been observed.

## Boundaries

These records are physical economic observations. No company news, earnings reports, geopolitical events, overnight or intraday technical scores were reclassified. Analyst retains the Catalyst Associator. WorldView retrieves and maps. KnowGraph remains the source evidence owner, ThinkGraph the hypothesis owner, Hedger the independent challenge, Quant the validation owner and Trader the allocation and execution owner. These readers issue no brokerage actions or graph writes. The updated Preview loaded `index-RkYDcoxe.js` and `directApplication-CKIw9IMa.js`. The Data drawer displayed 801 satellites, 43 earthquakes and a missing AISStream key. The on-demand Gulf radar query returned 12 dated navigable scene extents and I saw their outlines over the Gulf on the same globe. I did not demonstrate cross-agent reopening of a particular KnowGraph geometry. The oil jobs registered against an isolated scheduler check. Runtime availability of the new job frequencies awaits the first scheduled observation.
