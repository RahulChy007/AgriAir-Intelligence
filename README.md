# AgriAir

Deep learning based air quality forecasting for agricultural study zones in Bihar, India. The project is being developed in validated phases; model metrics are exploratory and their source/split limitations are documented.

## Current status

- **Current phase:** data pipeline plus exploratory model evaluation. Corrected weather alignment, three-seed neural comparisons, and rolling-origin Random Forest comparisons are complete. No model is approved for deployment.
- **Metadata discovery:** live inventory found 46 bounding-box location candidates; 45 sensor metadata lookups succeeded and one remains unresolved. Findings are recorded in [`documentation/research/data_feasibility_initial.md`](documentation/research/data_feasibility_initial.md).
- **Historical pilot:** September 2022 returned only 34–43% finite-value hourly coverage per sensor; it fails the project's provisional data screen.
- **Recent audit:** five Bihar locations now have a complete 642-day audit. Overall finite-value hourly coverage is 70.5–90.5%; Gaya, Patna, and Muzaffarpur are strongest. Monthly completeness, a shared 242-hour gap, and 140 query-boundary overlaps are documented.
- **Geography:** 44 of 46 candidate coordinates fall inside Bihar; two outside candidates are excluded. Darbhanga's recent duplicate location record remains unresolved.
- **Weather feasibility:** NASA POWER returned all 15,408 hourly timestamps for the same period at all five locations; four variables have 99.84% valid coverage, with Nov 23, 2026 missing across all sites. A documented interval-overlap join handles OpenAQ's `:30` starts against POWER's on-the-hour records.
- **Candidate PM/weather table:** 129,236 sensor-period rows created using interval-overlap weighting; about 99.8% of valid PM rows have complete weather coverage for all four variables. Review the weighting and missingness rules before treating it as a training dataset.
- **Candidate quality review:** a source-specific empirical p99.5 review queue has been generated for all 297,217 multi-year PM/weather candidates. It flags for human review only and does not delete or invalidate high observations. See [`documentation/research/observation_quality_review.md`](documentation/research/observation_quality_review.md).
- **Coverage sensitivity:** source-specific 72h/24h window counts were compared without modifying the observation archive. The all-valid candidate has 2,369 windows; requiring ≥75% coverage for every OpenAQ hour leaves 40 OpenAQ windows, while 100% leaves none. XKDR's unreported coverage is kept separate. See [`documentation/research/coverage_window_sensitivity.md`](documentation/research/coverage_window_sensitivity.md).
- **Historical source extension:** XKDR's CPCB-derived archive covers 2022–2025 for three core stations and 2023–2025 for Samastipur. The 2025 OpenAQ/XKDR comparison has same-label correlations of 0.961–0.994 across eight streams; source continuity is plausible but remains a documented domain shift.
- **Multi-year candidate:** the stitched PM table contains 297,217 rows. Extended NASA POWER weather has 99.94% valid hourly coverage, and the aligned candidate has 99.6–100% complete weather overlap by group.
- **Forecast covariates:** the archived ECMWF IFS audit retrieved 985/985 daily 00Z runs from 2024-03-14 through 2026-11-23; all five variables were complete for all four sites on 984 dates. Strict 72-hour input/24-hour target review found 329–470 source-consistent windows per pollutant at the three core stations and 33–34 at Samastipur.
- **Forecast alignment correction:** OpenAQ `:30` hourly intervals are aligned to on-the-hour weather by midpoint. Temperature, humidity, and wind use midpoint values. Precipitation uses half of each adjacent hourly accumulation, assuming uniform within-hour rate; lead 25 is support for target lead 24.
- **Modeling table candidate:** 2,369 complete, source-consistent 00Z windows are materialized, each with 72 PM input values, 24 PM labels, and 120 forecast-weather values. Windows overlap heavily and are not independent.
- **Evaluation status:** Corrected-weather GRU macro MAE/RMSE across three seeds is 17.481 ± 0.477 / 24.576 ± 0.485 µg/m³; previous-day seasonal naive is 16.895/25.458. Corrected-weather Random Forest is 14.846/22.022, but 2026 has been repeatedly inspected and contains the source transition and IFS cycle change. Four expanding 2025 folds are development evidence, not confirmatory. See [`model_evaluation_protocol.md`](documentation/research/model_evaluation_protocol.md) for assumptions and limits.
- **Backend prototype:** Read-only FastAPI endpoints serve the local audited station inventory and data readiness. `/api/v1/forecasts` remains disabled. `/api/v1/forecasts/demo` runs an explicitly labeled historical replay using the GRU checkpoint and latest archived input window.
- **Dashboard prototype:** React + TypeScript displays the station inventory, interactive Bihar boundary map, source-separated historical PM candidate explorer, and a 24-hour archived GRU replay chart. The replay is not a current forecast, validated operational output, or farm-level measurement.
- **AI field-note helper:** An opt-in FastAPI endpoint combines a selected station's recent source-tagged PM history, an archived GRU replay when available, and farmer-selected crop context. It returns a constrained, source-linked research note. It is not enabled until an OpenAI API key is configured; it cannot provide live forecasts or verified plot-specific agronomy advice.

## Start the OpenAQ feasibility audit

1. Create an OpenAQ Explorer account and generate an API key (see [`dataset_sources.md`](dataset_sources.md)).
2. Set `OPENAQ_API_KEY` in your local shell. Do not paste it into source code or commit it.
3. Install the small Python dependency set with `python -m pip install -r requirements.txt`.
4. Run inventory discovery first: `python -m data_pipeline.ingestion.audit --inventory-only`.
5. Review `datasets/intermediate/station_inventory.csv` and the generated report. Only after reviewing station candidates, run a bounded measurement audit, for example: `python -m data_pipeline.ingestion.audit --from 2023-01-01 --to 2024-01-01`.

Raw API response pages are saved unmodified under `datasets/raw/openaq/`; generated inventory and feasibility summaries are intermediate artifacts. Raw and downloaded datasets are ignored by Git.

## Project plan and architecture

See [`architecture.md`](architecture.md) for the system plan, milestones, risks, and initial task board. See [`dataset_sources.md`](dataset_sources.md) for source-specific caveats and attribution.
For a fast local walkthrough, use [`documentation/demo_runbook.md`](documentation/demo_runbook.md).

## Run the local API

Install the separate backend dependencies and start the read-only API from the repository root:

```powershell
python -m pip install -r requirements-backend.txt
python -m uvicorn backend.app.main:app --reload
```

The interactive API documentation is at `http://127.0.0.1:8000/docs`. `GET /health`, `GET /api/v1/data/status`, and `GET /api/v1/stations` are available. With `DATABASE_URL` configured, station results come from PostgreSQL; otherwise, they come from the generated `datasets/intermediate/station_inventory.csv`. Set `AGRIAIR_STATION_INVENTORY` to override the CSV location. `GET /api/v1/forecasts` returns 503; the separate `/api/v1/forecasts/demo` endpoint is an explicitly historical replay and requires the local forecast windows, GRU model artifact, and ML dependencies. It must not be presented as live service output.

When `DATABASE_URL` is set and the observation candidate import has completed, `GET /api/v1/observation-candidates` returns paginated records. Optional filters are `station_id`, `pollutant`, `from`, and `to` (ISO-8601 timestamps with offsets); `limit` is capped at 2,000 and `offset` selects a page. The dashboard's historical explorer uses this endpoint. The route and response label these as research candidates and preserve source provenance; they are not forecast values or farm-level measurements.

### Optional AI field-note helper

The farmer page includes an opt-in AI helper. It sends a 30-day window of station observations, an archived GRU replay when one exists, the selected crop/stage/activity, and the farmer's optional question to the configured OpenAI-compatible Responses API. It does not send the browser's location coordinates. The request sets `store: false`, uses a strict JSON Schema response, and the backend keeps the API key out of the frontend. The response is labeled as historical research support and can cite only the supplied ICAR references.

For local development, the backend loads `.env.local` from the repository root. Set `OPENAI_API_KEY` (or `MODEL_API_KEY` / `META_API_KEY`) and optionally `OPENAI_BASE_URL` and `AGRIAIR_AI_MODEL`, then restart the API. For Meta Model API, use base URL `https://api.meta.ai/v1` and model `muse-wonder-1.0`; for OpenAI, use its standard base URL and a compatible model. Keep the real key out of source control and the frontend. Without a key, `GET /api/v1/advisor/status` reports the helper disabled and the UI explains what setup is missing. `POST /api/v1/advisor/insights` requires PostgreSQL with the candidate observation import completed. Archived replay is available only for the combinations supported by the local model artifact; other stations still receive history-only context.

### Refresh recent inputs

`python -m data_pipeline.ingestion.refresh_recent` stages recent OpenAQ PM observations and the exact daily 00Z ECMWF IFS HRES run used during training for Gaya, Patna, and Muzaffarpur. It preserves raw responses in a run-specific directory, imports source-tagged PM rows idempotently when `DATABASE_URL` is configured, and writes a readiness report. When the 72 PM input intervals and 24 weather target intervals plus precipitation support are complete, it records future-only GRU and seasonal-naive research predictions for prospective evaluation. These predictions are **not served by the API**. The scorecard requires 30 qualifying issue days for every station/pollutant stream, ≥10% macro MAE improvement, wins on at least four of six streams, and macro RMSE no more than 5% worse than the baseline. Add `OPENAQ_API_KEY` and `DATABASE_URL` to the ignored root `.env.local` file before running unattended. On Windows, `scripts/install_daily_refresh_task.ps1` registers a daily 11:15 AM local-time Task Scheduler job only when both settings are present; logs go to `datasets/logs/scheduled_refresh.log`. Run `python -m data_pipeline.ingestion.refresh_recent --stage-only` to fetch and stage inputs without a database import.

The helper does not diagnose crop problems or prescribe chemical/fertilizer doses, irrigation schedules, or harvest timing. It should not be used for operational decisions until the input data and agronomic guidance have been independently validated with local agricultural experts.

To generate the local boundary and point-membership artifacts before starting the API, run `python -m data_pipeline.validation.geography` and `python -m data_pipeline.validation.fetch_bihar_boundary`. The latter preserves the ArcGIS JSON response under `datasets/raw/geography/` and creates `datasets/intermediate/bihar_boundary.geojson`. The API exposes that geometry at `GET /api/v1/geography/bihar-boundary`; station records include the audited boundary result when the geography CSV is present. The raw and intermediate files remain local and ignored by Git.

The dashboard uses OpenStreetMap standard tiles for interactive viewing with attribution. Keep tile requests to the visible map area; do not prefetch or package tiles for offline use. For production traffic, choose a tile provider with a suitable service agreement or host tiles. See the [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/).

## Optional PostgreSQL/PostGIS persistence

Backend requirements include SQLAlchemy, Alembic, GeoAlchemy, and Psycopg. Provision a PostgreSQL database with the PostGIS extension available, set `DATABASE_URL` (see `.env.example`), then run:

```powershell
alembic upgrade head
python -m data_pipeline.validation.import_metadata
```

The migrations create station metadata and WGS84 points, Bihar boundary geometry, audited station geography checks, candidate PM/weather observations, and model-release/forecast-run/value tables. The metadata importer is repeatable and updates inventory, geography, and boundary records. The separate candidate importer preserves source, station, timestamps, units, coverage, and missing weather as nulls; it upserts in batches and labels rows as research candidates. Neither importer creates forecast values. When `DATABASE_URL` is set in the API process, station, geography, and boundary endpoints read from PostgreSQL; without it, the API falls back to the local CSV/GeoJSON artifacts.

After importing the station metadata, update the schema and import the multi-year candidate series with:

```powershell
python -m alembic upgrade head
python -m data_pipeline.validation.import_observation_candidates
```

The default source is `datasets/intermediate/air_quality_multiyear_weather_candidate.csv` (about 297,000 rows). Importing this table does not make it approved training data or change forecast availability.

To regenerate the non-destructive source-stratified high-tail review outputs, run `python -m data_pipeline.validation.review_candidate_quality`. To rebuild coverage sensitivity window counts, run `python -m data_pipeline.validation.build_forecast_windows` with the archived forecast file and `--openaq-min-coverage 75` or `100`, then run `python -m data_pipeline.validation.summarize_coverage_window_sensitivity`. The p99.5 queue is for manual inspection only; it is not a regulatory cutoff or an automatic preprocessing rule.

The first migration intentionally has no automatic downgrade because dropping these tables would destroy imported records. Take and review a database backup before any manually planned schema removal.

To run the frontend, use `cd frontend`, `npm ci`, and `npm run dev`. The development server proxies API requests to `127.0.0.1:8000`.

## Scientific safeguards

- Nearby monitoring stations are reference observations, not farm-level measurements.
- Measurements, model estimates, and forecasts must be visibly distinguished.
- ERA5/NASA POWER historical weather and future weather forecasts have distinct roles.
- No metrics, station availability, or crop effects will be reported before verification.
- Do not select or deploy a model from the reused 2025 folds or 2026 development holdout. A future confirmatory evaluation must be frozen in advance and report source/regime-specific skill.

## Development environment

The initial data audit uses Python and HTTP requests. ML dependencies are separate so data audits remain lightweight. Install them with `python -m pip install -r requirements-ml.txt`; run `python -m data_pipeline.validation.train_sequence_models` for the pooled LSTM/GRU/CNN-LSTM experiment and `python -m data_pipeline.validation.train_random_forest` for the multi-output tree benchmark. Backend dependencies are in `requirements-backend.txt`, while the frontend manages its own npm dependencies under `frontend/`. Current PyTorch Windows wheels support Python 3.10–3.14 ([official installation guide](https://docs.pytorch.org/get-started/)).
