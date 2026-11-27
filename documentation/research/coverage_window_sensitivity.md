# Forecast-window coverage sensitivity

This is an availability sensitivity, not a model evaluation. Each variant requires a window's 72 PM inputs and 24 PM targets to be contiguous, source-consistent, and supported by the archived weather. The coverage policies apply to every OpenAQ PM period in that 96-hour sequence; XKDR coverage is unreported, so XKDR stays in a separate stratum and is unchanged.

| PM coverage policy | Complete windows | OpenAQ windows | XKDR windows | Change vs all-valid |
|---|---:|---:|---:|---:|
| All finite, nonnegative PM; retain reported coverage metadata | 2,369 | 282 | 2,087 | +0 (+0.0%) |
| OpenAQ ≥75% on all 96 PM hours; XKDR unknown retained | 2,127 | 40 | 2,087 | -242 (-10.2%) |
| OpenAQ 100% on all 96 PM hours; XKDR unknown retained | 2,087 | 0 | 2,087 | -282 (-11.9%) |
| OpenAQ targets ≥75%; history retained; XKDR unknown retained | 2,153 | 66 | 2,087 | -216 (-9.1%) |
| OpenAQ targets 100%; history retained; XKDR unknown retained | 2,089 | 2 | 2,087 | -280 (-11.8%) |

## OpenAQ coverage impact by station and pollutant

| Station | Pollutant | All-valid | OpenAQ ≥75% | OpenAQ 100% |
|---:|---|---:|---:|---:|
| 10599 | PM10 | 44 | 1 | 0 |
| 10599 | PM2.5 | 44 | 1 | 0 |
| 10823 | PM10 | 51 | 10 | 0 |
| 10823 | PM2.5 | 50 | 6 | 0 |
| 301391 | PM10 | 2 | 0 | 0 |
| 301391 | PM2.5 | 2 | 0 | 0 |
| 7494 | PM10 | 44 | 11 | 0 |
| 7494 | PM2.5 | 45 | 11 | 0 |

## Interpretation

The ≥75% and 100% rules are sensitivity scenarios, not selected exclusions. Requiring every input and target hour in a 96-hour window to meet a threshold has a compounding effect. Target-only rules test label completeness while retaining available history; they do not assert that low-coverage inputs are harmless. None of these counts mean excluded measurements are invalid. All existing periods have already informed development and must not be called an untouched test set.
For exploratory development, keep finite nonnegative values and carry coverage as quality metadata. For future evaluation, compare target-coverage scenarios on the same forecasts, report input-coverage strata separately, and keep XKDR's unknown coverage distinct. Do not choose a rule based on the model score.

Input variants:
- `E:\AgriAir Intelligence\datasets\intermediate\forecast_training_windows_00Z.csv`
- `E:\AgriAir Intelligence\datasets\intermediate\forecast_training_windows_00Z_openaq_ge75.csv`
- `E:\AgriAir Intelligence\datasets\intermediate\forecast_training_windows_00Z_openaq_100.csv`
- `E:\AgriAir Intelligence\datasets\intermediate\forecast_training_windows_00Z_target_ge75.csv`
- `E:\AgriAir Intelligence\datasets\intermediate\forecast_training_windows_00Z_target_100.csv`
Detailed counts: `E:\AgriAir Intelligence\datasets\intermediate\forecast_window_coverage_sensitivity.csv`.
