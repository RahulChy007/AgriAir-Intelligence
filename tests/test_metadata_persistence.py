import csv
from pathlib import Path

from backend.db.models import Base
from backend.db.repository import normalize_candidate_timezones
from data_pipeline.validation.import_metadata import BOUNDARY, GEOGRAPHY, INVENTORY, load_artifacts
from data_pipeline.validation.import_observation_candidates import map_row
from data_pipeline.validation.review_candidate_quality import linear_quantile, quality_review
from data_pipeline.validation.build_forecast_windows import passes_coverage_sensitivity, passes_target_coverage
from data_pipeline.validation.summarize_coverage_window_sensitivity import summarize


def test_database_schema_includes_postgis_and_forecast_entities():
    assert {"stations", "state_boundaries", "station_geography_checks", "observation_candidates", "model_releases", "forecast_runs", "forecast_values"} <= set(Base.metadata.tables)
    assert Base.metadata.tables["stations"].c.point.type.srid == 4326
    assert Base.metadata.tables["state_boundaries"].c.geometry.type.srid == 4326


def test_audited_artifacts_map_to_database_records():
    stations, checks, boundaries = load_artifacts(INVENTORY, GEOGRAPHY, BOUNDARY)
    assert len(stations) == 46
    assert sum(check["within_bihar"] is True for check in checks) == 44
    assert sum(check["within_bihar"] is False for check in checks) == 2
    assert len(boundaries) == 1
    assert boundaries[0]["state_name"] == "Bihar"
    assert stations[0]["point"] if "point" in stations[0] else stations[0]["latitude"] is not None


def test_coordinate_validation_rejects_invalid_location(tmp_path: Path):
    inventory = tmp_path / "stations.csv"
    inventory.write_text(
        "station_id,station_name,latitude,longitude\ninvalid,Invalid,91,84\n", encoding="utf-8"
    )
    try:
        load_artifacts(inventory, GEOGRAPHY, BOUNDARY)
    except ValueError as exc:
        assert "outside WGS84 bounds" in str(exc)
    else:
        raise AssertionError("invalid coordinates must be rejected")


def test_candidate_row_mapping_preserves_sources_times_and_missing_weather():
    mapped = map_row({
        "station_id": "7494", "station_name": "Gaya", "station_role": "core",
        "timestamp_utc": "2021-12-31T18:30:00Z", "period_end_utc": "2021-12-31T19:30:00Z",
        "timestamp_ist": "2022-01-01T00:00:00+05:30", "pollutant": "PM10",
        "value_ug_m3": "45.82", "source": "XKDR_CPCB_CAAQM", "source_station_id": "site_5338",
        "source_unit": "µg/m³", "source_sample_count": "1", "source_coverage_percent": "",
        "source_period_start": "2022-01-01 00:00:00", "T2M": "", "RH2M": "",
        "WS10M": "", "PRECTOTCORR": "", "T2M_time_coverage_fraction": "",
        "RH2M_time_coverage_fraction": "", "WS10M_time_coverage_fraction": "",
        "PRECTOTCORR_time_coverage_fraction": "",
    }, 2)
    assert mapped["station_id"] == "7494"
    assert mapped["source"] == "XKDR_CPCB_CAAQM"
    assert mapped["timestamp_utc"].utcoffset().total_seconds() == 0
    assert mapped["timestamp_ist"].utcoffset().total_seconds() == 19800
    assert mapped["value_ug_m3"] == 45.82
    assert mapped["t2m"] is None


def test_candidate_row_mapping_rejects_missing_required_pm_value():
    try:
        map_row({"station_id": "7494", "pollutant": "PM10", "source": "source", "timestamp_utc": "2022-01-01T00:00:00Z", "value_ug_m3": ""}, 12)
    except ValueError as exc:
        assert "Required PM value is empty" in str(exc)
    else:
        raise AssertionError("missing PM values must be rejected")


def test_database_response_normalizes_named_timezones():
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    row = normalize_candidate_timezones({
        "timestamp_utc": datetime.fromisoformat("2026-10-27T08:00:00+05:30"),
        "period_end": datetime.fromisoformat("2026-10-27T09:00:00+05:30"),
        "timestamp_ist": datetime.fromisoformat("2026-10-27T08:00:00+05:30"),
    })
    assert row["timestamp_utc"].isoformat() == "2026-10-27T02:30:00+00:00"
    assert row["period_end"].isoformat() == "2026-10-27T03:30:00+00:00"
    assert row["timestamp_ist"].tzinfo == ZoneInfo("Asia/Kolkata")
    assert row["timestamp_utc"].tzinfo == timezone.utc


def test_empirical_quantile_quality_review_flags_without_dropping_data(tmp_path: Path):
    source = tmp_path / "candidate.csv"
    fields = ["station_id", "pollutant", "source", "timestamp_utc", "value_ug_m3",
              "T2M", "RH2M", "WS10M", "PRECTOTCORR", "source_coverage_percent", "source_station_id"]
    with source.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for index, value in enumerate([1, 2, 3, 4, 100]):
            writer.writerow({
                "station_id": "7494", "pollutant": "PM10", "source": "test-source",
                "timestamp_utc": f"2026-01-01T0{index}:00:00Z", "value_ug_m3": value,
                "T2M": "" if index == 4 else "20", "RH2M": "70", "WS10M": "1", "PRECTOTCORR": "0",
                "source_coverage_percent": "25" if index == 4 else "100", "source_station_id": "sensor-a",
            })
    summary, flagged, report = tmp_path / "summary.csv", tmp_path / "tail.csv", tmp_path / "report.md"
    assert linear_quantile([1, 2, 3, 4], 0.5) == 2.5
    assert quality_review(source, summary, flagged, report) == (5, 1)
    with flagged.open(newline="", encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert rows[0]["value_ug_m3"] == "100"
    assert rows[0]["source_coverage_percent"] == "25"
    assert rows[0]["review_reason"].endswith("review_only_not_invalid")
    text = report.read_text(encoding="utf-8")
    assert "not regulatory limits" in text
    assert "not classified as erroneous" in text
    with summary.open(newline="", encoding="utf-8-sig") as stream:
        summary_row = next(csv.DictReader(stream))
    assert summary_row["source_coverage_100_rows"] == "4"
    assert summary_row["source_coverage_1_to_74_rows"] == "1"


def test_coverage_sensitivity_is_source_specific_and_retains_unknown_source_coverage():
    assert passes_coverage_sensitivity({"source": "OpenAQ_CPCB_sensor", "source_coverage_percent": "75"}, 75)
    assert not passes_coverage_sensitivity({"source": "OpenAQ_CPCB_sensor", "source_coverage_percent": "50"}, 75)
    assert passes_coverage_sensitivity({"source": "OpenAQ_CPCB_sensor", "source_coverage_percent": "100"}, 100)
    assert passes_coverage_sensitivity({"source": "XKDR_CPCB_CAAQM", "source_coverage_percent": ""}, 100)
    assert passes_target_coverage("OpenAQ_CPCB_sensor", [75.0, 100.0], 75)
    assert not passes_target_coverage("OpenAQ_CPCB_sensor", [75.0, 74.9], 75)
    assert passes_target_coverage("XKDR_CPCB_CAAQM", [None, None], 100)


def test_window_sensitivity_summary_keeps_unknown_source_as_separate_stratum(tmp_path: Path):
    fields = ["pm_source", "station_id", "pollutant", "issue_time_utc"]
    row_open = {"pm_source": "OpenAQ_CPCB_sensor", "station_id": "7494", "pollutant": "PM10", "issue_time_utc": "2026-01-01T00:00:00Z"}
    row_xkdr = {"pm_source": "XKDR_CPCB_CAAQM", "station_id": "7494", "pollutant": "PM10", "issue_time_utc": "2025-01-01T00:00:00Z"}
    names = ("all_valid", "openaq_ge75", "openaq_100", "target_ge75", "target_100")
    paths = {name: tmp_path / f"{name}.csv" for name in names}
    variants = (("all_valid", [row_open, row_xkdr]), ("openaq_ge75", [row_xkdr]),
                ("openaq_100", [row_xkdr]), ("target_ge75", [row_open, row_xkdr]),
                ("target_100", [row_xkdr]))
    for name, rows in variants:
        with paths[name].open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    result = summarize(paths, tmp_path / "counts.csv", tmp_path / "report.md")
    assert result["totals"] == {"all_valid": 2, "openaq_ge75": 1, "openaq_100": 1, "target_ge75": 2, "target_100": 1}
    assert result["openaq"]["openaq_100"] == 0
    assert result["xkdr"]["openaq_100"] == 1
