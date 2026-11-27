"""Discover OpenAQ candidates and optionally audit hourly PM history."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from data_pipeline.ingestion.openaq_client import OpenAQClient, OpenAQError, save_raw_page

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "datasets" / "raw" / "openaq"
OUT_DIR = ROOT / "datasets" / "intermediate"
# Candidate discovery box around Bihar. Coordinates must be checked against an authoritative boundary.
BIHAR_BBOX = "83.3,24.2,88.3,27.6"
TARGETS = {"pm25", "pm2.5", "pm10"}


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("_") or "unnamed"


def sensor_parameter(sensor: dict[str, Any]) -> str:
    parameter = sensor.get("parameter") or {}
    return str(parameter.get("name") or "").lower().replace("_", "")


def first_timestamp(obj: dict[str, Any], key: str) -> str | None:
    value = obj.get(key)
    if isinstance(value, dict):
        return value.get("utc") or value.get("local")
    return value


def measurement_timestamp(measurement: dict[str, Any]) -> str | None:
    """OpenAQ hourly timestamps are nested under period; retain fallback for API variants."""
    period = measurement.get("period") or {}
    return first_timestamp(period, "datetimeFrom") or first_timestamp(measurement, "datetimeFrom")


def chunk_dates_from_path(path: Path) -> tuple[date, date] | None:
    match = re.search(r"_chunk-(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})_page-", path.name)
    if not match:
        return None
    return date.fromisoformat(match.group(1)), date.fromisoformat(match.group(2))


def add_window_results(
    results: list[dict[str, Any]],
    sensor_id: int,
    window_start: datetime,
    window_end: datetime,
    window_id: str,
    destination: list[dict[str, Any]],
    seen_timestamps: dict[int, dict[datetime, tuple[Any, str]]],
    boundary_duplicates: dict[int, int],
    boundary_conflicts: dict[int, int],
) -> None:
    """Keep each period once, resolving query-overlap variants by native coverage."""
    seen = seen_timestamps[sensor_id]
    for measurement in results:
        parsed = parse_utc_timestamp(measurement_timestamp(measurement))
        if parsed is None:
            destination.append(measurement)
            continue
        value = measurement.get("value")
        previous = seen.get(parsed)
        if not (window_start <= parsed < window_end):
            continue
        coverage = measurement.get("coverage") or {}
        score = (
            coverage.get("percentCoverage") if isinstance(coverage.get("percentCoverage"), (int, float)) else -1,
            coverage.get("observedCount") if isinstance(coverage.get("observedCount"), int) else -1,
        )
        if previous and previous[1] != window_id:
            boundary_duplicates[sensor_id] += 1
            if previous[0] != value:
                boundary_conflicts[sensor_id] += 1
            if score > previous[2]:
                destination[previous[3]] = measurement
                seen[parsed] = (value, window_id, score, previous[3])
        elif previous:
            # Keep within-window duplicates visible so the audit flags them.
            destination.append(measurement)
        else:
            seen[parsed] = (value, window_id, score, len(destination))
            destination.append(measurement)


def parse_utc_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def month_start_after(value: date) -> date:
    return date(value.year + (value.month == 12), 1 if value.month == 12 else value.month + 1, 1)


def month_windows(start: date, end: date):
    """Yield non-overlapping date windows, at most one calendar month each."""
    cursor = start
    while cursor < end:
        next_month = month_start_after(cursor)
        chunk_end = min(end, next_month)
        yield cursor, chunk_end
        cursor = chunk_end


def snapshot_pages(snapshot_id: str, sensor_id: int, start: date, end: date) -> list[Path]:
    base = f"run-{snapshot_id}_sensor-{sensor_id}_{start.isoformat()}_{end.isoformat()}"
    pages = sorted((RAW_DIR / "measurements").glob(f"{base}_page-*.json"))
    if pages:
        return pages
    return sorted((RAW_DIR / "measurements").glob(f"{base}_chunk-*_page-*.json"))


def snapshot_is_complete(paths: list[Path]) -> bool:
    if not paths:
        return False
    try:
        first = json.loads(paths[0].read_bytes())
        meta = first.get("meta", {})
        found, limit = meta.get("found"), meta.get("limit", 100)
        if not isinstance(found, int) or not isinstance(limit, int) or limit < 1:
            return False
        expected_pages = max(1, (found + limit - 1) // limit)
        page_numbers = [int(path.stem.rsplit("page-", 1)[1]) for path in paths]
        return page_numbers == list(range(1, expected_pages + 1))
    except (OSError, json.JSONDecodeError, ValueError, IndexError):
        return False


def cached_sensor_metadata() -> dict[int, dict[str, Any]]:
    """Index the original sensor metadata responses saved during inventory discovery."""
    metadata: dict[int, dict[str, Any]] = {}
    for path in (RAW_DIR / "sensors").glob("*.json"):
        try:
            payload = json.loads(path.read_bytes())
        except (OSError, json.JSONDecodeError):
            continue
        for sensor in payload.get("results", []):
            sensor_id = sensor.get("id")
            if sensor_id is not None:
                metadata[int(sensor_id)] = sensor
    return metadata


def discover(
    client: OpenAQClient,
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]], dict[int, str]]:
    locations: list[dict[str, Any]] = []
    sensors_by_location: dict[int, list[dict[str, Any]]] = {}
    sensor_errors: dict[int, str] = {}
    for page, _payload, raw in client.iter_results("locations", {"iso": "IN", "bbox": BIHAR_BBOX}, page_size=100):
        save_raw_page(raw, RAW_DIR / "locations", "locations", page)
        # Re-read persisted page so the exact serialized API payload remains the source record.
        payload = json.loads(raw)
        locations.extend(payload.get("results", []))

    for location in locations:
        location_id = location.get("id")
        if location_id is None:
            continue
        label = f"location-{location_id}-sensors"
        cached_pages = sorted((RAW_DIR / "sensors").glob(f"{label}_page-*.json"))
        if cached_pages:
            cached_payloads = [json.loads(path.read_bytes()) for path in cached_pages]
            expected_pages = None
            if cached_payloads:
                meta = cached_payloads[0].get("meta", {})
                found = meta.get("found")
                limit = meta.get("limit", 100)
                if isinstance(found, int) and isinstance(limit, int) and limit > 0:
                    expected_pages = max(1, (found + limit - 1) // limit)
            cache_complete = (
                [payload.get("meta", {}).get("page") for payload in cached_payloads]
                == list(range(1, len(cached_payloads) + 1))
                and (
                    len(cached_payloads) >= expected_pages
                    if expected_pages is not None
                    else bool(cached_payloads)
                    and len(cached_payloads[-1].get("results", [])) < 100
                )
            )
            if cache_complete:
                sensor_list = [sensor for payload in cached_payloads for sensor in payload.get("results", [])]
                sensors_by_location[int(location_id)] = sensor_list
                continue
        sensor_list: list[dict[str, Any]] = []
        try:
            for page, _payload, raw in client.iter_results(f"locations/{location_id}/sensors", page_size=100):
                save_raw_page(raw, RAW_DIR / "sensors", label, page)
                sensor_list.extend(json.loads(raw).get("results", []))
        except OpenAQError as exc:
            # Keep the location visible and retry it on the next run; a failed lookup is
            # not evidence that the location has no sensors.
            sensor_errors[int(location_id)] = str(exc)
            continue
        sensors_by_location[int(location_id)] = sensor_list
    return locations, sensors_by_location, sensor_errors


def inventory_rows(
    locations: list[dict[str, Any]],
    sensors_by_location: dict[int, list[dict[str, Any]]],
    sensor_errors: dict[int, str] | None = None,
) -> list[dict[str, Any]]:
    sensor_errors = sensor_errors or {}
    rows = []
    for location in locations:
        location_id = int(location.get("id", -1))
        sensors = sensors_by_location.get(location_id, [])
        targets = [sensor for sensor in sensors if sensor_parameter(sensor) in TARGETS]
        params = sorted({str((s.get("parameter") or {}).get("name", "")).upper() for s in targets})
        starts = [first_timestamp(s, "datetimeFirst") for s in targets]
        ends = [first_timestamp(s, "datetimeLast") for s in targets]
        starts = [v for v in starts if v]
        ends = [v for v in ends if v]
        coords = location.get("coordinates") or {}
        country = location.get("country") or {}
        rows.append({
            "station_id": location_id,
            "station_name": location.get("name", ""),
            "district": location.get("locality") or "",
            "latitude": coords.get("latitude", ""),
            "longitude": coords.get("longitude", ""),
            "provider": (location.get("provider") or {}).get("name", ""),
            "country": country.get("code", ""),
            "available_pollutants": ";".join(params),
            "first_measurement": min(starts) if starts else "",
            "last_measurement": max(ends) if ends else "",
            "hourly_data_available": (
                "sensor lookup failed" if location_id in sensor_errors
                else "pending measurement audit" if targets
                else "no PM2.5/PM10 sensor"
            ),
            "data_completeness": "",
            "missing_value_percentage": "",
            "selected_for_training": "no - pending validation",
            "remarks": (
                f"Sensor metadata lookup failed: {sensor_errors[location_id]}. "
                "Retry this location before excluding it. " if location_id in sensor_errors else ""
            ) + "Bounding-box candidate; verify Bihar boundary, district, provider, sensor history, units, license, and data quality.",
            "sensor_metadata_status": "failed; retry" if location_id in sensor_errors else "retrieved",
            "sensor_ids": ";".join(str(s.get("id")) for s in targets),
        })
    return rows


def audit_measurements(
    client: OpenAQClient | None,
    rows: list[dict[str, Any]],
    start: date,
    end: date,
    station_ids: set[int] | None = None,
    reuse_raw_run_id: str | None = None,
    reuse_completed_snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Fetch bounded hourly values, preserve source pages, and summarize observed coverage."""
    if end <= start:
        raise ValueError("--to must be later than --from")
    all_measurements: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    sensor_to_station: dict[int, tuple[int, str]] = {}
    metadata = cached_sensor_metadata()
    request_start = datetime.combine(start, time.min, tzinfo=timezone.utc)
    request_end = datetime.combine(end, time.min, tzinfo=timezone.utc)
    start_utc = request_start.isoformat().replace("+00:00", "Z")
    end_utc = (request_end - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    run_id = reuse_raw_run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    skipped_outside_window: list[int] = []
    audited_station_ids: set[int] = set()
    measurement_failures: list[dict[str, Any]] = []
    failed_windows_by_sensor: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    reused_sensor_ids: list[int] = []
    seen_timestamps: dict[int, dict[datetime, tuple[Any, str]]] = defaultdict(dict)
    boundary_duplicates: dict[int, int] = defaultdict(int)
    boundary_conflicts: dict[int, int] = defaultdict(int)
    # Sensor IDs are included in inventory after metadata inspection.
    for row in rows:
        station_id = int(row["station_id"])
        if station_ids is not None and station_id not in station_ids:
            continue
        for raw_sensor_id in filter(None, row["sensor_ids"].split(";")):
            sensor_id = int(raw_sensor_id)
            sensor = metadata.get(sensor_id, {})
            sensor_start = parse_utc_timestamp(first_timestamp(sensor, "datetimeFirst"))
            sensor_end = parse_utc_timestamp(first_timestamp(sensor, "datetimeLast"))
            if sensor_start and sensor_end and (sensor_end < request_start or sensor_start >= request_end):
                skipped_outside_window.append(sensor_id)
                continue
            sensor_to_station[sensor_id] = (station_id, row["available_pollutants"])
            audited_station_ids.add(station_id)

    for sensor_id, (station_id, _parameter) in sensor_to_station.items():
        all_measurements.setdefault((station_id, str(sensor_id)), [])
        if reuse_raw_run_id:
            pages = snapshot_pages(run_id, sensor_id, start, end)
            if not pages:
                measurement_failures.append({"station_id": station_id, "sensor_id": sensor_id, "error": "no saved measurement pages found"})
                failed_windows_by_sensor[sensor_id].append((request_start, request_end))
                continue
            try:
                for page_path in pages:
                    payload = json.loads(page_path.read_bytes())
                    chunk = chunk_dates_from_path(page_path)
                    if chunk:
                        window_id = chunk[0].isoformat()
                    else:
                        window_id = "full-window"
                    add_window_results(
                        payload.get("results", []), sensor_id, request_start, request_end, window_id,
                        all_measurements[(station_id, str(sensor_id))], seen_timestamps,
                        boundary_duplicates, boundary_conflicts,
                    )
            except (OSError, json.JSONDecodeError) as exc:
                measurement_failures.append({"station_id": station_id, "sensor_id": sensor_id, "error": f"could not read saved raw page: {exc}"})
                failed_windows_by_sensor[sensor_id].append((request_start, request_end))
            continue

        if reuse_completed_snapshot_id:
            pages = snapshot_pages(reuse_completed_snapshot_id, sensor_id, start, end)
            if snapshot_is_complete(pages):
                for page_number, page_path in enumerate(pages, start=1):
                    raw = page_path.read_bytes()
                    payload = json.loads(raw)
                    label = f"run-{run_id}_sensor-{sensor_id}_{start.isoformat()}_{end.isoformat()}"
                    save_raw_page(raw, RAW_DIR / "measurements", label, page_number)
                    add_window_results(
                        payload.get("results", []), sensor_id, request_start, request_end, "full-window",
                        all_measurements[(station_id, str(sensor_id))], seen_timestamps,
                        boundary_duplicates, boundary_conflicts,
                    )
                reused_sensor_ids.append(sensor_id)
                continue

        if client is None:
            raise ValueError("An OpenAQ client is required unless reusing a raw run")
        # OpenAQ can time out on multi-month queries, so request one calendar month at a time.
        for chunk_start, chunk_end in month_windows(start, end):
            chunk_start_dt = datetime.combine(chunk_start, time.min, tzinfo=timezone.utc)
            chunk_end_dt = datetime.combine(chunk_end, time.min, tzinfo=timezone.utc)
            chunk_start_utc = chunk_start_dt.isoformat().replace("+00:00", "Z")
            chunk_end_utc = (chunk_end_dt - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
            try:
                for page, _payload, raw in client.iter_results(
                    f"sensors/{sensor_id}/measurements/hourly",
                    {"datetime_from": chunk_start_utc, "datetime_to": chunk_end_utc}, page_size=100,
                ):
                    label = (
                        f"run-{run_id}_sensor-{sensor_id}_{start.isoformat()}_{end.isoformat()}"
                        f"_chunk-{chunk_start.isoformat()}_{chunk_end.isoformat()}"
                    )
                    save_raw_page(raw, RAW_DIR / "measurements", label, page)
                    add_window_results(
                        json.loads(raw).get("results", []), sensor_id, request_start, request_end,
                        chunk_start.isoformat(), all_measurements[(station_id, str(sensor_id))],
                        seen_timestamps, boundary_duplicates, boundary_conflicts,
                    )
            except OpenAQError as exc:
                failed_windows_by_sensor[sensor_id].append((chunk_start_dt, chunk_end_dt))
                measurement_failures.append({
                    "station_id": station_id, "sensor_id": sensor_id,
                    "window_start": chunk_start.isoformat(), "window_end_exclusive": chunk_end.isoformat(),
                    "error": str(exc),
                })

    summaries = []
    monthly_summaries: list[dict[str, Any]] = []
    requested_hours = int((datetime.combine(end, time.min) - datetime.combine(start, time.min)).total_seconds() // 3600)
    station_stats: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for (station_id, sensor_id), values in all_measurements.items():
        stamps = []
        valid_stamps = set()
        negatives = 0
        invalid_values = 0
        native_coverage = []
        timestamped_values: list[tuple[datetime, float | None, float | None]] = []
        for item in values:
            dt = measurement_timestamp(item)
            parsed_dt = parse_utc_timestamp(dt)
            in_failed_window = parsed_dt is not None and any(
                failed_start <= parsed_dt < failed_end
                for failed_start, failed_end in failed_windows_by_sensor.get(int(sensor_id), [])
            )
            if dt:
                stamps.append(dt)
            value = item.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                if value < 0 and not in_failed_window:
                    negatives += 1
                elif dt and not in_failed_window and value >= 0:
                    valid_stamps.add(dt)
            elif not in_failed_window:
                invalid_values += 1
            coverage_pct = (item.get("coverage") or {}).get("percentCoverage")
            if isinstance(coverage_pct, (int, float)) and math.isfinite(coverage_pct) and not in_failed_window:
                native_coverage.append(float(coverage_pct))
            timestamped_values.append((parsed_dt, float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None,
                                       float(coverage_pct) if isinstance(coverage_pct, (int, float)) and math.isfinite(coverage_pct) else None))
        unique_stamps = set(stamps)
        sensor = metadata.get(int(sensor_id), {})
        sensor_start = parse_utc_timestamp(first_timestamp(sensor, "datetimeFirst")) or request_start
        sensor_end = parse_utc_timestamp(first_timestamp(sensor, "datetimeLast")) or (request_end - timedelta(hours=1))
        active_start = max(request_start, sensor_start.replace(minute=0, second=0, microsecond=0))
        active_end = min(request_end, sensor_end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        expected_sensor_hours = max(0, int((active_end - active_start).total_seconds() // 3600))
        month_cursor = date(start.year, start.month, 1)
        while month_cursor < end:
            month_after = month_start_after(month_cursor)
            month_window_start = max(request_start, active_start, datetime.combine(month_cursor, time.min, tzinfo=timezone.utc))
            month_window_end = min(request_end, active_end, datetime.combine(month_after, time.min, tzinfo=timezone.utc))
            month_expected = max(0, int((month_window_end - month_window_start).total_seconds() // 3600))
            month_values = [
                item for item in timestamped_values
                if item[0] is not None and month_window_start <= item[0] < month_window_end
            ]
            month_failed = any(
                failed_start < month_window_end and failed_end > month_window_start
                for failed_start, failed_end in failed_windows_by_sensor.get(int(sensor_id), [])
            )
            month_valid = {
                item[0] for item in month_values
                if item[1] is not None and item[1] >= 0
            }
            month_coverage = [item[2] for item in month_values if item[2] is not None]
            month_pct = 100 * len(month_valid) / month_expected if month_expected else 0
            monthly_summaries.append({
                "station_id": station_id,
                "sensor_id": int(sensor_id),
                "parameter": str((sensor.get("parameter") or {}).get("name", "")).upper(),
                "year_month": month_cursor.strftime("%Y-%m"),
                "expected_hours": month_expected,
                "finite_value_hours": None if month_failed else len(month_valid),
                "completeness_percent": None if month_failed else round(month_pct, 2),
                "mean_native_hour_coverage_percent": None if month_failed else round(sum(month_coverage) / len(month_coverage), 2) if month_coverage else None,
                "fetch_status": "failed" if month_failed else "complete",
            })
            month_cursor = month_after
        active_stamps = {
            stamp for stamp in valid_stamps
            if (parsed := parse_utc_timestamp(stamp)) is not None and active_start <= parsed < active_end
        }
        phase_source = next(
            (parse_utc_timestamp(stamp) for stamp in stamps if parse_utc_timestamp(stamp) is not None),
            active_start,
        )
        slot_offset = timedelta(minutes=phase_source.minute, seconds=phase_source.second, microseconds=phase_source.microsecond)
        first_slot = active_start.replace(minute=0, second=0, microsecond=0) + slot_offset
        expected_slots = [first_slot + timedelta(hours=index) for index in range(expected_sensor_hours)]
        valid_slots = {
            parsed for stamp in active_stamps
            if (parsed := parse_utc_timestamp(stamp)) is not None
        }
        longest_missing_run = 0
        current_missing_run = 0
        failed_expected_hours = 0
        for failed_start, failed_end in failed_windows_by_sensor.get(int(sensor_id), []):
            intersection_start = max(active_start, failed_start)
            intersection_end = min(active_end, failed_end)
            if intersection_end > intersection_start:
                failed_expected_hours += int((intersection_end - intersection_start).total_seconds() // 3600)
        for slot in expected_slots:
            if any(failed_start <= slot < failed_end for failed_start, failed_end in failed_windows_by_sensor.get(int(sensor_id), [])):
                current_missing_run = 0
                continue
            if slot in valid_slots:
                current_missing_run = 0
            else:
                current_missing_run += 1
                longest_missing_run = max(longest_missing_run, current_missing_run)
        fetched_expected_hours = max(0, expected_sensor_hours - failed_expected_hours)
        valid_fetched_stamps = {
            stamp for stamp in active_stamps
            if not any(
                failed_start <= parse_utc_timestamp(stamp) < failed_end
                for failed_start, failed_end in failed_windows_by_sensor.get(int(sensor_id), [])
            )
        }
        missing_pct = (
            100 * max(0, fetched_expected_hours - len(valid_fetched_stamps)) / fetched_expected_hours
            if fetched_expected_hours else 0
        )
        stats = {
            "station_id": station_id, "sensor_id": int(sensor_id), "returned_rows": len(values),
            "unique_hour_timestamps": len(unique_stamps), "duplicate_rows": len(values) - len(unique_stamps),
            "valid_unique_hour_timestamps": len(valid_fetched_stamps), "missing_or_invalid_value_rows": invalid_values,
            "requested_hours": requested_hours, "expected_active_hours": expected_sensor_hours,
            "fetched_expected_hours": fetched_expected_hours,
            "fetch_status": "partial" if failed_expected_hours else "complete",
            "fetch_failed_hours": failed_expected_hours,
            "longest_missing_run_hours": longest_missing_run,
            "mean_native_hour_coverage_percent": round(sum(native_coverage) / len(native_coverage), 2) if native_coverage else None,
            "native_hours_below_75_percent": sum(value < 75 for value in native_coverage),
            "boundary_duplicate_rows": boundary_duplicates[int(sensor_id)],
            "boundary_conflicting_values": boundary_conflicts[int(sensor_id)],
            "missing_value_percentage": round(missing_pct, 2) if fetched_expected_hours else None,
            "negative_value_rows": negatives, "first_returned": min(stamps) if stamps else "",
            "last_returned": max(stamps) if stamps else "",
        }
        summaries.append(stats)
        station_stats[station_id].append(stats)

    for row in rows:
        if station_ids is not None and int(row["station_id"]) not in station_ids:
            continue
        stats = station_stats.get(int(row["station_id"]), [])
        if not stats or not any(item["returned_rows"] for item in stats):
            has_failed_sensor = any(item["station_id"] == int(row["station_id"]) for item in measurement_failures)
            row["hourly_data_available"] = "measurement fetch failed" if has_failed_sensor else "no rows returned for requested period"
            continue
        expected = sum(item["fetched_expected_hours"] for item in stats)
        missing = sum(
            item["fetched_expected_hours"] * item["missing_value_percentage"] / 100
            for item in stats if item["missing_value_percentage"] is not None
        )
        coverage = 100 * (expected - missing) / expected if expected else 0
        missing = 100 - coverage
        row["hourly_data_available"] = "yes"
        row["data_completeness"] = round(coverage, 2)
        row["missing_value_percentage"] = round(missing, 2)
        has_failed_sensor = any(item["station_id"] == int(row["station_id"]) for item in measurement_failures)
        row["hourly_data_available"] = "partial - measurement fetch failed" if has_failed_sensor else "yes"
        row["selected_for_training"] = "no - measurement fetch failed" if has_failed_sensor else (
            "preliminary candidate - longer validation required"
            if coverage >= 70 and all(s["duplicate_rows"] == 0 for s in stats)
            else "no - quality review"
        )

    return {
        "requested_from_utc": start_utc, "requested_to_utc": end_utc,
        "requested_hours_per_sensor": requested_hours, "sensor_summaries": summaries,
        "monthly_summaries": monthly_summaries,
        "audited_station_ids": sorted(audited_station_ids),
        "sensors_skipped_outside_requested_window": sorted(skipped_outside_window),
        "duplicate_rows_total": sum(s["duplicate_rows"] for s in summaries),
        "boundary_duplicate_rows_total": sum(boundary_duplicates.values()),
        "boundary_conflicting_values_total": sum(boundary_conflicts.values()),
        "negative_value_rows_total": sum(s["negative_value_rows"] for s in summaries),
        "missing_or_invalid_value_rows_total": sum(s["missing_or_invalid_value_rows"] for s in summaries),
        "longest_missing_run_hours_max": max((s["longest_missing_run_hours"] for s in summaries), default=0),
        "measurement_raw_run_id": run_id,
        "reused_completed_sensor_ids": sorted(reused_sensor_ids),
        "measurement_failures": measurement_failures,
        "note": "Missing percentage counts expected hourly timestamps without a finite, nonnegative value. OpenAQ's native percentCoverage is reported separately because an hourly aggregate may be based on only part of its underlying sub-hour observations. Monthly query responses can overlap at midnight; each value is assigned to the request window containing its period start, and overlapping values that disagree are reported separately. Negative values are flagged, not corrected. The 70% station screening criterion is a project rule, not a regulatory standard.",
    }


def write_outputs(rows: list[dict[str, Any]], report: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    inventory_path = OUT_DIR / "station_inventory.csv"
    fieldnames = list(rows[0].keys()) if rows else ["station_id", "station_name", "district", "latitude", "longitude", "provider", "available_pollutants", "first_measurement", "last_measurement", "hourly_data_available", "data_completeness", "missing_value_percentage", "selected_for_training", "remarks"]
    with inventory_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    monthly_path = OUT_DIR / "monthly_completeness.csv"
    monthly_rows = report.get("monthly_summaries", [])
    monthly_fields = ["station_id", "sensor_id", "parameter", "year_month", "expected_hours", "finite_value_hours", "completeness_percent", "mean_native_hour_coverage_percent", "fetch_status"]
    with monthly_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=monthly_fields)
        writer.writeheader()
        writer.writerows(monthly_rows)
    report["location_count"] = len(rows)
    report["candidate_locations_with_pm_sensors"] = sum(bool(r.get("sensor_ids")) for r in rows)
    report["raw_data_directory"] = str(RAW_DIR.relative_to(ROOT))
    report["inventory_csv"] = str(inventory_path.relative_to(ROOT))
    report["monthly_completeness_csv"] = str(monthly_path.relative_to(ROOT))
    report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    (OUT_DIR / "feasibility_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown = [
        "# OpenAQ feasibility audit", "",
        f"Generated (UTC): {report['generated_at_utc']}", "",
        f"Bounding-box candidate locations: **{report['location_count']}**",
        f"Candidates with PM2.5/PM10 sensors: **{report['candidate_locations_with_pm_sensors']}**", "",
        f"Sensor metadata lookups needing retry: **{len(report.get('sensor_metadata_failures', []))}**", "",
        "This is a discovery inventory, not confirmation of Bihar station coverage or training suitability. Verify coordinates against an authoritative boundary and inspect provider, licensing, sensor history, and completeness.", "",
        f"Inventory: `{report['inventory_csv']}`", f"Raw source responses: `{report['raw_data_directory']}`", "",
    ]
    if report.get("monthly_summaries"):
        markdown += [f"Monthly station/sensor completeness detail: `{report['monthly_completeness_csv']}` ({len(report['monthly_summaries'])} station-sensor-month rows).", ""]
    if "sensor_summaries" in report:
        markdown += ["## Bounded hourly data audit", "", f"Requested window: `{report['requested_from_utc']}` to `{report['requested_to_utc']}`", f"Raw measurement snapshot: `{report.get('measurement_raw_run_id', '')}`", "", "| Station | Sensor | Rows | Finite-value hours | Duplicates | Boundary overlap | Conflicts | Missing % | Longest gap (h) | Mean source coverage % | Negative | Null/invalid |", "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        markdown.extend(f"| {s['station_id']} | {s['sensor_id']} | {s['returned_rows']} | {s['valid_unique_hour_timestamps']} | {s['duplicate_rows']} | {s['boundary_duplicate_rows']} | {s['boundary_conflicting_values']} | {s['missing_value_percentage']} | {s['longest_missing_run_hours']} | {s['mean_native_hour_coverage_percent']} | {s['negative_value_rows']} | {s['missing_or_invalid_value_rows']} |" for s in report["sensor_summaries"])
        markdown += ["", f"Boundary overlap rows: `{report.get('boundary_duplicate_rows_total', 0)}`; conflicting overlapping values: `{report.get('boundary_conflicting_values_total', 0)}`.", f"Audited locations: `{report.get('audited_station_ids', [])}`", f"Reused complete sensor snapshots: `{report.get('reused_completed_sensor_ids', [])}`", f"Sensors skipped because their metadata does not overlap this window: `{report.get('sensors_skipped_outside_requested_window', [])}`", f"Longest missing run across sensors: `{report.get('longest_missing_run_hours_max', 0)}` hours", "", report["note"], ""]
    if report.get("measurement_failures"):
        markdown += ["## Measurement requests to retry", ""]
        markdown.extend(
            f"- Location {item['station_id']}, sensor {item['sensor_id']}"
            f"{', window ' + item['window_start'] + ' to ' + item['window_end_exclusive'] if item.get('window_start') else ''}: {item['error']}"
            for item in report["measurement_failures"]
        )
        markdown += [""]
    if report.get("sensor_metadata_failures"):
        markdown += ["## Sensor lookups to retry", ""]
        markdown.extend(f"- Location {item['location_id']}: {item['error']}" for item in report["sensor_metadata_failures"])
        markdown += [""]
    (OUT_DIR / "feasibility_report.md").write_text("\n".join(markdown), encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory-only", action="store_true", help="discover locations and sensors without requesting history")
    parser.add_argument("--from", dest="start", type=date.fromisoformat, help="inclusive UTC start date (YYYY-MM-DD), enables hourly audit")
    parser.add_argument("--to", dest="end", type=date.fromisoformat, help="exclusive UTC end date (YYYY-MM-DD)")
    parser.add_argument("--station-ids", help="optional comma-separated OpenAQ location IDs to audit; all locations are inventoried regardless")
    parser.add_argument("--reprocess-raw-run-id", help="recalculate metrics offline from a saved measurement snapshot ID")
    parser.add_argument("--reuse-completed-snapshot", help="reuse complete sensor responses from a prior full-range snapshot while fetching any remaining data in monthly chunks")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.reprocess_raw_run_id:
        try:
            report_path = OUT_DIR / "feasibility_report.json"
            inventory_path = OUT_DIR / "station_inventory.csv"
            report = json.loads(report_path.read_text(encoding="utf-8"))
            with inventory_path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            start = date.fromisoformat(report["requested_from_utc"][:10])
            end = date.fromisoformat(report["requested_to_utc"][:10]) + timedelta(days=1)
            station_ids = {int(value) for value in report.get("audited_station_ids", [])}
            report.update(audit_measurements(
                None, rows, start, end, station_ids,
                reuse_raw_run_id=args.reprocess_raw_run_id,
            ))
            write_outputs(rows, report)
        except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
            print(f"Offline reprocessing stopped: {exc}", file=sys.stderr)
            return 1
        print(f"Reprocessed raw measurement snapshot {args.reprocess_raw_run_id} without network access.")
        print(f"Report: {OUT_DIR / 'feasibility_report.md'}")
        return 0
    if not args.inventory_only and (args.start is None or args.end is None):
        print("Set both --from and --to for measurement audit, or choose --inventory-only.", file=sys.stderr)
        return 2
    try:
        client = OpenAQClient()
        locations, sensors, sensor_errors = discover(client)
        rows = inventory_rows(locations, sensors, sensor_errors)
        report: dict[str, Any] = {
            "source": "OpenAQ API v3", "bbox": BIHAR_BBOX, "inventory_only": args.inventory_only,
            "sensor_metadata_failures": [
                {"location_id": location_id, "error": error}
                for location_id, error in sorted(sensor_errors.items())
            ],
        }
        if not args.inventory_only:
            selected_station_ids = (
                {int(value.strip()) for value in args.station_ids.split(",") if value.strip()}
                if args.station_ids else None
            )
            known_station_ids = {int(row["station_id"]) for row in rows}
            if selected_station_ids and not selected_station_ids.issubset(known_station_ids):
                unknown = sorted(selected_station_ids - known_station_ids)
                raise ValueError(f"Unknown station IDs in --station-ids: {unknown}")
            report.update(audit_measurements(
                client, rows, args.start, args.end, selected_station_ids,
                reuse_completed_snapshot_id=args.reuse_completed_snapshot,
            ))
        write_outputs(rows, report)
    except (OpenAQError, ValueError) as exc:
        print(f"Audit stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Found {len(rows)} bounding-box location candidates.")
    print(f"Inventory: {OUT_DIR / 'station_inventory.csv'}")
    print(f"Report: {OUT_DIR / 'feasibility_report.md'}")
    print(f"Raw responses: {RAW_DIR}")
    if sensor_errors:
        print(f"Warning: {len(sensor_errors)} sensor lookups failed; those locations remain marked for retry in the inventory.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
