"""Fit a multi-output Random Forest on the same issue-time windows/splits."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
OUT_DIR = ROOT / "datasets" / "intermediate"
ARTIFACT_DIR = ROOT / "model_artifacts" / "random_forest_00Z"
CORE_STATIONS = {"7494", "10599", "10823"}
WEATHER = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-file", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--trees", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.trees <= 0:
        raise ValueError("--trees must be positive")
    if not args.windows_file.exists():
        raise FileNotFoundError(f"Forecast windows are missing: {args.windows_file}")
    try:
        import joblib
        import numpy as np
        import sklearn
        from sklearn.ensemble import RandomForestRegressor
    except ImportError as exc:
        raise RuntimeError("Install ML dependencies with `python -m pip install -r requirements-ml.txt`") from exc

    with args.windows_file.open(newline="", encoding="utf-8") as handle:
        examples = [row for row in csv.DictReader(handle) if row["station_id"] in CORE_STATIONS]
    if not examples:
        raise ValueError("No examples for the core stations")
    station_ids = sorted(CORE_STATIONS)
    pollutants = sorted({row["pollutant"] for row in examples})
    input_fields = [f"pm_input_lag_{lag:02d}_ug_m3" for lag in range(72, 0, -1)]
    target_fields = [f"pm_target_lead_{lead:02d}_ug_m3" for lead in range(1, 25)]

    def features(row: dict[str, str]) -> list[float]:
        values = [float(row[field]) for field in input_fields]
        for lead in range(1, 25):
            values.extend(float(row[f"{name}_lead_{lead:02d}"]) for name in WEATHER[:3])
            direction = math.radians(float(row[f"wind_direction_10m_lead_{lead:02d}"]))
            values.extend([math.sin(direction), math.cos(direction)])
            values.append(float(row[f"precipitation_lead_{lead:02d}"]))
        values.extend(float(row["station_id"] == station) for station in station_ids)
        values.extend(float(row["pollutant"] == pollutant) for pollutant in pollutants)
        return values

    def issue_date(row: dict[str, str]) -> date:
        return datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()

    train = [row for row in examples if issue_date(row).year == 2024]
    validation = [row for row in examples if issue_date(row).year == 2025]
    holdout = [row for row in examples if issue_date(row).year == 2026]
    if not train or not validation or not holdout:
        raise ValueError(f"Expected nonempty 2024/2025/2026 splits; got {len(train)}/{len(validation)}/{len(holdout)}")

    model = RandomForestRegressor(
        n_estimators=args.trees, max_features=0.7, min_samples_leaf=2,
        random_state=args.seed, n_jobs=-1,
    )
    x_train = np.asarray([features(row) for row in train], dtype=np.float32)
    y_train = np.asarray([[float(row[field]) for field in target_fields] for row in train], dtype=np.float32)
    model.fit(x_train, y_train)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, ARTIFACT_DIR / "random_forest.joblib")
    (ARTIFACT_DIR / "feature_schema.json").write_text(json.dumps({
        "input_pm_fields": input_fields,
        "future_weather_raw_variables": list(WEATHER),
        "wind_direction_encoding": ["sin", "cos"],
        "station_one_hot_order": station_ids,
        "pollutant_one_hot_order": pollutants,
        "target_fields": target_fields,
        "training_issue_year": 2024,
        "hyperparameters": {
            "n_estimators": args.trees, "max_features": 0.7,
            "min_samples_leaf": 2, "random_state": args.seed,
        },
    }, indent=2), encoding="utf-8")

    predictions: list[dict[str, Any]] = []
    split_rows = (("train", train), ("validation", validation), ("holdout", holdout))
    cycle_change = date(2026, 5, 12)
    for split, rows in split_rows:
        x = np.asarray([features(row) for row in rows], dtype=np.float32)
        y_hat = np.maximum(model.predict(x), 0.0)
        for row, forecasts in zip(rows, y_hat):
            issue = issue_date(row)
            cycle = "pre_2026-05-12" if issue < cycle_change else "post_2026-05-12"
            for lead, predicted in enumerate(forecasts, start=1):
                actual = float(row[target_fields[lead - 1]])
                predictions.append({
                    "model": "random_forest", "split": split,
                    "station_id": row["station_id"], "pollutant": row["pollutant"],
                    "issue_time_utc": row["issue_time_utc"], "test_cycle_period": cycle,
                    "lead_hour": lead, "actual_ug_m3": actual,
                    "prediction_ug_m3": float(predicted),
                })

    groups: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in predictions:
        lead = int(row["lead_hour"])
        start = ((lead - 1) // 6) * 6 + 1
        lead_group = f"lead_{start:02d}_{start + 5:02d}"
        cycle = row["test_cycle_period"] if row["split"] == "holdout" else "all"
        groups[(row["split"], row["station_id"], row["pollutant"], cycle, lead_group)].append(row)
        groups[(row["split"], row["station_id"], row["pollutant"], cycle, "all")].append(row)
        if row["split"] == "holdout":
            groups[(row["split"], row["station_id"], row["pollutant"], "all", lead_group)].append(row)
            groups[(row["split"], row["station_id"], row["pollutant"], "all", "all")].append(row)
    metrics = []
    for key, rows in sorted(groups.items()):
        errors = [float(row["prediction_ug_m3"]) - float(row["actual_ug_m3"]) for row in rows]
        metrics.append({
            "model": "random_forest", "split": key[0], "station_id": key[1], "pollutant": key[2],
            "test_cycle_period": key[3], "lead_group": key[4], "n_targets": len(rows),
            "mae_ug_m3": round(mean(abs(error) for error in errors), 4),
            "rmse_ug_m3": round(math.sqrt(mean(error * error for error in errors)), 4),
            "bias_ug_m3": round(mean(errors), 4),
        })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    predictions_path = OUT_DIR / "random_forest_predictions_00Z.csv"
    with predictions_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(predictions[0]))
        writer.writeheader()
        writer.writerows(predictions)
    metrics_path = OUT_DIR / "random_forest_metrics_00Z.csv"
    with metrics_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)

    baseline = OUT_DIR / "baseline_metrics_00Z.csv"
    baseline_by_stream = defaultdict(list)
    if baseline.exists():
        with baseline.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["split"] == "test" and row["test_cycle_period"] == "all" and row["lead_group"] == "all":
                    baseline_by_stream[(row["station_id"], row["pollutant"])].append(row)
    macro_rows = [row for row in metrics if row["split"] == "holdout" and row["test_cycle_period"] == "all" and row["lead_group"] == "all"]
    best_naive_mae = []
    for row in macro_rows:
        values = [float(item["mae_ug_m3"]) for item in baseline_by_stream[(row["station_id"], row["pollutant"])] if item["baseline"] in {"persistence", "previous_day_seasonal_naive"}]
        if values:
            best_naive_mae.append(min(values))
    macro_mae = mean(float(row["mae_ug_m3"]) for row in macro_rows)
    macro_rmse = mean(float(row["rmse_ug_m3"]) for row in macro_rows)
    naive_wins = sum(
        float(row["mae_ug_m3"]) < min(
            float(item["mae_ug_m3"]) for item in baseline_by_stream[(row["station_id"], row["pollutant"])]
            if item["baseline"] in {"persistence", "previous_day_seasonal_naive"}
        )
        for row in macro_rows
    )
    report_path = OUT_DIR / "random_forest_evaluation_00Z.md"
    report_path.write_text("\n".join([
        "# Random Forest evaluation", "",
        f"Fitted one multi-output RandomForestRegressor to {len(train)} core-station 2024 training windows. 2025 ({len(validation)} windows) was not used for tuning; 2026 ({len(holdout)} windows) is a source-shift development holdout. Fixed settings: {args.trees} trees, max_features=0.7, min_samples_leaf=2, seed={args.seed}.",
        "Inputs are the 72 PM history values, 24-hour exact-run weather forecasts (wind direction sin/cos encoded), and one-hot station/pollutant IDs. The model predicts 24 PM values jointly; negative predictions are floored at zero. Features are unscaled; model fitting uses training rows only.",
        f"Core six-stream 2026 stream-macro MAE/RMSE: {macro_mae:.3f}/{macro_rmse:.3f} µg/m³. Best naive MAE macro across the same streams: {mean(best_naive_mae):.3f} µg/m³; Random Forest has lower MAE than the best naive baseline on {naive_wins}/{len(macro_rows)} streams.",
        "The holdout has been used for prior model comparisons and is not pristine confirmatory evidence. Report by station, pollutant, lead, and pre/post 2026-05-12 cycle; test errors are also confounded by the XKDR-to-OpenAQ source shift. This is a fixed-parameter benchmark, not a tuned Random Forest or deployment model.",
        f"Predictions: `{predictions_path}`. Per-stream/lead metrics: `{metrics_path}`. Model artifact: `{ARTIFACT_DIR / 'random_forest.joblib'}`.", "",
    ]), encoding="utf-8")
    print(f"Core stream-macro holdout MAE/RMSE: {macro_mae:.3f}/{macro_rmse:.3f}")
    print(f"Metrics: {metrics_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Random Forest training stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
