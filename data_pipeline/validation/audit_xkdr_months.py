"""Calculate monthly valid-hour coverage from a saved XKDR annual audit run."""

from __future__ import annotations

import argparse
import calendar
import csv
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RAW_ROOT = ROOT / "datasets" / "raw" / "xkdr"
OUT_DIR = ROOT / "datasets" / "intermediate"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, help="XKDR raw run directory suffix")
    parser.add_argument("--from-year", type=int, required=True)
    parser.add_argument("--to-year-exclusive", type=int, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    raw_dir = RAW_ROOT / f"run-{args.run_id}"
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"XKDR raw run directory not found: {raw_dir}")
    if args.to_year_exclusive <= args.from_year:
        raise ValueError("--to-year-exclusive must be later than --from-year")
    month_rows: list[dict[str, Any]] = []
    for path in sorted(raw_dir.glob("*_hourly.csv")):
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        if not rows:
            continue
        station_id, pollutant, year_token = path.stem.removesuffix("_hourly").rsplit("_", 2)
        year = int(year_token)
        if not args.from_year <= year < args.to_year_exclusive:
            continue
        by_month: dict[int, list[dict[str, str]]] = defaultdict(list)
        for row in rows:
            stamp = datetime.fromisoformat(row["period_start"])
            if stamp.year == year:
                by_month[stamp.month].append(row)
        for month in range(1, 13):
            days = calendar.monthrange(year, month)[1]
            expected = days * 24
            values = by_month.get(month, [])
            timestamps = {row.get("period_start", "") for row in values}
            valid = 0
            for row in values:
                try:
                    value = float(row["mean"])
                    if value >= 0 and value < float("inf"):
                        valid += 1
                except (KeyError, ValueError):
                    pass
            month_rows.append({
                "xkdr_station_id": station_id, "pollutant": pollutant,
                "year": year, "month": f"{month:02d}", "expected_hours": expected,
                "returned_rows": len(values), "unique_period_starts": len(timestamps),
                "duplicate_rows": len(values) - len(timestamps), "valid_hours": valid,
                "coverage_percent": round(100 * valid / expected, 2),
                "below_70_percent": int(100 * valid / expected < 70),
            })
    if not month_rows:
        raise ValueError("No annual XKDR measurement files found for this run and year range")
    output = OUT_DIR / f"xkdr_monthly_completeness_{args.from_year}_{args.to_year_exclusive}.csv"
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(month_rows[0]))
        writer.writeheader()
        writer.writerows(month_rows)
    low = [row for row in month_rows if row["below_70_percent"]]
    lines = [
        "# XKDR monthly completeness audit", "",
        f"XKDR raw run: `{args.run_id}`. Calendar years: {args.from_year}–{args.to_year_exclusive - 1} (IST).",
        f"Monthly sensor streams: {len(month_rows)}. Months below 70% valid nonnegative hourly means: {len(low)}.",
        "Coverage denominator is the full calendar-month hour count. This matches the project screen and does not remove suspected instrument outages or validate the readings.", "",
        "| XKDR station | Pollutant | Year | Months <70% | Minimum month | Average monthly coverage |",
        "|---|---|---:|---:|---:|---:|",
    ]
    grouped: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in month_rows:
        grouped[(row["xkdr_station_id"], row["pollutant"], row["year"])].append(row)
    for (station, pollutant, year), rows in sorted(grouped.items()):
        lows = [row for row in rows if row["below_70_percent"]]
        minimum = min(rows, key=lambda row: row["coverage_percent"])
        avg = round(sum(row["coverage_percent"] for row in rows) / len(rows), 2)
        lines.append(f"| {station} | {pollutant} | {year} | {len(lows)} | {minimum['month']} ({minimum['coverage_percent']}%) | {avg}% |")
    lines.extend([
        "", "Months below the screening threshold:", "",
    ])
    for row in low:
        lines.append(f"- {row['xkdr_station_id']} {row['pollutant']} {row['year']}-{row['month']}: {row['coverage_percent']}%")
    lines.extend(["", f"Detailed monthly values: `{output}`.", ""])
    report = OUT_DIR / f"xkdr_monthly_completeness_{args.from_year}_{args.to_year_exclusive}.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {len(month_rows)} station-month rows")
    print(f"Months below 70%: {len(low)}")
    print(f"Report: {report}")
    print(f"Monthly table: {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as exc:
        print(f"Monthly audit stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
