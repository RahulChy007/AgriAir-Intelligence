# OpenAQ initial station feasibility findings

**Audit snapshot:** 2026-11-24 UTC  
**Source:** OpenAQ API v3  
**Status:** OpenAQ inventory/recent audit, Bihar boundary validation, XKDR historical audit/source comparison, multi-year PM/weather alignment, and full ECMWF IFS 00Z archived-forecast audit are complete. Timestamp semantics have been reviewed and forecast weather windows rebuilt for precipitation interval overlap. Corrected-weather sequence models were rerun across three seeds and compared with rolling-origin Random Forest folds. No model is selected for deployment.

## What the live inventory confirms

- OpenAQ returned **46 location candidates** for the India + Bihar-region bounding-box query.
- Sensor metadata was retrieved for **45** candidates. One sensor lookup failed with HTTP 500: location `6551004` (Town Hall - Lal Bagh, Darbhanga). It remains unresolved and must not be interpreted as sensor-free.
- Each of the 45 successful sensor responses exposed PM2.5 and/or PM10 sensor metadata. This confirms sensor records exist, not that they contain complete, valid hourly data.
- Two location names clearly refer to outside-Bihar sites (Gorakhpur, Uttar Pradesh; Darjeeling, West Bengal). The bounding box is therefore demonstrably broader than Bihar. Validate all coordinates against an authoritative boundary before final selection.
- Three pairs of IDs have effectively identical coordinates (rounded to four decimal places): Darbhanga `229730`/`6551004`, Buxar `270722`/`3409339`, and Begusarai `306252`/`3409338`. Treat these as possible duplicate location records; do not count them as independent stations without resolving provider and sensor history.
- OpenAQ's `locality` field was empty in the inventory rows. Districts need validation/derivation from station names and coordinates.

## Historical sensor metadata for the six initial candidate cities

The following location IDs have PM2.5 and PM10 sensor metadata spanning September 2022. They are suitable for a **bounded one-month completeness pilot**, not yet approved training stations.

| Candidate city | OpenAQ location ID | Sensor-history overlap relevant to the pilot |
|---|---:|---|
| Gaya | 7494 | PM sensors dated 2020-03 through 2022-10; additional sensor series begins 2025-02 |
| Patna | 10599 | PM sensors dated 2019-12 through 2022-10; additional sensor series begins 2025-02 |
| Muzaffarpur | 10823 | PM sensors dated 2020-08 through 2022-10; additional sensor series begins 2025-02 |
| Darbhanga | 229730 | PM sensors dated 2021-07 through 2022-10; duplicate location ID `6551004` still has a sensor-lookup error |
| Samastipur | 301391 | PM sensors dated 2022-03 through 2022-10; additional series begins 2025-02 |
| Purnia | 270725 | PM sensors dated 2021-11 through 2022-10; additional sensor series begins 2025-02 |

Metadata ranges are per sensor. The apparent 2022-to-2025 gap in the newer sensor series means multiple IDs must not be concatenated into one continuous record without checking timestamps, units, provenance, and station continuity. Older records from other IDs (including 2016-2018) also require explicit station matching before any merge.

## Initial pilot window

Use **2022-09-01 inclusive to 2022-10-01 exclusive (UTC)** for a first hourly completeness pilot across the six candidate cities. This date window overlaps the historical PM2.5/PM10 metadata for all six locations and avoids requesting sensors whose metadata starts in 2025 or later. The pilot does not establish multi-year training suitability; it measures whether the selected sensors return a usable, sufficiently complete hourly month.

Command (run in the same PowerShell session where `OPENAQ_API_KEY` is set):

```powershell
python -m data_pipeline.ingestion.audit --from 2022-09-01 --to 2022-10-01 --station-ids 7494,10599,10823,229730,301391,270725
```

The pipeline is rate paced below OpenAQ's documented 60 requests/minute general-use limit. It only fetches selected location IDs and skips sensors whose cached metadata shows that their measurement period does not intersect the requested dates. Raw measurement pages are labeled by sensor and date window.

## September 2022 pilot result

The pilot completed for all 12 PM2.5/PM10 sensors at the six locations. The raw responses were reprocessed offline after fixing the parser to read OpenAQ's nested `period.datetimeFrom` timestamp; the original raw pages were preserved.

- Only **248–313 of 720 expected hourly intervals per sensor** had a finite, nonnegative value (**34.4–43.5%**).
- The longest missing run per sensor was **296–300 consecutive hours** (about 12 days).
- Mean OpenAQ native `percentCoverage` within returned hourly aggregates was only **25.0–25.7%**. Most hourly aggregates therefore reflect only a fraction of the source's expected sub-hour observations.
- No duplicate hourly timestamps or negative values appeared in this pilot. A few null values occurred.
- No station reached the provisional 70–75% completeness target. This September 2022 slice is **not suitable for training**.

This is one month and does not prove every historical period is equally sparse. However, the metadata also shows sensor series that end around October 2022 and newer series that begin around February 2025, leaving a substantial apparent gap. Before any model work, audit one month from the newer sensor series and investigate alternate sources (for example CPCB's own downloads or another licensed historical archive). Do not merge the older and newer series without timestamp, unit, provider, and station-continuity checks.

The corrected report is `datasets/intermediate/feasibility_report.md`; raw snapshot ID `20261124T165448Z` can be replayed without network access using `python -m data_pipeline.ingestion.audit --reprocess-raw-run-id 20261124T165448Z`.

## September 2025 pilot result

The follow-up audit sampled the newer sensor series at five locations (Darbhanga was omitted because its newer location ID `6551004` still has a sensor lookup failure). All ten PM2.5/PM10 sensors returned a finite, nonnegative value for **80.1–96.4%** of the expected 720 hourly intervals. The longest missing run ranged from **6 to 67 hours**. Mean native source coverage ranged from **81.1% to 91.7%**. There were no duplicate timestamps or negative values; two null values appeared.

| Location | PM2.5 hourly completeness | PM10 hourly completeness | Longest missing run |
|---|---:|---:|---:|
| Gaya (`7494`) | 88.33% | 88.33% | 67 h |
| Patna (`10599`) | 87.64% | 87.92% | 36 h |
| Muzaffarpur (`10823`) | 96.39% | 96.39% | 6 h |
| Purnia (`270725`) | 80.14% | 80.97% | 16 h |
| Samastipur (`301391`) | 83.19% | 83.33% | 39 h |

This clears the provisional one-month screen and justifies a longer audit. It does **not** establish multi-year suitability: the newer sensor series begin around February 2025, so the common continuous window is about 21 months as of this snapshot. The sparse 2022 records are separated by a substantial gap and must not be joined into a continuous sequence without a defensible source/station continuity analysis.

## Full-range audit outcome

The first request for the entire 642-day window was too broad for OpenAQ's hourly endpoint. After switching to one-calendar-month queries, the retry completed all **220 sensor-month requests** (10 sensors × 22 months) across five locations. The two complete Samastipur histories were reused from the prior run.

### Overall finite-value hourly coverage

| Candidate | PM2.5 | PM10 | Monthly results below 70% |
|---|---:|---:|---|
| Gaya (`7494`) | 89.03% | 88.98% | 1 month each |
| Patna (`10599`) | 89.19% | 89.27% | 1 month each |
| Muzaffarpur (`10823`) | 90.52% | 90.51% | 1 month each |
| Purnia (`270725`) | 79.51% | 79.71% | 4 months each |
| Samastipur (`301391`) | 70.53% | 71.43% | 10 PM2.5 months; 9 PM10 months |

All five locations clear the provisional 70% overall screening floor across the audited window, but the reliability is uneven. Samastipur is marginal, and Purnia has weaker months. Gaya, Patna, and Muzaffarpur are the strongest candidates for a core exploratory dataset.

All ten sensors share a **242-hour missing run** around 2026-01-10 through 2026-01-20 UTC. The source does not explain the interruption. Mean native within-hour coverage ranges from about 83% to 91%. There were no negative values in nine sensor streams; one Patna PM2.5 stream had one negative value and ten null values, and Gaya PM2.5 had two null values. These must be flagged or excluded during preprocessing.

Monthly query windows returned 140 duplicate period timestamps at their boundaries; 122 had differing aggregate values. Raw responses remain preserved. The audit assigns each timestamp once and resolves a conflicting overlap by keeping the record with higher OpenAQ native `percentCoverage` (then higher `observedCount`). After this boundary resolution, no within-sensor duplicate timestamps remained. The resolution rule and overlap counts are included in the feasibility report.

For OpenAQ alone, the recent common window is **642 days (about 21 months)**, shorter than the preferred two-to-three years. The alternative CPCB-derived archive findings below provide a candidate way to extend three core station histories; the source-switch comparison and timestamp rules must be retained. Do not interpolate long missing periods.

## Geographic validation

The Bihar GIS State Boundary layer was queried for all **46** candidate coordinates. **44** intersect Bihar and **2** are outside Bihar: Gorakhpur (`228840`, Uttar Pradesh) and Darjeeling (`6552084`, West Bengal). All five locations used in the recent-period audit are inside Bihar. Three same-coordinate groups remain possible duplicate location records: Darbhanga `229730`/`6551004`, Buxar `270722`/`3409339`, and Begusarai `306252`/`3409338`. The Darbhanga duplicate `6551004` still returns HTTP 500 on sensor lookup; the other Darbhanga entry has only the older 2021–2022 series. The dashboard boundary overlay is exported as GeoJSON from this same layer; it is for map context, while the point-membership audit values remain separately sourced from the GIS query result.

The per-station results are in `datasets/intermediate/geographic_validation.csv`; raw GIS responses are preserved under `datasets/raw/geography/bihar-state-layer/`. Boundary membership does not verify station operation or farm-level representativeness.

## Alternate historical air-quality source: XKDR archive

Because the OpenAQ recent sensor series only cover about 21 months, an alternate CPCB-derived hourly archive was checked. XKDR Forum's India Air Quality Database lists CPCB CAAQM stations from 2009 onward, and its station catalog produced exact station-name and coordinate matches for four OpenAQ candidates:

| OpenAQ location | XKDR site | Match | XKDR catalog first seen (IST) |
|---:|---|---|---|
| Gaya (`7494`) | `site_5338` SFTI Kusdihra | exact name and coordinates | 2020-01-01 |
| Patna (`10599`) | `site_5262` Rajbansi Nagar | exact name and coordinates | 2019-12-24 |
| Muzaffarpur (`10823`) | `site_5370` Buddha Colony | exact name and coordinates | 2020-01-01 |
| Samastipur (`301391`) | `site_5552` DM Office_Kasipur | exact name and coordinates | 2022-01-01 |

Purnia's same-named archive entry has different coordinates (approximately 25.3663, 87.1175 versus the OpenAQ candidate at 25.7657, 87.4668), so it is excluded until the identity/coordinate discrepancy is resolved.

A live 2022–2025 hourly API audit was completed for PM2.5 and PM10 at the four coordinate-matched stations. Annual valid coverage ranged from **78.57% to 98.69%** across the station-years. Monthly audit found no month below 70% at Gaya, Patna, or Muzaffarpur in 2022–2025. Samastipur had seven months below 70% in 2022 (annual coverage 58%), so the multi-year candidate starts that site in 2023; later Samastipur years have annual coverage around 78.6–83.7%, with isolated months below 70%. Reports are `datasets/intermediate/xkdr_overlap_audit_2022_2026.md` and `datasets/intermediate/xkdr_monthly_completeness_2022_2026.md`; raw CSV responses are under `datasets/raw/xkdr/`.

This is a third-party CPCB compilation, not the official CPCB download service. XKDR states that readings are published as received, without gap filling, outlier removal, or calibration, and are preliminary; it offers the compilation under CC BY 4.0 with attribution to XKDR and the underlying CPCB/US Embassy sources. Its documentation says CPCB records are timestamped in IST on the hour. [XKDR dataset notes and license](https://airquality.xkdr.org/)

The 2025 overlapping-period comparison paired OpenAQ UTC starts converted to IST with XKDR CPCB timestamps. Across eight station/pollutant streams, same-label Pearson correlations ranged **0.9612–0.9938**, with no improvement from a ±1-hour shift. Mean bias (XKDR minus OpenAQ) ranged from **−0.072 to 0.690 µg/m³**; MAE ranged from **1.023 to 5.990 µg/m³**. This supports a provisional source switch, but does not prove the sources are interchangeable. Detailed metrics are in `datasets/intermediate/source_comparison_2025.md`.

The generated multi-year candidate uses XKDR through local 2025-12-31 and OpenAQ from local 2026-01-01, preserving source IDs, units, and period labels per row. It contains **297,217 rows** across the three core sites (2022–2026) and secondary Samastipur (2023–2026); invalid PM values are excluded, while missing periods remain absent. The candidate and counts are `datasets/intermediate/air_quality_multiyear_candidate.csv` and `datasets/intermediate/air_quality_multiyear_annual_counts.csv`. Purnia is excluded from the extended series because the XKDR name match failed the coordinate check.

This source policy is reviewable and reversible. The 2025 overlap supports a cautious switch, but a later OpenAQ-only period remains a source/domain shift to disclose in evaluation. Raw source files are unchanged.

## Reproducible full-range audit command

The full-range audit is complete. To reproduce it, rerun the command below. It reuses already completed raw sensor snapshots from run `20261124T171933Z` where available, fetches any missing sensor-months, and refreshes the generated report and monthly completeness table.

```powershell
python -m data_pipeline.ingestion.audit --from 2025-02-20 --to 2026-11-24 --station-ids 7494,10599,10823,301391,270725 --reuse-completed-snapshot 20261124T171933Z
```

Latest run output confirms 46 bounding-box candidates and warns that one sensor lookup remains retryable. The successful run refreshed `datasets/intermediate/feasibility_report.md` and `datasets/intermediate/monthly_completeness.csv`; this metadata lookup warning does not affect the five selected stations, but Darbhanga's duplicate location `6551004` remains unresolved.

## NASA POWER weather overlap check

The initial NASA POWER weather run covered **2025-02-20 to 2026-11-24** for five stations. An extended run covered **2022-01-01 to 2026-11-24** at the four coordinate-matched sites, returning 42,912 hourly timestamps each. All four meteorological variables had **99.94% valid coverage** (one shared recent missing day). The extended report and data are `datasets/intermediate/weather_feasibility_2022_2026.md` and `datasets/intermediate/weather_hourly_2022_2026.csv`.

| Station | Returned timestamps | Valid hours per variable | Coverage |
|---|---:|---:|---:|
| Gaya (`7494`) | 15,408 / 15,408 | 15,384 / 15,408 | 99.84% |
| Patna (`10599`) | 15,408 / 15,408 | 15,384 / 15,408 | 99.84% |
| Muzaffarpur (`10823`) | 15,408 / 15,408 | 15,384 / 15,408 | 99.84% |
| Purnia (`270725`) | 15,408 / 15,408 | 15,384 / 15,408 | 99.84% |
| Samastipur (`301391`) | 15,408 / 15,408 | 15,384 / 15,408 | 99.84% |

All four variables were missing for **2026-11-23 UTC** at all five grid points in this retrieval. NASA POWER returned grid coordinates rounded to 0.001 degrees, close to each requested station coordinate. This confirms broad temporal availability, not station-level weather observation accuracy: POWER is gridded modeled/reanalysis data. The report, row-level CSV, and summary are `datasets/intermediate/weather_feasibility.md`, `datasets/intermediate/weather_hourly.csv`, and `datasets/intermediate/weather_overlap.csv`; original API responses are preserved under `datasets/raw/weather/nasa_power/`.

NASA documents POWER hourly timestamps as the start of each hour and notes typical meteorology latency of 2–3 days; the missing final day may reflect latency and should be checked again later ([NASA POWER time FAQ](https://power.larc.nasa.gov/docs/faqs/other/), [NASA POWER data FAQ](https://power.larc.nasa.gov/docs/faqs/data/)).

The initial availability check did not merge the weather rows because OpenAQ periods can start at `:30` UTC, while POWER labels the beginning of UTC clock hours. The interval-overlap handling and its limitations are documented below. This audit does not establish access to weather forecasts for future prediction.

### Candidate interval-overlap join

After confirming that POWER's timestamp labels the start of each UTC hour, an interval-overlap join was generated from each OpenAQ `period.datetimeFrom`/`datetimeTo` interval and the corresponding POWER one-hour intervals. Temperature, humidity, and wind are overlap-duration weighted averages. `PRECTOTCORR` is overlap-integrated from its mm/hour values. Partial overlaps are retained with per-variable time-coverage fractions; invalid PM rows also remain flagged rather than silently removed. Cross-month duplicate PM periods use the same higher-coverage then higher-observed-count resolution as the audit.

The OpenAQ-only joined table contains **129,236 PM sensor-period rows**, with around **99.8%** complete weather overlap. An extended source-stitch candidate was also aligned to historical NASA POWER weather; complete weather overlap is **99.6–100%** across source/station/pollutant groups. See `datasets/intermediate/air_quality_multiyear_weather_candidate.md` and its CSV/summary artifacts.

Treat these as documented preprocessing candidates, not final training tables: interval weighting assumes a POWER hourly average is representative within each hour. NASA weather remains gridded model/reanalysis data, not a station observation. The 72-hour input/24-hour output sample builder and complete archived forecast-weather coverage are still pending.

## Archived forecast weather

Open-Meteo's ECMWF IFS HRES Single Runs API preserves the exact run initialization, which avoids using a later forecast for an earlier prediction. A live September 2025 sample retrieved the 00:00 UTC run on **30/30 days** for all four stations; each run returned all 24 future hours for temperature, relative humidity, wind speed/direction, and precipitation. Raw run responses and sample tables are under `datasets/raw/weather/open_meteo_single_runs/` and `datasets/intermediate/forecast_weather_*20250901_20251001_run00Z.*`.

The full daily 00Z archive audit retrieved **985/985 runs** from 2024-03-14 through 2026-11-23 for four sites. Every run returned the 24 requested forecast hours; all five variables were complete at all four sites on **984/985 dates**. The one all-site missing run is 2026-06-23, where all five values are null. Files are `datasets/intermediate/forecast_weather_feasibility_20240314_20261124_run00Z.md`, `forecast_weather_coverage_20240314_20261124_run00Z.csv`, and `forecast_weather_sample_20240314_20261124_run00Z.csv`; raw replies are in `datasets/raw/weather/open_meteo_single_runs/run-20261124T194713Z/`.

A strict daily-issue sequence audit matched 72 consecutive prior PM interval midpoints, 24 consecutive target PM intervals, and complete 24-hour future weather. It found **329–470 source-consistent windows per pollutant at the three core sites** (Gaya, Patna, Muzaffarpur), and only **33–34** for Samastipur. Per-year counts show 2024 and 2025 carry most windows; 2026 has 44–51 per core stream through the audited cutoff. Materializing only source-consistent examples produced **2,369 overlapping windows** across all sites/pollutants. This supports a carefully scoped baseline/data-pipeline pilot, but is thin for independent deep-learning claims, especially a standalone Samastipur model. The run-window report is `datasets/intermediate/forecast_sequence_feasibility.md`; the wide feature/label candidate and annual counts are `datasets/intermediate/forecast_training_windows_00Z.csv` and `forecast_training_windows_annual_00Z.csv`.

OpenAQ explicitly provides hourly period bounds; the audited ranges are exactly one hour from UTC `:30` to next UTC `:30`, placing the midpoint on the hour. XKDR documents CPCB readings as IST timestamps on the hour; its `period_start` is treated as the start of an hourly interval. That one-hour duration interpretation is an assumption from the hourly schema. Open-Meteo temperature, relative humidity, and wind values are instantaneous at valid time. Precipitation is the sum over the preceding hour, so the feature aligned to PM midpoint `t` is `(precip(t) + precip(t+1h))/2`, assuming a uniform rate within each weather hour. Lead 25 is therefore needed as support for target lead 24. The feature table has been rebuilt using this convention. Preserve run/model-version provenance: Open-Meteo archives IFS HRES runs from March 2024, and the model cycle changed on 2026-05-12. See the [Open-Meteo Single Runs documentation](https://open-meteo.com/en/docs/single-runs-api) and the separate [forecast alignment and evaluation protocol](model_evaluation_protocol.md).

## Feasibility decision

**Conditional pass for a limited multi-year forecasting pilot; no confirmatory model-skill claim.** Three core sites (Gaya, Patna, Muzaffarpur) have a multi-year source-stitch candidate, high 2025 overlap agreement, and 329–470 source-consistent daily 00Z 72-hour-input/24-hour-target windows per pollutant. Archived forecast weather is available on 984/985 days with all five audited variables at all four sites. The 2,369-row modeling candidate is highly overlapping and should be split chronologically by issue date; it does not provide thousands of independent episodes. Samastipur has only 33–34 strict windows and should remain secondary or be excluded from deep-learning training. Purnia is excluded from the extension because the alternate archive failed coordinate matching; Darbhanga's newer duplicate location remains unresolved. The source switch in 2026, 242-hour shared OpenAQ gap, and 2026 model-cycle change require explicit temporal evaluation and separate reporting. Timestamp and precipitation alignment assumptions are now implemented and documented. All available evaluation periods remain development data; these audits establish availability and support pilot comparisons only, not confirmatory predictive skill or operational readiness.

## Chronological naive baselines

`data_pipeline/validation/evaluate_baselines.py` reports persistence, previous-day seasonal naive, and a station/pollutant-specific mean fitted only on 2024 targets, with MAE, RMSE, and bias by lead groups. These baselines use no weather features, so their PM-only scores are unaffected by the precipitation alignment correction. The 2026 split is a repeatedly inspected development holdout, not a pristine test set, and has source/model-regime shifts.

For the six core station/pollutant streams, the unweighted stream-macro 2026 development-holdout MAE/RMSE was **16.895/25.458 µg/m³** for previous-day seasonal naive and **18.746/27.600 µg/m³** for persistence; the train-only mean was **34.854/41.311 µg/m³**. It contains 278 core windows (44–51 per stream), with overlapping target hours. Since 2026 uses OpenAQ while training/validation years use XKDR, and the weather model cycle changes during the year, these are development comparison metrics under distribution shift—not a clean estimate of future performance. Full tables are `datasets/intermediate/baseline_metrics_00Z.csv` and `datasets/intermediate/baseline_evaluation_00Z.md`.

## Initial deep-learning experiment

The pooled sequence experiment trains LSTM, GRU, and CNN-LSTM encoder/decoder variants on the three core sites. It uses 885 2024 training windows, selects checkpoints by 2025 validation loss (1,139 windows), and evaluates 278 2026 development-holdout windows. Samastipur is excluded. PM and weather standardization is fit on training windows only; wind direction is encoded as sine/cosine, and negative PM predictions are floored at zero at scoring time. Three seeds (42, 123, 777) were rerun using corrected precipitation alignment. The 2026 period is a development holdout, not a confirmatory test.

Across corrected-weather seeds 42, 123, and 777, six-stream macro mean MAE/RMSE was **17.481 ± 0.477 / 24.576 ± 0.485 µg/m³** for GRU, **18.236 ± 0.782 / 26.125 ± 0.942** for LSTM, and **18.672 ± 0.835 / 26.536 ± 0.891** for CNN-LSTM (population SD across seeds, not confidence intervals). Previous-day seasonal naive scored **16.895/25.458**; persistence scored 18.746/27.600. Thus no neural model beats seasonal naive on six-stream macro MAE, although GRU beats it in three of six streams on average. The low sample count, overlapping windows, source transition, seed variation, and 2026 model-cycle change prevent a strong model claim. Repeated model/feature comparisons have used 2026, so it remains a development holdout; future confirmatory claims need a later untouched period or a preplanned rolling-origin evaluation. Checkpoints/manifests are under `model_artifacts/sequence_models_00Z_seed*/`; predictions, per-seed lead metrics, and reports are `datasets/intermediate/sequence_model_predictions_00Z_seed*.csv`, `sequence_model_metrics_00Z_seed*.csv`, and `sequence_model_seed_stability_00Z.md`.

## Fixed-parameter Random Forest benchmark

A multi-output `RandomForestRegressor` with 200 trees, `max_features=0.7`, and `min_samples_leaf=2` uses PM history, forecast weather (wind direction sine/cosine encoded), and one-hot station/pollutant IDs. On the corrected precipitation windows, 2026 development-holdout macro MAE/RMSE is **14.846/22.022 µg/m³** versus **16.895/25.458** for previous-day seasonal naive; it has lower MAE than that comparator in five of six streams. It was fitted on 885 core-station 2024 training windows; repeated inspection of 2026 and source/model shifts mean this is not a final model-selection result. The corrected-weather RF is also compared on four expanding 2025 XKDR-only folds; RF macro MAE vs seasonal-naive MAE was 22.710 vs 26.215 (Q1), 13.035 vs 16.467 (Q2), 8.044 vs 8.556 (Q3), and 14.321 vs 15.514 (Q4). Since 2025 informed model iteration, those are development diagnostics. Details: `datasets/intermediate/rolling_origin_evaluation_00Z.md`, `random_forest_metrics_00Z.csv`, `random_forest_predictions_00Z.csv`, and `random_forest_evaluation_00Z.md`.

## Source and interpretation notes

- Candidate discovery used the OpenAQ `/v3/locations` API with `iso=IN` and bbox `83.3,24.2,88.3,27.6`, followed by `/v3/locations/{id}/sensors`.
- OpenAQ provides source-reported ambient observations. They are not direct measurements on farms.
- A sensor's `datetimeFirst` and `datetimeLast` are bounds only; they do not prove continuous reporting or hourly completeness.
- OpenAQ API documentation: https://docs.openaq.org/.
- Bihar's GIS portal publishes the state boundary layer used for point-in-polygon validation: https://gis.fmiscwrdbihar.gov.in/arcgis/rest/services/BEAMS/BASE/MapServer/13.
