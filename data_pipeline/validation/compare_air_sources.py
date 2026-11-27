"""Compare OpenAQ and XKDR hourly values at matching CPCB stations in 2025."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from data_pipeline.ingestion.align_weather import fetch_measurements, get_sensor_inventory

ROOT = Path(__file__).resolve().parents[2]
XKDR_RAW = ROOT / "datasets" / "raw" / "xkdr"
OUT_DIR = ROOT / "datasets" / "intermediate"
MATCHES = {
    7494: "site_5338", 10599: "site_5262", 10823: "site_5370", 301391: "site_5552",
}
OPENAQ_START = date(2025, 2, 20)
OPENAQ_END = date(2026, 11, 24)
IST = ZoneInfo("Asia/Kolkata")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xkdr-run-id", required=True, help="Run folder suffix, e.g. 20261124T192602Z")
    parser.add_argument("--openaq-run-id", default="20261124T174924Z")
    return parser.parse_args()


def corr(left: list[float], right: list[float]) -> float | None:
    if len(left) < 2:
        return None
    mean_left, mean_right = statistics.fmean(left), statistics.fmean(right)
    denom_left = sum((x - mean_left) ** 2 for x in left)
    denom_right = sum((y - mean_right) ** 2 for y in right)
    if denom_left <= 0 or denom_right <= 0:
        return None
    return sum((x - mean_left) * (y - mean_right) for x, y in zip(left, right)) / math.sqrt(denom_left * denom_right)


def summarize_pairs(xkdr: dict, openaq: dict, offset_hours: int) -> dict:
    pairs = []
    for stamp, xrow in xkdr.items():
        o_stamp = stamp + timedelta(hours=offset_hours)
        orow = openaq.get(o_stamp)
        if orow is None:
            continue
        xv, ov = xrow["value"], orow["value"]
        if not (
            isinstance(xv, (int, float)) and math.isfinite(xv) and xv >= 0
            and isinstance(ov, (int, float)) and math.isfinite(ov) and ov >= 0
        ):
            continue
        pairs.append((ov, xv))
    oa = [pair[0] for pair in pairs]
    xk = [pair[1] for pair in pairs]
    differences = [b - a for a, b in pairs]
    return {
        "offset_hours": offset_hours, "matched_pairs": len(pairs),
        "pearson_r": round(corr(oa, xk), 4) if corr(oa, xk) is not None else None,
        "mae_ug_m3": round(statistics.fmean(abs(x) for x in differences), 3) if pairs else None,
        "rmse_ug_m3": round(math.sqrt(statistics.fmean(x * x for x in differences)), 3) if pairs else None,
        "mean_bias_xkdr_minus_openaq": round(statistics.fmean(differences), 3) if pairs else None,
        "median_abs_difference_ug_m3": round(statistics.median(abs(x) for x in differences), 3) if pairs else None,
    }


def main() -> int:
    args = parse_args()
    run_dir = XKDR_RAW / f"run-{args.xkdr_run_id}"
    if not run_dir.is_dir():
        raise FileNotFoundError(f"XKDR raw run folder not found: {run_dir}")
    station_ids = set(MATCHES)
    sensors = get_sensor_inventory(station_ids, OPENAQ_START, OPENAQ_END)
    openaq_rows, duplicates, conflicts = fetch_measurements(sensors, args.openaq_run_id, OPENAQ_START, OPENAQ_END)
    openaq_by_stream: dict[tuple[int, str], dict] = defaultdict(dict)
    for row in openaq_rows:
        timestamp = datetime.fromisoformat(row["pm_period_start_utc"].replace("Z", "+00:00"))
        local = timestamp.astimezone(IST).replace(tzinfo=None)
        if local.year != 2025:
            continue
        pollutant = row["pollutant"]
        openaq_by_stream[(int(row["station_id"]), pollutant)][local] = {
            "value": row["pm_value_ug_m3"], "valid": row["pm_value_valid"],
        }

    results = []
    for openaq_id, xkdr_station in MATCHES.items():
        for pollutant, file_token in (("PM25", "PM25"), ("PM10", "PM10")):
            path = run_dir / f"{xkdr_station}_{file_token}_2025_hourly.csv"
            if not path.exists():
                raise FileNotFoundError(f"Missing XKDR overlap data: {path}")
            with path.open(newline="", encoding="utf-8-sig") as handle:
                xrows = list(csv.DictReader(handle))
            xkdr_by_time = {}
            for row in xrows:
                timestamp = datetime.fromisoformat(row["period_start"])
                try:
                    value = float(row["mean"])
                except (TypeError, ValueError):
                    value = float("nan")
                xkdr_by_time[timestamp] = {"value": value, "unit": row.get("unit", "")}
            ovals = openaq_by_stream.get((openaq_id, pollutant), {})
            summaries = [summarize_pairs(xkdr_by_time, ovals, offset) for offset in (-1, 0, 1)]
            direct = next(row for row in summaries if row["offset_hours"] == 0)
            best = max(summaries, key=lambda row: row["pearson_r"] if row["pearson_r"] is not None else -2)
            results.append({
                "openaq_location_id": openaq_id, "xkdr_station_id": xkdr_station,
                "pollutant": pollutant, "openaq_valid_2025_rows": sum(row["valid"] == 1 for row in ovals.values()),
                "xkdr_valid_2025_rows": sum(math.isfinite(row["value"]) and row["value"] >= 0 for row in xkdr_by_time.values()),
                "exact_ist_label_matches": direct["matched_pairs"],
                "exact_label_pearson_r": direct["pearson_r"], "exact_label_mae_ug_m3": direct["mae_ug_m3"],
                "exact_label_rmse_ug_m3": direct["rmse_ug_m3"],
                "exact_label_bias_xkdr_minus_openaq": direct["mean_bias_xkdr_minus_openaq"],
                "best_offset_hours": best["offset_hours"], "best_offset_pearson_r": best["pearson_r"],
                "best_offset_mae_ug_m3": best["mae_ug_m3"],
                "xkdr_units": next((row["unit"] for row in xrows if row.get("unit")), ""),
            })

    summary_path = OUT_DIR / "source_comparison_2025.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    report = [
        "# OpenAQ and XKDR 2025 source comparison", "",
        f"OpenAQ raw run: `{args.openaq_run_id}`. XKDR raw run: `{args.xkdr_run_id}`.",
        "The compared overlap spans 2025-02-20 through 2025-12-31 local time, limited by OpenAQ's selected audit window. OpenAQ period starts were converted from UTC to Asia/Kolkata; XKDR CPCB timestamps are naive IST on the hour. Values were paired by station, pollutant, and local period-start label. Pearson correlation and error metrics are descriptive agreement measures, not proof the sources are interchangeable.",
        f"OpenAQ cross-month overlap records resolved during extraction: {duplicates} repeats, {conflicts} differing values.", "",
        "| Station | Pollutant | Matched rows | Pearson r (same IST label) | MAE | RMSE | Bias XKDR−OpenAQ | Best lag (h) | r at best lag |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in results:
        report.append(
            f"| {row['openaq_location_id']} / {row['xkdr_station_id']} | {row['pollutant']} | {row['exact_ist_label_matches']} | "
            f"{row['exact_label_pearson_r']} | {row['exact_label_mae_ug_m3']} | {row['exact_label_rmse_ug_m3']} | "
            f"{row['exact_label_bias_xkdr_minus_openaq']} | {row['best_offset_hours']} | {row['best_offset_pearson_r']} |"
        )
    report.extend([
        "", "A strong correlation alone is not sufficient for concatenation. Review the source units, sample counts, interval definitions, bias, outliers, provider provenance, and differences by season and concentration range. If an offset materially improves agreement, investigate timezone or aggregation semantics rather than silently shifting data.",
        "", f"Detailed comparison: `{summary_path}`.", "",
    ])
    report_path = OUT_DIR / "source_comparison_2025.md"
    report_path.write_text("\n".join(report), encoding="utf-8")
    print(f"Compared {len(results)} station/pollutant streams")
    print(f"Summary: {summary_path}")
    print(f"Report: {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Source comparison stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
