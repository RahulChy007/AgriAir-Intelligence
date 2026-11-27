"""Read-only API over verified AgriAir project artifacts."""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from backend.db import repository as db_repository
from backend.app.forecast_demo import generate_archived_replay
from backend.app.farm_advisor import (
    AdvisorConfigurationError,
    AdvisorProviderError,
    advisor_enabled,
    advisor_model,
    advisor_provider,
    generate_advice,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INVENTORY = PROJECT_ROOT / "datasets" / "intermediate" / "station_inventory.csv"
GEOGRAPHIC_VALIDATION = PROJECT_ROOT / "datasets" / "intermediate" / "geographic_validation.csv"
BIHAR_BOUNDARY = PROJECT_ROOT / "datasets" / "intermediate" / "bihar_boundary.geojson"


def inventory_path() -> Path:
    configured = os.getenv("AGRIAIR_STATION_INVENTORY")
    if not configured:
        return DEFAULT_INVENTORY
    path = Path(configured).expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


def split_values(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.replace(";", ",").split(",") if item.strip()]


def optional_float(value: str | None) -> float | None:
    if not value or not value.strip():
        return None
    try:
        return float(value)
    except ValueError:
        return None


class Station(BaseModel):
    station_id: str
    station_name: str
    district: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    provider: str | None = None
    country: str | None = None
    available_pollutants: list[str]
    first_measurement: str | None = None
    last_measurement: str | None = None
    hourly_data_available: str | None = None
    data_completeness: float | None = None
    missing_value_percentage: float | None = None
    selected_for_training: str | None = None
    remarks: str | None = None
    sensor_metadata_status: str | None = None
    geography_status: Literal["inside_bihar", "outside_bihar", "unknown"] = "unknown"
    boundary_matched_state: str | None = None
    geography_checked_at: str | None = None


class DataStatus(BaseModel):
    inventory_available: bool
    inventory_station_count: int | None
    bihar_boundary_available: bool
    geographic_validation_available: bool
    stations_inside_bihar: int | None
    stations_outside_bihar: int | None
    stations_with_unknown_geography: int | None
    forecast_windows_available: bool
    forecast_artifact_available: bool
    forecast_service_ready: bool
    note: str


class ObservationCandidate(BaseModel):
    station_id: str
    station_name: str
    station_role: str
    pollutant: str
    timestamp_utc: datetime
    period_end: datetime | None = None
    timestamp_ist: datetime | None = None
    value_ug_m3: float
    source: str
    source_station_id: str | None = None
    source_unit: str | None = None
    source_sample_count: int | None = None
    source_coverage_percent: float | None = None
    source_period_start: str | None = None
    t2m: float | None = None
    rh2m: float | None = None
    ws10m: float | None = None
    prectotcorr: float | None = None
    t2m_time_coverage_fraction: float | None = None
    rh2m_time_coverage_fraction: float | None = None
    ws10m_time_coverage_fraction: float | None = None
    prectotcorr_time_coverage_fraction: float | None = None
    source_dataset: str


class ObservationCandidatePage(BaseModel):
    total: int
    limit: int
    offset: int
    note: str
    items: list[ObservationCandidate]


class FarmAdvisorRequest(BaseModel):
    station_id: str = Field(min_length=1, max_length=64)
    pollutant: Literal["PM10", "PM2.5"]
    crop: Literal["Rice", "Wheat", "Maize", "Pulses", "Vegetables", "Other crop"]
    crop_stage: Literal["Early growth", "Flowering", "Grain or fruit development", "Ripening", "After harvest", "Not sure"]
    planned_activity: Literal["General crop check", "Spraying", "Irrigation", "Residue handling", "Other"]
    question: str = Field(default="", max_length=600)
    language: Literal["English", "Hindi"] = "English"


app = FastAPI(
    title="AgriAir API",
    description=(
        "Read-only project API. Station data is sourced from PostgreSQL when DATABASE_URL is configured, "
        "otherwise from the local audited inventory. "
        "Forecast delivery remains disabled until a versioned inference artifact is registered."
    ),
    version="0.1.0",
)


def database_configured() -> bool:
    return bool(os.getenv("DATABASE_URL", "").strip())


def database_unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail="Configured database is unavailable or its schema is not ready")


def read_inventory() -> list[Station]:
    if database_configured():
        try:
            return [Station.model_validate(row) for row in db_repository.read_stations()]
        except SQLAlchemyError as exc:
            raise database_unavailable(exc) from exc
    path = inventory_path()
    if not path.is_file():
        raise HTTPException(
            status_code=503,
            detail=f"Station inventory is unavailable at configured path: {path}",
        )
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        raise HTTPException(status_code=503, detail="Station inventory could not be read") from exc
    stations = []
    geography_index = read_geography_validation()
    for row in rows:
        station_id = (row.get("station_id") or "").strip()
        station_name = (row.get("station_name") or "").strip()
        if not station_id or not station_name:
            continue
        geography = geography_index.get(station_id, {})
        boundary_result = geography.get("within_bihar", "unknown").casefold()
        geography_status = {
            "true": "inside_bihar",
            "false": "outside_bihar",
        }.get(boundary_result, "unknown")
        stations.append(Station(
            station_id=station_id,
            station_name=station_name,
            district=(row.get("district") or "").strip() or None,
            latitude=optional_float(row.get("latitude")),
            longitude=optional_float(row.get("longitude")),
            provider=(row.get("provider") or "").strip() or None,
            country=(row.get("country") or "").strip() or None,
            available_pollutants=split_values(row.get("available_pollutants")),
            first_measurement=(row.get("first_measurement") or "").strip() or None,
            last_measurement=(row.get("last_measurement") or "").strip() or None,
            hourly_data_available=(row.get("hourly_data_available") or "").strip() or None,
            data_completeness=optional_float(row.get("data_completeness")),
            missing_value_percentage=optional_float(row.get("missing_value_percentage")),
            selected_for_training=(row.get("selected_for_training") or "").strip() or None,
            remarks=(row.get("remarks") or "").strip() or None,
            sensor_metadata_status=(row.get("sensor_metadata_status") or "").strip() or None,
            geography_status=geography_status,
            boundary_matched_state=(geography.get("matched_state") or "").strip() or None,
            geography_checked_at=(geography.get("checked_at_utc") or "").strip() or None,
        ))
    return stations


def read_geography_validation() -> dict[str, dict[str, str]]:
    if not GEOGRAPHIC_VALIDATION.is_file():
        return {}
    try:
        with GEOGRAPHIC_VALIDATION.open(newline="", encoding="utf-8-sig") as handle:
            return {
                (row.get("station_id") or "").strip(): row
                for row in csv.DictReader(handle)
                if (row.get("station_id") or "").strip()
            }
    except (OSError, csv.Error):
        return {}


def read_bihar_boundary() -> dict[str, Any]:
    if database_configured():
        try:
            return db_repository.read_boundary()
        except LookupError as exc:
            raise HTTPException(status_code=503, detail="Bihar boundary is not present in the database") from exc
        except SQLAlchemyError as exc:
            raise database_unavailable(exc) from exc
    if not BIHAR_BOUNDARY.is_file():
        raise HTTPException(status_code=503, detail="Bihar boundary GeoJSON has not been generated")
    try:
        with BIHAR_BOUNDARY.open(encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="Bihar boundary GeoJSON could not be read") from exc
    if payload.get("type") != "FeatureCollection" or not payload.get("features"):
        raise HTTPException(status_code=503, detail="Bihar boundary artifact is invalid")
    return payload


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agriair-api"}


@app.get("/api/v1/data/status", response_model=DataStatus)
def data_status() -> DataStatus:
    if database_configured():
        try:
            summary = db_repository.read_data_summary()
        except SQLAlchemyError as exc:
            raise database_unavailable(exc) from exc
        inventory_available = summary["station_count"] > 0
        count = summary["station_count"]
        boundary_available = summary["boundary_count"] > 0
        geography_available = summary["geography_count"] > 0
        inside_count = summary["inside_count"]
        outside_count = summary["outside_count"]
        unknown_count = summary["unknown_count"]
    else:
        path = inventory_path()
        inventory_available = path.is_file()
        count = len(read_inventory()) if inventory_available else None
        geography_rows = read_geography_validation()
        memberships = [row.get("within_bihar", "unknown").strip().casefold() for row in geography_rows.values()]
        boundary_available = BIHAR_BOUNDARY.is_file()
        geography_available = GEOGRAPHIC_VALIDATION.is_file()
        inside_count = sum(value == "true" for value in memberships) if geography_rows else None
        outside_count = sum(value == "false" for value in memberships) if geography_rows else None
        unknown_count = sum(value not in {"true", "false"} for value in memberships) if geography_rows else None
    windows = PROJECT_ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
    # There is intentionally no implicit model discovery: only a separately
    # registered and versioned inference artifact can make forecasts available.
    registered_model = os.getenv("AGRIAIR_FORECAST_ARTIFACT")
    model_available = bool(registered_model and Path(registered_model).expanduser().is_file())
    return DataStatus(
        inventory_available=inventory_available,
        inventory_station_count=count,
        bihar_boundary_available=boundary_available,
        geographic_validation_available=geography_available,
        stations_inside_bihar=inside_count,
        stations_outside_bihar=outside_count,
        stations_with_unknown_geography=unknown_count,
        forecast_windows_available=windows.is_file(),
        forecast_artifact_available=model_available,
        forecast_service_ready=False,
        note="Live forecast serving is disabled: the current GRU has not cleared the evaluation gate. The refresh job stages current inputs for review only.",
    )


@app.get("/api/v1/geography/bihar-boundary")
def bihar_boundary() -> dict[str, Any]:
    return read_bihar_boundary()


@app.get("/api/v1/stations", response_model=list[Station])
def list_stations(
    district: Annotated[str | None, Query(min_length=1)] = None,
    pollutant: Annotated[str | None, Query(min_length=1)] = None,
    selected_only: bool = False,
) -> list[Station]:
    stations = read_inventory()
    if district:
        stations = [station for station in stations if (station.district or "").casefold() == district.casefold()]
    if pollutant:
        stations = [
            station for station in stations
            if pollutant.casefold() in {item.casefold() for item in station.available_pollutants}
        ]
    if selected_only:
        stations = [
            station for station in stations
            if (station.selected_for_training or "").strip().casefold() in {"yes", "true", "selected"}
        ]
    return stations


@app.get("/api/v1/forecasts")
def forecasts_unavailable() -> None:
    raise HTTPException(
        status_code=503,
        detail="No validated forecast inference service is registered. No forecast values are being served.",
    )


@app.get("/api/v1/forecasts/demo")
def forecast_demo(
    station_id: Annotated[str, Query(min_length=1, max_length=32)] = "7494",
    pollutant: Annotated[str, Query(min_length=1, max_length=16)] = "PM10",
) -> dict[str, Any]:
    """Historical model replay for demonstration; never presented as live forecast."""
    try:
        return generate_archived_replay(station_id, pollutant)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/advisor/status")
def farm_advisor_status() -> dict[str, Any]:
    return {
        "enabled": advisor_enabled(),
        "provider": advisor_provider() if advisor_enabled() else None,
        "model": advisor_model() if advisor_enabled() else None,
        "data_mode": "historical station observations and archived forecast replay",
    }


@app.post("/api/v1/advisor/insights")
def farm_advisor_insights(request: FarmAdvisorRequest) -> dict[str, Any]:
    """Generate a one-shot, source-grounded research advisory for a selected monitor."""
    if not advisor_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI adviser is not configured. Add the provider API key to the backend environment, then restart the API.",
        )
    if not database_configured():
        raise HTTPException(status_code=503, detail="The adviser needs the observation database to be configured.")

    station = next((
        item for item in read_inventory()
        if item.station_id == request.station_id and item.geography_status == "inside_bihar"
    ), None)
    if station is None:
        raise HTTPException(status_code=404, detail="Choose a monitoring station inside Bihar.")

    end_time = datetime.now(timezone.utc)
    observation_window_end = end_time
    start_time = end_time - timedelta(days=30)
    using_latest_available_window = False
    try:
        observations, total = db_repository.read_observation_candidates(
            station_id=request.station_id,
            pollutant=request.pollutant,
            from_time=start_time,
            to_time=end_time,
            limit=2000,
            offset=0,
        )
        if not observations:
            # The project archive is finite. Reuse its latest known window as
            # historical context, while explicitly marking that it is stale.
            _, archive_total = db_repository.read_observation_candidates(
                station_id=request.station_id,
                pollutant=request.pollutant,
                from_time=None,
                to_time=end_time,
                limit=1,
                offset=0,
            )
            if archive_total:
                latest_rows, _ = db_repository.read_observation_candidates(
                    station_id=request.station_id,
                    pollutant=request.pollutant,
                    from_time=None,
                    to_time=end_time,
                    limit=1,
                    offset=archive_total - 1,
                )
                latest_archived_time = latest_rows[0]["timestamp_utc"]
                observation_window_end = latest_archived_time
                start_time = latest_archived_time - timedelta(days=30)
                observations, total = db_repository.read_observation_candidates(
                    station_id=request.station_id,
                    pollutant=request.pollutant,
                    from_time=start_time,
                    to_time=latest_archived_time,
                    limit=2000,
                    offset=0,
                )
                using_latest_available_window = True
    except SQLAlchemyError as exc:
        raise database_unavailable(exc) from exc
    if not observations:
        raise HTTPException(
            status_code=422,
            detail="There are no candidate readings for this station and pollutant in the last 30 days.",
        )

    by_source: dict[str, list[dict[str, Any]]] = {}
    for row in observations:
        by_source.setdefault(row["source"], []).append(row)
    source, rows = max(
        by_source.items(),
        key=lambda item: (max(row["timestamp_utc"] for row in item[1]), len(item[1])),
    )
    daily: dict[str, list[float]] = {}
    for row in rows:
        day = row["timestamp_utc"].astimezone(timezone.utc).date().isoformat()
        daily.setdefault(day, []).append(float(row["value_ug_m3"]))
    daily_summary = [
        {"date_utc": day, "mean_ug_m3": round(sum(values) / len(values), 2), "record_count": len(values)}
        for day, values in sorted(daily.items())[-14:]
    ]
    recent_rows = sorted(rows, key=lambda row: row["timestamp_utc"], reverse=True)[:12]
    latest = max(row["timestamp_utc"] for row in rows)
    coverage_values = [
        float(row["source_coverage_percent"])
        for row in rows if row.get("source_coverage_percent") is not None
    ]

    archived_forecast: dict[str, Any] | None = None
    forecast_note = "No archived replay is registered for this station and pollutant."
    try:
        replay = generate_archived_replay(request.station_id, request.pollutant)
        archived_forecast = {
            "mode": replay["mode"],
            "model": replay["model"],
            "issue_time_utc": replay["issue_time_utc"],
            "source": replay["pm_source"],
            "source_consistent_window": replay["source_consistent_window"],
            "points": replay["points"],
            "note": replay["note"],
        }
        forecast_note = replay["note"]
    except (ValueError, LookupError, FileNotFoundError, RuntimeError):
        pass

    context = {
        "location": {"station_name": station.station_name, "station_id": station.station_id, "district": station.district},
        "data_window_utc": {"from": start_time.isoformat(), "to": observation_window_end.isoformat()},
        "observation": {
            "kind": "historical candidate station observations; not farm measurements",
            "using_latest_available_archive_window_not_current": using_latest_available_window,
            "pollutant": request.pollutant,
            "unit": "µg/m³",
            "source": source,
            "records_in_window": len(rows),
            "matching_records_all_sources": total,
            "latest_timestamp_utc": latest.isoformat(),
            "latest_timestamp_ist": max(
                (row.get("timestamp_ist") for row in rows if row.get("timestamp_ist") is not None),
                default=None,
            ).isoformat() if any(row.get("timestamp_ist") is not None for row in rows) else None,
            "source_coverage_percent_min_max": [round(min(coverage_values), 1), round(max(coverage_values), 1)] if coverage_values else None,
            "daily_means_last_14_days_with_data": daily_summary,
            "most_recent_records": [
                {"timestamp_utc": row["timestamp_utc"].isoformat(), "value_ug_m3": round(float(row["value_ug_m3"]), 2)}
                for row in recent_rows
            ],
        },
        "forecast": archived_forecast,
        "forecast_note": forecast_note,
        "farmer_context": {
            "crop": request.crop,
            "crop_stage": request.crop_stage,
            "planned_activity": request.planned_activity,
            "question": request.question.strip(),
            "language": request.language,
        },
        "allowed_reference_notes": [
            {"id": source_id, **item} for source_id, item in (
                ("icar_farmers_corner", {"title": "ICAR Farmers Corner and Kisan Sarathi", "note": "ICAR directs farmers to Kisan Sarathi for personalized advice from agricultural experts and KVKs."}),
                ("icar_bihar_kvks", {"title": "ICAR Bihar KVK directory", "note": "ICAR maintains a directory of Bihar Krishi Vigyan Kendras for local agricultural advice."}),
                ("icar_crop_residue", {"title": "ICAR crop residue management guide", "note": "ICAR describes pollution and soil nutrient losses associated with burning crop residues and discusses residue management alternatives."}),
            )
        ],
    }
    try:
        return generate_advice(context)
    except AdvisorConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AdvisorProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.get("/api/v1/observation-candidates", response_model=ObservationCandidatePage)
def observation_candidates(
    station_id: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    pollutant: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    from_time: Annotated[datetime | None, Query(alias="from")] = None,
    to_time: Annotated[datetime | None, Query(alias="to")] = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ObservationCandidatePage:
    if not database_configured():
        raise HTTPException(status_code=503, detail="Observation candidate history requires DATABASE_URL")
    if from_time and from_time.utcoffset() is None or to_time and to_time.utcoffset() is None:
        raise HTTPException(status_code=422, detail="from and to timestamps must include a UTC offset")
    if from_time and to_time and from_time > to_time:
        raise HTTPException(status_code=422, detail="from must be earlier than or equal to to")
    try:
        rows, total = db_repository.read_observation_candidates(
            station_id=station_id,
            pollutant=pollutant,
            from_time=from_time,
            to_time=to_time,
            limit=limit,
            offset=offset,
        )
    except SQLAlchemyError as exc:
        raise database_unavailable(exc) from exc
    return ObservationCandidatePage(
        total=total,
        limit=limit,
        offset=offset,
        note=("Research candidate observations with source provenance. They are not farm-level measurements "
              "and are not validated forecast output."),
        items=rows,
    )
