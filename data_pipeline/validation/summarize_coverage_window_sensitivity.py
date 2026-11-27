"""Compare source-consistent forecast-window counts across coverage policies."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
INTERMEDIATE = ROOT / "datasets/intermediate"
DEFAULT_INPUTS = {
    "all_valid": INTERMEDIATE / "forecast_training_windows_00Z.csv",
    "openaq_ge75": INTERMEDIATE / "forecast_training_windows_00Z_openaq_ge75.csv",
    "openaq_100": INTERMEDIATE / "forecast_training_windows_00Z_openaq_100.csv",
    "target_ge75": INTERMEDIATE / "forecast_training_windows_00Z_target_ge75.csv",
    "target_100": INTERMEDIATE / "forecast_training_windows_00Z_target_100.csv",
}
DEFAULT_CSV = INTERMEDIATE / "forecast_window_coverage_sensitivity.csv"
DEFAULT_REPORT = ROOT / "documentation/research/coverage_window_sensitivity.md"


def read_groups(path: Path) -> Counter[tuple[str, str, str, str]]:
    groups: Counter[tuple[str, str, str, str]] = Counter()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            groups[(row["pm_source"], row["station_id"], row["pollutant"], row["issue_time_utc"][:4])] += 1
    return groups


def summarize(inputs: dict[str, Path], output_csv: Path, report_path: Path) -> dict[str, Any]:
    groups = {name: read_groups(path) for name, path in inputs.items()}
    all_keys = sorted(set().union(*(counter.keys() for counter in groups.values())))
    policies = list(inputs)
    fields = ["source", "station_id", "pollutant", "issue_year", *[f"{name}_windows" for name in policies]]
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for key in all_keys:
            source, station, pollutant, year = key
            writer.writerow({
                "source": source, "station_id": station, "pollutant": pollutant, "issue_year": year,
                **{f"{name}_windows": groups[name].get(key, 0) for name in policies},
            })

    totals = {name: sum(counter.values()) for name, counter in groups.items()}
    openaq = {
        name: sum(count for (source, _station, _pollutant, _year), count in counter.items() if source == "OpenAQ_CPCB_sensor")
        for name, counter in groups.items()
    }
    xkdr = {
        name: sum(count for (source, _station, _pollutant, _year), count in counter.items() if source == "XKDR_CPCB_CAAQM")
        for name, counter in groups.items()
    }
    base = totals["all_valid"]
    summary = {"totals": totals, "openaq": openaq, "xkdr": xkdr, "groups": len(all_keys)}
    lines = [
        "# Forecast-window coverage sensitivity", "",
        "This is an availability sensitivity, not a model evaluation. Each variant requires a window's 72 PM inputs and 24 PM targets to be contiguous, source-consistent, and supported by the archived weather. The coverage policies apply to every OpenAQ PM period in that 96-hour sequence; XKDR coverage is unreported, so XKDR stays in a separate stratum and is unchanged.", "",
        "| PM coverage policy | Complete windows | OpenAQ windows | XKDR windows | Change vs all-valid |",
        "|---|---:|---:|---:|---:|",
    ]
    labels = [
        ("all_valid", "All finite, nonnegative PM; retain reported coverage metadata"),
        ("openaq_ge75", "OpenAQ ≥75% on all 96 PM hours; XKDR unknown retained"),
        ("openaq_100", "OpenAQ 100% on all 96 PM hours; XKDR unknown retained"),
        ("target_ge75", "OpenAQ targets ≥75%; history retained; XKDR unknown retained"),
        ("target_100", "OpenAQ targets 100%; history retained; XKDR unknown retained"),
    ]
    for policy, label in labels:
        delta = totals[policy] - base
        pct = 100 * delta / base if base else 0.0
        lines.append(f"| {label} | {totals[policy]:,} | {openaq[policy]:,} | {xkdr[policy]:,} | {delta:+,} ({pct:+.1f}%) |")
    lines.extend([
        "", "## OpenAQ coverage impact by station and pollutant", "",
        "| Station | Pollutant | All-valid | OpenAQ ≥75% | OpenAQ 100% |",
        "|---:|---|---:|---:|---:|",
    ])
    station_keys = sorted({(station, pollutant) for source, station, pollutant, _year in all_keys if source == "OpenAQ_CPCB_sensor"})
    for station, pollutant in station_keys:
        counts = {}
        for policy in groups:
            counts[policy] = sum(value for (source, sid, pol, _year), value in groups[policy].items()
                                 if source == "OpenAQ_CPCB_sensor" and sid == station and pol == pollutant)
        lines.append(f"| {station} | {pollutant} | {counts['all_valid']} | {counts['openaq_ge75']} | {counts['openaq_100']} |")
    lines.extend([
        "", "## Interpretation", "",
        "The ≥75% and 100% rules are sensitivity scenarios, not selected exclusions. Requiring every input and target hour in a 96-hour window to meet a threshold has a compounding effect. Target-only rules test label completeness while retaining available history; they do not assert that low-coverage inputs are harmless. None of these counts mean excluded measurements are invalid. All existing periods have already informed development and must not be called an untouched test set.",
        "For exploratory development, keep finite nonnegative values and carry coverage as quality metadata. For future evaluation, compare target-coverage scenarios on the same forecasts, report input-coverage strata separately, and keep XKDR's unknown coverage distinct. Do not choose a rule based on the model score.",
        "", "Input variants:", *[f"- `{path}`" for path in inputs.values()],
        f"Detailed counts: `{output_csv}`.",
    ])
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all-valid", type=Path, default=DEFAULT_INPUTS["all_valid"])
    parser.add_argument("--openaq-ge75", type=Path, default=DEFAULT_INPUTS["openaq_ge75"])
    parser.add_argument("--openaq-100", type=Path, default=DEFAULT_INPUTS["openaq_100"])
    parser.add_argument("--target-ge75", type=Path, default=DEFAULT_INPUTS["target_ge75"])
    parser.add_argument("--target-100", type=Path, default=DEFAULT_INPUTS["target_100"])
    parser.add_argument("--output-csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    inputs = {"all_valid": args.all_valid, "openaq_ge75": args.openaq_ge75, "openaq_100": args.openaq_100,
              "target_ge75": args.target_ge75, "target_100": args.target_100}
    result = summarize(inputs, args.output_csv, args.report)
    print(f"All-valid windows: {result['totals']['all_valid']}")
    print(f"OpenAQ >=75% windows: {result['openaq']['openaq_ge75']}")
    print(f"OpenAQ 100% windows: {result['openaq']['openaq_100']}")
    print(f"OpenAQ target-only >=75% windows: {result['openaq']['target_ge75']}")
    print(f"OpenAQ target-only 100% windows: {result['openaq']['target_100']}")
    print(f"Report: {args.report}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, KeyError, ValueError) as exc:
        print(f"Coverage-window summary stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)
