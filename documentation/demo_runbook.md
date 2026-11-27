# AgriAir two-day demo runbook

## Start the application

Run these commands from the project root in two separate PowerShell terminals. The API and dashboard need to stay running during the demo.

**Terminal 1 — API**

```powershell
python -m uvicorn backend.app.main:app --reload
```

**Terminal 2 — dashboard**

```powershell
cd frontend
npm run dev
```

Open the local URL printed by Vite, usually `http://localhost:5173`. If a dependency is missing, install it once:

```powershell
python -m pip install -r requirements-backend.txt
python -m pip install -r requirements-ml.txt
cd frontend
npm ci
```

The archived replay also needs the local ignored files `datasets/intermediate/forecast_training_windows_00Z.csv` and `model_artifacts/sequence_models_00Z/` with its GRU checkpoint and preprocessing file. Do not commit API keys or database passwords.

## Quick health check

In a third PowerShell terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/forecasts/demo?station_id=7494&pollutant=PM10'
```

The demo response should have `mode: archived_replay` and 24 hourly points. The normal `/api/v1/forecasts` route intentionally returns HTTP 503; there is no live forecast service.

## Presentation walkthrough

1. Introduce AgriAir as a Bihar air-quality research prototype that combines CPCB/OpenAQ monitoring-station records, archived weather forecasts, a Python/FastAPI backend, and a React dashboard.
2. Show the station map and explain that it checks candidate station coordinates against Bihar's boundary; it does not claim measurements were taken on farms.
3. Show the historical observations view and its source labels. Explain that these are monitoring references and source coverage differs.
4. Scroll to **Archived 24-hour replay**. Select a station and PM pollutant. Point out the run time, GRU seed, source, hourly estimates, and µg/m³ axis.
5. State the limitation plainly: this is a replay from the latest available archived window for that selected stream, not a current forecast. Existing 2025/2026 periods have been used in development, so the scores are exploratory and not independent validation.

## If something fails

- **Dashboard says it cannot connect:** confirm Terminal 1 is still running at port 8000 and refresh the Vite page.
- **Replay says model files are missing:** check the two local artifact paths listed above. They are ignored generated data, so a source-only copy of the repository will not contain them.
- **Observation history reports a database error:** use the map and replay sections for the demo; the historical explorer requires the local PostgreSQL database and `DATABASE_URL`.
- **Some selected series has an older issue time:** the latest complete archived 00Z window differs by station and pollutant. This is expected and the dashboard displays the selected series' issue time.

## Two-day priority

- **Day 1:** start the app on the presentation computer, verify the six supported station/pollutant combinations, capture screenshots, and fix only blockers that affect the demo.
- **Day 2:** rehearse the short walkthrough, prepare the report/slides using the limitations above, and avoid changing model/data rules immediately before submission.
