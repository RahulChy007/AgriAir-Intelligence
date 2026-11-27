# Forecast alignment and evaluation protocol

**Status:** Development protocol, updated 2026-11-25. Current metrics remain exploratory; no model is selected.

## Target and weather timestamps

- OpenAQ hourly observations have explicit `period.datetimeFrom` and `period.datetimeTo` bounds. The audited OpenAQ intervals are one hour long and run from UTC `:30` to the next UTC `:30`. Their midpoint is on the UTC hour.
- XKDR's CPCB-derived archive documents timestamps as IST on the hour. Its `period_start` values are treated as the start of one-hour periods; that duration interpretation is an assumption based on the archive's hourly series and schema.
- PM labels are associated with the hourly forecast valid time at the PM interval midpoint. This places both sources on the same valid-time grid while retaining source boundaries and labels.
- Open-Meteo temperature, relative humidity, wind speed, and wind direction are instantaneous values at the forecast valid time. Use values at each PM interval midpoint.
- Open-Meteo precipitation at hour `t` is a sum over `(t-1h, t]`, not an instantaneous rate. For a PM interval centered at `t`, the feature builder combines `precip(t)` and `precip(t+1h)` with equal half-hour weights. This is a temporal-overlap approximation that assumes precipitation is uniform within each weather hour. Lead 25 is read to construct the feature for PM target lead 24; it is support data, not an additional prediction target.

The feature builder and sequence audit implement these rules. The replayed forecast-weather table contains the archived hourly values plus the support lead. Its derived modeling windows contain 72 PM history values, 24 PM targets, and 5 weather covariates at each of 24 target times; the precipitation covariate uses the adjacent-hour overlap calculation.

## Current development comparisons

- The primary current chronological diagnostic is four expanding-window folds within 2025, trained and validated on XKDR-only windows. Each quarter is validation once; training uses only earlier issue dates. These folds compare a fixed Random Forest with persistence and previous-day seasonal naive.
- 2025 has already informed feature and model iteration, so these are development folds, not confirmatory estimates. Their overlapping target windows also make row-wise independent confidence intervals inappropriate.
- The 2026 split is a repeatedly inspected development holdout. It also crosses the XKDR-to-OpenAQ source transition and the Open-Meteo IFS model-cycle change dated 2026-05-12. It must not be described as an untouched test set or clean future generalization estimate.
- Existing 2024/2025/2026 year-split baseline and model metrics created before the precipitation overlap correction are superseded. Recompute them from the corrected window table before comparing methods. Metrics that use only PM targets and no weather features are unaffected by the precipitation correction but retain their original split limitations.

## Observation completeness and coverage sensitivity

- Preserve the multi-year candidate source table. Do not automatically clip or exclude high but finite, nonnegative PM observations based on the review-only empirical p99.5 queue.
- For exploratory development, retain finite nonnegative PM values and retain source, sensor, period, and coverage provenance. Do not feed coverage into the model as a feature until a separate leakage/availability analysis justifies that use.
- OpenAQ's hourly coverage is reported as a percentage of expected sub-hour observations. Compare unfiltered OpenAQ windows against ≥75% and 100% coverage scenarios. The current sensitivity requires the policy across all 72 inputs and 24 targets, and is therefore a conservative feasibility screen, not a selected target-quality rule.
- XKDR's corresponding coverage is unreported. Keep XKDR as a separate source stratum; never substitute 100% or zero for unknown coverage.
- The current all-valid table yields 2,369 complete windows (2,087 XKDR, 282 OpenAQ). Applying ≥75% to every OpenAQ period leaves 2,127 total windows, including only 40 OpenAQ windows. Requiring 100% leaves no OpenAQ windows. See [`coverage_window_sensitivity.md`](coverage_window_sensitivity.md). This demonstrates limited OpenAQ sequence feasibility under strict completeness, not that its excluded records are invalid.

## Reporting and future confirmation

For any future frozen comparison, define issue dates, source eligibility, model versions, missingness rules, coverage scenario, features, hyperparameters, and selection criteria before examining evaluation labels. Report MAE, RMSE, and bias by site, pollutant, and lead group, plus a stream-macro summary. Report results separately across source and weather-model regimes. Do not choose a final model on the reused 2025 folds or 2026 development holdout. A later untouched period or a preregistered rolling-origin design is required for confirmatory claims. Any uncertainty interval should account for serial dependence and overlapping target windows, for example by resampling issue-date blocks rather than individual forecast rows.
