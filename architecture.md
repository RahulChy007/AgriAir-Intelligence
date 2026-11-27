# AgriAir — execution plan and architecture

## Current phase

The project is in exploratory ML evaluation. The OpenAQ audit, alternate CPCB-derived history check, retrospective weather alignment, archived forecast weather, candidate sequence materialization, and corrected-weather model comparisons are complete. A bounding box is a candidate discovery tool, not proof a location lies within Bihar; results require geographic and provider validation. No model has been approved for deployment.

## System architecture (target)

```mermaid
flowchart TD
  A[Public air quality APIs] --> B[Ingestion clients]
  C[Historical weather sources] --> B
  D[Weather forecast API]
  B --> E[Immutable raw responses]
  E --> F[Validation and provenance]
  F --> G[Processed time series]
  G --> H[Training and evaluation: persistence, RF, LSTM, GRU, CNN-LSTM]
  H --> I[Versioned model artifacts]
  I --> J[Scheduled inference]
  G --> K[(PostgreSQL + PostGIS)]
  J --> K
  K --> L[FastAPI]
  L --> M[React + TypeScript dashboard]
```

Predictions are stored with model version and generation time. The interface must label observed measurements, spatial estimates, and forecasts separately. Training and inference are separate jobs.

## Initial repository structure

```text
README.md
requirements.txt
.env.example
.gitignore
architecture.md
dataset_sources.md
data_pipeline/ingestion/       OpenAQ client and feasibility audit
datasets/raw/                  immutable downloaded source responses (ignored)
datasets/intermediate/         generated inventory/audit (ignored)
backend/                       planned FastAPI service
frontend/                      planned React + TypeScript application
ml_engine/                     planned preprocessing, models, evaluation
documentation/                 planned research and project deliverables
```

## Technical decisions

- **OpenAQ v3 first:** documented API supports location discovery, per-location sensors, and hourly aggregations. An API key is required. Use `X-API-Key`; never hardcode it.
- **Conservative discovery:** query ISO `IN` plus a Bihar-region bounding box, then validate each result's coordinates/location metadata. The box may include nearby out-of-state locations.
- **Raw preservation:** save each JSON response page byte-for-byte as returned (decoded JSON serialization is not a source-preserving export; the client therefore stores the response body directly) and keep derived summaries separate.
- **Small runtime footprint:** only `requests` is required for the initial CLI. No database, frontend, or ML framework is introduced before feasibility is known.
- **Measurement audit:** hourly values are fetched only when an explicit date interval is supplied. Completeness is calculated against the requested interval and available sensor span; duplicate timestamps and implausible negative values are flagged, not silently altered.
- **Time handling:** API UTC timestamps are kept as supplied in raw data. Derived timestamps are normalized to UTC. IST is a presentation concern.
- **Forecast alignment:** OpenAQ hourly periods are bounded and have midpoints on the UTC hour. XKDR `period_start` is interpreted as the start of an hourly period, based on provider documentation. Instantaneous weather is matched at PM midpoint; precipitation is overlap-weighted across adjacent preceding-hour sums, with a uniform-within-hour assumption.
- **Promotion gate:** pilot models are exploratory. The 2025 folds have been used for iteration, and the repeatedly inspected 2026 period includes PM source and weather-model shifts. Require a frozen, later or preplanned confirmatory evaluation before selecting a model.

## Milestones

1. **Research and feasibility (complete for pilot scope):** OpenAQ inventory and recent audit, Bihar boundary validation, XKDR historical extension/source comparison, historical weather alignment, and archived forecast/sequence audits are complete. Review source continuity and timestamp assumptions before final claims.
2. **Data engineering:** source-specific ingestion, immutable raw/intermediate/processed separation, cleaning rules, provenance, EDA, and reproducible features. The audited 297,217-row multi-year PM/weather candidate has been imported into PostgreSQL with source provenance and null weather preservation. A source-stratified p99.5 review-only quality audit and all/≥75%/100% OpenAQ coverage window sensitivity are complete; prospective confirmatory data remain pending.
3. **ML experiments (active):** corrected-weather three-seed sequence models and four expanding 2025 XKDR-only Random Forest folds have been evaluated. Treat all existing periods as development data. Next assess per-stream stability, source shifts, and a frozen confirmatory design.
4. **Backend/database (started):** read-only FastAPI service exposes station inventory and data readiness. PostgreSQL/PostGIS schema, initial migration, idempotent audited-artifact importer, and optional database-backed station/geography API reads are implemented. An archived GRU replay endpoint demonstrates inference separately; live forecast serving remains disabled pending validation and an operational artifact contract.
5. **Frontend (started):** React/TypeScript dashboard displays station inventory, readiness, a map with the Bihar state GIS boundary, a source-separated historical PM candidate scatter plot, and a 24-hour archived GRU replay. The replay is not a current prediction. Boundary membership does not validate station data or farm-level relevance.
6. **Integration and deployment:** tests, Docker, cloud deployment, operational documentation, academic report, presentation, and viva materials.

## Initial task board

| Status | Work |
|---|---|
| Done | Inspect repository and available runtimes; confirm clean, uncommitted Git repository |
| Done | Verify OpenAQ v3 key/header and rate-limit requirements from official documentation |
| Done | Implement inventory discovery, resumable sensor lookups, and bounded hourly feasibility audit |
| Done | Live OpenAQ metadata inventory: 46 candidates; 45 sensor lookups succeeded; one remains retryable |
| Done | September 2022 pilot failed; September 2025 pilot passed at five locations; 642-day audit completed for five Bihar locations |
| Done | Bihar GIS boundary check: 44 inside, two outside; three co-located ID pairs flagged |
| Done | NASA POWER hourly feasibility audit and interval-overlap PM/weather candidate table generated for five locations |
| Done | Conservative complete-case preprocessing candidate and chronological split-count review generated |
| Done | XKDR 2022–2025 audit, monthly completeness review, 2025 cross-source comparison, and reversible multi-year PM candidate |
| Done | NASA POWER historical weather extended through 2022–2026 and aligned to the multi-year PM candidate |
| Done | Daily 00Z ECMWF IFS Single Runs audit: 985/985 runs; all weather variables complete for all four sites on 984 days |
| Done | Strict 72-hour PM input / 24-hour target window feasibility review; core sites have 329–470 source-consistent windows per pollutant, Samastipur 33–34 |
| Done | Materialize 2,369 source-consistent 00Z candidate examples with 72 PM inputs, 24 targets, and exact-run forecast weather |
| Done | Implement persistence, previous-day seasonal-naive, and train-mean benchmarks with lead metrics; weather-feature model scores from the initial precipitation alignment are superseded |
| Done | Correct instantaneous weather matching to PM interval midpoint and precipitation to adjacent-hour overlap weighting; document uniform-within-hour assumption |
| Done | Add four expanding 2025 XKDR-only rolling-origin Random Forest folds; these are development diagnostics, not confirmatory evidence |
| Done | Refresh three-seed LSTM/GRU/CNN-LSTM evaluation using corrected weather features |
| Pending | Freeze a future confirmatory evaluation; quantify source/model-regime effects and evaluate station generalization before any model promotion |
| Done | Add read-only FastAPI health, station inventory, and data-readiness endpoints; forecast route explicitly reports unavailable |
| Done | Add React dashboard with live inventory filters, forecast-readiness states, and an OSM candidate-location map |
| Done | Export Bihar State Boundary geometry from the official GIS layer and expose it with audited inside/outside status in the API and map |
| Done | Define PostgreSQL/PostGIS station, boundary, geography-check, model-release, and forecast tables; add initial migration and idempotent metadata importer |
| Done | Provision local PostgreSQL/PostGIS, apply the migration, and import the audited metadata; API supports DB reads when configured |
| Done | Add source-aware batch persistence for the multi-year PM/weather candidate with null preservation and idempotent upsert |
| Done | Apply the observation-table migration and import the 297,217-row candidate dataset; verify imported record output and timestamp coverage |
| Done | Add filtered, paginated candidate-history API and dashboard scatter plot with per-source labels, summary statistics, and filtered CSV export |
| Done | Add a separate archived GRU forecast-replay API and dashboard chart; retain 503 for the live forecast endpoint |
| Done | Generate source-stratified p99.5 high-tail review files without dropping candidate records; inspect the Patna 2026 episode against preserved OpenAQ raw responses |
| Done | Preserve original PM data and produce source-specific p99.5 review queues plus source-coverage window sensitivity; document the exploratory inclusion policy |
| Pending | Collect a new prospective evaluation period after freezing model, feature, coverage, and selection rules |
| Pending | Design persistence and API contracts for forecast runs only after the inference artifact and database schema are defined |

## Risks and gates

- **Sparse or inconsistent stations:** likely the primary project risk. Do not force six candidate cities into scope; select only supported locations or revise sources.
- **Bounding box includes outside Bihar:** verify coordinates against an authoritative Bihar boundary before selection.
- **API history/request volume:** free tier is rate limited; keep the audit bounded, respect 429 responses, and avoid unattended bulk requests.
- **Station quality/provenance:** OpenAQ aggregates publicly available datasets and does not represent all global monitoring data. Verify provider, units, licenses, and gaps.
- **Leakage:** chronological splits, training-only scalers, and prediction-time covariates are required.
- **Farm interpretation:** station observations cannot be represented as measurements at individual farms.
- **Crop impacts:** exposure display must remain descriptive unless literature and validated data support crop-specific risk claims.

## External dependencies

- Required now: OpenAQ Explorer account/API key; internet access to `api.openaq.org`.
- Later candidates: CPCB sources, NASA POWER, ERA5/CDS (credentials/terms may apply), Open-Meteo (usage and attribution terms), Bihar statistics, PostgreSQL/PostGIS, PyTorch, FastAPI, React/TypeScript, and cloud hosting. Verify current terms and capabilities before integration.
