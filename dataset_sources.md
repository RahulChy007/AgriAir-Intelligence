# Dataset sources and collection notes

## OpenAQ API v3 — first source

- Documentation: https://docs.openaq.org/
- Base URL: `https://api.openaq.org/v3`
- Authentication: API key required in `X-API-Key`. Generate from an OpenAQ Explorer account at https://explore.openaq.org/register and manage it at https://explore.openaq.org/account.
- Documented general-use rate limit at time of setup: 60 requests/minute and 2,000/hour; monitor response headers and honor 429 responses.
- Relevant routes: `GET /locations` for discovery; `GET /locations/{id}/sensors` for sensor inventory; `GET /sensors/{id}/measurements/hourly` for bounded hourly aggregates.
- Discovery uses ISO `IN` and a Bihar-region bounding box. Bounding-box results are candidates and can include neighboring states; confirm coordinates against a geographic boundary before assigning district or selecting a station.
- OpenAQ describes its records as public data but requires users to comply with third-party terms and provide source attribution. Check provider-level license metadata before redistributing.
- The API provides measurements and metadata; a returned location is not automatically an active CPCB reference station or a farm sensor.

### Local setup

PowerShell (current terminal only):

```powershell
$env:OPENAQ_API_KEY = "paste-your-key-here"
python -m pip install -r requirements.txt
python -m data_pipeline.ingestion.audit --inventory-only
```

Keep the key in a private environment variable or a local ignored `.env` managed by your own tooling. Do not send the key in chat. A key is not needed to inspect this repository, but a live OpenAQ feasibility audit cannot run without it.

## Sources to evaluate after station feasibility

| Source | Intended role | Important qualification |
|---|---|---|
| CPCB | Station cross-check, standards, AQI method | Verify accessible data, station identity, method version, and validity conditions |
| NASA POWER | Historical meteorology | Hourly point API checked for five stations (2025-02-20 to 2026-11-24 UTC); gridded modeled data, not station observations. Confirm units and time-interval labels before joining to OpenAQ. |
| XKDR India Air Quality Database | CPCB-derived historical extension | Exact station name/coordinate matches found for Gaya, Patna, Muzaffarpur, and Samastipur. 2022–2025 audit and 2025 overlap comparison are complete. Third-party compilation, preliminary as received, CC BY 4.0 attribution required; disclose the 2026 switch to OpenAQ. |
| ERA5 | Historical weather reanalysis | Never treat future reanalysis values as information available at prediction time |
| Open-Meteo Single Runs | Archived forecast weather available at a past issue time | ECMWF IFS 00Z daily runs are being audited from 2024-03-14 onward for 24-hour lead windows at four stations. Preserve the run issue time and model-cycle version; cite Open-Meteo attribution and verify current terms. |
| Bihar Directorate of Economics & Statistics / state resources | District crop area, production, yield, crop calendar | Record source publication and year; do not fabricate missing values |
| Sentinel-5P/TROPOMI (optional) | Atmospheric-column context | Column measurements are not ground-level PM2.5/PM10 |

## Audit outputs

The CLI writes an inventory CSV and feasibility report beneath `datasets/intermediate/`, plus unmodified response pages under `datasets/raw/openaq/`. These local data outputs are excluded from Git. The report should be treated as evidence only after a successful live run, not as a claim of station availability.

The NASA POWER feasibility command is `python -m data_pipeline.ingestion.weather_audit`. It writes `weather_hourly.csv`, `weather_overlap.csv`, and `weather_feasibility.md` under `datasets/intermediate/`, and preserves source JSON under `datasets/raw/weather/nasa_power/`. The current candidate interval-overlap join can be regenerated with `python -m data_pipeline.ingestion.align_weather`; it reads the preserved OpenAQ snapshot and weather CSV and writes the joined table plus a coverage summary under `datasets/intermediate/`. Review the documented overlap-weighting assumption before training.

The XKDR archive feasibility command is `python -m data_pipeline.ingestion.xkdr_audit`. Set `XKDR_API_KEY` in the shell first; the key is read from the environment and is never written to disk or printed. The public demo key can query 2024 only. Use `--from-year 2022 --to-year-exclusive 2026` with a personal key to audit four full years, including 2025 for source overlap validation. The tool saves raw CSV responses in a run-specific directory under `datasets/raw/xkdr/` and generates a range-specific summary/report under `datasets/intermediate/`.

The archived forecast audit command is `python -m data_pipeline.ingestion.forecast_weather_audit --from 2024-03-14 --to 2026-11-24 --run-hour-utc 0`. It checks the 24 hours after each daily ECMWF IFS initialization, saves raw run replies in a run-specific directory, and writes hourly rows, per-station coverage, and a report under `datasets/intermediate/`. It requests temperature in °C, wind in m/s, and precipitation in mm; direction is in degrees. The 72-hour PM-input/24-hour target sequence audit is `python -m data_pipeline.validation.audit_forecast_sequences --forecast-file datasets/intermediate/forecast_weather_sample_20240314_20261124_run00Z.csv`. To materialize complete source-consistent windows, run `python -m data_pipeline.validation.build_forecast_windows --forecast-file datasets/intermediate/forecast_weather_sample_20240314_20261124_run00Z.csv`. Do not substitute later forecast runs or retrospective weather for the weather that was available at the prediction issue time.
