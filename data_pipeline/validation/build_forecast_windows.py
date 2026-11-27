"""Materialize complete, source-consistent 72h PM -> 24h PM/weather examples."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PM_FILE = ROOT / "datasets" / "intermediate" / "air_quality_multiyear_candidate.csv"
OUT_DIR = ROOT / "datasets" / "intermediate"
WEATHER = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast-file", type=Path, required=True)
    parser.add_argument("--output-suffix", default="00Z")
    parser.add_argument(
        "--openaq-min-coverage", type=float, choices=(75.0, 100.0), default=None,
        help="Sensitivity run: require this coverage for every OpenAQ PM input/target; unknown-coverage XKDR remains separate and retained.",
    )
    parser.add_argument(
        "--openaq-target-min-coverage", type=float, choices=(75.0, 100.0), default=None,
        help="Sensitivity run: require this coverage for all 24 OpenAQ target labels only; historical inputs remain available.",
    )
    return parser.parse_args()


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def passes_coverage_sensitivity(row: dict[str, str], minimum: float | None) -> bool:
    """Apply an optional reported-coverage sensitivity only to OpenAQ rows."""
    if minimum is None or row.get("source") != "OpenAQ_CPCB_sensor":
        return True
    try:
        coverage = float(row.get("source_coverage_percent", ""))
    except (TypeError, ValueError):
        return False
    return coverage >= minimum


def passes_target_coverage(source: str, coverages: list[float | None], minimum: float | None) -> bool:
    """Filter OpenAQ labels without requiring every historical input to be complete."""
    if minimum is None or source != "OpenAQ_CPCB_sensor":
        return True
    return all(coverage is not None and coverage >= minimum for coverage in coverages)


def main() -> int:
    args = parse_args()
    if not PM_FILE.exists() or not args.forecast_file.exists():
        raise FileNotFoundError(f"Required PM or forecast file is missing: {PM_FILE} / {args.forecast_file}")

    pm: dict[tuple[str, str], dict[datetime, tuple[float, str, float | None]]] = defaultdict(dict)
    names: dict[str, str] = {}
    excluded_openaq_coverage = 0
    for row in read_rows(PM_FILE):
        try:
            value = float(row["value_ug_m3"])
        except (TypeError, ValueError):
            continue
        if value < 0:
            continue
        if not passes_coverage_sensitivity(row, args.openaq_min_coverage):
            excluded_openaq_coverage += 1
            continue
        station, pollutant = row["station_id"], row["pollutant"]
        names[station] = row["station_name"]
        coverage = None
        try:
            coverage = float(row.get("source_coverage_percent", ""))
        except (TypeError, ValueError):
            pass
        pm[(station, pollutant)][parse_utc(row["timestamp_utc"])] = (value, row["source"], coverage)

    forecasts: dict[datetime, dict[tuple[str, datetime], dict[str, str]]] = defaultdict(dict)
    for row in read_rows(args.forecast_file):
        run, valid = parse_utc(row["run_utc"]), parse_utc(row["valid_time_utc"])
        forecasts[run][(row["station_id"], valid)] = row

    fields = ["station_id", "station_name", "pollutant", "issue_time_utc", "pm_source", "source_consistent_96h"]
    fields.extend(f"pm_input_lag_{lag:02d}_ug_m3" for lag in range(72, 0, -1))
    fields.extend(f"pm_target_lead_{lead:02d}_ug_m3" for lead in range(1, 25))
    fields.extend(f"pm_input_coverage_lag_{lag:02d}_percent" for lag in range(72, 0, -1))
    fields.extend(f"pm_target_coverage_lead_{lead:02d}_percent" for lead in range(1, 25))
    fields.extend(f"{variable}_lead_{lead:02d}" for lead in range(1, 25) for variable in WEATHER)

    examples: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    by_group: dict[tuple[str, str, int], int] = Counter()
    for (station, pollutant), series in sorted(pm.items()):
        for run in sorted(forecasts):
            counts["candidate_stream_runs"] += 1
            input_midpoints = [run - timedelta(hours=lag) for lag in range(72, 0, -1)]
            target_midpoints = [run + timedelta(hours=lead) for lead in range(1, 25)]
            input_starts = [stamp - timedelta(minutes=30) for stamp in input_midpoints]
            target_starts = [stamp - timedelta(minutes=30) for stamp in target_midpoints]
            pm_stamps = input_starts + target_starts
            if not all(stamp in series for stamp in pm_stamps):
                counts["incomplete_pm_windows"] += 1
                continue
            sources = {series[stamp][1] for stamp in pm_stamps}
            if len(sources) != 1:
                counts["mixed_source_windows"] += 1
                continue
            target_source = next(iter(sources))
            target_coverages = [series[stamp][2] for stamp in target_starts]
            if not passes_target_coverage(target_source, target_coverages, args.openaq_target_min_coverage):
                counts["coverage_filtered_windows"] += 1
                continue
            weather_rows = []
            for midpoint in target_midpoints:
                current = forecasts[run].get((station, midpoint))
                following = forecasts[run].get((station, midpoint + timedelta(hours=1)))
                if (
                    current is None or following is None
                    or any(current.get(name, "") in ("", "None", "null") for name in WEATHER[:-1])
                    or current.get("precipitation", "") in ("", "None", "null")
                    or following.get("precipitation", "") in ("", "None", "null")
                ):
                    weather_rows = []
                    break
                aligned = dict(current)
                # Open-Meteo precipitation at valid time t is the amount over t-1..t.
                # A PM hour centered at t spans t-0.5..t+0.5, overlapping half
                # of the preceding and following forecast-hour accumulation.
                aligned["precipitation"] = (
                    float(current["precipitation"]) + float(following["precipitation"])
                ) / 2.0
                weather_rows.append(aligned)
            if len(weather_rows) != 24:
                counts["incomplete_forecast_weather_windows"] += 1
                continue

            item: dict[str, Any] = {
                "station_id": station,
                "station_name": names.get(station, ""),
                "pollutant": pollutant,
                "issue_time_utc": run.isoformat().replace("+00:00", "Z"),
                "pm_source": next(iter(sources)),
                "source_consistent_96h": 1,
            }
            for lag, stamp in zip(range(72, 0, -1), input_starts):
                item[f"pm_input_lag_{lag:02d}_ug_m3"] = series[stamp][0]
            for lead, stamp in zip(range(1, 25), target_starts):
                item[f"pm_target_lead_{lead:02d}_ug_m3"] = series[stamp][0]
            for lag, stamp in zip(range(72, 0, -1), input_starts):
                item[f"pm_input_coverage_lag_{lag:02d}_percent"] = series[stamp][2]
            for lead, stamp in zip(range(1, 25), target_starts):
                item[f"pm_target_coverage_lead_{lead:02d}_percent"] = series[stamp][2]
            for lead, row in zip(range(1, 25), weather_rows):
                assert row is not None
                for variable in WEATHER:
                    item[f"{variable}_lead_{lead:02d}"] = row[variable]
            examples.append(item)
            counts["complete_examples"] += 1
            by_group[(station, pollutant, run.year)] += 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUT_DIR / f"forecast_training_windows_{args.output_suffix}.csv"
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(examples)
    annual_rows = [
        {"station_id": station, "pollutant": pollutant, "issue_year": year, "complete_windows": count}
        for (station, pollutant, year), count in sorted(by_group.items())
    ]
    annual_path = OUT_DIR / f"forecast_training_windows_annual_{args.output_suffix}.csv"
    with annual_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["station_id", "pollutant", "issue_year", "complete_windows"])
        writer.writeheader()
        writer.writerows(annual_rows)

    report_path = OUT_DIR / f"forecast_training_windows_{args.output_suffix}.md"
    lines = [
        "# Forecast training-window candidate", "",
        "Each row represents one daily 00Z example: 72 previous PM hourly values, 24 future PM targets, and five weather variables from the same archived forecast run for each target lead. OpenAQ provides exact hourly PM period start/end bounds; the XKDR timestamps are CPCB local-hour period starts. Their one-hour PM interval midpoints align with on-the-hour forecast valid times.",
        "Temperature, humidity, and wind are instantaneous forecast values at each PM interval midpoint. Open-Meteo precipitation is a preceding-hour accumulation, so the PM interval's precipitation feature is the half-hour-overlap-weighted combination of the accumulation ending at the midpoint and the following hour's accumulation. This uses forecast support lead 25 for the final target lead.",
        "Only windows with complete PM periods, aligned five-variable future weather, and one consistent PM source across all 96 periods are included. Historical NASA POWER values are not model inputs because the product is retrospective and has multi-day latency; only issue-time archived forecast covariates are used for future hours.",
        ("Coverage sensitivity: no OpenAQ coverage filter; finite nonnegative values are retained." if args.openaq_min_coverage is None else
         f"Coverage sensitivity: every OpenAQ PM value across the 96-period window must report at least {args.openaq_min_coverage:.0f}% source coverage. XKDR coverage is unreported and remains a separate source stratum; its rows are retained and are not represented as complete."),
        f"OpenAQ PM rows excluded by the coverage sensitivity: {excluded_openaq_coverage}.",
        ("Target-label sensitivity: no additional target-only filter." if args.openaq_target_min_coverage is None else
         f"Target-label sensitivity: all 24 OpenAQ labels must report at least {args.openaq_target_min_coverage:.0f}% coverage; lower-coverage PM history may remain in the input sequence."),
        f"Windows excluded by the target-only coverage sensitivity: {counts['coverage_filtered_windows']}.",
        "This table is a reproducible feature/label candidate, not a training result. Its rows are highly overlapping daily windows; do not treat them as independent random samples. Use chronological splits by issue time, fit transformations on training only, and report the limited holdout size.", "",
        f"Complete examples: {counts['complete_examples']}. Candidate source table: `{PM_FILE}`. Forecast table: `{args.forecast_file}`.",
        f"Window exclusions: incomplete PM={counts['incomplete_pm_windows']}, mixed PM source={counts['mixed_source_windows']}, incomplete forecast weather={counts['incomplete_forecast_weather_windows']}.",
        f"Wide feature/label rows: `{output_path}`. Annual counts: `{annual_path}`.", "",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Complete examples: {counts['complete_examples']}")
    print(f"Windows: {output_path}")
    print(f"Annual counts: {annual_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Window build stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
