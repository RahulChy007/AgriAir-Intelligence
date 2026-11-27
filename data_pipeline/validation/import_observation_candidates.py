"""Batch-import the audited multi-year PM/weather candidate into PostgreSQL."""

from __future__ import annotations

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from backend.db.session import create_db_engine

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FILE = ROOT / "datasets/intermediate/air_quality_multiyear_weather_candidate.csv"
SOURCE_DATASET = "air_quality_multiyear_weather_candidate"
NUMERIC_FIELDS = {
    "value_ug_m3": "value_ug_m3",
    "source_coverage_percent": "source_coverage_percent",
    "T2M": "t2m", "RH2M": "rh2m", "WS10M": "ws10m", "PRECTOTCORR": "prectotcorr",
    "T2M_time_coverage_fraction": "t2m_time_coverage_fraction",
    "RH2M_time_coverage_fraction": "rh2m_time_coverage_fraction",
    "WS10M_time_coverage_fraction": "ws10m_time_coverage_fraction",
    "PRECTOTCORR_time_coverage_fraction": "prectotcorr_time_coverage_fraction",
}
INSERT = text("""
INSERT INTO observation_candidates (
 station_id, pollutant, timestamp_utc, source, station_name, station_role, period_end,
 timestamp_ist, value_ug_m3, source_station_id, source_unit, source_sample_count,
 source_coverage_percent, source_period_start, t2m, rh2m, ws10m, prectotcorr,
 t2m_time_coverage_fraction, rh2m_time_coverage_fraction, ws10m_time_coverage_fraction,
 prectotcorr_time_coverage_fraction, source_dataset
) VALUES (
 :station_id, :pollutant, :timestamp_utc, :source, :station_name, :station_role, :period_end,
 :timestamp_ist, :value_ug_m3, :source_station_id, :source_unit, :source_sample_count,
 :source_coverage_percent, :source_period_start, :t2m, :rh2m, :ws10m, :prectotcorr,
 :t2m_time_coverage_fraction, :rh2m_time_coverage_fraction, :ws10m_time_coverage_fraction,
 :prectotcorr_time_coverage_fraction, :source_dataset
)
ON CONFLICT (station_id, pollutant, timestamp_utc, source) DO UPDATE SET
 station_name=EXCLUDED.station_name, station_role=EXCLUDED.station_role, period_end=EXCLUDED.period_end,
 timestamp_ist=EXCLUDED.timestamp_ist, value_ug_m3=EXCLUDED.value_ug_m3,
 source_station_id=EXCLUDED.source_station_id, source_unit=EXCLUDED.source_unit,
 source_sample_count=EXCLUDED.source_sample_count, source_coverage_percent=EXCLUDED.source_coverage_percent,
 source_period_start=EXCLUDED.source_period_start, t2m=EXCLUDED.t2m, rh2m=EXCLUDED.rh2m,
 ws10m=EXCLUDED.ws10m, prectotcorr=EXCLUDED.prectotcorr,
 t2m_time_coverage_fraction=EXCLUDED.t2m_time_coverage_fraction,
 rh2m_time_coverage_fraction=EXCLUDED.rh2m_time_coverage_fraction,
 ws10m_time_coverage_fraction=EXCLUDED.ws10m_time_coverage_fraction,
 prectotcorr_time_coverage_fraction=EXCLUDED.prectotcorr_time_coverage_fraction,
 source_dataset=EXCLUDED.source_dataset
""")


def parse_datetime(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))


def parse_number(value: str | None, *, required: bool = False) -> float | None:
    if value is None or not value.strip():
        if required:
            raise ValueError("Required PM value is empty")
        return None
    number = float(value)
    if not math.isfinite(number):
        if required:
            raise ValueError("Required PM value must be finite")
        return None
    return number


def map_row(row: dict[str, str], line_number: int, source_dataset: str = SOURCE_DATASET) -> dict[str, Any]:
    station_id = (row.get("station_id") or "").strip()
    pollutant = (row.get("pollutant") or "").strip()
    source = (row.get("source") or "").strip()
    if not station_id or not pollutant or not source:
        raise ValueError(f"Line {line_number}: station_id, pollutant, and source are required")
    try:
        timestamp = parse_datetime(row.get("timestamp_utc"))
        if timestamp is None or timestamp.utcoffset() is None:
            raise ValueError("timestamp_utc must include a UTC offset")
        source_count = row.get("source_sample_count", "").strip()
        mapped: dict[str, Any] = {
            "station_id": station_id,
            "pollutant": pollutant,
            "timestamp_utc": timestamp,
            "source": source,
            "station_name": (row.get("station_name") or station_id).strip(),
            "station_role": (row.get("station_role") or "unclassified").strip(),
            "period_end": parse_datetime(row.get("period_end_utc")),
            "timestamp_ist": parse_datetime(row.get("timestamp_ist")),
            "source_station_id": (row.get("source_station_id") or "").strip() or None,
            "source_unit": (row.get("source_unit") or "").strip() or None,
            "source_sample_count": int(source_count) if source_count else None,
            "source_period_start": (row.get("source_period_start") or "").strip() or None,
            "source_dataset": source_dataset,
        }
        for input_name, output_name in NUMERIC_FIELDS.items():
            mapped[output_name] = parse_number(row.get(input_name), required=input_name == "value_ug_m3")
        return mapped
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Line {line_number}: {exc}") from exc


def import_candidates(
    path: Path = DEFAULT_FILE,
    batch_size: int = 2000,
    source_dataset: str = SOURCE_DATASET,
) -> int:
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    engine = create_db_engine()
    imported = 0
    batch: list[dict[str, Any]] = []
    try:
        with path.open(newline="", encoding="utf-8-sig") as stream, engine.begin() as connection:
            reader = csv.DictReader(stream)
            required_columns = {"station_id", "pollutant", "timestamp_utc", "value_ug_m3", "source"}
            missing = required_columns - set(reader.fieldnames or [])
            if missing:
                raise ValueError(f"Input is missing required columns: {', '.join(sorted(missing))}")
            for line_number, row in enumerate(reader, start=2):
                batch.append(map_row(row, line_number, source_dataset))
                if len(batch) >= batch_size:
                    connection.execute(INSERT, batch)
                    imported += len(batch)
                    batch.clear()
            if batch:
                connection.execute(INSERT, batch)
                imported += len(batch)
    finally:
        engine.dispose()
    return imported


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    parser.add_argument("--batch-size", type=int, default=2000)
    parser.add_argument("--source-dataset", default=SOURCE_DATASET)
    args = parser.parse_args()
    count = import_candidates(args.file, args.batch_size, args.source_dataset)
    print(f"Imported {count} candidate observation rows from {args.file.name}.")


if __name__ == "__main__":
    main()
