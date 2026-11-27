"""Write a conservative complete-case PM/weather observation table."""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "datasets" / "intermediate" / "pm_weather_aligned.csv"
OUTPUT = ROOT / "datasets" / "intermediate" / "pm_weather_preprocessed.csv"
SUMMARY = ROOT / "datasets" / "intermediate" / "preprocessing_counts.csv"
WEATHER = ("T2M", "RH2M", "WS10M", "PRECTOTCORR")


def main() -> int:
    if not SOURCE.exists():
        raise FileNotFoundError(f"Aligned input is missing: {SOURCE}")
    counts: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: {"input_rows": 0, "invalid_pm": 0, "incomplete_weather": 0, "kept_rows": 0})
    kept = 0
    with SOURCE.open(newline="", encoding="utf-8") as source, OUTPUT.open("w", newline="", encoding="utf-8") as target:
        reader = csv.DictReader(source)
        fields = list(reader.fieldnames or [])
        writer = csv.DictWriter(target, fieldnames=fields + ["record_class"])
        writer.writeheader()
        for row in reader:
            key = (row["station_id"], row["pollutant"])
            counts[key]["input_rows"] += 1
            if row["pm_value_valid"] != "1":
                counts[key]["invalid_pm"] += 1
                continue
            if any(float(row[f"{name}_time_coverage_fraction"]) < 0.9999 for name in WEATHER):
                counts[key]["incomplete_weather"] += 1
                continue
            row["record_class"] = "retrospective_aligned_observation"
            writer.writerow(row)
            counts[key]["kept_rows"] += 1
            kept += 1
    summary_rows = [
        {"station_id": station, "pollutant": pollutant, **values}
        for (station, pollutant), values in sorted(counts.items())
    ]
    with SUMMARY.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary_rows[0]))
        writer.writeheader()
        writer.writerows(summary_rows)
    print(f"Input rows: {sum(row['input_rows'] for row in summary_rows)}")
    print(f"Kept complete-case rows: {kept}")
    print(f"Preprocessed observations: {OUTPUT}")
    print(f"Removal counts: {SUMMARY}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Preprocessing stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
