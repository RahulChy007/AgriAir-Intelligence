"""Score prospectively logged GRU forecasts against a seasonal-naive baseline."""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "datasets" / "intermediate" / "scheduled_refresh"
REPORT_PATH = ROOT / "datasets" / "intermediate" / "prospective_model_evaluation.json"
STREAMS = (("7494", "PM10"), ("7494", "PM2.5"), ("10599", "PM10"), ("10599", "PM2.5"), ("10823", "PM10"), ("10823", "PM2.5"))
MIN_QUALIFYING_DAYS_PER_STREAM = 30
MIN_HOURS_PER_DAY = 14
EXPECTED_HOURS_PER_DAY = 18


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def stamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def evaluate(now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    observations: dict[tuple[str, str, datetime], float] = {}
    predictions: dict[tuple[str, str, datetime, int], dict[str, str]] = {}
    all_prediction_rows: list[dict[str, str]] = []
    for run_dir in sorted(path for path in RUNS_DIR.iterdir() if path.is_dir()) if RUNS_DIR.is_dir() else []:
        for row in read_rows(run_dir / "recent_observations.csv"):
            if row.get("source") != "OpenAQ_CPCB_sensor":
                continue
            try:
                key = (row["station_id"], row["pollutant"], stamp(row["timestamp_utc"]))
                value = float(row["value_ug_m3"])
            except (KeyError, ValueError):
                continue
            if math.isfinite(value) and value >= 0:
                observations[key] = value
        for row in read_rows(run_dir / "research_forecasts.csv"):
            try:
                key = (row["station_id"], row["pollutant"], stamp(row["issue_time_utc"]), int(row["lead_hour"]))
                generated = stamp(row["generated_at_utc"])
                valid_midpoint = stamp(row["valid_time_utc"])
            except (KeyError, ValueError):
                continue
            target_start = valid_midpoint - timedelta(minutes=30)
            if generated >= target_start:
                continue
            predictions[key] = row
            all_prediction_rows.append(row)

    # Never combine results from different checkpoint bytes in one prospective gate.
    active_hash = max(
        all_prediction_rows,
        key=lambda row: stamp(row["generated_at_utc"]),
    ).get("model_artifact_sha256") if all_prediction_rows else None
    if active_hash:
        predictions = {
            key: row for key, row in predictions.items()
            if row.get("model_artifact_sha256") == active_hash
        }

    grouped: dict[tuple[str, str, datetime], list[tuple[float, float]]] = defaultdict(list)
    for (station, pollutant, issue, lead), row in predictions.items():
        valid_time = stamp(row["valid_time_utc"])
        target_start = valid_time - timedelta(minutes=30)
        actual = observations.get((station, pollutant, target_start))
        if actual is None:
            continue
        try:
            model_value = float(row["gru_prediction_ug_m3"])
            baseline_value = float(row["seasonal_naive_ug_m3"])
        except (KeyError, ValueError):
            continue
        if math.isfinite(model_value) and math.isfinite(baseline_value):
            grouped[(station, pollutant, issue)].append((actual - model_value, actual - baseline_value))

    stream_metrics = []
    for station, pollutant in STREAMS:
        daily = [
            errors for (sid, pol, _issue), errors in grouped.items()
            if sid == station and pol == pollutant and len(errors) >= MIN_HOURS_PER_DAY
        ]
        model_errors = [error[0] for day in daily for error in day]
        baseline_errors = [error[1] for day in daily for error in day]
        stream_metrics.append({
            "station_id": station, "pollutant": pollutant,
            "qualifying_issue_days": len(daily), "paired_hourly_targets": len(model_errors),
            "gru_mae_ug_m3": round(mean(abs(value) for value in model_errors), 3) if model_errors else None,
            "seasonal_naive_mae_ug_m3": round(mean(abs(value) for value in baseline_errors), 3) if baseline_errors else None,
            "gru_rmse_ug_m3": round(math.sqrt(mean(value * value for value in model_errors)), 3) if model_errors else None,
            "seasonal_naive_rmse_ug_m3": round(math.sqrt(mean(value * value for value in baseline_errors)), 3) if baseline_errors else None,
        })

    enough_days = all(row["qualifying_issue_days"] >= MIN_QUALIFYING_DAYS_PER_STREAM for row in stream_metrics)
    available = [row for row in stream_metrics if row["gru_mae_ug_m3"] is not None]
    model_macro = mean(row["gru_mae_ug_m3"] for row in available) if available else None
    baseline_macro = mean(row["seasonal_naive_mae_ug_m3"] for row in available) if available else None
    model_rmse_macro = mean(row["gru_rmse_ug_m3"] for row in available) if available else None
    baseline_rmse_macro = mean(row["seasonal_naive_rmse_ug_m3"] for row in available) if available else None
    stream_wins = sum(
        row["gru_mae_ug_m3"] is not None and row["gru_mae_ug_m3"] < row["seasonal_naive_mae_ug_m3"]
        for row in stream_metrics
    )
    performance_pass = bool(
        model_macro is not None and baseline_macro and baseline_macro > 0
        and model_macro <= baseline_macro * 0.90
        and stream_wins >= 4
        and model_rmse_macro is not None and baseline_rmse_macro is not None
        and model_rmse_macro <= baseline_rmse_macro * 1.05
    )
    passed = enough_days and performance_pass
    reasons = []
    if not enough_days:
        reasons.append(f"Need at least {MIN_QUALIFYING_DAYS_PER_STREAM} qualifying issue days for each of six station/pollutant streams.")
    if enough_days and not performance_pass:
        reasons.append("GRU must reduce macro MAE by at least 10%, beat the baseline on at least four of six streams, and keep macro RMSE within 5% of the baseline.")
    return {
        "evaluated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "evaluation_type": "prospective, daily non-overlapping issue windows",
        "holdout_starts_after": "2026-11-26T23:00:00Z",
        "gate_passed": passed,
        "live_forecast_enabled": False,
        "model_artifact_sha256": active_hash,
        "gate_reasons": reasons,
        "gate_criteria": {
            "minimum_issue_days_per_stream": MIN_QUALIFYING_DAYS_PER_STREAM,
            "minimum_paired_hours_per_issue_day": MIN_HOURS_PER_DAY,
            "expected_future_hours_per_issue_day": EXPECTED_HOURS_PER_DAY,
            "required_macro_mae_reduction": 0.10,
            "required_stream_wins": 4,
            "maximum_macro_rmse_increase": 0.05,
        },
        "macro": {
            "gru_mae_ug_m3": round(model_macro, 3) if model_macro is not None else None,
            "seasonal_naive_mae_ug_m3": round(baseline_macro, 3) if baseline_macro is not None else None,
            "gru_rmse_ug_m3": round(model_rmse_macro, 3) if model_rmse_macro is not None else None,
            "seasonal_naive_rmse_ug_m3": round(baseline_rmse_macro, 3) if baseline_rmse_macro is not None else None,
            "stream_wins": stream_wins,
        },
        "streams": stream_metrics,
        "notes": [
            "This scorecard uses only forecast targets that were still in the future when the archived single-run forecast was retrieved.",
            "A metric pass is necessary but not sufficient for deployment; review source continuity and artifact integrity before enabling the API.",
        ],
    }


def write_report(report: dict[str, Any], path: Path = REPORT_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temporary.replace(path)


if __name__ == "__main__":
    result = evaluate()
    write_report(result)
    print(f"Prospective model gate passed: {result['gate_passed']}")
    print(f"Evaluation report: {REPORT_PATH}")
