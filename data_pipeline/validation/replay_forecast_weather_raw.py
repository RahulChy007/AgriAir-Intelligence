"""Rebuild lead-hour forecast rows from immutable Open-Meteo run replies."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RAW_ROOT = ROOT / "datasets" / "raw" / "weather" / "open_meteo_single_runs"
OUT_DIR = ROOT / "datasets" / "intermediate"
STATIONS = {
    7494: "Gaya", 10599: "Patna", 10823: "Muzaffarpur", 301391: "Samastipur",
}
VARIABLES = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")
EXPECTED_REPLIES = 985


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUT_DIR / "forecast_weather_sample_20240314_20261124_run00Z_with_support.csv")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.raw_run_dir.is_dir():
        raise FileNotFoundError(f"Raw forecast directory is missing: {args.raw_run_dir}")
    files = sorted(args.raw_run_dir.glob("ecmwf_ifs_*T00Z.json"))
    if len(files) != EXPECTED_REPLIES:
        raise ValueError(f"Expected {EXPECTED_REPLIES} daily run replies, found {len(files)}")
    rows: list[dict[str, Any]] = []
    for path in files:
        match = re.fullmatch(r"ecmwf_ifs_(\d{8})T00Z\.json", path.name)
        if not match:
            raise ValueError(f"Unexpected raw run filename: {path.name}")
        run_date = datetime.strptime(match.group(1), "%Y%m%d").date()
        run = datetime.combine(run_date, datetime.min.time(), tzinfo=timezone.utc)
        payload = json.loads(path.read_text(encoding="utf-8"))
        locations = payload if isinstance(payload, list) else [payload]
        if len(locations) != len(STATIONS):
            raise ValueError(f"{path.name}: expected {len(STATIONS)} locations, got {len(locations)}")
        for (station_id, station_name), location in zip(STATIONS.items(), locations):
            hourly = location.get("hourly") or {}
            stamps = hourly.get("time", [])
            for lead in range(1, 26):
                valid = run + timedelta(hours=lead)
                stamp = valid.strftime("%Y-%m-%dT%H:%M")
                try:
                    index = stamps.index(stamp)
                except ValueError as exc:
                    raise ValueError(f"{path.name}: missing support lead {lead} for {station_name}") from exc
                row = {
                    "station_id": station_id, "station_name": station_name,
                    "model": "ECMWF IFS HRES via Open-Meteo Single Runs",
                    "run_utc": run.isoformat().replace("+00:00", "Z"),
                    "valid_time_utc": valid.isoformat().replace("+00:00", "Z"),
                    "forecast_lead_hour": lead,
                }
                for variable in VARIABLES:
                    values = hourly.get(variable, [])
                    row[variable] = values[index] if index < len(values) else None
                rows.append(row)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Raw run replies replayed: {len(files)}")
    print(f"Forecast rows including precipitation support lead 25: {len(rows)}")
    print(f"Rebuilt table: {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Forecast replay stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
