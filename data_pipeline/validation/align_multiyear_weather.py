"""Interval-align extended NASA POWER weather to the multi-year PM candidate."""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from data_pipeline.ingestion.align_weather import merge_weather
from data_pipeline.ingestion.weather_audit import PARAMETERS

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "datasets" / "intermediate"
AIR_PATH = OUT_DIR / "air_quality_multiyear_candidate.csv"
WEATHER_PATH = OUT_DIR / "weather_hourly_2022_2026.csv"


def load_weather() -> dict[int, dict[datetime, dict[str, float | None]]]:
    data: dict[int, dict[datetime, dict[str, float | None]]] = defaultdict(dict)
    with WEATHER_PATH.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            timestamp = datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00"))
            values = {name: float(row[name]) if row.get(name, "") else None for name in PARAMETERS}
            data[int(row["station_id"])][timestamp] = values
    return data


def main() -> int:
    if not AIR_PATH.exists() or not WEATHER_PATH.exists():
        raise FileNotFoundError("Build the multi-year air table and extended NASA POWER weather table first")
    weather = load_weather()
    counts: dict[tuple[int, str, str], dict[str, int]] = defaultdict(lambda: {"rows": 0, "complete_weather_rows": 0})
    output_path = OUT_DIR / "air_quality_multiyear_weather_candidate.csv"
    with AIR_PATH.open(newline="", encoding="utf-8") as air, output_path.open("w", newline="", encoding="utf-8") as output:
        reader = csv.DictReader(air)
        fields = list(reader.fieldnames or []) + list(PARAMETERS) + [f"{name}_time_coverage_fraction" for name in PARAMETERS]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for row in reader:
            start = datetime.fromisoformat(row["timestamp_utc"].replace("Z", "+00:00"))
            end = datetime.fromisoformat(row["period_end_utc"].replace("Z", "+00:00"))
            values, fractions = merge_weather(start, end, weather.get(int(row["station_id"]), {}))
            row.update(values)
            row.update({f"{name}_time_coverage_fraction": round(fractions[name], 4) for name in PARAMETERS})
            writer.writerow(row)
            key = (int(row["station_id"]), row["pollutant"], row["source"])
            counts[key]["rows"] += 1
            if all(fractions[name] >= 0.9999 for name in PARAMETERS):
                counts[key]["complete_weather_rows"] += 1

    summary = [
        {"station_id": station, "pollutant": pollutant, "source": source, **metrics,
         "complete_weather_percent": round(100 * metrics["complete_weather_rows"] / metrics["rows"], 2) if metrics["rows"] else 0}
        for (station, pollutant, source), metrics in sorted(counts.items())
    ]
    summary_path = OUT_DIR / "air_quality_multiyear_weather_summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    report = [
        "# Multi-year PM/weather interval-alignment candidate", "",
        f"PM source table: `{AIR_PATH}`. Historical weather: `{WEATHER_PATH}`.",
        "Each PM interval is aligned against the NASA POWER hourly intervals using duration overlap. Temperature, humidity, and wind are weighted averages; precipitation is integrated over the PM interval. Rows retain variable-specific time-coverage fractions.",
        "", "| Station | Pollutant | PM source | Rows | Complete weather rows | Coverage |",
        "|---:|---|---|---:|---:|---:|",
    ]
    for row in summary:
        report.append(f"| {row['station_id']} | {row['pollutant']} | {row['source']} | {row['rows']} | {row['complete_weather_rows']} | {row['complete_weather_percent']}% |")
    report.extend([
        "", "This preserves retrospective weather only. It must not be used as future weather at forecast time; archived ECMWF single-run covariates are maintained separately. This table remains a candidate pending source and preprocessing review.",
        "", f"Aligned candidate: `{output_path}`. Summary: `{summary_path}`.", "",
    ])
    report_path = OUT_DIR / "air_quality_multiyear_weather_candidate.md"
    report_path.write_text("\n".join(report), encoding="utf-8")
    print(f"Aligned PM rows: {sum(item['rows'] for item in summary)}")
    print(f"Report: {report_path}")
    print(f"Summary: {summary_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Multi-year weather alignment stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
