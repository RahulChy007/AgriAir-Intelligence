"""Summarize sequence-model development-holdout metrics across random seeds."""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "datasets" / "intermediate"
BASELINE_FILE = OUT_DIR / "baseline_metrics_00Z.csv"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metric-files", nargs="+", type=Path, required=True)
    parser.add_argument("--baseline-file", type=Path, default=BASELINE_FILE)
    return parser.parse_args()


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"No rows to write: {path}")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    all_metrics: list[dict[str, str]] = []
    for path in args.metric_files:
        if not path.exists():
            raise FileNotFoundError(f"Model metrics are missing: {path}")
        seed = path.stem.rsplit("seed", 1)[-1]
        for row in read(path):
            if row["test_cycle_period"] == "all" and row["lead_group"] == "all":
                all_metrics.append({**row, "seed": seed})
    baseline_rows = read(args.baseline_file)
    core = {"7494", "10599", "10823"}
    baseline_best: dict[tuple[str, str], float] = {}
    for row in baseline_rows:
        if row["split"] != "test" or row["test_cycle_period"] != "all" or row["lead_group"] != "all":
            continue
        if row["station_id"] not in core or row["baseline"] not in {"persistence", "previous_day_seasonal_naive"}:
            continue
        key = (row["station_id"], row["pollutant"])
        baseline_best[key] = min(baseline_best.get(key, float("inf")), float(row["mae_ug_m3"]))

    per_seed: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in all_metrics:
        per_seed[(row["seed"], row["model"])].append(row)
    seed_rows: list[dict[str, Any]] = []
    for (seed, model), rows in sorted(per_seed.items()):
        rows = [row for row in rows if row["station_id"] in core]
        wins = sum(
            float(row["mae_ug_m3"]) < baseline_best[(row["station_id"], row["pollutant"])]
            for row in rows
        )
        seed_rows.append({
            "seed": seed, "model": model, "core_streams": len(rows),
            "macro_mae_ug_m3": statistics.mean(float(row["mae_ug_m3"]) for row in rows),
            "macro_rmse_ug_m3": statistics.mean(float(row["rmse_ug_m3"]) for row in rows),
            "streams_beating_best_naive_mae": wins,
        })
    combined: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in seed_rows:
        combined[row["model"]].append(row)
    summary_rows = []
    for model, rows in sorted(combined.items()):
        summary_rows.append({
            "model": model, "seeds": len(rows),
            "macro_mae_mean_ug_m3": round(statistics.mean(row["macro_mae_ug_m3"] for row in rows), 4),
            "macro_mae_sd_ug_m3": round(statistics.pstdev(row["macro_mae_ug_m3"] for row in rows), 4),
            "macro_rmse_mean_ug_m3": round(statistics.mean(row["macro_rmse_ug_m3"] for row in rows), 4),
            "macro_rmse_sd_ug_m3": round(statistics.pstdev(row["macro_rmse_ug_m3"] for row in rows), 4),
            "stream_wins_mean_out_of_6": round(statistics.mean(row["streams_beating_best_naive_mae"] for row in rows), 2),
        })

    out_path = OUT_DIR / "sequence_model_seed_stability_00Z.csv"
    write(out_path, summary_rows)
    seed_path = OUT_DIR / "sequence_model_seed_scores_00Z.csv"
    write(seed_path, seed_rows)
    report_path = OUT_DIR / "sequence_model_seed_stability_00Z.md"
    baseline_means = {}
    for baseline in ("persistence", "previous_day_seasonal_naive"):
        vals = [
            float(row["mae_ug_m3"]) for row in baseline_rows
            if row["split"] == "test" and row["test_cycle_period"] == "all" and row["lead_group"] == "all"
            and row["station_id"] in core and row["baseline"] == baseline
        ]
        baseline_means[baseline] = statistics.mean(vals)
    lines = [
        "# Sequence-model seed stability", "",
        f"Seeds summarized: {', '.join(sorted({row['seed'] for row in seed_rows}))}. Each seed contributes a six-stream macro score on the same chronological 2026 development-holdout windows. Standard deviations below are population SD across seeds, not confidence intervals.",
        "| Model | Macro MAE mean ± SD (µg/m³) | Macro RMSE mean ± SD (µg/m³) | Mean streams beating best naive MAE |",
        "|---|---:|---:|---:|",
    ]
    for row in summary_rows:
        lines.append(
            f"| {row['model']} | {row['macro_mae_mean_ug_m3']:.3f} ± {row['macro_mae_sd_ug_m3']:.3f} | "
            f"{row['macro_rmse_mean_ug_m3']:.3f} ± {row['macro_rmse_sd_ug_m3']:.3f} | {row['stream_wins_mean_out_of_6']}/6 |"
        )
    lines.extend([
        "", f"Persistence macro MAE: {baseline_means['persistence']:.3f} µg/m³; previous-day seasonal-naive macro MAE: {baseline_means['previous_day_seasonal_naive']:.3f} µg/m³.",
        f"Per-seed scores: `{seed_path}`. Summary CSV: `{out_path}`.",
        "Three seeds are a small sensitivity check, not a statistical guarantee. This repeatedly inspected development holdout remains affected by the XKDR-to-OpenAQ source switch and 2026 model-cycle change.", "",
    ])
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Seed stability report: {report_path}")
    print(f"Seed summary: {out_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Seed summary stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
