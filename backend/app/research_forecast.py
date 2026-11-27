"""Research-only GRU inference for prospectively logged, run-aligned inputs."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from backend.app.forecast_demo import _load_model

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GRU_ARTIFACT = PROJECT_ROOT / "model_artifacts" / "sequence_models_00Z" / "gru.pt"


def model_artifact_sha256() -> str:
    digest = hashlib.sha256()
    with GRU_ARTIFACT.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def predict_research_window(
    station_id: str,
    pollutant: str,
    issue_time: datetime,
    pm_history: list[float],
    weather: list[dict[str, float]],
) -> list[dict[str, Any]]:
    """Return archived GRU and seasonal-naive values for exactly aligned inputs."""
    if len(pm_history) != 72 or len(weather) != 24:
        raise ValueError("Research inference requires 72 PM hours and 24 aligned weather hours")
    np, torch, model, prep = _load_model()
    station_id, pollutant = str(station_id), pollutant.upper()
    if station_id not in prep["station_ids"] or pollutant not in prep["pollutants"]:
        raise ValueError("The GRU supports stations 7494, 10599, 10823 and PM10/PM2.5")

    raw_weather_names = (
        "temperature_2m", "relative_humidity_2m", "wind_speed_10m",
        "wind_direction_10m", "precipitation",
    )
    weather_array = np.asarray(
        [[float(row[name]) for name in raw_weather_names] for row in weather],
        dtype=np.float32,
    )[None, :, :]
    direction = np.deg2rad(weather_array[:, :, 3])
    weather_array = np.concatenate((
        weather_array[:, :, :3], np.sin(direction)[:, :, None],
        np.cos(direction)[:, :, None], weather_array[:, :, 4:5],
    ), axis=2)
    history = np.asarray([pm_history], dtype=np.float32)
    pm_mean, pm_std = float(prep["pm_mean"]), float(prep["pm_std"])
    weather_mean = np.asarray(prep["weather_mean"], dtype=np.float32).reshape(1, 1, -1)
    weather_std = np.asarray(prep["weather_std"], dtype=np.float32).reshape(1, 1, -1)
    station_index = prep["station_ids"].index(station_id)
    pollutant_index = prep["pollutants"].index(pollutant)
    with torch.no_grad():
        normalized = model(
            torch.from_numpy((history - pm_mean) / pm_std),
            torch.from_numpy((weather_array - weather_mean) / weather_std),
            torch.tensor([station_index]), torch.tensor([pollutant_index]),
        ).numpy()[0]
    predictions = np.maximum(normalized * pm_std + pm_mean, 0.0)

    rows = []
    for lead, value in enumerate(predictions, start=1):
        # Match the baseline construction used in the training evaluation.
        seasonal_lag = 24 - lead if lead < 24 else 24
        rows.append({
            "lead_hour": lead,
            "valid_time_utc": (issue_time + timedelta(hours=lead)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "gru_prediction_ug_m3": round(float(value), 3),
            "seasonal_naive_ug_m3": round(float(pm_history[72 - seasonal_lag]), 3),
        })
    return rows
