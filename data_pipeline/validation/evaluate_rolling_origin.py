"""Compare naive and fixed Random Forest forecasts in source-consistent folds."""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
OUT_DIR = ROOT / "datasets" / "intermediate"
CORE = {"7494", "10599", "10823"}
STATIONS = sorted(CORE)
POLLUTANTS = ("PM10", "PM2.5")
WEATHER = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")
FOLDS = (
    ("fold_1_2025Q1", date(2025, 1, 1), date(2025, 4, 1)),
    ("fold_2_2025Q2", date(2025, 4, 1), date(2025, 7, 1)),
    ("fold_3_2025Q3", date(2025, 7, 1), date(2025, 10, 1)),
    ("fold_4_2025Q4", date(2025, 10, 1), date(2026, 1, 1)),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-file", type=Path, default=WINDOWS)
    parser.add_argument("--trees", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def parse_date(row: dict[str, str]) -> date:
    return datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()


def main() -> int:
    args = parse_args()
    if not args.windows_file.exists():
        raise FileNotFoundError(f"Forecast windows are missing: {args.windows_file}")
    try:
        import numpy as np
        from sklearn.ensemble import RandomForestRegressor
    except ImportError as exc:
        raise RuntimeError("Install ML dependencies with `python -m pip install -r requirements-ml.txt`") from exc

    with args.windows_file.open(newline="", encoding="utf-8") as handle:
        examples = [row for row in csv.DictReader(handle) if row["station_id"] in CORE]
    if any(row["pm_source"] != "XKDR_CPCB_CAAQM" for row in examples if parse_date(row).year <= 2025):
        raise ValueError("Pre-2026 rolling evaluation expects XKDR-only windows")
    input_fields = [f"pm_input_lag_{lag:02d}_ug_m3" for lag in range(72, 0, -1)]
    target_fields = [f"pm_target_lead_{lead:02d}_ug_m3" for lead in range(1, 25)]

    def features(row: dict[str, str]) -> list[float]:
        output = [float(row[field]) for field in input_fields]
        for lead in range(1, 25):
            output.extend(float(row[f"{name}_lead_{lead:02d}"]) for name in WEATHER[:3])
            direction = math.radians(float(row[f"wind_direction_10m_lead_{lead:02d}"]))
            output.extend((math.sin(direction), math.cos(direction)))
            output.append(float(row[f"precipitation_lead_{lead:02d}"]))
        output.extend(float(row["station_id"] == station) for station in STATIONS)
        output.extend(float(row["pollutant"] == pollutant) for pollutant in POLLUTANTS)
        return output

    prediction_rows: list[dict[str, Any]] = []
    fold_counts = []
    for fold_name, start, end in FOLDS:
        train_rows = [row for row in examples if parse_date(row) < start]
        validation_rows = [row for row in examples if start <= parse_date(row) < end]
        if not train_rows or not validation_rows:
            raise ValueError(f"Empty fold {fold_name}: train={len(train_rows)}, validation={len(validation_rows)}")
        x_train = np.asarray([features(row) for row in train_rows], dtype=np.float32)
        y_train = np.asarray([[float(row[field]) for field in target_fields] for row in train_rows], dtype=np.float32)
        model = RandomForestRegressor(
            n_estimators=args.trees, max_features=0.7, min_samples_leaf=2,
            random_state=args.seed, n_jobs=-1,
        )
        model.fit(x_train, y_train)
        x_val = np.asarray([features(row) for row in validation_rows], dtype=np.float32)
        forest_predictions = np.maximum(model.predict(x_val), 0.0)
        fold_counts.append({
            "fold": fold_name, "train_start": min(parse_date(row) for row in train_rows),
            "train_end_exclusive": start, "validation_start": start,
            "validation_end_exclusive": end, "train_windows": len(train_rows),
            "validation_windows": len(validation_rows),
        })
        for row, forest in zip(validation_rows, forest_predictions):
            for lead in range(1, 25):
                actual = float(row[target_fields[lead - 1]])
                seasonal_lag = 24 - lead if lead < 24 else 24
                forecasts = {
                    "random_forest": float(forest[lead - 1]),
                    "persistence": float(row["pm_input_lag_01_ug_m3"]),
                    "previous_day_seasonal_naive": float(row[f"pm_input_lag_{seasonal_lag:02d}_ug_m3"]),
                }
                for model_name, prediction in forecasts.items():
                    prediction_rows.append({
                        "fold": fold_name, "model": model_name, "station_id": row["station_id"],
                        "pollutant": row["pollutant"], "issue_time_utc": row["issue_time_utc"],
                        "lead_hour": lead, "actual_ug_m3": actual, "prediction_ug_m3": prediction,
                    })

    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in prediction_rows:
        lead = int(row["lead_hour"])
        start = ((lead - 1) // 6) * 6 + 1
        band = f"lead_{start:02d}_{start + 5:02d}"
        key = (row["fold"], row["model"], row["station_id"], row["pollutant"])
        grouped[(*key, band)].append(row)
        grouped[(*key, "all")].append(row)
    metrics = []
    for key, rows in sorted(grouped.items()):
        errors = [float(row["prediction_ug_m3"]) - float(row["actual_ug_m3"]) for row in rows]
        metrics.append({
            "fold": key[0], "model": key[1], "station_id": key[2], "pollutant": key[3],
            "lead_group": key[4], "n_targets": len(rows),
            "mae_ug_m3": round(mean(abs(error) for error in errors), 4),
            "rmse_ug_m3": round(math.sqrt(mean(error * error for error in errors)), 4),
            "bias_ug_m3": round(mean(errors), 4),
        })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prediction_path = OUT_DIR / "rolling_origin_predictions_00Z.csv"
    with prediction_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(prediction_rows[0]))
        writer.writeheader()
        writer.writerows(prediction_rows)
    metric_path = OUT_DIR / "rolling_origin_metrics_00Z.csv"
    with metric_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)
    fold_path = OUT_DIR / "rolling_origin_folds_00Z.csv"
    with fold_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fold_counts[0]))
        writer.writeheader()
        writer.writerows(fold_counts)

    report = [
        "# Source-consistent rolling-origin evaluation", "",
        "Four expanding-window folds evaluate 2025 quarter by quarter. Every training and validation example is from the same XKDR source, and each fold trains only on issue times before its validation block. 2026 is excluded from fold fitting/selection because it is a source/model-cycle development holdout.",
        "These are development folds, not independent confirmatory tests: 2025 has already been used for neural early stopping and model iteration. The design is useful for checking temporal consistency without the 2026 source transition. Daily 00Z target windows are contiguous, not randomly shuffled; validation inputs may use prior observed PM values from training dates, as those would be available at issue time.",
        f"Fixed Random Forest settings: {args.trees} trees, max_features=0.7, min_samples_leaf=2, seed={args.seed}. Naive baselines use the same windows. Core six-stream scores are equally averaged across station/pollutant metrics.", "",
        "| Fold | Model | Stream-macro MAE | Stream-macro RMSE | Stream-macro bias |",
        "|---|---|---:|---:|---:|",
    ]
    for fold in fold_counts:
        for model_name in ("random_forest", "previous_day_seasonal_naive", "persistence"):
            selection = [row for row in metrics if row["fold"] == fold["fold"] and row["model"] == model_name and row["lead_group"] == "all"]
            report.append(
                f"| {fold['fold']} | {model_name} | {mean(float(row['mae_ug_m3']) for row in selection):.3f} | "
                f"{mean(float(row['rmse_ug_m3']) for row in selection):.3f} | {mean(float(row['bias_ug_m3']) for row in selection):.3f} |"
            )
    report.extend([
        "", "## Fold sizes", "", "| Fold | Training windows | Validation windows |", "|---|---:|---:|",
    ])
    for fold in fold_counts:
        report.append(f"| {fold['fold']} | {fold['train_windows']} | {fold['validation_windows']} |")
    report.extend([
        "", "Metrics by stream and lead band: `" + str(metric_path) + "`.",
        "Predictions: `" + str(prediction_path) + "`. Fold boundaries: `" + str(fold_path) + "`.", "",
    ])
    report_path = OUT_DIR / "rolling_origin_evaluation_00Z.md"
    report_path.write_text("\n".join(report), encoding="utf-8")
    print(f"Rolling-origin report: {report_path}")
    print(f"Metrics: {metric_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Rolling-origin evaluation stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
