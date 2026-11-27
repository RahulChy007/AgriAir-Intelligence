"""Idempotently import audited station and Bihar geography artifacts to PostGIS."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from backend.db.session import create_db_engine

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "datasets/intermediate/station_inventory.csv"
GEOGRAPHY = ROOT / "datasets/intermediate/geographic_validation.csv"
BOUNDARY = ROOT / "datasets/intermediate/bihar_boundary.geojson"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def optional_float(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    return float(value)


def optional_datetime(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


def load_artifacts(inventory_path: Path, geography_path: Path, boundary_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    now = datetime.now(timezone.utc)
    stations = []
    for row in read_csv(inventory_path):
        station_id = (row.get("station_id") or "").strip()
        if not station_id:
            continue
        lat, lon = optional_float(row.get("latitude")), optional_float(row.get("longitude"))
        if lat is not None and not -90 <= lat <= 90 or lon is not None and not -180 <= lon <= 180:
            raise ValueError(f"Station {station_id} has coordinates outside WGS84 bounds")
        stations.append({
            "station_id": station_id,
            "station_name": (row.get("station_name") or station_id).strip(),
            "district": (row.get("district") or "").strip() or None,
            "provider": (row.get("provider") or "").strip() or None,
            "country": (row.get("country") or "").strip() or None,
            "latitude": lat, "longitude": lon,
            "available_pollutants": [x.strip() for x in (row.get("available_pollutants") or "").replace(";", ",").split(",") if x.strip()],
            "first_measurement": (row.get("first_measurement") or "").strip() or None,
            "last_measurement": (row.get("last_measurement") or "").strip() or None,
            "hourly_data_available": (row.get("hourly_data_available") or "").strip() or None,
            "data_completeness": optional_float(row.get("data_completeness")),
            "missing_value_percentage": optional_float(row.get("missing_value_percentage")),
            "selected_for_training": (row.get("selected_for_training") or "").strip() or None,
            "remarks": (row.get("remarks") or "").strip() or None,
            "sensor_metadata_status": (row.get("sensor_metadata_status") or "").strip() or None,
            "sensor_ids": [x.strip() for x in (row.get("sensor_ids") or "").replace(";", ",").split(",") if x.strip()],
            "source_updated_at": now,
        })

    checks = []
    for row in read_csv(geography_path):
        station_id = (row.get("station_id") or "").strip()
        if not station_id:
            continue
        membership = (row.get("within_bihar") or "").strip().lower()
        checks.append({
            "station_id": station_id,
            "within_bihar": True if membership == "true" else False if membership == "false" else None,
            "matched_state": (row.get("matched_state") or "").strip() or None,
            "duplicate_coordinate_group": (row.get("duplicate_coordinate_group") or "").strip() or None,
            "boundary_layer": (row.get("boundary_layer") or "").strip() or None,
            "checked_at": optional_datetime(row.get("checked_at_utc")),
            "validation_error": (row.get("validation_error") or "").strip() or None,
        })

    with boundary_path.open(encoding="utf-8") as stream:
        collection = json.load(stream)
    features = collection.get("features", [])
    if collection.get("type") != "FeatureCollection" or not features:
        raise ValueError("Boundary must be a non-empty GeoJSON FeatureCollection")
    boundaries = []
    for feature in features:
        geom = feature.get("geometry")
        if not geom:
            continue
        boundaries.append({
            "state_name": (feature.get("properties", {}).get("ST_NAME") or "Bihar").strip(),
            "source_url": "https://gis.fmiscwrdbihar.gov.in/arcgis/rest/services/BEAMS/BASE/MapServer/13/query",
            "geojson": json.dumps(geom, separators=(",", ":")),
            "source_updated_at": now,
        })
    if not boundaries:
        raise ValueError("Boundary FeatureCollection contains no geometries")
    return stations, checks, boundaries


STATION_UPSERT = text("""
INSERT INTO stations (station_id, station_name, district, provider, country, latitude, longitude, point,
 available_pollutants, first_measurement, last_measurement, hourly_data_available, data_completeness,
 missing_value_percentage, selected_for_training, remarks, sensor_metadata_status, sensor_ids, source_updated_at)
VALUES (:station_id, :station_name, :district, :provider, :country, :latitude, :longitude,
 CASE WHEN :latitude IS NULL OR :longitude IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326) END,
 CAST(:available_pollutants AS jsonb), :first_measurement, :last_measurement, :hourly_data_available,
 :data_completeness, :missing_value_percentage, :selected_for_training, :remarks, :sensor_metadata_status,
 CAST(:sensor_ids AS jsonb), :source_updated_at)
ON CONFLICT (station_id) DO UPDATE SET station_name=EXCLUDED.station_name, district=EXCLUDED.district,
 provider=EXCLUDED.provider, country=EXCLUDED.country, latitude=EXCLUDED.latitude, longitude=EXCLUDED.longitude,
 point=EXCLUDED.point, available_pollutants=EXCLUDED.available_pollutants, first_measurement=EXCLUDED.first_measurement,
 last_measurement=EXCLUDED.last_measurement, hourly_data_available=EXCLUDED.hourly_data_available,
 data_completeness=EXCLUDED.data_completeness, missing_value_percentage=EXCLUDED.missing_value_percentage,
 selected_for_training=EXCLUDED.selected_for_training, remarks=EXCLUDED.remarks,
 sensor_metadata_status=EXCLUDED.sensor_metadata_status, sensor_ids=EXCLUDED.sensor_ids, source_updated_at=EXCLUDED.source_updated_at
""")

CHECK_UPSERT = text("""
INSERT INTO station_geography_checks (station_id, within_bihar, matched_state, duplicate_coordinate_group, boundary_layer, checked_at, validation_error)
VALUES (:station_id, :within_bihar, :matched_state, :duplicate_coordinate_group, :boundary_layer, :checked_at, :validation_error)
ON CONFLICT (station_id) DO UPDATE SET within_bihar=EXCLUDED.within_bihar, matched_state=EXCLUDED.matched_state,
 duplicate_coordinate_group=EXCLUDED.duplicate_coordinate_group, boundary_layer=EXCLUDED.boundary_layer,
 checked_at=EXCLUDED.checked_at, validation_error=EXCLUDED.validation_error
""")

BOUNDARY_UPSERT = text("""
INSERT INTO state_boundaries (state_name, source_url, geometry, source_updated_at)
VALUES (:state_name, :source_url, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(:geojson), 4326)), :source_updated_at)
ON CONFLICT (state_name) DO UPDATE SET source_url=EXCLUDED.source_url, geometry=EXCLUDED.geometry, source_updated_at=EXCLUDED.source_updated_at
""")


def import_metadata(inventory_path: Path = INVENTORY, geography_path: Path = GEOGRAPHY, boundary_path: Path = BOUNDARY) -> tuple[int, int, int]:
    stations, checks, boundaries = load_artifacts(inventory_path, geography_path, boundary_path)
    engine = create_db_engine()
    try:
        with engine.begin() as connection:
            connection.execute(STATION_UPSERT, [{**r, "available_pollutants": json.dumps(r["available_pollutants"]), "sensor_ids": json.dumps(r["sensor_ids"])} for r in stations])
            connection.execute(CHECK_UPSERT, checks)
            connection.execute(BOUNDARY_UPSERT, boundaries)
    finally:
        engine.dispose()
    return len(stations), len(checks), len(boundaries)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=INVENTORY)
    parser.add_argument("--geography", type=Path, default=GEOGRAPHY)
    parser.add_argument("--boundary", type=Path, default=BOUNDARY)
    args = parser.parse_args()
    counts = import_metadata(args.inventory, args.geography, args.boundary)
    print(f"Imported {counts[0]} station records, {counts[1]} geography checks, {counts[2]} boundaries.")


if __name__ == "__main__":
    main()
