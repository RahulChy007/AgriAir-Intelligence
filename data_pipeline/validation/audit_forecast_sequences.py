"""Count leakage-safe daily 72-hour input / 24-hour forecast windows."""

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
WEATHER_DIR = ROOT / "datasets" / "intermediate"
OUT_DIR = WEATHER_DIR
WEATHER = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m", "precipitation")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast-file", type=Path, required=True, help="Full archived forecast hourly CSV")
    return parser.parse_args()


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    if not PM_FILE.exists() or not args.forecast_file.exists():
        raise FileNotFoundError(f"Required candidate or forecast file is missing: {PM_FILE} / {args.forecast_file}")
    pm_by_stream: dict[tuple[str, str], dict[datetime, str]] = defaultdict(dict)
    for row in load_csv(PM_FILE):
        try:
            value = float(row["value_ug_m3"])
        except (TypeError, ValueError):
            continue
        if value < 0:
            continue
        stream = (row["station_id"], row["pollutant"])
        pm_by_stream[stream][parse_utc(row["timestamp_utc"])] = row["source"]

    weather_by_run: dict[datetime, dict[datetime, dict[str, bool]]] = defaultdict(dict)
    for row in load_csv(args.forecast_file):
        run, valid = parse_utc(row["run_utc"]), parse_utc(row["valid_time_utc"])
        values = {name: row.get(name, "") not in ("", "None", "null") for name in WEATHER}
        weather_by_run[run][valid] = values

    run_dates = sorted(weather_by_run)
    stream_rows: list[dict[str, Any]] = []
    annual: dict[tuple[str, str, int], Counter[str]] = defaultdict(Counter)
    for (station, pollutant), periods in sorted(pm_by_stream.items()):
        counts = Counter()
        source_switches = Counter()
        for run in run_dates:
            inputs = [run - timedelta(hours=offset) for offset in range(72, 0, -1)]
            targets = [run + timedelta(hours=lead) for lead in range(1, 25)]
            # Candidate timestamps are PM interval starts (UTC :30); forecast valid times
            # are interval midpoints on the hour, so compare forecast times to PM midpoints.
            input_starts = [stamp - timedelta(minutes=30) for stamp in inputs]
            target_starts = [stamp - timedelta(minutes=30) for stamp in targets]
            input_ok = all(stamp in periods for stamp in input_starts)
            target_ok = all(stamp in periods for stamp in target_starts)
            weather_ok = all(
                valid in weather_by_run[run]
                and all(weather_by_run[run][valid][name] for name in WEATHER[:-1])
                and weather_by_run[run][valid]["precipitation"]
                and valid + timedelta(hours=1) in weather_by_run[run]
                and weather_by_run[run][valid + timedelta(hours=1)]["precipitation"]
                for valid in targets
            )
            passed = input_ok and target_ok and weather_ok
            source_consistent = passed and len({periods[stamp] for stamp in input_starts + target_starts}) == 1
            counts["available_runs"] += 1
            counts["complete_input_72h"] += input_ok
            counts["complete_target_24h"] += target_ok
            counts["complete_forecast_weather_24h"] += weather_ok
            counts["complete_all"] += passed
            counts["complete_source_consistent_96h"] += source_consistent
            if passed:
                sources = {periods[stamp] for stamp in target_starts}
                source_switches["source_mixed_target"] += len(sources) > 1
            annual[(station, pollutant, run.year)]["complete_all"] += passed
            annual[(station, pollutant, run.year)]["source_consistent_96h"] += source_consistent
            annual[(station, pollutant, run.year)]["available_runs"] += 1
        stream_rows.append({
            "station_id": station, "pollutant": pollutant, **counts,
            "complete_window_percent": round(100 * counts["complete_all"] / counts["available_runs"], 2) if counts["available_runs"] else 0,
            "complete_windows_crossing_source_boundary": source_switches["source_mixed_target"],
        })

    annual_rows = [
        {"station_id": station, "pollutant": pollutant, "year": year, **counts}
        for (station, pollutant, year), counts in sorted(annual.items())
    ]
    summary_path = OUT_DIR / "forecast_sequence_feasibility.csv"
    annual_path = OUT_DIR / "forecast_sequence_feasibility_annual.csv"
    write_csv(summary_path, stream_rows)
    write_csv(annual_path, annual_rows)
    report_path = OUT_DIR / "forecast_sequence_feasibility.md"
    lines = [
        "# Forecast sequence feasibility", "",
        "A daily 00Z issue is counted only when a station/pollutant has 72 uninterrupted hourly PM input periods before issue time, 24 uninterrupted hourly PM targets after issue time, instantaneous temperature/RH/wind at all target midpoints, and the two preceding-hour precipitation accumulations needed to overlap each PM interval.",
        "OpenAQ exposes hourly PM interval start/end; XKDR CPCB period_start is on the IST hour. The resulting PM interval spans UTC :30 to :30, so its midpoint matches the on-the-hour weather valid time. Open-Meteo precipitation is a preceding-hour sum; the target PM interval uses half of each adjacent hourly accumulation, requiring the next support lead (lead 25 at the horizon end).",
        f"Forecast runs checked: {len(run_dates)}. Candidate PM file: `{PM_FILE}`. Forecast file: `{args.forecast_file}`.", "",
        "| Station | Pollutant | Runs | Input 72h | Target 24h | Weather 24h | All complete | Source-consistent 96h | Window rate | Mixed-source targets |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in stream_rows:
        lines.append(
            f"| {row['station_id']} | {row['pollutant']} | {row['available_runs']} | {row['complete_input_72h']} | {row['complete_target_24h']} | "
            f"{row['complete_forecast_weather_24h']} | {row['complete_all']} | {row['complete_source_consistent_96h']} | {row['complete_window_percent']}% | {row['complete_windows_crossing_source_boundary']} |"
        )
    lines.extend(["", "Annual counts include complete and source-consistent windows for chronological split design. This audit counts availability only; it does not train a model or establish predictive skill.", ""])
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Sequence review: {report_path}")
    print(f"By stream: {summary_path}")
    print(f"By year: {annual_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Sequence audit stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
