"""Build a provenance-preserving multi-year PM candidate from audited sources."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from data_pipeline.ingestion.align_weather import fetch_measurements, get_sensor_inventory

ROOT = Path(__file__).resolve().parents[2]
RAW_XKDR = ROOT / "datasets" / "raw" / "xkdr"
OUT_DIR = ROOT / "datasets" / "intermediate"
OPENAQ_START = date(2025, 2, 20)
OPENAQ_END = date(2026, 11, 24)
IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
STATIONS = {
    7494: {"xkdr": "site_5338", "name": "SFTI Kusdihra, Gaya - BSPCB", "first_year": 2022, "role": "core"},
    10599: {"xkdr": "site_5262", "name": "Rajbansi Nagar, Patna - BSPCB", "first_year": 2022, "role": "core"},
    10823: {"xkdr": "site_5370", "name": "Buddha Colony, Muzaffarpur - BSPCB", "first_year": 2022, "role": "core"},
    # 2022 fails the coverage screen; keep this station only from 2023 onward.
    301391: {"xkdr": "site_5552", "name": "DM Office_Kasipur, Samastipur - BSPCB", "first_year": 2023, "role": "secondary"},
}
POLLUTANTS = {"PM2.5": "PM25", "PM10": "PM10"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xkdr-run-id", required=True)
    parser.add_argument("--openaq-run-id", default="20261124T174924Z")
    return parser.parse_args()


def numeric(value: Any) -> float | None:
    try:
        output = float(value)
        return output if math.isfinite(output) else None
    except (TypeError, ValueError):
        return None


def load_xkdr(run_dir: Path) -> tuple[list[dict[str, Any]], Counter]:
    rows = []
    rejected = Counter()
    for station_id, station in STATIONS.items():
        for year in range(station["first_year"], 2026):
            for pollutant, file_token in POLLUTANTS.items():
                path = run_dir / f"{station['xkdr']}_{file_token}_{year}_hourly.csv"
                if not path.exists():
                    raise FileNotFoundError(f"Missing XKDR audited file: {path}")
                with path.open(newline="", encoding="utf-8-sig") as handle:
                    for row in csv.DictReader(handle):
                        local = datetime.fromisoformat(row["period_start"]).replace(tzinfo=IST)
                        value = numeric(row.get("mean"))
                        if value is None or value < 0:
                            rejected[(station_id, pollutant, year)] += 1
                            continue
                        rows.append({
                            "station_id": station_id, "station_name": station["name"],
                            "station_role": station["role"], "timestamp_utc": local.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                            "period_end_utc": (local + timedelta(hours=1)).astimezone(UTC).isoformat().replace("+00:00", "Z"),
                            "timestamp_ist": local.isoformat(), "pollutant": pollutant,
                            "value_ug_m3": value, "source": "XKDR_CPCB_CAAQM",
                            "source_station_id": station["xkdr"], "source_unit": row.get("unit", ""),
                            "source_sample_count": row.get("n", ""), "source_coverage_percent": "",
                            "source_period_start": row.get("period_start", ""),
                        })
    return rows, rejected


def main() -> int:
    args = parse_args()
    xkdr_dir = RAW_XKDR / f"run-{args.xkdr_run_id}"
    if not xkdr_dir.is_dir():
        raise FileNotFoundError(f"XKDR raw run not found: {xkdr_dir}")
    rows, rejected = load_xkdr(xkdr_dir)
    sensor_map = get_sensor_inventory(set(STATIONS), OPENAQ_START, OPENAQ_END)
    openaq_rows, overlap_duplicates, overlap_conflicts = fetch_measurements(sensor_map, args.openaq_run_id, OPENAQ_START, OPENAQ_END)
    for row in openaq_rows:
        local = datetime.fromisoformat(row["pm_period_start_utc"].replace("Z", "+00:00")).astimezone(IST)
        if local.year < 2026:
            continue
        station_id = int(row["station_id"])
        station = STATIONS[station_id]
        pollutant = {"PM25": "PM2.5", "PM10": "PM10"}[row["pollutant"]]
        if row["pm_value_valid"] != 1:
            rejected[(station_id, pollutant, local.year)] += 1
            continue
        rows.append({
            "station_id": station_id, "station_name": station["name"],
            "station_role": station["role"], "timestamp_utc": row["pm_period_start_utc"],
            "period_end_utc": row["pm_period_end_utc"],
            "timestamp_ist": local.isoformat(), "pollutant": pollutant,
            "value_ug_m3": row["pm_value_ug_m3"], "source": "OpenAQ_CPCB_sensor",
            "source_station_id": row["sensor_id"], "source_unit": "µg/m³",
            "source_sample_count": "", "source_coverage_percent": row["pm_source_coverage_percent"],
            "source_period_start": row["pm_period_start_utc"],
        })
    rows.sort(key=lambda row: (row["station_id"], row["pollutant"], row["timestamp_utc"]))

    key_counts = Counter((row["station_id"], row["pollutant"], row["timestamp_utc"]) for row in rows)
    duplicates = [key for key, count in key_counts.items() if count > 1]
    if duplicates:
        raise ValueError(f"Stitched source produced {len(duplicates)} duplicate station/pollutant/timestamp keys")

    combined_path = OUT_DIR / "air_quality_multiyear_candidate.csv"
    fields = list(rows[0])
    with combined_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    annual = defaultdict(lambda: {"rows": 0, "valid_hours": 0})
    for row in rows:
        local = datetime.fromisoformat(row["timestamp_ist"])
        key = (row["station_id"], row["pollutant"], local.year, row["source"])
        annual[key]["rows"] += 1
        annual[key]["valid_hours"] += 1
    annual_rows = [
        {"station_id": station_id, "pollutant": pollutant, "year": year, "source": source, **counts}
        for (station_id, pollutant, year, source), counts in sorted(annual.items())
    ]
    annual_path = OUT_DIR / "air_quality_multiyear_annual_counts.csv"
    with annual_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(annual_rows[0]))
        writer.writeheader()
        writer.writerows(annual_rows)

    rejected_total = sum(rejected.values())
    lines = [
        "# Multi-year air-quality source-stitch candidate", "",
        f"XKDR raw run: `{args.xkdr_run_id}`. OpenAQ raw run: `{args.openaq_run_id}`.",
        "For the four exact coordinate/name matches, this candidate uses XKDR CPCB-derived hourly means through local time 2025-12-31, then the audited OpenAQ hourly sensor values from local time 2026-01-01 onward. The source switch is at a calendar-year boundary; every row retains source, source ID, unit, and native period metadata.",
        "Samastipur starts in 2023 in this candidate because both pollutants failed the 70% annual screen in 2022. The 2025 source comparison found very high same-hour agreement (Pearson r 0.96–0.99, depending on station/pollutant), but the sources are still not declared interchangeable. Purnia is omitted from this extended history because the similarly named XKDR record does not match coordinates.",
        f"Rejected null/invalid/negative PM rows during candidate assembly: {rejected_total}. OpenAQ query-boundary overlap variants encountered: {overlap_duplicates} repeats, {overlap_conflicts} differing values; the higher-source-coverage record was selected during extraction.",
        "", "| Station | Pollutant | Year | Source | Valid rows |",
        "|---:|---|---:|---|---:|",
    ]
    for row in annual_rows:
        lines.append(f"| {row['station_id']} | {row['pollutant']} | {row['year']} | {row['source']} | {row['valid_hours']} |")
    lines.extend([
        "", "This is a source-stitching candidate, not yet the final model table. It is an irregular observation table: missing hours are not inserted or interpolated, and weather has not been joined. Review source-comparison and monthly-completeness reports before using it for model development.",
        "", f"Candidate table: `{combined_path}`. Annual counts: `{annual_path}`.", "",
    ])
    report_path = OUT_DIR / "air_quality_multiyear_candidate.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Stitched rows: {len(rows)}")
    print(f"Rejected invalid PM rows: {rejected_total}")
    print(f"Candidate: {combined_path}")
    print(f"Annual counts: {annual_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Stitch stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
