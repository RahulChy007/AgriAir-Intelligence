"""PostgreSQL/PostGIS persistence models for audited metadata and forecasts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Station(Base):
    __tablename__ = "stations"

    station_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    station_name: Mapped[str] = mapped_column(Text, nullable=False)
    district: Mapped[str | None] = mapped_column(String(128))
    provider: Mapped[str | None] = mapped_column(String(128))
    country: Mapped[str | None] = mapped_column(String(8))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    point: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    available_pollutants: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    first_measurement: Mapped[str | None] = mapped_column(String(64))
    last_measurement: Mapped[str | None] = mapped_column(String(64))
    hourly_data_available: Mapped[str | None] = mapped_column(String(128))
    data_completeness: Mapped[float | None] = mapped_column(Float)
    missing_value_percentage: Mapped[float | None] = mapped_column(Float)
    selected_for_training: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    sensor_metadata_status: Mapped[str | None] = mapped_column(String(64))
    sensor_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


Index("ix_stations_point_gist", Station.point, postgresql_using="gist")


class StateBoundary(Base):
    __tablename__ = "state_boundaries"

    state_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    source_url: Mapped[str | None] = mapped_column(Text)
    geometry: Mapped[Any] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


Index("ix_state_boundaries_geometry_gist", StateBoundary.geometry, postgresql_using="gist")


class StationGeographyCheck(Base):
    __tablename__ = "station_geography_checks"

    station_id: Mapped[str] = mapped_column(ForeignKey("stations.station_id", ondelete="CASCADE"), primary_key=True)
    within_bihar: Mapped[bool | None] = mapped_column(Boolean)
    matched_state: Mapped[str | None] = mapped_column(String(128))
    duplicate_coordinate_group: Mapped[str | None] = mapped_column(String(128))
    boundary_layer: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validation_error: Mapped[str | None] = mapped_column(Text)


class ObservationCandidate(Base):
    """Audited PM/weather candidate rows, retained with source provenance."""

    __tablename__ = "observation_candidates"
    __table_args__ = (
        Index("ix_observation_candidates_pollutant_time", "pollutant", "timestamp_utc"),
    )

    station_id: Mapped[str] = mapped_column(ForeignKey("stations.station_id"), primary_key=True)
    pollutant: Mapped[str] = mapped_column(String(32), primary_key=True)
    timestamp_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    source: Mapped[str] = mapped_column(String(128), primary_key=True)
    station_name: Mapped[str] = mapped_column(Text, nullable=False)
    station_role: Mapped[str] = mapped_column(String(32), nullable=False)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timestamp_ist: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    value_ug_m3: Mapped[float] = mapped_column(Float, nullable=False)
    source_station_id: Mapped[str | None] = mapped_column(String(128))
    source_unit: Mapped[str | None] = mapped_column(String(64))
    source_sample_count: Mapped[int | None] = mapped_column(Integer)
    source_coverage_percent: Mapped[float | None] = mapped_column(Float)
    source_period_start: Mapped[str | None] = mapped_column(String(64))
    t2m: Mapped[float | None] = mapped_column(Float)
    rh2m: Mapped[float | None] = mapped_column(Float)
    ws10m: Mapped[float | None] = mapped_column(Float)
    prectotcorr: Mapped[float | None] = mapped_column(Float)
    t2m_time_coverage_fraction: Mapped[float | None] = mapped_column(Float)
    rh2m_time_coverage_fraction: Mapped[float | None] = mapped_column(Float)
    ws10m_time_coverage_fraction: Mapped[float | None] = mapped_column(Float)
    prectotcorr_time_coverage_fraction: Mapped[float | None] = mapped_column(Float)
    source_dataset: Mapped[str] = mapped_column(String(128), nullable=False)


class ModelRelease(Base):
    __tablename__ = "model_releases"

    model_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    artifact_uri: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    evaluation_protocol: Mapped[str | None] = mapped_column(Text)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ForecastRun(Base):
    __tablename__ = "forecast_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_version: Mapped[str] = mapped_column(ForeignKey("model_releases.model_version"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    input_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, nullable=False, default=dict)


class ForecastValue(Base):
    __tablename__ = "forecast_values"
    __table_args__ = (
        UniqueConstraint("run_id", "station_id", "pollutant", "valid_time", name="uq_forecast_value_key"),
        Index("ix_forecast_values_station_valid_time", "station_id", "valid_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("forecast_runs.run_id", ondelete="CASCADE"), nullable=False)
    station_id: Mapped[str] = mapped_column(ForeignKey("stations.station_id"), nullable=False)
    pollutant: Mapped[str] = mapped_column(String(32), nullable=False)
    valid_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lead_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    lower_bound: Mapped[float | None] = mapped_column(Float)
    upper_bound: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
