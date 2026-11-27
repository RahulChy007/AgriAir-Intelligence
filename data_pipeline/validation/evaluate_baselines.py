"""Evaluate leakage-safe naive baselines on chronological forecast windows."""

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
DEFAULT_INPUT = ROOT / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv"
OUT_DIR = ROOT / "datasets" / "intermediate"
MODEL_CYCLE_CHANGE = date(2026, 5, 12)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-file", type=Path, default=DEFAULT_INPUT)
    return parser.parse_args()


def lead_band(lead: int) -> str:
    start = ((lead - 1) // 6) * 6 + 1
    return f"lead_{start:02d}_{start + 5:02d}"


def model_cycle(issue_day: date) -> str:
    return "pre_2026-05-12" if issue_day < MODEL_CYCLE_CHANGE else "post_2026-05-12"


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    errors = [row["prediction"] - row["actual"] for row in rows]
    absolute = [abs(error) for error in errors]
    return {
        "n_targets": len(rows),
        "mae_ug_m3": round(mean(absolute), 4),
        "rmse_ug_m3": round(math.sqrt(mean(error * error for error in errors)), 4),
        "bias_ug_m3": round(mean(errors), 4),
    }


def main() -> int:
    args = parse_args()
    if not args.windows_file.exists():
        raise FileNotFoundError(f"Forecast windows are missing: {args.windows_file}")
    with args.windows_file.open(newline="", encoding="utf-8") as handle:
        examples = list(csv.DictReader(handle))
    if not examples:
        raise ValueError("Forecast windows file contains no examples")

    train_means: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in examples:
        issue_day = datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()
        if issue_day.year == 2024:
            key = (row["station_id"], row["pollutant"])
            train_means[key].extend(float(row[f"pm_target_lead_{lead:02d}_ug_m3"]) for lead in range(1, 25))
    mean_by_stream = {key: mean(values) for key, values in train_means.items() if values}

    grouped: dict[tuple[str, str, str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    windows_by_split: dict[str, int] = defaultdict(int)
    for row in examples:
        issue_day = datetime.fromisoformat(row["issue_time_utc"].replace("Z", "+00:00")).date()
        if issue_day.year not in (2024, 2025, 2026):
            continue
        split = {2024: "train", 2025: "validation", 2026: "test"}[issue_day.year]
        windows_by_split[split] += 1
        stream = (row["station_id"], row["pollutant"])
        if stream not in mean_by_stream:
            raise ValueError(f"No 2024 training targets for stream {stream}")
        cycle = model_cycle(issue_day)
        for lead in range(1, 25):
            actual = float(row[f"pm_target_lead_{lead:02d}_ug_m3"])
            seasonal_lag = 24 - lead if lead < 24 else 24
            predictions = {
                "persistence": float(row["pm_input_lag_01_ug_m3"]),
                "previous_day_seasonal_naive": float(row[f"pm_input_lag_{seasonal_lag:02d}_ug_m3"]),
                "training_mean": mean_by_stream[stream],
            }
            for baseline, prediction in predictions.items():
                point = {"actual": actual, "prediction": prediction}
                groups = [
                    (split, "all", "all"),
                    (split, "all", lead_band(lead)),
                ]
                if split == "test":
                    groups.extend([
                        (split, cycle, "all"),
                        (split, cycle, lead_band(lead)),
                    ])
                for split_name, cycle_name, lead_name in groups:
                    grouped[(row["station_id"], row["pollutant"], baseline, split_name, cycle_name, lead_name)].append(point)

    metrics: list[dict[str, Any]] = []
    for (station, pollutant, baseline, split, cycle, leads), points in sorted(grouped.items()):
        metrics.append({
            "station_id": station, "pollutant": pollutant, "baseline": baseline,
            "split": split, "test_cycle_period": cycle, "lead_group": leads,
            **summarize(points),
        })
    out_path = OUT_DIR / "baseline_metrics_00Z.csv"
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)

    report_path = OUT_DIR / "baseline_evaluation_00Z.md"
    lines = [
        "# Naive baseline evaluation", "",
        f"Input windows: `{args.windows_file}`. Split by forecast issue year: 2024 train, 2025 validation, 2026 development holdout. Window counts: train {windows_by_split['train']}, validation {windows_by_split['validation']}, holdout {windows_by_split['test']}.",
        "The 2026 development holdout is also divided at the ECMWF IFS model-cycle change on 2026-05-12. It uses OpenAQ while 2024–2025 uses XKDR, so errors combine temporal generalization with a measurement-source shift. Repeated model/feature comparisons have used this holdout; it is not a pristine confirmatory test set.",
        "Baselines: persistence repeats the latest PM input at all leads; previous-day seasonal naive uses the matching hour from one day earlier (lead 24 uses the two-day-old value because the hour at issue time is not an input); training mean is calculated only from 2024 target values for each station/pollutant stream. No values are scaled, imputed, or fit using validation/test targets.",
        "Metrics are calculated over hourly target points. Windows overlap across issue dates, so target counts are not independent observations. Compare lead groups and report per stream; do not use random splits.", "",
        "## Test results by station and pollutant", "",
        "| Station | Pollutant | Baseline | Cycle period | Lead group | N targets | MAE | RMSE | Bias |",
        "|---:|---|---|---|---|---:|---:|---:|---:|",
    ]
    for row in metrics:
        if row["split"] == "test":
            lines.append(
                f"| {row['station_id']} | {row['pollutant']} | {row['baseline']} | {row['test_cycle_period']} | {row['lead_group']} | {row['n_targets']} | "
                f"{row['mae_ug_m3']} | {row['rmse_ug_m3']} | {row['bias_ug_m3']} |"
            )
    core = {"7494", "10599", "10823"}
    lines.extend([
        "", "## Core-station stream-macro summary", "",
        "The values below equally average the six Gaya/Patna/Muzaffarpur station-pollutant stream metrics; they are not pooled by hourly row count.",
        "| Split | Baseline | Macro MAE (µg/m³) | Macro RMSE (µg/m³) |",
        "|---|---|---:|---:|",
    ])
    for split_name in ("train", "validation", "test"):
        for baseline in ("persistence", "previous_day_seasonal_naive", "training_mean"):
            selected = [
                row for row in metrics
                if row["station_id"] in core and row["split"] == split_name
                and row["baseline"] == baseline and row["test_cycle_period"] == "all"
                and row["lead_group"] == "all"
            ]
            if selected:
                macro_mae = mean(float(row["mae_ug_m3"]) for row in selected)
                macro_rmse = mean(float(row["rmse_ug_m3"]) for row in selected)
                lines.append(f"| {split_name} | {baseline} | {macro_mae:.3f} | {macro_rmse:.3f} |")
    lines.extend(["", f"All split and lead-group metrics: `{out_path}`.", "", "This benchmark is a pipeline checkpoint, not a final performance claim. Evaluate deep models against these baselines on identical issue windows and splits.", ""])
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Window counts: {dict(windows_by_split)}")
    print(f"Metrics: {out_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Baseline evaluation stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
