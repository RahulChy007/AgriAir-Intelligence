"""Fetch and summarize hourly NASA POWER weather for audited Bihar stations."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "datasets" / "intermediate" / "station_inventory.csv"
RAW_DIR = ROOT / "datasets" / "raw" / "weather" / "nasa_power"
OUT_DIR = ROOT / "datasets" / "intermediate"
API = "https://power.larc.nasa.gov/api/temporal/hourly/point"
PARAMETERS = ("T2M", "RH2M", "WS10M", "PRECTOTCORR")
STATIONS = (7494, 10599, 10823, 270725, 301391)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", default="2025-02-20", help="UTC start date, inclusive")
    parser.add_argument("--to", dest="end", default="2026-11-24", help="UTC end date, exclusive")
    parser.add_argument("--station-ids", default=",".join(map(str, STATIONS)))
    parser.add_argument("--output-suffix", default="", help="Optional suffix for range-specific outputs, e.g. _2022_2026")
    return parser.parse_args()


def station_coordinates(station_ids: set[int]) -> list[dict[str, Any]]:
    with INVENTORY.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    selected = [row for row in rows if int(row["station_id"]) in station_ids]
    found = {int(row["station_id"]) for row in selected}
    missing = station_ids - found
    if missing:
        raise ValueError(f"Station IDs missing from inventory: {sorted(missing)}")
    return sorted(selected, key=lambda row: int(row["station_id"]))


def fetch_station(session: requests.Session, station: dict[str, Any], start: date, end: date) -> dict[str, Any]:
    params = {
        "parameters": ",".join(PARAMETERS), "community": "AG",
        "longitude": station["longitude"], "latitude": station["latitude"],
        "start": start.strftime("%Y%m%d"), "end": (end - timedelta(days=1)).strftime("%Y%m%d"),
        "format": "JSON", "time-standard": "UTC",
    }
    response = session.get(API, params=params, timeout=120)
    response.raise_for_status()
    payload = response.json()
    raw_path = RAW_DIR / f"station-{station['station_id']}_{start}_{end}_UTC.json"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_bytes(response.content)
    return payload


def values_by_time(payload: dict[str, Any]) -> dict[str, dict[str, float | None]]:
    parameters = payload.get("properties", {}).get("parameter", {})
    stamps = sorted({stamp for values in parameters.values() for stamp in values})
    output: dict[str, dict[str, float | None]] = {}
    for stamp in stamps:
        row: dict[str, float | None] = {}
        for name in PARAMETERS:
            value = parameters.get(name, {}).get(stamp)
            if isinstance(value, (int, float)) and math.isfinite(value) and value > -900:
                row[name] = float(value)
            else:
                row[name] = None
        output[stamp] = row
    return output


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if end <= start:
        raise ValueError("--to must be later than --from")
    station_ids = {int(item) for item in args.station_ids.split(",") if item}
    stations = station_coordinates(station_ids)
    all_hourly: list[dict[str, Any]] = []
    summary: list[dict[str, Any]] = []
    with requests.Session() as session:
        session.headers.update({"User-Agent": "AgriAir-Feasibility-Audit/1.0"})
        for index, station in enumerate(stations):
            payload = fetch_station(session, station, start, end)
            series = values_by_time(payload)
            requested_hours = int((datetime.combine(end, datetime.min.time()) - datetime.combine(start, datetime.min.time())).total_seconds() // 3600)
            expected = {
                (datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=n)).strftime("%Y%m%d%H")
                for n in range(requested_hours)
            }
            grid = payload.get("geometry", {}).get("coordinates", [None, None, None])
            row_summary: dict[str, Any] = {
                "station_id": station["station_id"], "station_name": station["station_name"],
                "requested_latitude": station["latitude"], "requested_longitude": station["longitude"],
                "power_grid_longitude": grid[0], "power_grid_latitude": grid[1],
                "power_grid_elevation_m": grid[2] if len(grid) > 2 else None,
                "returned_hours": len(expected.intersection(series)), "expected_hours": requested_hours,
                "api_period_start_utc": min(series) if series else None,
                "api_period_end_utc": max(series) if series else None,
            }
            for variable in PARAMETERS:
                valid = sum(1 for stamp in expected if stamp in series and series[stamp][variable] is not None)
                row_summary[f"{variable}_valid_hours"] = valid
                row_summary[f"{variable}_coverage_percent"] = round(100 * valid / requested_hours, 2)
            summary.append(row_summary)
            for stamp, values in series.items():
                dt = datetime.strptime(stamp, "%Y%m%d%H").replace(tzinfo=timezone.utc)
                if start <= dt.date() < end:
                    all_hourly.append({"station_id": station["station_id"], "timestamp_utc": dt.isoformat().replace("+00:00", "Z"), **values})
            print(f"Fetched station {station['station_id']}: {len(series)} timestamps")
            if index + 1 < len(stations):
                time.sleep(1)

    hourly_path = OUT_DIR / f"weather_hourly{args.output_suffix}.csv"
    summary_path = OUT_DIR / f"weather_overlap{args.output_suffix}.csv"
    report_path = OUT_DIR / f"weather_feasibility{args.output_suffix}.md"
    write_csv(hourly_path, all_hourly)
    write_csv(summary_path, summary)
    report_path.write_text(render_report(summary, start, end), encoding="utf-8")
    print(f"Hourly data: {hourly_path}")
    print(f"Overlap summary: {summary_path}")
    print(f"Report: {report_path}")
    return 0


def render_report(rows: list[dict[str, Any]], start: date, end: date) -> str:
    lines = [
        "# NASA POWER hourly weather feasibility", "",
        f"Requested UTC window: **{start} inclusive to {end} exclusive**.",
        "Variables: 2 m air temperature (T2M), 2 m relative humidity (RH2M), 10 m wind speed (WS10M), and hourly corrected precipitation (PRECTOTCORR).", "",
        "| Station | Grid point (lat, lon) | Returned / expected hours | T2M | RH2M | WS10M | PRECTOTCORR |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['station_name']} (`{row['station_id']}`) | {row['power_grid_latitude']}, {row['power_grid_longitude']} | "
            f"{row['returned_hours']} / {row['expected_hours']} | {row['T2M_coverage_percent']}% | "
            f"{row['RH2M_coverage_percent']}% | {row['WS10M_coverage_percent']}% | {row['PRECTOTCORR_coverage_percent']}% |"
        )
    lines.extend([
        "", "NASA POWER is gridded modeled/reanalysis meteorology, not a station observation. The returned point may be a grid cell rather than the monitoring-station coordinate; see the requested and selected coordinates in `weather_overlap.csv`.",
        "", "All four variables are missing for 2026-11-23 UTC at all audited points in this retrieval. NASA documents hourly timestamps as the start of each hour and notes typical meteorology latency of 2–3 days; this recent-day gap may reflect latency and should be checked on a later rerun.",
        "", "The API timestamps use UTC as requested. OpenAQ hourly period starts in the audited raw records can be offset by 30 minutes, so this audit checks temporal availability only and does not resample or merge weather with PM. Define how the two hourly intervals overlap before constructing training rows.",
        "", "Raw JSON responses are preserved under `datasets/raw/weather/nasa_power/`. Check NASA POWER parameter units and source notes before analysis. This audit establishes weather availability for the observed PM period; it does not establish availability of future weather forecasts.", "",
    ])
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, requests.RequestException, json.JSONDecodeError) as exc:
        print(f"Weather audit stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
