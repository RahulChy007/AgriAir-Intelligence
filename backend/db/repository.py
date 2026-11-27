"""Read-only query functions used by the API when DATABASE_URL is configured."""

from __future__ import annotations

import json
from functools import lru_cache
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


@lru_cache(maxsize=4)
def _engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def engine_for_url(url: str | None = None) -> Engine:
    from os import getenv

    db_url = url or getenv("DATABASE_URL", "").strip()
    if not db_url:
        raise RuntimeError("DATABASE_URL is not configured")
    return _engine(db_url)


def _station(row: Any) -> dict[str, Any]:
    membership = row["within_bihar"]
    return {
        "station_id": row["station_id"],
        "station_name": row["station_name"],
        "district": row["district"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "provider": row["provider"],
        "country": row["country"],
        "available_pollutants": row["available_pollutants"] or [],
        "first_measurement": row["first_measurement"],
        "last_measurement": row["last_measurement"],
        "hourly_data_available": row["hourly_data_available"],
        "data_completeness": row["data_completeness"],
        "missing_value_percentage": row["missing_value_percentage"],
        "selected_for_training": row["selected_for_training"],
        "remarks": row["remarks"],
        "sensor_metadata_status": row["sensor_metadata_status"],
        "geography_status": "inside_bihar" if membership is True else "outside_bihar" if membership is False else "unknown",
        "boundary_matched_state": row["matched_state"],
        "geography_checked_at": row["checked_at"].isoformat() if row["checked_at"] else None,
    }


def normalize_candidate_timezones(row: dict[str, Any]) -> dict[str, Any]:
    """Expose UTC and IST columns in their declared zones after PostgreSQL retrieval."""
    utc = timezone.utc
    ist = ZoneInfo("Asia/Kolkata")
    for key in ("timestamp_utc", "period_end"):
        value = row.get(key)
        if isinstance(value, datetime) and value.tzinfo is not None:
            row[key] = value.astimezone(utc)
    value = row.get("timestamp_ist")
    if isinstance(value, datetime) and value.tzinfo is not None:
        row["timestamp_ist"] = value.astimezone(ist)
    return row


def read_stations() -> list[dict[str, Any]]:
    query = text("""
        SELECT s.station_id, s.station_name, s.district, s.latitude, s.longitude,
               s.provider, s.country, s.available_pollutants, s.first_measurement,
               s.last_measurement, s.hourly_data_available, s.data_completeness,
               s.missing_value_percentage, s.selected_for_training, s.remarks,
               s.sensor_metadata_status, g.within_bihar, g.matched_state, g.checked_at
        FROM stations AS s
        LEFT JOIN station_geography_checks AS g USING (station_id)
        ORDER BY s.station_name, s.station_id
    """)
    with engine_for_url().connect() as connection:
        return [_station(row) for row in connection.execute(query).mappings()]


def read_boundary() -> dict[str, Any]:
    query = text("SELECT state_name, ST_AsGeoJSON(geometry) AS geometry FROM state_boundaries ORDER BY state_name")
    with engine_for_url().connect() as connection:
        rows = connection.execute(query).mappings().all()
    if not rows:
        raise LookupError("No boundary geometry is stored")
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"ST_NAME": row["state_name"]}, "geometry": json.loads(row["geometry"])}
            for row in rows
        ],
    }


def read_data_summary() -> dict[str, int]:
    query = text("""
        SELECT
          (SELECT count(*) FROM stations) AS station_count,
          (SELECT count(*) FROM state_boundaries) AS boundary_count,
          (SELECT count(*) FROM station_geography_checks) AS geography_count,
          (SELECT count(*) FROM station_geography_checks WHERE within_bihar IS TRUE) AS inside_count,
          (SELECT count(*) FROM station_geography_checks WHERE within_bihar IS FALSE) AS outside_count,
          (SELECT count(*) FROM station_geography_checks WHERE within_bihar IS NULL) AS unknown_count
    """)
    with engine_for_url().connect() as connection:
        row = connection.execute(query).mappings().one()
    return dict(row)


def read_observation_candidates(
    *,
    station_id: str | None,
    pollutant: str | None,
    from_time: Any | None,
    to_time: Any | None,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int]:
    """Return one bounded page and its matching count from candidate history."""
    filters: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    for column, value, param in (
        ("station_id", station_id, "station_id"),
        ("pollutant", pollutant, "pollutant"),
        ("timestamp_utc", from_time, "from_time"),
    ):
        if value is not None:
            op = ">=" if column == "timestamp_utc" else "="
            filters.append(f"{column} {op} :{param}")
            params[param] = value
    if to_time is not None:
        filters.append("timestamp_utc <= :to_time")
        params["to_time"] = to_time
    where = " WHERE " + " AND ".join(filters) if filters else ""
    count_query = text(f"SELECT count(*) FROM observation_candidates{where}")
    rows_query = text(f"""
        SELECT station_id, station_name, station_role, pollutant, timestamp_utc, period_end,
               timestamp_ist, value_ug_m3, source, source_station_id, source_unit,
               source_sample_count, source_coverage_percent, source_period_start,
               t2m, rh2m, ws10m, prectotcorr,
               t2m_time_coverage_fraction, rh2m_time_coverage_fraction,
               ws10m_time_coverage_fraction, prectotcorr_time_coverage_fraction,
               source_dataset
        FROM observation_candidates{where}
        ORDER BY timestamp_utc, station_id, pollutant, source
        LIMIT :limit OFFSET :offset
    """)
    with engine_for_url().connect() as connection:
        total = connection.execute(count_query, params).scalar_one()
        rows = [normalize_candidate_timezones(dict(row)) for row in connection.execute(rows_query, params).mappings()]
    return rows, total
