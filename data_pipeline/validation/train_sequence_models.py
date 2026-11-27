"""Train compact pooled sequence models on the audited 72h -> 24h windows."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
OUT_DIR = ROOT / "datasets" / "intermediate"
CORE_STATIONS = {"7494", "10599", "10823"}
MODEL_NAMES = ("lstm", "gru", "cnn_lstm")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-file", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--patience", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    if args.epochs <= 0 or args.patience <= 0 or args.batch_size <= 0:
        raise ValueError("epochs, patience, and batch size must be positive")
    if not args.windows_file.exists():
        raise FileNotFoundError(f"Forecast windows are missing: {args.windows_file}")
    run_suffix = f"00Z_seed{args.seed}"
    artifact_dir = ROOT / "model_artifacts" / f"sequence_models_{run_suffix}"
    try:
        import numpy as np
        import torch
        from torch import nn
        from torch.utils.data import DataLoader, TensorDataset
    except ImportError as exc:
        raise RuntimeError("Install ML dependencies with `python -m pip install -r requirements-ml.txt`") from exc

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    with args.windows_file.open(newline="", encoding="utf-8") as handle:
        all_examples = list(csv.DictReader(handle))
    examples = [row for row in all_examples if row["station_id"] in CORE_STATIONS]
    if not examples:
        raise ValueError("No examples for the three core stations")

    def issue_date(row: dict[str, str]) -> date:
        return datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()

    train_rows = [row for row in examples if issue_date(row).year == 2024]
    val_rows = [row for row in examples if issue_date(row).year == 2025]
    test_rows = [row for row in examples if issue_date(row).year == 2026]
    if not train_rows or not val_rows or not test_rows:
        raise ValueError(f"Expected nonempty 2024/2025/2026 splits; got {len(train_rows)}/{len(val_rows)}/{len(test_rows)}")

    station_ids = sorted(CORE_STATIONS)
    pollutant_ids = sorted({row["pollutant"] for row in examples})
    station_index = {station: index for index, station in enumerate(station_ids)}
    pollutant_index = {pollutant: index for index, pollutant in enumerate(pollutant_ids)}
    pm_input_fields = [f"pm_input_lag_{lag:02d}_ug_m3" for lag in range(72, 0, -1)]
    pm_target_fields = [f"pm_target_lead_{lead:02d}_ug_m3" for lead in range(1, 25)]
    raw_weather_names = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")
    weather_names = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_sin", "wind_direction_cos", "precipitation")

    def matrices(rows: list[dict[str, str]]) -> tuple[Any, Any, Any, Any, Any]:
        pm_x = np.asarray([[float(row[field]) for field in pm_input_fields] for row in rows], dtype=np.float32)
        weather_rows = np.asarray([
            [[float(row[f"{name}_lead_{lead:02d}"]) for name in raw_weather_names] for lead in range(1, 25)]
            for row in rows
        ], dtype=np.float32)
        direction = np.deg2rad(weather_rows[:, :, 3])
        weather_x = np.concatenate([
            weather_rows[:, :, :3], np.sin(direction)[:, :, None],
            np.cos(direction)[:, :, None], weather_rows[:, :, 4:5],
        ], axis=2)
        pm_y = np.asarray([[float(row[field]) for field in pm_target_fields] for row in rows], dtype=np.float32)
        station = np.asarray([station_index[row["station_id"]] for row in rows], dtype=np.int64)
        pollutant = np.asarray([pollutant_index[row["pollutant"]] for row in rows], dtype=np.int64)
        return pm_x, weather_x, pm_y, station, pollutant

    x_train_raw, w_train_raw, y_train_raw, s_train, p_train = matrices(train_rows)
    x_val_raw, w_val_raw, y_val_raw, s_val, p_val = matrices(val_rows)
    x_test_raw, w_test_raw, y_test_raw, s_test, p_test = matrices(test_rows)
    pm_scale_values = np.concatenate([x_train_raw.reshape(-1), y_train_raw.reshape(-1)])
    pm_mean, pm_std = float(pm_scale_values.mean()), float(pm_scale_values.std())
    weather_scale_values = w_train_raw.reshape(-1, len(weather_names))
    weather_mean = weather_scale_values.mean(axis=0)
    weather_std = weather_scale_values.std(axis=0)
    pm_std = pm_std if pm_std > 1e-6 else 1.0
    weather_std = np.where(weather_std > 1e-6, weather_std, 1.0)

    def normalized(values: tuple[Any, Any, Any, Any, Any]) -> tuple[Any, ...]:
        pm_x, weather_x, pm_y, station, pollutant = values
        return (
            (pm_x - pm_mean) / pm_std,
            (weather_x - weather_mean.reshape(1, 1, -1)) / weather_std.reshape(1, 1, -1),
            (pm_y - pm_mean) / pm_std,
            station,
            pollutant,
        )

    train_arrays = normalized((x_train_raw, w_train_raw, y_train_raw, s_train, p_train))
    val_arrays = normalized((x_val_raw, w_val_raw, y_val_raw, s_val, p_val))
    test_arrays = normalized((x_test_raw, w_test_raw, y_test_raw, s_test, p_test))

    class ForecastNet(nn.Module):
        def __init__(self, architecture: str, hidden_size: int = 32) -> None:
            super().__init__()
            self.architecture = architecture
            if architecture == "cnn_lstm":
                self.conv = nn.Sequential(
                    nn.Conv1d(1, 16, kernel_size=3, padding=1), nn.GELU(),
                    nn.Conv1d(16, 16, kernel_size=3, padding=1), nn.GELU(),
                )
                encoder_size = 16
                self.encoder = nn.LSTM(encoder_size, hidden_size, batch_first=True)
            else:
                self.conv = None
                self.encoder = (nn.LSTM if architecture == "lstm" else nn.GRU)(1, hidden_size, batch_first=True)
            self.station_embedding = nn.Embedding(len(station_ids), 8)
            self.pollutant_embedding = nn.Embedding(len(pollutant_ids), 4)
            decoder_type = nn.GRU if architecture == "gru" else nn.LSTM
            self.decoder = decoder_type(6 + 8 + 4, hidden_size, batch_first=True)
            self.head = nn.Linear(hidden_size, 1)

        def forward(self, pm_history: Any, future_weather: Any, station: Any, pollutant: Any) -> Any:
            encoded_input = pm_history.unsqueeze(-1)
            if self.conv is not None:
                encoded_input = self.conv(encoded_input.transpose(1, 2)).transpose(1, 2)
            encoded, state = self.encoder(encoded_input)
            station_code = self.station_embedding(station)
            pollutant_code = self.pollutant_embedding(pollutant)
            identity = torch.cat([station_code, pollutant_code], dim=-1).unsqueeze(1).expand(-1, 24, -1)
            decoder_input = torch.cat([future_weather, identity], dim=-1)
            decoded, _ = self.decoder(decoder_input, state)
            return self.head(decoded).squeeze(-1)

    def loader(arrays: tuple[Any, ...], batch_size: int, shuffle: bool) -> Any:
        tensors = [torch.from_numpy(array) for array in arrays]
        return DataLoader(TensorDataset(*tensors), batch_size=batch_size, shuffle=shuffle)

    train_loader = loader(train_arrays, args.batch_size, True)
    val_loader = loader(val_arrays, args.batch_size, False)
    test_loader = loader(test_arrays, args.batch_size, False)

    def score(model: Any, batches: Any) -> tuple[float, Any, Any]:
        model.eval()
        loss_sum, count = 0.0, 0
        preds, actuals = [], []
        with torch.no_grad():
            for pm_x, weather_x, pm_y, station, pollutant in batches:
                pm_x, weather_x = pm_x.to(device), weather_x.to(device)
                pm_y = pm_y.to(device)
                station, pollutant = station.to(device), pollutant.to(device)
                prediction = model(pm_x, weather_x, station, pollutant)
                loss_sum += float(nn.functional.mse_loss(prediction, pm_y, reduction="sum").item())
                count += pm_y.numel()
                preds.append(prediction.cpu().numpy())
                actuals.append(pm_y.cpu().numpy())
        return loss_sum / max(count, 1), np.concatenate(preds), np.concatenate(actuals)

    artifact_dir.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    history_rows: list[dict[str, Any]] = []
    score_rows: list[dict[str, Any]] = []
    best_checkpoints: dict[str, dict[str, Any]] = {}
    for model_name in MODEL_NAMES:
        torch.manual_seed(args.seed)
        model = ForecastNet(model_name).to(device)
        optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)
        best_loss, best_epoch, stale = float("inf"), 0, 0
        checkpoint = artifact_dir / f"{model_name}.pt"
        for epoch in range(1, args.epochs + 1):
            model.train()
            epoch_loss, points = 0.0, 0
            for pm_x, weather_x, pm_y, station, pollutant in train_loader:
                pm_x, weather_x = pm_x.to(device), weather_x.to(device)
                pm_y = pm_y.to(device)
                station, pollutant = station.to(device), pollutant.to(device)
                optimizer.zero_grad(set_to_none=True)
                prediction = model(pm_x, weather_x, station, pollutant)
                loss = nn.functional.mse_loss(prediction, pm_y)
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
                optimizer.step()
                epoch_loss += float(loss.item()) * pm_y.shape[0]
                points += pm_y.shape[0]
            val_loss, _, _ = score(model, val_loader)
            history_rows.append({
                "model": model_name, "epoch": epoch,
                "train_mse_normalized": round(epoch_loss / max(points, 1), 6),
                "validation_mse_normalized": round(val_loss, 6),
            })
            if val_loss < best_loss:
                best_loss, best_epoch, stale = val_loss, epoch, 0
                torch.save(model.state_dict(), checkpoint)
            else:
                stale += 1
                if stale >= args.patience:
                    break
        model.load_state_dict(torch.load(checkpoint, map_location=device, weights_only=True))
        best_checkpoints[model_name] = {
            "best_epoch": best_epoch,
            "best_validation_mse_normalized": round(best_loss, 8),
            "checkpoint": checkpoint.name,
        }
        _, prediction_z, actual_z = score(model, test_loader)
        predictions = np.maximum(prediction_z * pm_std + pm_mean, 0.0)
        actuals = actual_z * pm_std + pm_mean
        test_metadata = test_rows
        for index, row in enumerate(test_metadata):
            issue_day = datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()
            for lead in range(1, 25):
                actual = float(actuals[index, lead - 1])
                prediction = float(predictions[index, lead - 1])
                score_rows.append({
                    "model": model_name, "station_id": row["station_id"], "pollutant": row["pollutant"],
                    "issue_time_utc": row["issue_time_utc"], "test_cycle_period": model_cycle(issue_day),
                    "lead_hour": lead, "actual_ug_m3": actual, "prediction_ug_m3": prediction,
                    "absolute_error_ug_m3": abs(prediction - actual),
                    "squared_error": (prediction - actual) ** 2,
                })
        print(f"{model_name}: best validation epoch {best_epoch}, normalized MSE {best_loss:.5f}")

    write_csv(artifact_dir / "training_history.csv", history_rows)
    score_path = OUT_DIR / f"sequence_model_predictions_{run_suffix}.csv"
    write_csv(score_path, score_rows)
    metric_groups: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in score_rows:
        start = ((int(row["lead_hour"]) - 1) // 6) * 6 + 1
        lead_group = f"lead_{start:02d}_{start + 5:02d}"
        metric_groups[(row["model"], row["station_id"], row["pollutant"], row["test_cycle_period"], lead_group)].append(row)
        metric_groups[(row["model"], row["station_id"], row["pollutant"], row["test_cycle_period"], "all")].append(row)
        metric_groups[(row["model"], row["station_id"], row["pollutant"], "all", lead_group)].append(row)
        metric_groups[(row["model"], row["station_id"], row["pollutant"], "all", "all")].append(row)
    metric_rows = []
    for key, points in sorted(metric_groups.items()):
        errors = [float(row["prediction_ug_m3"]) - float(row["actual_ug_m3"]) for row in points]
        metric_rows.append({
            "model": key[0], "station_id": key[1], "pollutant": key[2], "test_cycle_period": key[3], "lead_group": key[4],
            "n_targets": len(points), "mae_ug_m3": round(mean(abs(error) for error in errors), 4),
            "rmse_ug_m3": round(math.sqrt(mean(error * error for error in errors)), 4),
            "bias_ug_m3": round(mean(errors), 4),
        })
    metrics_path = OUT_DIR / f"sequence_model_metrics_{run_suffix}.csv"
    write_csv(metrics_path, metric_rows)
    scale_path = artifact_dir / "preprocessing.json"
    scale_path.write_text(json.dumps({
        "pm_mean": pm_mean, "pm_std": pm_std,
        "weather_names": weather_names,
        "weather_mean": weather_mean.tolist(), "weather_std": weather_std.tolist(),
        "station_ids": station_ids, "pollutants": pollutant_ids,
        "train_issue_year": 2024, "validation_issue_year": 2025, "test_issue_year": 2026,
        "seed": args.seed, "device": str(device),
    }, indent=2), encoding="utf-8")
    manifest_path = artifact_dir / "experiment_manifest.json"
    manifest_path.write_text(json.dumps({
        "torch_version": torch.__version__,
        "python_version": sys.version.split()[0],
        "device": str(device),
        "architectures": best_checkpoints,
        "training_examples": len(train_rows),
        "validation_examples": len(val_rows),
        "test_examples": len(test_rows),
        "excluded_samastipur_examples": len(all_examples) - len(examples),
        "issue_year_splits": {"train": 2024, "validation": 2025, "test": 2026},
        "seed": args.seed,
        "max_epochs": args.epochs,
        "early_stopping_patience": args.patience,
        "batch_size": args.batch_size,
        "learning_rate": 0.001,
        "weight_decay": 0.0001,
        "gradient_clip_norm": 1.0,
        "pm_output_floor_ug_m3": 0,
    }, indent=2), encoding="utf-8")

    baseline_path = OUT_DIR / "baseline_metrics_00Z.csv"
    baseline_index: dict[tuple[str, str, str, str], dict[str, str]] = {}
    if baseline_path.exists():
        with baseline_path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["split"] == "test" and row["lead_group"] == "all":
                    baseline_index[(row["station_id"], row["pollutant"], row["baseline"], row["test_cycle_period"])] = row
    report_path = OUT_DIR / f"sequence_model_evaluation_{run_suffix}.md"
    lines = [
        "# Pooled sequence-model evaluation", "",
        f"Training examples: {len(train_rows)} across the three core stations; validation examples: {len(val_rows)}; test examples: {len(test_rows)}. Samastipur is excluded because its audited window count is too small for this pooled experiment.",
        "Architectures: LSTM encoder/decoder, GRU encoder/decoder, and a two-layer 1D CNN followed by an LSTM encoder/decoder. The encoder consumes 72 normalized PM inputs; the decoder receives six weather channels from the exact-run 24-hour forecast (wind direction encoded as sine/cosine) plus station and pollutant embeddings. PM and weather scalers are fit on 2024 training examples only. Best checkpoints are selected on 2025 validation loss; 2026 is an exploratory development holdout. Negative PM predictions are floored at zero during scoring.",
        "The 2026 development holdout is a source-shift period (OpenAQ after XKDR in training/validation) and crosses the 2026-05-12 ECMWF model-cycle change. Repeated model/feature comparisons have used this holdout; it is not a pristine confirmatory test set. Scores are exploratory and are compared with persistence and previous-day seasonal naive on the same windows. Daily windows overlap and target hours are correlated.",
        f"Training history, model checkpoints, preprocessing state, and the experiment manifest are under `{artifact_dir}`. Prediction rows and metrics are under `datasets/intermediate/`.", "",
        "| Model | Station | Pollutant | Cycle period | Lead group | N targets | MAE | RMSE | Bias | Best baseline MAE |",
        "|---|---:|---|---|---|---:|---:|---:|---:|---:|",
    ]
    baseline_candidates = ("persistence", "previous_day_seasonal_naive")
    for row in metric_rows:
        if row["lead_group"] != "all":
            continue
        baselines = [baseline_index.get((row["station_id"], row["pollutant"], name, row["test_cycle_period"])) for name in baseline_candidates]
        best_baseline = min((float(item["mae_ug_m3"]) for item in baselines if item), default=float("nan"))
        lines.append(
            f"| {row['model']} | {row['station_id']} | {row['pollutant']} | {row['test_cycle_period']} | {row['lead_group']} | {row['n_targets']} | "
            f"{row['mae_ug_m3']} | {row['rmse_ug_m3']} | {row['bias_ug_m3']} | {best_baseline:.4f} |"
        )
    core = CORE_STATIONS
    lines.extend([
        "", "## Full-year 2026 stream-macro comparison", "",
        "Each value equally averages station-pollutant MAE/RMSE across the six core streams, rather than pooling every target hour.",
        "| Method | Macro MAE (µg/m³) | Macro RMSE (µg/m³) | Streams beating best naive baseline |",
        "|---|---:|---:|---:|",
    ])
    full_year_rows = [
        row for row in metric_rows if row["test_cycle_period"] == "all" and row["lead_group"] == "all"
    ]
    for model_name in MODEL_NAMES:
        selected = [row for row in full_year_rows if row["model"] == model_name and row["station_id"] in core]
        wins = 0
        for row in selected:
            baseline_values = [
                float(baseline_index[(row["station_id"], row["pollutant"], baseline, "all")]["mae_ug_m3"])
                for baseline in baseline_candidates
                if (row["station_id"], row["pollutant"], baseline, "all") in baseline_index
            ]
            wins += bool(baseline_values) and float(row["mae_ug_m3"]) < min(baseline_values)
        lines.append(
            f"| {model_name} | {mean(float(row['mae_ug_m3']) for row in selected):.3f} | "
            f"{mean(float(row['rmse_ug_m3']) for row in selected):.3f} | {wins}/{len(selected)} |"
        )
    for baseline in baseline_candidates:
        selected = [
            baseline_index[(station, pollutant, baseline, "all")]
            for station in sorted(core)
            for pollutant in pollutant_ids
            if (station, pollutant, baseline, "all") in baseline_index
        ]
        lines.append(
            f"| {baseline} | {mean(float(row['mae_ug_m3']) for row in selected):.3f} | "
            f"{mean(float(row['rmse_ug_m3']) for row in selected):.3f} | — |"
        )
    lines.extend(["", f"Detailed per-lead metrics: `{metrics_path}`. Predictions: `{score_path}`.", "", "Do not promote a deep model unless it improves on the naive baselines across held-out streams/leads and remains stable across both 2026 subperiods.", ""])
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Device: {device}")
    print(f"Model metrics: {metrics_path}")
    print(f"Evaluation report: {report_path}")
    print(f"Artifacts: {artifact_dir}")
    return 0


def model_cycle(issue_day: date) -> str:
    return "pre_2026-05-12" if issue_day < date(2026, 5, 12) else "post_2026-05-12"


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Sequence training stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
