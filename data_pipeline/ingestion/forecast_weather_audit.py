"""Check archived ECMWF run availability for a 24-hour Bihar weather forecast window."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from datetime import date, datetime, time as day_time, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "datasets" / "raw" / "weather" / "open_meteo_single_runs"
OUT_DIR = ROOT / "datasets" / "intermediate"
API = "https://single-runs-api.open-meteo.com/v1/forecast"
STATIONS = {
    7494: {"name": "Gaya", "latitude": 24.762518, "longitude": 84.982348},
    10599: {"name": "Patna", "latitude": 25.599486, "longitude": 85.113666},
    10823: {"name": "Muzaffarpur", "latitude": 26.114420, "longitude": 85.398130},
    301391: {"name": "Samastipur", "latitude": 25.859655, "longitude": 85.779440},
}
VARIABLES = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", default="2025-09-01", help="First daily run date, inclusive")
    parser.add_argument("--to", dest="end", default="2025-10-01", help="End date, exclusive")
    parser.add_argument("--run-hour-utc", type=int, default=0, choices=(0, 6, 12, 18))
    return parser.parse_args()


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"No rows to write: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if end <= start:
        raise ValueError("--to must be later than --from")
    dates = []
    cursor = start
    while cursor < end:
        dates.append(cursor)
        cursor += timedelta(days=1)
    lats = ",".join(str(station["latitude"]) for station in STATIONS.values())
    lons = ",".join(str(station["longitude"]) for station in STATIONS.values())
    forecast_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []
    failures = []
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_run_dir = RAW_DIR / f"run-{run_id}"
    raw_run_dir.mkdir(parents=True, exist_ok=False)
    with requests.Session() as session:
        session.headers["User-Agent"] = "AgriAir-Forecast-Feasibility/1.0"
        for index, run_date in enumerate(dates):
            run = datetime.combine(run_date, day_time(args.run_hour_utc), tzinfo=timezone.utc)
            params = {
                "latitude": lats, "longitude": lons, "models": "ecmwf_ifs",
                "run": run.strftime("%Y-%m-%dT%H:%M"), "forecast_hours": 48,
                "hourly": ",".join(VARIABLES), "timezone": "UTC", "wind_speed_unit": "ms",
                "precipitation_unit": "mm", "temperature_unit": "celsius",
            }
            try:
                response = session.get(API, params=params, timeout=90)
                response.raise_for_status()
                payload = response.json()
                raw_path = raw_run_dir / f"ecmwf_ifs_{run:%Y%m%dT%H}Z.json"
                raw_path.write_bytes(response.content)
                locations = payload if isinstance(payload, list) else [payload]
                if len(locations) != len(STATIONS):
                    raise ValueError(f"Expected {len(STATIONS)} location responses, received {len(locations)}")
                for (station_id, station), location in zip(STATIONS.items(), locations):
                    hourly = location.get("hourly") or {}
                    stamps = hourly.get("time", [])
                    indexes = [i for i, stamp in enumerate(stamps) if run < datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc) <= run + timedelta(hours=24)]
                    stats = {name: sum(1 for i in indexes if i < len(hourly.get(name, [])) and hourly[name][i] is not None) for name in VARIABLES}
                    summary_rows.append({
                        "run_utc": run.isoformat().replace("+00:00", "Z"), "station_id": station_id,
                        "station_name": station["name"], "grid_latitude": location.get("latitude"),
                        "grid_longitude": location.get("longitude"), "forecast_hours_available": len(indexes),
                        **{f"{name}_valid_hours": value for name, value in stats.items()},
                        **{f"{name}_coverage_percent": round(100 * value / 24, 2) for name, value in stats.items()},
                    })
                    for i in indexes:
                        row = {
                            "station_id": station_id, "station_name": station["name"],
                            "model": "ECMWF IFS HRES via Open-Meteo Single Runs",
                            "run_utc": run.isoformat().replace("+00:00", "Z"),
                            "valid_time_utc": datetime.fromisoformat(stamps[i]).replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
                        }
                        for name in VARIABLES:
                            values = hourly.get(name, [])
                            row[name] = values[i] if i < len(values) else None
                        forecast_rows.append(row)
                print(f"Fetched run {run:%Y-%m-%dT%H:%M}Z")
            except (requests.RequestException, ValueError, KeyError, json.JSONDecodeError) as exc:
                failures.append({"run_utc": run.isoformat(), "error": str(exc)})
                print(f"Run unavailable {run:%Y-%m-%dT%H:%M}Z: {exc}", file=sys.stderr)
            if index + 1 < len(dates):
                time.sleep(1)

    suffix = f"{start:%Y%m%d}_{end:%Y%m%d}_run{args.run_hour_utc:02d}Z"
    rows_path = OUT_DIR / f"forecast_weather_sample_{suffix}.csv"
    summary_path = OUT_DIR / f"forecast_weather_coverage_{suffix}.csv"
    write_csv(rows_path, forecast_rows)
    write_csv(summary_path, summary_rows)
    complete_station_runs = [
        row for row in summary_rows
        if row["forecast_hours_available"] == 24
        and all(row[f"{name}_valid_hours"] == 24 for name in VARIABLES)
    ]
    complete_station_counts = Counter(row["run_utc"] for row in complete_station_runs)
    complete_dates = {run for run, count in complete_station_counts.items() if count == len(STATIONS)}
    report_lines = [
        "# Archived forecast-weather feasibility audit", "",
        f"Model: ECMWF IFS HRES; daily run time {args.run_hour_utc:02d}:00 UTC; run dates {start} inclusive to {end} exclusive.",
        "For each run, the audit checks the next 24 valid hours after initialization (hour 1 through hour 24; lead hour 0 is excluded). The single-run archive preserves the specific forecast issue, so this tests real historical future covariates rather than substituting reanalysis observations.",
        f"Available runs: {len(dates) - len(failures)} / {len(dates)}. Failed runs: {len(failures)}.",
        f"Runs with complete 24-hour coverage for all variables at all stations: {len(complete_dates)} / {len(dates)}.", "",
        "Units: temperature °C; wind speed m/s; wind direction degrees; precipitation mm (hourly amount).",
        "| Station | Run | Forecast hours | T2M | RH2M | Wind speed | Wind direction | Precipitation |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary_rows:
        report_lines.append(
            f"| {row['station_name']} (`{row['station_id']}`) | {row['run_utc']} | {row['forecast_hours_available']} | "
            f"{row['temperature_2m_coverage_percent']}% | {row['relative_humidity_2m_coverage_percent']}% | "
            f"{row['wind_speed_10m_coverage_percent']}% | {row['wind_direction_10m_coverage_percent']}% | {row['precipitation_coverage_percent']}% |"
        )
    report_lines.extend([
        "", "These are weather forecast inputs, not air-quality predictions. Forecast run availability is not a skill result; compare forecast meteorology with an observation/reanalysis reference and evaluate the pollutant model on chronological holdouts. Open-Meteo's archive/licensing and the chosen model version must be cited in any research or application.",
        "", f"Raw run replies: `{raw_run_dir}`. Hourly sample: `{rows_path}`. Coverage table: `{summary_path}`.", "",
    ])
    report_path = OUT_DIR / f"forecast_weather_feasibility_{suffix}.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"Forecast rows: {len(forecast_rows)}")
    print(f"Coverage: {summary_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Forecast weather audit stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
