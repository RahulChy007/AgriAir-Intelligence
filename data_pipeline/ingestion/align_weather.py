"""Create an interval-overlap PM/weather table from preserved source files."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from data_pipeline.ingestion.audit import RAW_DIR as OPENAQ_RAW_DIR
from data_pipeline.ingestion.audit import cached_sensor_metadata, snapshot_pages
from data_pipeline.ingestion.weather_audit import OUT_DIR, PARAMETERS

ROOT = Path(__file__).resolve().parents[2]
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", default="2025-02-20")
    parser.add_argument("--to", dest="end", default="2026-11-24", help="exclusive UTC date")
    parser.add_argument("--station-ids", default="7494,10599,10823,301391,270725")
    parser.add_argument("--openaq-run-id", default="20261124T174924Z")
    parser.add_argument("--weather-file", default="weather_hourly.csv", help="Weather CSV under datasets/intermediate")
    return parser.parse_args()


def parse_stamp(value: Any) -> datetime | None:
    if isinstance(value, dict):
        value = value.get("utc") or value.get("local")
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def get_sensor_inventory(station_ids: set[int], start_date: date, end_date: date) -> dict[int, tuple[int, str]]:
    inventory_path = OUT_DIR / "station_inventory.csv"
    with inventory_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    mapping: dict[int, tuple[int, str]] = {}
    metadata = cached_sensor_metadata()
    for row in rows:
        station_id = int(row["station_id"])
        if station_id not in station_ids:
            continue
        for raw_id in filter(None, row["sensor_ids"].split(";")):
            sensor_id = int(raw_id)
            sensor = metadata.get(sensor_id, {})
            period = sensor.get("datetimeFirst") or {}
            first = parse_stamp(period)
            period_last = sensor.get("datetimeLast") or {}
            last = parse_stamp(period_last)
            window_start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
            window_end = datetime.combine(end_date, time.min, tzinfo=timezone.utc)
            if first and last and (last < window_start or first >= window_end):
                continue
            parameter = str((sensor.get("parameter") or {}).get("name") or "").lower().replace(".", "")
            if parameter in {"pm25", "pm2_5"} or parameter == "pm2_5":
                parameter = "PM25"
            elif parameter == "pm10":
                parameter = "PM10"
            if parameter in {"PM25", "PM10"}:
                mapping[sensor_id] = (station_id, parameter)
    if not mapping:
        raise ValueError("No PM sensors found for the requested stations")
    return mapping


def load_weather(path: Path) -> dict[int, dict[datetime, dict[str, float | None]]]:
    by_station: dict[int, dict[datetime, dict[str, float | None]]] = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            start = parse_stamp(row["timestamp_utc"])
            if start is None:
                continue
            values = {}
            for name in PARAMETERS:
                value = row.get(name, "")
                values[name] = float(value) if value else None
            by_station[int(row["station_id"])][start] = values
    return by_station


def merge_weather(
    start: datetime, end: datetime, weather: dict[datetime, dict[str, float | None]]
) -> tuple[dict[str, float | None], dict[str, float]]:
    weighted: dict[str, float] = {name: 0.0 for name in PARAMETERS}
    valid_hours: dict[str, float] = {name: 0.0 for name in PARAMETERS}
    weather_start = start.replace(minute=0, second=0, microsecond=0)
    while weather_start < end:
        values = weather.get(weather_start)
        weather_end = weather_start + timedelta(hours=1)
        overlap = max(0.0, (min(end, weather_end) - max(start, weather_start)).total_seconds() / 3600)
        if overlap <= 0 or values is None:
            weather_start = weather_end
            continue
        for name in PARAMETERS:
            value = values[name]
            if value is not None and math.isfinite(value):
                weighted[name] += value * overlap
                valid_hours[name] += overlap
        weather_start = weather_end
    duration = (end - start).total_seconds() / 3600
    output: dict[str, float | None] = {}
    coverage: dict[str, float] = {}
    for name in PARAMETERS:
        coverage[name] = min(1.0, valid_hours[name] / duration) if duration > 0 else 0.0
        if valid_hours[name] <= 0:
            output[name] = None
        elif name == "PRECTOTCORR":
            # POWER precipitation is an hourly rate/depth in mm/hour; integrate over overlap.
            output[name] = weighted[name]
        else:
            output[name] = weighted[name] / valid_hours[name]
    return output, coverage


def fetch_measurements(
    sensor_map: dict[int, tuple[int, str]], run_id: str, start_date: date, end_date: date
) -> tuple[list[dict[str, Any]], int, int]:
    start_dt = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end_date, time.min, tzinfo=timezone.utc)
    winners: dict[tuple[int, datetime], tuple[dict[str, Any], str, tuple[float, int]]] = {}
    duplicates = conflicts = 0
    for sensor_id, (station_id, _parameter) in sensor_map.items():
        pages = snapshot_pages(run_id, sensor_id, start_date, end_date)
        if not pages:
            print(f"Warning: no raw pages for sensor {sensor_id}", file=sys.stderr)
            continue
        for path in pages:
            chunk = None
            if "_chunk-" in path.name:
                try:
                    chunk = path.name.split("_chunk-", 1)[1].split("_page-", 1)[0].split("_")
                    window_id = chunk[0]
                except IndexError:
                    window_id = path.name
            else:
                window_id = "full-window"
            try:
                payload = json.loads(path.read_bytes())
            except (OSError, json.JSONDecodeError) as exc:
                print(f"Warning: skipping unreadable raw page {path.name}: {exc}", file=sys.stderr)
                continue
            for item in payload.get("results", []):
                period = item.get("period") or {}
                pstart = parse_stamp(period.get("datetimeFrom"))
                pend = parse_stamp(period.get("datetimeTo"))
                if pstart is None or pend is None or pend <= pstart or not (start_dt <= pstart < end_dt):
                    continue
                coverage = item.get("coverage") or {}
                score = (
                    float(coverage.get("percentCoverage", -1)) if isinstance(coverage.get("percentCoverage"), (int, float)) else -1.0,
                    int(coverage.get("observedCount", -1)) if isinstance(coverage.get("observedCount"), int) else -1,
                )
                key = (sensor_id, pstart)
                previous = winners.get(key)
                if previous and previous[1] != window_id:
                    duplicates += 1
                    if previous[0].get("value") != item.get("value"):
                        conflicts += 1
                    if score > previous[2]:
                        winners[key] = (item, window_id, score)
                elif previous:
                    # Keep within-window duplicates visible in the output.
                    winners[(sensor_id, pstart + timedelta(microseconds=len(winners)))] = (item, window_id, score)
                else:
                    winners[key] = (item, window_id, score)
    output = []
    for (sensor_id, key_stamp), (item, _window, _score) in winners.items():
        station_id, parameter = sensor_map[sensor_id]
        period = item.get("period") or {}
        pstart, pend = parse_stamp(period.get("datetimeFrom")), parse_stamp(period.get("datetimeTo"))
        if pstart is None or pend is None or pend <= pstart:
            continue
        value = item.get("value")
        valid_pm = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
        output.append({
            "station_id": station_id, "sensor_id": sensor_id, "pollutant": parameter,
            "pm_period_start_utc": pstart.isoformat().replace("+00:00", "Z"),
            "pm_period_end_utc": pend.isoformat().replace("+00:00", "Z"),
            "pm_value_ug_m3": float(value) if valid_pm else None,
            "pm_value_valid": int(valid_pm),
            "pm_source_coverage_percent": (item.get("coverage") or {}).get("percentCoverage"),
        })
    output.sort(key=lambda row: (row["station_id"], row["sensor_id"], row["pm_period_start_utc"]))
    return output, duplicates, conflicts


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    start_date, end_date = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if end_date <= start_date:
        raise ValueError("--to must be later than --from")
    station_ids = {int(item) for item in args.station_ids.split(",") if item}
    sensor_map = get_sensor_inventory(station_ids, start_date, end_date)
    weather_path = OUT_DIR / args.weather_file
    weather = load_weather(weather_path)
    records, duplicates, conflicts = fetch_measurements(sensor_map, args.openaq_run_id, start_date, end_date)
    joined: list[dict[str, Any]] = []
    for row in records:
        pstart = datetime.fromisoformat(row["pm_period_start_utc"].replace("Z", "+00:00"))
        pend = datetime.fromisoformat(row["pm_period_end_utc"].replace("Z", "+00:00"))
        values, fractions = merge_weather(pstart, pend, weather.get(row["station_id"], []))
        joined.append({**row, **values, **{f"{key}_time_coverage_fraction": round(value, 4) for key, value in fractions.items()}})
    out_path = OUT_DIR / "pm_weather_aligned.csv"
    write_csv(out_path, joined)
    summary: list[dict[str, Any]] = []
    for station_id in sorted(station_ids):
        station_rows = [row for row in joined if int(row["station_id"]) == station_id]
        for pollutant in ("PM25", "PM10"):
            stream = [row for row in station_rows if row["pollutant"] == pollutant]
            valid_pm = [row for row in stream if row["pm_value_valid"] == 1]
            summary_row: dict[str, Any] = {
                "station_id": station_id, "pollutant": pollutant, "rows": len(stream),
                "valid_pm_rows": len(valid_pm), "weather_overlap_duplicates": duplicates,
                "conflicting_overlap_values": conflicts,
            }
            for name in PARAMETERS:
                summary_row[f"{name}_complete_rows"] = sum(1 for row in valid_pm if row[f"{name}_time_coverage_fraction"] >= 0.9999)
                summary_row[f"{name}_complete_percent_of_valid_pm"] = round(100 * summary_row[f"{name}_complete_rows"] / len(valid_pm), 2) if valid_pm else 0.0
            summary.append(summary_row)
    write_csv(OUT_DIR / "pm_weather_alignment_summary.csv", summary)
    report = [
        "# OpenAQ PM and NASA POWER interval alignment", "",
        f"OpenAQ raw snapshot: `{args.openaq_run_id}`; window: {start_date} inclusive to {end_date} exclusive (UTC).",
        "Weather values are joined by the actual OpenAQ period `[datetimeFrom, datetimeTo)` and the NASA POWER hour `[timestamp, timestamp + 1 hour)`. Variables are weighted by temporal overlap. For temperature, humidity, and wind this is an overlap-duration weighted mean; for hourly precipitation depth/rate the overlap-weighted values are integrated to the OpenAQ period. Partial weather intervals remain visible through each variable's `*_time_coverage_fraction` column.",
        "", f"Query-boundary overlaps resolved by higher native coverage then observed count: {duplicates} duplicates, {conflicts} conflicts. Raw source pages remain unchanged.",
        "", "| Station | Pollutant | Rows | Valid PM rows | Complete weather overlap by variable (of valid PM rows) |",
        "|---:|---|---:|---:|---|",
    ]
    for row in summary:
        counts = ", ".join(f"{name} {row[f'{name}_complete_percent_of_valid_pm']}%" for name in PARAMETERS)
        report.append(f"| {row['station_id']} | {row['pollutant']} | {row['rows']} | {row['valid_pm_rows']} | {counts} |")
    report.extend([
        "", "This is an auditable candidate alignment, not a claim that modeled gridded weather equals station weather. Rows with incomplete weather coverage or invalid PM values remain in the CSV and should be filtered or imputed only under a documented preprocessing rule. Forecast-time weather availability and target/feature leakage checks remain outstanding.",
        "", f"Joined table: `{out_path}`. Summary: `datasets/intermediate/pm_weather_alignment_summary.csv`.", "",
    ])
    (OUT_DIR / "pm_weather_alignment.md").write_text("\n".join(report), encoding="utf-8")
    print(f"Joined rows: {len(joined)}")
    print(f"Aligned table: {out_path}")
    print(f"Summary: {OUT_DIR / 'pm_weather_alignment_summary.csv'}")
    print(f"Report: {OUT_DIR / 'pm_weather_alignment.md'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Alignment stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
