"""Audit high-tail PM values without deleting or relabeling candidate records."""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "datasets/intermediate/air_quality_multiyear_weather_candidate.csv"
DEFAULT_SUMMARY = ROOT / "datasets/intermediate/observation_quality_summary.csv"
DEFAULT_FLAGGED = ROOT / "datasets/intermediate/observation_quality_upper_tail.csv"
DEFAULT_REPORT = ROOT / "datasets/intermediate/observation_quality_review.md"
WEATHER = ("T2M", "RH2M", "WS10M", "PRECTOTCORR")
QUANTILE = 0.995


def finite_number(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        result = float(value)
    except ValueError:
        return None
    return result if math.isfinite(result) else None


def parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError(f"Timestamp must include an offset: {value}")
    return parsed.astimezone(timezone.utc)


def linear_quantile(values: list[float], quantile: float) -> float:
    """Linearly interpolate an empirical quantile at (n - 1) * q."""
    if not values:
        raise ValueError("Cannot calculate a quantile from no finite values")
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def valid_stream(row: dict[str, str]) -> tuple[str, str, str]:
    fields = (row.get("station_id", "").strip(), row.get("pollutant", "").strip(), row.get("source", "").strip())
    if not all(fields):
        raise ValueError("Every record must identify station_id, pollutant, and source")
    return fields


def quality_review(
    input_path: Path = DEFAULT_INPUT,
    summary_path: Path = DEFAULT_SUMMARY,
    flagged_path: Path = DEFAULT_FLAGGED,
    report_path: Path = DEFAULT_REPORT,
) -> tuple[int, int]:
    required = {"station_id", "pollutant", "source", "timestamp_utc", "value_ug_m3", *WEATHER}
    groups: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(
        lambda: {"values": [], "timestamps": [], "negative": 0, "nonfinite": 0,
                 "weather_incomplete": 0, "coverage_complete": 0, "coverage_partial_75_99": 0,
                 "coverage_partial_1_74": 0, "coverage_zero": 0, "coverage_over_100": 0,
                 "coverage_missing": 0}
    )
    total_rows = 0
    with input_path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Input is missing columns: {', '.join(sorted(missing))}")
        for row in reader:
            total_rows += 1
            key = valid_stream(row)
            metrics = groups[key]
            value = finite_number(row.get("value_ug_m3"))
            if value is None:
                metrics["nonfinite"] += 1
                continue
            if value < 0:
                metrics["negative"] += 1
                continue
            metrics["values"].append(value)
            metrics["timestamps"].append(parse_timestamp(row["timestamp_utc"]))
            if any(finite_number(row.get(field)) is None for field in WEATHER):
                metrics["weather_incomplete"] += 1
            coverage = finite_number(row.get("source_coverage_percent"))
            if coverage is None:
                metrics["coverage_missing"] += 1
            elif coverage > 100:
                metrics["coverage_over_100"] += 1
            elif coverage == 100:
                metrics["coverage_complete"] += 1
            elif coverage >= 75:
                metrics["coverage_partial_75_99"] += 1
            elif coverage > 0:
                metrics["coverage_partial_1_74"] += 1
            else:
                metrics["coverage_zero"] += 1

    if total_rows == 0:
        raise ValueError("Candidate observation file is empty")

    summaries: list[dict[str, Any]] = []
    thresholds: dict[tuple[str, str, str], float] = {}
    flagged_times: dict[tuple[str, str, str], list[datetime]] = defaultdict(list)
    for key, metrics in sorted(groups.items()):
        values = metrics["values"]
        if not values:
            continue
        threshold = linear_quantile(values, QUANTILE)
        thresholds[key] = threshold
        tail_times = sorted(timestamp for value, timestamp in zip(values, metrics["timestamps"]) if value >= threshold)
        flagged_times[key] = tail_times
        episodes = 0
        previous = None
        for timestamp in tail_times:
            if previous is None or timestamp - previous > timedelta(hours=2):
                episodes += 1
            previous = timestamp
        summaries.append({
            "station_id": key[0], "pollutant": key[1], "source": key[2],
            "valid_nonnegative_rows": len(values),
            "negative_pm_rows": metrics["negative"], "nonfinite_or_missing_pm_rows": metrics["nonfinite"],
            "weather_incomplete_rows": metrics["weather_incomplete"],
            "source_coverage_100_rows": metrics["coverage_complete"],
            "source_coverage_75_to_99_rows": metrics["coverage_partial_75_99"],
            "source_coverage_1_to_74_rows": metrics["coverage_partial_1_74"],
            "source_coverage_zero_rows": metrics["coverage_zero"],
            "source_coverage_over_100_rows": metrics["coverage_over_100"],
            "source_coverage_missing_rows": metrics["coverage_missing"],
            "p95_ug_m3": linear_quantile(values, 0.95), "p99_ug_m3": linear_quantile(values, 0.99),
            "p99_5_review_threshold_ug_m3": threshold,
            "upper_tail_rows_including_ties": len(tail_times),
            "upper_tail_episodes_with_gap_over_2h": episodes,
            "max_ug_m3": max(values),
        })

    for output_path in (summary_path, flagged_path, report_path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
    flagged_count = 0
    with input_path.open(newline="", encoding="utf-8-sig") as source, flagged_path.open("w", newline="", encoding="utf-8-sig") as output:
        reader = csv.DictReader(source)
        fields = list(reader.fieldnames or []) + ["review_p99_5_threshold_ug_m3", "review_reason"]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for row in reader:
            key = valid_stream(row)
            threshold = thresholds.get(key)
            value = finite_number(row.get("value_ug_m3"))
            if threshold is not None and value is not None and value >= threshold:
                writer.writerow({**row, "review_p99_5_threshold_ug_m3": f"{threshold:.6f}",
                                 "review_reason": "at_or_above_stream_specific_p99_5; review_only_not_invalid"})
                flagged_count += 1

    with summary_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)

    lines = [
        "# Candidate observation quality review", "",
        f"Input artifact: `{input_path}`.",
        f"Rows read: **{total_rows:,}**. Valid finite nonnegative PM records summarized: **{sum(r['valid_nonnegative_rows'] for r in summaries):,}**.",
        f"Rows written to upper-tail review file: **{flagged_count:,}**.", "",
        "## Method", "",
        "Records are grouped by station ID, pollutant, and source. The 99.5th empirical percentile is calculated independently for each group using linear interpolation at `(n - 1) × q`. Values at or above that stream-specific threshold are copied to a review file with source coverage and weather fields intact.",
        "This is a review queue only. A high value is not classified as erroneous, clipped, deleted, or excluded from training by this script. Thresholds are empirical screening cutoffs, not regulatory limits or accepted model-training rules. Missing weather and incomplete source coverage are counted and preserved.", "",
        "## Stream summary", "",
        "| Station | Pollutant | Source | Valid PM | p95 | p99 | p99.5 review threshold | Tail rows | Tail episodes | Max | Weather incomplete | Coverage 100% | Coverage 75–99% | Coverage 1–74% | Coverage 0% | Coverage unknown |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summaries:
        lines.append(
            f"| {row['station_id']} | {row['pollutant']} | {row['source']} | {row['valid_nonnegative_rows']} | "
            f"{row['p95_ug_m3']:.2f} | {row['p99_ug_m3']:.2f} | {row['p99_5_review_threshold_ug_m3']:.2f} | "
            f"{row['upper_tail_rows_including_ties']} | {row['upper_tail_episodes_with_gap_over_2h']} | {row['max_ug_m3']:.2f} | "
            f"{row['weather_incomplete_rows']} | {row['source_coverage_100_rows']} | {row['source_coverage_75_to_99_rows']} | "
            f"{row['source_coverage_1_to_74_rows']} | {row['source_coverage_zero_rows']} | {row['source_coverage_missing_rows']} |"
        )
    lines.extend([
        "", "## Interpretation", "",
        "Review the flagged rows alongside the original provider response, neighboring timestamps, sensor status, and source coverage before defining any exclusion rule. A multi-hour high episode may be a real event; a single low-coverage aggregate may be less reliable, but neither condition alone establishes invalidity.",
        "Coverage tiers are reported separately: 100%, 75–99%, 1–74%, 0%, and unreported. Unreported source coverage is not treated as 100% or as zero.",
        "", f"Summary CSV: `{summary_path}`.", f"Upper-tail review CSV: `{flagged_path}`.",
    ])
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return total_rows, flagged_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    parser.add_argument("--flagged", type=Path, default=DEFAULT_FLAGGED)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    total, flagged = quality_review(args.input, args.summary, args.flagged, args.report)
    print(f"Reviewed {total:,} candidate rows; flagged {flagged:,} upper-tail rows for review only.")
    print(f"Summary: {args.summary}")
    print(f"Review rows: {args.flagged}")
    print(f"Report: {args.report}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Candidate quality review stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
