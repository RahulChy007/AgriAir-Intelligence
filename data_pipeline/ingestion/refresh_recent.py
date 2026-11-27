"""Refresh recent OpenAQ observations and ECMWF forecast inputs for model stations.

This stages and imports source-tagged inputs; it does not publish predictions.
The current GRU has not passed the project's deployment evaluation gate.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

from data_pipeline.ingestion.audit import (
    cached_sensor_metadata,
    first_timestamp,
    measurement_timestamp,
    parse_utc_timestamp,
    sensor_parameter,
)
from data_pipeline.ingestion.openaq_client import OpenAQClient, save_raw_page
from data_pipeline.validation.import_observation_candidates import import_candidates
from backend.app.research_forecast import model_artifact_sha256, predict_research_window


ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "datasets" / "intermediate" / "station_inventory.csv"
RAW_DIR = ROOT / "datasets" / "raw" / "scheduled_refresh"
OUT_DIR = ROOT / "datasets" / "intermediate" / "scheduled_refresh"
FORECAST_API = "https://single-runs-api.open-meteo.com/v1/forecast"
MODEL_STATIONS = {"7494", "10599", "10823"}
WEATHER_FIELDS = (
    "temperature_2m", "relative_humidity_2m", "wind_speed_10m",
    "wind_direction_10m", "precipitation",
)
IST = ZoneInfo("Asia/Kolkata")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def normalized_pollutant(sensor: dict[str, Any]) -> str | None:
    value = sensor_parameter(sensor).replace(".", "").lower()
    return {"pm25": "PM2.5", "pm2_5": "PM2.5", "pm10": "PM10"}.get(value)


def is_ug_m3(sensor: dict[str, Any]) -> bool:
    units = str((sensor.get("parameter") or {}).get("units") or "").lower()
    return units.replace("μ", "u").replace("µ", "u").replace("³", "3").replace(" ", "") in {
        "ug/m3", "ugm-3", "micrograms/m3", "microgram/m3",
    }


def current_sensor_map(station_rows: list[dict[str, str]], now: datetime) -> dict[int, tuple[dict[str, str], dict[str, Any], str]]:
    metadata = cached_sensor_metadata()
    grouped: dict[tuple[str, str], list[tuple[datetime, int, dict[str, str], dict[str, Any], str]]] = defaultdict(list)
    for station in station_rows:
        if station["station_id"] not in MODEL_STATIONS:
            continue
        for raw_id in filter(None, station.get("sensor_ids", "").split(";")):
            sensor_id = int(raw_id)
            sensor = metadata.get(sensor_id)
            if not sensor or not is_ug_m3(sensor):
                continue
            pollutant = normalized_pollutant(sensor)
            if not pollutant:
                continue
            latest_text = first_timestamp(sensor.get("datetimeLast") or {}, "utc")
            latest = parse_utc_timestamp(latest_text) if latest_text else None
            if latest is None or latest < now - timedelta(days=30):
                continue
            grouped[(station["station_id"], pollutant)].append((latest, sensor_id, station, sensor, pollutant))

    selected: dict[int, tuple[dict[str, str], dict[str, Any], str]] = {}
    for options in grouped.values():
        _, sensor_id, station, sensor, pollutant = max(options, key=lambda item: item[0])
        selected[sensor_id] = (station, sensor, pollutant)
    return selected


def fetch_pm(now: datetime, days: int, run_id: str, station_rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    start, end = now - timedelta(days=days), now
    selected = current_sensor_map(station_rows, now)
    if not selected:
        raise RuntimeError("No recent PM sensors in the audited inventory. Rerun inventory discovery and review sensor metadata.")

    run_raw_dir = RAW_DIR / run_id / "openaq"
    rows_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    client = OpenAQClient()
    for sensor_id, (station, sensor, pollutant) in selected.items():
        params = {
            "datetime_from": start.isoformat().replace("+00:00", "Z"),
            "datetime_to": now.isoformat().replace("+00:00", "Z"),
        }
        label = f"sensor-{sensor_id}"
        for page, payload, raw in client.iter_results(
            f"sensors/{sensor_id}/measurements/hourly", params, page_size=100,
        ):
            save_raw_page(raw, run_raw_dir, label, page)
            for item in payload.get("results", []):
                period = item.get("period") or {}
                stamp = parse_utc_timestamp(measurement_timestamp(item))
                end_stamp = parse_utc_timestamp(first_timestamp(period, "datetimeTo"))
                value = item.get("value")
                if stamp is None or end_stamp is None or end_stamp <= stamp:
                    continue
                if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
                    continue
                coverage = item.get("coverage") or {}
                local_stamp = stamp.astimezone(IST)
                row = {
                    "station_id": station["station_id"], "station_name": station["station_name"],
                    "station_role": "monitoring_station", "timestamp_utc": stamp.isoformat().replace("+00:00", "Z"),
                    "period_end_utc": end_stamp.isoformat().replace("+00:00", "Z"),
                    "timestamp_ist": local_stamp.isoformat(), "pollutant": pollutant,
                    "value_ug_m3": float(value), "source": "OpenAQ_CPCB_sensor",
                    "source_station_id": str(sensor_id),
                    "source_unit": (sensor.get("parameter") or {}).get("units"),
                    "source_sample_count": coverage.get("observedCount"),
                    "source_coverage_percent": coverage.get("percentCoverage"),
                    "source_period_start": stamp.isoformat().replace("+00:00", "Z"),
                }
                key = (row["station_id"], pollutant, row["timestamp_utc"])
                prior = rows_by_key.get(key)
                if prior is None or (row.get("source_coverage_percent") or -1) > (prior.get("source_coverage_percent") or -1):
                    rows_by_key[key] = row

    rows = sorted(rows_by_key.values(), key=lambda item: (item["station_id"], item["pollutant"], item["timestamp_utc"]))
    return rows, {"selected_sensors": len(selected), "rows": len(rows), "from_utc": start.isoformat(), "to_utc": now.isoformat()}


def fetch_weather(now: datetime, run_id: str, station_rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    issue_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stations = {row["station_id"]: row for row in station_rows if row["station_id"] in MODEL_STATIONS}
    raw_dir = RAW_DIR / run_id / "weather"
    raw_dir.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict[str, Any]] = []
    readiness: list[dict[str, Any]] = []
    with requests.Session() as session:
        session.headers["User-Agent"] = "AgriAir-Research-Refresh/1.0"
        for station_id in sorted(MODEL_STATIONS):
            station = stations.get(station_id)
            if not station or not station.get("latitude") or not station.get("longitude"):
                readiness.append({"station_id": station_id, "weather_hours_available": 0, "weather_complete_24h": False, "reason": "station coordinates missing"})
                continue
            params = {
                "latitude": station["latitude"], "longitude": station["longitude"],
                "models": "ecmwf_ifs", "hourly": ",".join(WEATHER_FIELDS),
                "run": issue_time.strftime("%Y-%m-%dT%H:%M"), "forecast_hours": 48,
                "timezone": "UTC", "wind_speed_unit": "ms",
                "precipitation_unit": "mm", "temperature_unit": "celsius",
            }
            try:
                response = session.get(FORECAST_API, params=params, timeout=60)
                response.raise_for_status()
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                reason = f"exact {issue_time:%H}Z run unavailable" + (f" (HTTP {status})" if status else f" ({type(exc).__name__})")
                readiness.append({
                    "station_id": station_id, "weather_hours_available": 0,
                    "weather_complete_24h_with_support": False,
                    "weather_model": "ECMWF IFS HRES, exact single run",
                    "reason": reason,
                })
                continue
            raw = response.content
            (raw_dir / f"station-{station_id}.json").write_bytes(raw)
            payload = response.json()
            hourly = payload.get("hourly") or {}
            stamps = hourly.get("time") or []
            station_rows_out = []
            for index, stamp_text in enumerate(stamps):
                stamp = datetime.fromisoformat(stamp_text).replace(tzinfo=timezone.utc)
                values = {field: (hourly.get(field) or [None] * len(stamps))[index] for field in WEATHER_FIELDS}
                if issue_time < stamp <= issue_time + timedelta(hours=25) and all(isinstance(values[field], (int, float)) and math.isfinite(values[field]) for field in WEATHER_FIELDS):
                    station_rows_out.append({
                        "station_id": station_id, "station_name": station["station_name"],
                        "model": "ECMWF IFS HRES via Open-Meteo Single Runs API",
                        "run_utc": issue_time.isoformat().replace("+00:00", "Z"),
                        "retrieved_at_utc": now.isoformat().replace("+00:00", "Z"),
                        "valid_time_utc": stamp.isoformat().replace("+00:00", "Z"), **values,
                    })
            all_rows.extend(station_rows_out)
            weather_by_time = {datetime.fromisoformat(row["valid_time_utc"].replace("Z", "+00:00")): row for row in station_rows_out}
            required_times = [issue_time + timedelta(hours=lead) for lead in range(1, 26)]
            complete = all(
                stamp in weather_by_time and stamp + timedelta(hours=1) in weather_by_time
                for stamp in required_times[:24]
            )
            readiness.append({
                "station_id": station_id, "weather_hours_available": len(station_rows_out),
                "weather_complete_24h_with_support": complete,
                "weather_model": "ECMWF IFS HRES, exact single run",
                "weather_run_utc": issue_time.isoformat().replace("+00:00", "Z"),
            })
    return all_rows, readiness


def pm_readiness(rows: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    results = []
    for station_id in sorted(MODEL_STATIONS):
        for pollutant in ("PM10", "PM2.5"):
            values = sorted(
                [
                    (datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00")), row)
                    for row in rows if row["station_id"] == station_id and row["pollutant"] == pollutant
                ],
                key=lambda item: item[0],
            )
            recent = [(stamp, row) for stamp, row in values if now - timedelta(hours=74) <= stamp <= now]
            contiguous = len(recent) >= 72 and all(
                (recent[index][0] - recent[index - 1][0]) == timedelta(hours=1)
                for index in range(1, len(recent))
            )
            source_consistent = len({row["source"] for _, row in recent[-72:]}) <= 1
            results.append({
                "station_id": station_id, "pollutant": pollutant,
                "observation_hours": len(recent), "observations_ready": contiguous and source_consistent,
                "single_source": source_consistent,
            })
    return results


def input_window(
    rows: list[dict[str, Any]], station_id: str, pollutant: str, issue_time: datetime,
) -> tuple[list[float] | None, str | None]:
    expected = [
        issue_time - timedelta(hours=72, minutes=30) + timedelta(hours=index)
        for index in range(72)
    ]
    by_time: dict[datetime, dict[str, Any]] = {}
    for row in rows:
        if row["station_id"] != station_id or row["pollutant"] != pollutant:
            continue
        stamp = datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
        by_time[stamp] = row
    missing = [stamp for stamp in expected if stamp not in by_time]
    if missing:
        return None, f"{len(missing)} of 72 expected PM input hours are missing"
    selected = [by_time[stamp] for stamp in expected]
    sources = {row["source"] for row in selected}
    if len(sources) != 1:
        return None, "PM history switches source within the 72-hour input window"
    try:
        values = [float(row["value_ug_m3"]) for row in selected]
    except (TypeError, ValueError):
        return None, "PM history contains an invalid value"
    if not all(math.isfinite(value) and value >= 0 for value in values):
        return None, "PM history contains a negative or non-finite value"
    return values, None


def aligned_weather_window(
    rows: list[dict[str, Any]], station_id: str, issue_time: datetime,
) -> list[dict[str, float]] | None:
    by_time = {
        datetime.fromisoformat(row["valid_time_utc"].replace("Z", "+00:00")).astimezone(timezone.utc): row
        for row in rows if row["station_id"] == station_id and row.get("run_utc") == issue_time.isoformat().replace("+00:00", "Z")
    }
    output = []
    for lead in range(1, 25):
        stamp = issue_time + timedelta(hours=lead)
        current, following = by_time.get(stamp), by_time.get(stamp + timedelta(hours=1))
        if current is None or following is None:
            return None
        if any(current.get(name) is None for name in WEATHER_FIELDS[:-1]) or current.get("precipitation") is None or following.get("precipitation") is None:
            return None
        output.append({
            **{name: float(current[name]) for name in WEATHER_FIELDS[:-1]},
            "precipitation": (float(current["precipitation"]) + float(following["precipitation"])) / 2.0,
        })
    return output


def generate_research_forecasts(
    pm_rows: list[dict[str, Any]], weather_rows: list[dict[str, Any]], now: datetime, issue_time: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    forecasts, readiness = [], []
    artifact_hash: str | None = None
    for station_id in sorted(MODEL_STATIONS):
        for pollutant in ("PM10", "PM2.5"):
            history, reason = input_window(pm_rows, station_id, pollutant, issue_time)
            weather = aligned_weather_window(weather_rows, station_id, issue_time)
            row_status = {"station_id": station_id, "pollutant": pollutant, "issue_time_utc": issue_time.isoformat().replace("+00:00", "Z")}
            if history is None or weather is None:
                row_status.update({"research_inference_ready": False, "reason": reason or "exact-run 24-hour weather window or precipitation support is incomplete"})
                readiness.append(row_status)
                continue
            # Do not score partially elapsed target intervals as prospective forecasts.
            try:
                predictions = predict_research_window(station_id, pollutant, issue_time, history, weather)
            except (ImportError, RuntimeError, ValueError) as exc:
                row_status.update({"research_inference_ready": False, "reason": f"inference unavailable ({type(exc).__name__})"})
                readiness.append(row_status)
                continue
            future = [
                item for item in predictions
                if datetime.fromisoformat(item["valid_time_utc"].replace("Z", "+00:00")) - timedelta(minutes=30) > now
            ]
            if future and artifact_hash is None:
                artifact_hash = model_artifact_sha256()
            for item in future:
                forecasts.append({
                    "station_id": station_id, "pollutant": pollutant,
                    "issue_time_utc": issue_time.isoformat().replace("+00:00", "Z"),
                    "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
                    "pm_source": "OpenAQ_CPCB_sensor",
                    "weather_run": "ECMWF IFS HRES via Open-Meteo Single Runs API",
                    "model_artifact_sha256": artifact_hash,
                    **item,
                })
            row_status.update({
                "research_inference_ready": len(future) > 0,
                "prospective_hours_logged": len(future),
                "latest_input_hour_utc": issue_time.isoformat().replace("+00:00", "Z"),
            })
            readiness.append(row_status)
    return forecasts, readiness


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=8, help="recent observation window (default: 8 days)")
    parser.add_argument("--stage-only", action="store_true", help="write input snapshots without importing observations to PostgreSQL")
    args = parser.parse_args()
    if not 3 <= args.days <= 30:
        parser.error("--days must be between 3 and 30")

    load_dotenv(ROOT / ".env.local", override=False)
    if not os.getenv("OPENAQ_API_KEY", "").strip():
        print("OPENAQ_API_KEY is missing; add it to .env.local before scheduling refreshes.", file=sys.stderr)
        return 2
    if not INVENTORY.is_file():
        print(f"Station inventory is missing: {INVENTORY}", file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%SZ") + f"_{datetime.now(timezone.utc).microsecond:06d}"
    with INVENTORY.open(newline="", encoding="utf-8-sig") as stream:
        inventory = list(csv.DictReader(stream))
    pm_rows, pm_summary = fetch_pm(now, args.days, run_id, inventory)
    if not pm_rows:
        raise RuntimeError("OpenAQ returned no valid hourly PM rows for the selected model stations; no refresh was published.")
    weather_rows, weather_ready = fetch_weather(now, run_id, inventory)
    issue_time = now.replace(hour=0, minute=0, second=0, microsecond=0)

    run_dir = OUT_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    pm_csv, weather_csv = run_dir / "recent_observations.csv", run_dir / "forecast_weather.csv"
    write_csv(pm_csv, pm_rows)
    write_csv(weather_csv, weather_rows)
    database_import: dict[str, Any] = {"attempted": False, "imported_rows": 0}
    if not args.stage_only and os.getenv("DATABASE_URL", "").strip():
        imported = import_candidates(pm_csv, source_dataset="openaq_scheduled_refresh")
        database_import = {"attempted": True, "imported_rows": imported}
    elif not args.stage_only:
        database_import["reason"] = "DATABASE_URL is not set; observations were staged as CSV only."

    inference_time = datetime.now(timezone.utc)
    pm_ready = pm_readiness(pm_rows, now)
    research_forecasts, inference_readiness = generate_research_forecasts(pm_rows, weather_rows, inference_time, issue_time)
    forecast_readiness = []
    for pm_item in pm_ready:
        weather_item = next((w for w in weather_ready if w["station_id"] == pm_item["station_id"]), {})
        inference_item = next((w for w in inference_readiness if w["station_id"] == pm_item["station_id"] and w["pollutant"] == pm_item["pollutant"]), {})
        forecast_readiness.append({
            **pm_item, **weather_item, **inference_item,
            "coverage_complete": inference_item.get("research_inference_ready", False),
        })
    forecast_csv = run_dir / "research_forecasts.csv"
    write_csv(forecast_csv, research_forecasts)

    from data_pipeline.validation.evaluate_prospective_forecasts import evaluate, write_report as write_gate_report

    gate_report = evaluate(now)
    write_gate_report(gate_report)
    report = {
        "run_id": run_id, "retrieved_at_utc": now.isoformat().replace("+00:00", "Z"),
        "mode": "input_refresh_only_no_forecast_served",
        "observation_summary": pm_summary, "database_import": database_import,
        "readiness": forecast_readiness,
        "research_forecasts_generated": len(research_forecasts),
        "prospective_evaluation": {
            "gate_passed": gate_report["gate_passed"],
            "report": str(ROOT / "datasets" / "intermediate" / "prospective_model_evaluation.json"),
        },
        "weather_model": "ECMWF IFS HRES via Open-Meteo Single Runs API",
        "inference_gate": {
            "eligible": False, "metric_gate_passed": gate_report["gate_passed"],
            "reason": "Research predictions are logged for prospective evaluation only. The live API remains disabled until the scorecard passes and the release is reviewed.",
        },
        "caveat": "Inputs are prepared for research use only. The GRU has not cleared the deployment evaluation gate; no operational forecast is generated.",
        "artifacts": {
            "observations_csv": str(pm_csv), "weather_csv": str(weather_csv),
            "research_forecasts_csv": str(forecast_csv) if research_forecasts else None,
            "raw_dir": str(RAW_DIR / run_id),
        },
    }
    (run_dir / "readiness.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Refresh staged: {run_dir}")
    print(f"PM rows: {len(pm_rows)}; weather rows: {len(weather_rows)}")
    print(f"Database imported: {database_import.get('imported_rows', 0)} rows")
    print(f"Readiness report: {run_dir / 'readiness.json'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, requests.RequestException, json.JSONDecodeError) as exc:
        print(f"Recent data refresh stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
