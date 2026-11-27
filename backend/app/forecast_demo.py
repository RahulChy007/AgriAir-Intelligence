"""Generate an explicitly historical replay from a trained GRU checkpoint."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WINDOWS_PATH = PROJECT_ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
ARTIFACT_DIR = PROJECT_ROOT / "model_artifacts" / "sequence_models_00Z"


def _torch_components() -> tuple[Any, Any, Any]:
    try:
        import numpy as np
        import torch
        from torch import nn
    except ImportError as exc:  # pragma: no cover - depends on optional ML install
        raise RuntimeError("Install requirements-ml.txt to run the archived forecast demo") from exc

    class ForecastNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.encoder = nn.GRU(1, 32, batch_first=True)
            self.station_embedding = nn.Embedding(3, 8)
            self.pollutant_embedding = nn.Embedding(2, 4)
            self.decoder = nn.GRU(18, 32, batch_first=True)
            self.head = nn.Linear(32, 1)

        def forward(self, pm_history: Any, future_weather: Any, station: Any, pollutant: Any) -> Any:
            _, state = self.encoder(pm_history.unsqueeze(-1))
            identity = torch.cat((self.station_embedding(station), self.pollutant_embedding(pollutant)), dim=-1)
            identity = identity.unsqueeze(1).expand(-1, 24, -1)
            decoded, _ = self.decoder(torch.cat((future_weather, identity), dim=-1), state)
            return self.head(decoded).squeeze(-1)

    return np, torch, ForecastNet


@lru_cache(maxsize=1)
def _load_model() -> tuple[Any, Any, Any, dict[str, Any]]:
    np, torch, model_type = _torch_components()
    preprocessing_path = ARTIFACT_DIR / "preprocessing.json"
    checkpoint_path = ARTIFACT_DIR / "gru.pt"
    if not preprocessing_path.is_file() or not checkpoint_path.is_file():
        raise FileNotFoundError("GRU demo artifacts are missing; train the sequence model first")
    preprocessing = json.loads(preprocessing_path.read_text(encoding="utf-8"))
    model = model_type()
    state = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    model.eval()
    return np, torch, model, preprocessing


def generate_archived_replay(station_id: str, pollutant: str) -> dict[str, Any]:
    """Predict from the latest archived example, explicitly labeled as replay."""
    if not WINDOWS_PATH.is_file():
        raise FileNotFoundError("Archived forecast windows are missing")
    np, torch, model, prep = _load_model()
    station_id, pollutant = str(station_id), pollutant.upper()
    if station_id not in prep["station_ids"] or pollutant not in prep["pollutants"]:
        raise ValueError("The demo GRU supports stations 7494, 10599, 10823 and PM10/PM2.5")

    with WINDOWS_PATH.open(newline="", encoding="utf-8") as handle:
        matches = [row for row in csv.DictReader(handle) if row["station_id"] == station_id and row["pollutant"].upper() == pollutant]
    if not matches:
        raise LookupError("No archived forecast window exists for this station and pollutant")
    row = max(matches, key=lambda item: item["issue_time_utc"])

    history = np.asarray([[float(row[f"pm_input_lag_{lag:02d}_ug_m3"]) for lag in range(72, 0, -1)]], dtype=np.float32)
    raw_names = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")
    weather = np.asarray([[[float(row[f"{name}_lead_{lead:02d}"]) for name in raw_names] for lead in range(1, 25)]], dtype=np.float32)
    direction = np.deg2rad(weather[:, :, 3])
    weather = np.concatenate((weather[:, :, :3], np.sin(direction)[:, :, None], np.cos(direction)[:, :, None], weather[:, :, 4:5]), axis=2)
    pm_mean, pm_std = float(prep["pm_mean"]), float(prep["pm_std"])
    weather_mean = np.asarray(prep["weather_mean"], dtype=np.float32).reshape(1, 1, -1)
    weather_std = np.asarray(prep["weather_std"], dtype=np.float32).reshape(1, 1, -1)
    station_idx = prep["station_ids"].index(station_id)
    pollutant_idx = prep["pollutants"].index(pollutant)
    with torch.no_grad():
        prediction = model(
            torch.from_numpy((history - pm_mean) / pm_std),
            torch.from_numpy((weather - weather_mean) / weather_std),
            torch.tensor([station_idx]), torch.tensor([pollutant_idx]),
        ).numpy()[0]
    prediction = np.maximum(prediction * pm_std + pm_mean, 0.0)
    issue = datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00"))
    return {
        "mode": "archived_replay",
        "model": "GRU (seed 42)",
        "station_id": station_id,
        "station_name": row["station_name"],
        "pollutant": pollutant,
        "issue_time_utc": row["issue_time_utc"],
        "pm_source": row["pm_source"],
        "source_consistent_window": row["source_consistent_96h"] == "1",
        "note": "Historical replay using an archived 00Z weather run. This is a research demonstration, not a current forecast or validated operational service.",
        "points": [
            {"lead_hour": lead, "valid_time_utc": (issue + timedelta(hours=lead)).isoformat().replace("+00:00", "Z"), "prediction_ug_m3": round(float(value), 2)}
            for lead, value in enumerate(prediction, start=1)
        ],
    }
