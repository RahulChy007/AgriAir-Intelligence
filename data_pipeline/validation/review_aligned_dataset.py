"""Summarize aligned PM/weather data quality and chronological split counts."""

from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "datasets" / "intermediate" / "pm_weather_aligned.csv"
SUMMARY = ROOT / "datasets" / "intermediate" / "preprocessing_review.csv"
REPORT = ROOT / "datasets" / "intermediate" / "preprocessing_review.md"
WEATHER_FIELDS = ("T2M", "RH2M", "WS10M", "PRECTOTCORR")
START = datetime(2025, 2, 20, tzinfo=timezone.utc)
END = datetime(2026, 11, 24, tzinfo=timezone.utc)


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def main() -> int:
    if not DATA.exists():
        raise FileNotFoundError(f"Aligned table is missing: {DATA}")
    groups: dict[tuple[int, int, str], list[dict[str, Any]]] = defaultdict(list)
    with DATA.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            groups[(int(row["station_id"]), int(row["sensor_id"]), row["pollutant"])].append(row)

    train_cut = START + (END - START) * 0.70
    validation_cut = START + (END - START) * 0.85
    results: list[dict[str, Any]] = []
    for (station_id, sensor_id, pollutant), rows in sorted(groups.items()):
        by_timestamp: dict[datetime, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_timestamp[parse_dt(row["pm_period_start_utc"])].append(row)
        timestamps = sorted(by_timestamp)
        phase = timestamps[0].minute
        phase_start = START.replace(minute=phase, second=0, microsecond=0)
        expected_count = int(((END - phase_start).total_seconds() + 3599) // 3600)
        expected = [phase_start + timedelta(hours=i) for i in range(expected_count)]
        valid_by_time = {
            stamp: any(row["pm_value_valid"] == "1" for row in dupes)
            for stamp, dupes in by_timestamp.items()
        }
        duplicate_timestamps = sum(1 for dupes in by_timestamp.values() if len(dupes) > 1)
        valid_pm_rows = sum(1 for row in rows if row["pm_value_valid"] == "1")
        invalid_pm_rows = len(rows) - valid_pm_rows
        complete_weather_valid_rows = sum(
            1 for row in rows
            if row["pm_value_valid"] == "1"
            and all(float(row[f"{name}_time_coverage_fraction"]) >= 0.9999 for name in WEATHER_FIELDS)
        )
        missing_runs: list[int] = []
        run = 0
        valid_targets = set(stamp for stamp, valid in valid_by_time.items() if valid)
        for slot in expected:
            if slot in valid_targets:
                if run:
                    missing_runs.append(run)
                    run = 0
            else:
                run += 1
        if run:
            missing_runs.append(run)
        split_counts = Counter()
        for row in rows:
            if row["pm_value_valid"] != "1" or any(float(row[f"{name}_time_coverage_fraction"]) < 0.9999 for name in WEATHER_FIELDS):
                continue
            stamp = parse_dt(row["pm_period_start_utc"])
            split = "train" if stamp < train_cut else "validation" if stamp < validation_cut else "test"
            split_counts[split] += 1
        results.append({
            "station_id": station_id, "sensor_id": sensor_id, "pollutant": pollutant,
            "returned_rows": len(rows), "unique_period_starts": len(by_timestamp),
            "duplicate_period_start_keys": duplicate_timestamps,
            "valid_pm_rows": valid_pm_rows, "invalid_pm_rows": invalid_pm_rows,
            "complete_weather_valid_pm_rows": complete_weather_valid_rows,
            "longest_missing_target_run_hours": max(missing_runs, default=0),
            "train_rows_candidate": split_counts["train"],
            "validation_rows_candidate": split_counts["validation"],
            "test_rows_candidate": split_counts["test"],
        })

    with SUMMARY.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)

    lines = [
        "# Preprocessing and split feasibility review", "",
        f"Aligned input: `{DATA}`.",
        f"Candidate chronological boundaries over the full UTC window: train < `{train_cut.isoformat()}`, validation < `{validation_cut.isoformat()}`, test through `{END.isoformat()}`.",
        "Rows counted below have a finite nonnegative PM target and complete temporal coverage for all four weather variables. Invalid PM rows and partial-weather rows are retained in the source joined table but excluded from these candidate counts.", "",
        "| Station | Pollutant | Sensor | Returned | Unique periods | Duplicate keys | Valid PM | Invalid PM | Longest target gap (h) | Train | Validation | Test |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in results:
        lines.append(
            f"| {row['station_id']} | {row['pollutant']} | {row['sensor_id']} | {row['returned_rows']} | {row['unique_period_starts']} | "
            f"{row['duplicate_period_start_keys']} | {row['valid_pm_rows']} | {row['invalid_pm_rows']} | {row['longest_missing_target_run_hours']} | "
            f"{row['train_rows_candidate']} | {row['validation_rows_candidate']} | {row['test_rows_candidate']} |"
        )
    lines.extend([
        "", "## Conservative preprocessing proposal", "",
        "1. Preserve raw records and the interval-aligned table unchanged as audit artifacts.",
        "2. Exclude a PM target if it is null, non-finite, or negative; do not clip a negative reading to zero.",
        "3. Require full time coverage for each selected weather feature for a target row; keep the partial-coverage fraction for audit. Do not fill multi-hour PM gaps by interpolation.",
        "4. Keep each sensor/pollutant stream identified. Do not average different stations or combine PM2.5 with PM10 into one target.",
        "5. Evaluate with a shared chronological split, never a random row split. Fit any scaler or imputer using train rows only. The proposed 70/15/15 date split is a feasibility layout, not a final validation design.",
        "6. For one-step prediction, define the information cutoff explicitly. NASA POWER historical weather is gridded reanalysis and has multi-day latency, so it cannot be treated as weather available in real time. A future-weather feature requires archived forecast predictions or a live forecast source with a defensible backtest.",
        "7. Report performance per station and pollutant as well as pooled metrics; compare against persistence and seasonal-naive baselines before deep learning.",
        "", "## Decision", "",
        "The joined archive is sufficient to proceed to a reproducible preprocessing implementation and a retrospective baseline design. It is not sufficient to claim operational forecast readiness: the period is about 21 months, station reliability differs, a shared long PM outage remains, and historical POWER values are not prediction-time weather forecasts.",
        "", f"Detailed counts: `{SUMMARY}`.", "",
    ])
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Reviewed {len(results)} sensor/pollutant streams")
    print(f"Summary: {SUMMARY}")
    print(f"Report: {REPORT}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Review stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
