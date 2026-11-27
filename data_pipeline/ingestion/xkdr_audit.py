"""Audit a CPCB-derived hourly archive for exact Bihar station matches."""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
from datetime import datetime, timezone
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "datasets" / "raw" / "xkdr"
OUT_DIR = ROOT / "datasets" / "intermediate"
BASE = "https://airquality.xkdr.org/v1"
# CPCB site IDs and coordinates from the XKDR station inventory. Purnia is intentionally
# excluded because its similarly named XKDR entry has a material coordinate disagreement.
MATCHES = {
    7494: {"xkdr_station_id": "site_5338", "name": "SFTI Kusdihra, Gaya - BSPCB", "lat": 24.762518, "lon": 84.982348},
    10599: {"xkdr_station_id": "site_5262", "name": "Rajbansi Nagar, Patna - BSPCB", "lat": 25.599486, "lon": 85.113666},
    10823: {"xkdr_station_id": "site_5370", "name": "Buddha Colony, Muzaffarpur - BSPCB", "lat": 26.114420, "lon": 85.398130},
    301391: {"xkdr_station_id": "site_5552", "name": "DM Office_Kasipur, Samastipur - BSPCB", "lat": 25.859655, "lon": 85.779440},
}
POLLUTANTS = ("PM2.5", "PM10")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, help="Audit one year (equivalent to --from-year YEAR --to-year-exclusive YEAR+1)")
    parser.add_argument("--from-year", type=int, default=2024)
    parser.add_argument("--to-year-exclusive", type=int, default=2025)
    return parser.parse_args()


def api_get(session: requests.Session, path: str, params: dict[str, Any] | None = None) -> requests.Response:
    key = os.environ.get("XKDR_API_KEY")
    if not key:
        raise ValueError("Set XKDR_API_KEY in the current shell; never paste a private key into source or chat")
    response = session.get(f"{BASE}/{path}", headers={"Authorization": f"Bearer {key}"}, params=params, timeout=90)
    response.raise_for_status()
    return response


def verify_station_metadata(session: requests.Session) -> dict[int, dict[str, Any]]:
    response = api_get(session, "stations", {"state": "Bihar", "format": "json"})
    data = response.json().get("data", [])
    by_id = {row["station_id"]: row for row in data}
    result = {}
    for openaq_id, expected in MATCHES.items():
        item = by_id.get(expected["xkdr_station_id"])
        if item is None:
            raise ValueError(f"Expected XKDR station {expected['xkdr_station_id']} not returned in Bihar station inventory")
        distance = max(abs(float(item["latitude"]) - expected["lat"]), abs(float(item["longitude"]) - expected["lon"]))
        if item.get("station_name") != expected["name"] or distance > 0.001:
            raise ValueError(f"XKDR station metadata does not match OpenAQ station {openaq_id}: {item}")
        result[openaq_id] = item
    return result


def main() -> int:
    args = parse_args()
    first_year, end_year = (args.year, args.year + 1) if args.year is not None else (args.from_year, args.to_year_exclusive)
    if end_year <= first_year:
        raise ValueError("--to-year-exclusive must be later than --from-year")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_run_dir = RAW_DIR / f"run-{run_id}"
    raw_run_dir.mkdir(parents=True, exist_ok=False)
    summaries = []
    with requests.Session() as session:
        stations = verify_station_metadata(session)
        for openaq_id, item in stations.items():
            # Store the exact station catalog row used to establish the cross-source match.
            (raw_run_dir / f"station-{item['station_id']}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        for openaq_id, item in stations.items():
            for year in range(first_year, end_year):
                start = date(year, 1, 1)
                end = date(year + 1, 1, 1)
                expected_hours = 8784 if (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)) else 8760
                for pollutant in POLLUTANTS:
                    params = {
                        "station": item["station_id"], "parameter": pollutant,
                        "start": start.isoformat(), "end": (end - timedelta(days=1)).isoformat(),
                        "agg": "hourly", "format": "csv",
                    }
                    response = api_get(session, "measurements", params)
                    if response.headers.get("X-Truncated", "false").lower() == "true":
                        raise ValueError(f"XKDR response truncated for {item['station_id']} {pollutant} {year}; use a personal key or smaller window")
                    raw_path = raw_run_dir / f"{item['station_id']}_{pollutant.replace('.', '')}_{year}_hourly.csv"
                    raw_path.write_bytes(response.content)
                    parsed = list(csv.DictReader(io.StringIO(response.text)))
                    stamps = [row.get("period_start", "") for row in parsed]
                    unique = set(stamps)
                    valid = [row for row in parsed if _finite_nonnegative(row.get("mean"))]
                    row = {
                        "openaq_location_id": openaq_id, "xkdr_station_id": item["station_id"],
                        "station_name": item["station_name"], "pollutant": pollutant,
                        "metadata_first_seen_ist": item.get("first_seen"), "metadata_last_seen_ist": item.get("last_seen"),
                        "latitude": item.get("latitude"), "longitude": item.get("longitude"),
                        "year": year, "expected_hours": expected_hours,
                        "response_rows_header": response.headers.get("X-Row-Count"),
                        "returned_rows": len(parsed), "unique_period_starts": len(unique),
                        "duplicate_period_starts": len(stamps) - len(unique),
                        "valid_nonnegative_mean_rows": len(valid),
                        "valid_percent_of_expected_hours": round(100 * len(valid) / expected_hours, 2),
                        "first_period_start_ist": min(unique) if unique else "",
                        "last_period_start_ist": max(unique) if unique else "",
                    }
                    summaries.append(row)
                    print(f"Fetched {item['station_id']} {pollutant} {year}: {len(parsed)} rows; {row['valid_percent_of_expected_hours']}% valid")

    summary_path = OUT_DIR / f"xkdr_overlap_audit_{first_year}_{end_year}.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    report_lines = [
        "# XKDR CPCB-derived archive overlap audit", "",
        f"Audited years: **{first_year}–{end_year - 1}** (CPCB data source timestamps use IST; dates are inclusive).",
        "Four station records were selected only after name and coordinate checks against the OpenAQ inventory: Gaya SFTI Kusdihra, Patna Rajbansi Nagar, Muzaffarpur Buddha Colony, and Samastipur DM Office_Kasipur. Purnia was excluded because its same-named archive entry has materially different coordinates.", "",
        "| OpenAQ location | XKDR site | Pollutant | Valid rows / expected hours | Coverage | Duplicate starts |",
        "|---:|---|---|---:|---:|---:|",
    ]
    for row in summaries:
        report_lines.append(
            f"| {row['openaq_location_id']} | {row['xkdr_station_id']} | {row['pollutant']} | "
            f"{row['valid_nonnegative_mean_rows']} / {row['expected_hours']} | {row['valid_percent_of_expected_hours']}% | {row['duplicate_period_starts']} |"
        )
    report_lines.extend([
        "", "This is a third-party compilation of CPCB continuous-monitoring network data. The archive reports CPCB timestamps in IST on the hour; it publishes values as received, without gap filling, outlier removal, or calibration, and labels readings preliminary. Do not silently concatenate these records with OpenAQ values. First compare station provenance, units, measurement interval semantics, and overlapping-period values.",
        "", "Actual hourly rows were fetched for every requested station, pollutant, and year. Monthly completeness and the independent 2025 source comparison are reported separately; annual coverage alone is not sufficient to approve concatenation. Source attribution/licence terms must be preserved.",
        "", f"Raw CSV replies: `{raw_run_dir}`; summary: `{summary_path}`.", "",
    ])
    report_path = OUT_DIR / f"xkdr_overlap_audit_{first_year}_{end_year}.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"Summary: {summary_path}")
    print(f"Report: {report_path}")
    return 0


def _finite_nonnegative(value: str | None) -> bool:
    try:
        number = float(value or "")
        return math.isfinite(number) and number >= 0
    except ValueError:
        return False


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, requests.RequestException, json.JSONDecodeError) as exc:
        print(f"XKDR audit stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
