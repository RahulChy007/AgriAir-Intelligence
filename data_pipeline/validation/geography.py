"""Validate inventory coordinates against Bihar's official state-boundary GIS layer."""

from __future__ import annotations

import csv
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "datasets" / "intermediate" / "station_inventory.csv"
OUTPUT_DIR = ROOT / "datasets" / "intermediate"
RAW_DIR = ROOT / "datasets" / "raw" / "geography" / "bihar-state-layer"
SERVICE_QUERY_URL = "https://gis.fmiscwrdbihar.gov.in/arcgis/rest/services/BEAMS/BASE/MapServer/13/query"


class BoundaryQueryError(RuntimeError):
    """Raised when the Bihar GIS service cannot validate a point."""


def response_states(payload: dict[str, Any]) -> list[str]:
    return [
        str((feature.get("attributes") or {}).get("ST_NAME", ""))
        for feature in payload.get("features", [])
        if (feature.get("attributes") or {}).get("ST_NAME")
    ]


def query_point(session: requests.Session, station_id: str, longitude: float, latitude: float) -> tuple[bool, list[str], bytes]:
    params = {
        "where": "1=1",
        "geometry": f"{longitude},{latitude}",
        "geometryType": "esriGeometryPoint",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "ST_NAME",
        "returnGeometry": "false",
        "f": "json",
    }
    for attempt in range(4):
        try:
            response = session.get(SERVICE_QUERY_URL, params=params, timeout=(10, 30))
        except requests.RequestException as exc:
            if attempt == 3:
                raise BoundaryQueryError(f"station {station_id}: GIS request failed after retries: {exc}") from exc
            time.sleep(min(2**attempt, 8))
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == 3:
                raise BoundaryQueryError(f"station {station_id}: GIS returned HTTP {response.status_code} after retries")
            time.sleep(min(2**attempt, 8))
            continue
        if response.status_code >= 400:
            raise BoundaryQueryError(f"station {station_id}: GIS returned HTTP {response.status_code}: {response.text[:300]}")
        try:
            payload = response.json()
        except requests.JSONDecodeError as exc:
            raise BoundaryQueryError(f"station {station_id}: GIS returned invalid JSON") from exc
        if payload.get("error"):
            raise BoundaryQueryError(f"station {station_id}: GIS error: {payload['error']}")
        states = response_states(payload)
        return any(name.casefold() == "bihar" for name in states), states, response.content
    raise BoundaryQueryError(f"station {station_id}: GIS query did not complete")


def duplicate_coordinate_groups(rows: list[dict[str, str]]) -> dict[str, str]:
    groups: dict[tuple[float, float], list[str]] = defaultdict(list)
    for row in rows:
        try:
            key = (round(float(row["latitude"]), 4), round(float(row["longitude"]), 4))
        except (KeyError, TypeError, ValueError):
            continue
        groups[key].append(str(row.get("station_id", "")))
    return {
        station_id: ";".join(station_ids)
        for station_ids in groups.values() if len(station_ids) > 1
        for station_id in station_ids
    }


def validate_inventory(inventory_path: Path = INVENTORY_PATH) -> list[dict[str, Any]]:
    with inventory_path.open(newline="", encoding="utf-8") as file:
        inventory = list(csv.DictReader(file))
    duplicates = duplicate_coordinate_groups(inventory)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    results: list[dict[str, Any]] = []
    for index, row in enumerate(inventory):
        checked_at = datetime.now(timezone.utc).isoformat()
        base = {
            "station_id": row.get("station_id", ""),
            "station_name": row.get("station_name", ""),
            "latitude": row.get("latitude", ""),
            "longitude": row.get("longitude", ""),
            "provider": row.get("provider", ""),
            "sensor_metadata_status": row.get("sensor_metadata_status", ""),
            "duplicate_coordinate_group": duplicates.get(str(row.get("station_id", "")), ""),
            "boundary_layer": SERVICE_QUERY_URL,
            "checked_at_utc": checked_at,
        }
        try:
            latitude, longitude = float(row["latitude"]), float(row["longitude"])
        except (KeyError, TypeError, ValueError):
            results.append({**base, "within_bihar": "unknown", "matched_state": "", "validation_error": "missing or invalid coordinates"})
            continue
        try:
            within_bihar, states, raw = query_point(session, str(row.get("station_id", "")), longitude, latitude)
            raw_path = RAW_DIR / f"station-{re.sub(r'[^A-Za-z0-9_.-]+', '_', str(row.get('station_id', 'unknown')))}.json"
            raw_path.write_bytes(raw)
            results.append({
                **base,
                "within_bihar": str(within_bihar).lower(),
                "matched_state": ";".join(states),
                "validation_error": "",
                "raw_response": str(raw_path.relative_to(ROOT)),
            })
        except BoundaryQueryError as exc:
            results.append({**base, "within_bihar": "unknown", "matched_state": "", "validation_error": str(exc)})
        if index + 1 < len(inventory):
            time.sleep(1.05)
    return results


def write_report(results: list[dict[str, Any]]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIR / "geographic_validation.csv"
    fields = [
        "station_id", "station_name", "latitude", "longitude", "provider",
        "sensor_metadata_status", "within_bihar", "matched_state",
        "duplicate_coordinate_group", "boundary_layer", "checked_at_utc",
        "raw_response", "validation_error",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)
    counts = defaultdict(int)
    for row in results:
        counts[row["within_bihar"]] += 1
    summary = {
        "source": SERVICE_QUERY_URL,
        "candidate_count": len(results),
        "within_bihar": counts["true"],
        "outside_bihar": counts["false"],
        "unknown": counts["unknown"],
        "duplicate_coordinate_groups": sorted({row["duplicate_coordinate_group"] for row in results if row["duplicate_coordinate_group"]}),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "csv": str(csv_path.relative_to(ROOT)),
    }
    (OUTPUT_DIR / "geographic_validation.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    markdown = [
        "# Geographic inventory validation", "",
        f"Generated (UTC): {summary['generated_at_utc']}",
        f"Candidates checked: **{summary['candidate_count']}**",
        f"Inside Bihar: **{summary['within_bihar']}**",
        f"Outside Bihar: **{summary['outside_bihar']}**",
        f"Unknown due to missing coordinates or request errors: **{summary['unknown']}**", "",
        f"Result table: `{summary['csv']}`",
        f"Raw GIS responses: `{RAW_DIR.relative_to(ROOT)}`", "",
        "This point-in-polygon check uses the Bihar GIS portal's State Boundary layer. It establishes whether a candidate coordinate intersects Bihar; it does not verify the monitoring station's operation, district assignment, measurement quality, or farm-level representativeness.", "",
    ]
    outside = [row for row in results if row["within_bihar"] == "false"]
    if outside:
        markdown += ["## Outside Bihar", "", "| Station ID | Station | Coordinates | Matched state |", "|---:|---|---|---|"]
        markdown.extend(f"| {row['station_id']} | {row['station_name']} | {row['latitude']}, {row['longitude']} | {row['matched_state'] or 'no Bihar polygon match'} |" for row in outside)
        markdown += [""]
    (OUTPUT_DIR / "geographic_validation.md").write_text("\n".join(markdown), encoding="utf-8")


def main() -> int:
    try:
        results = validate_inventory()
        write_report(results)
    except (OSError, csv.Error) as exc:
        print(f"Geographic validation stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Validated {len(results)} station coordinates against Bihar's GIS state boundary.")
    print(f"Report: {OUTPUT_DIR / 'geographic_validation.md'}")
    print(f"CSV: {OUTPUT_DIR / 'geographic_validation.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
