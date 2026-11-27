import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from data_pipeline.ingestion.audit import audit_measurements, inventory_rows, month_windows
from data_pipeline.ingestion.openaq_client import OpenAQClient, OpenAQError
from data_pipeline.validation.geography import duplicate_coordinate_groups, response_states


class OpenAQAuditTests(unittest.TestCase):
    def test_month_windows_split_at_calendar_boundaries(self):
        self.assertEqual(
            list(month_windows(date(2025, 2, 20), date(2025, 4, 3))),
            [(date(2025, 2, 20), date(2025, 3, 1)),
             (date(2025, 3, 1), date(2025, 4, 1)),
             (date(2025, 4, 1), date(2025, 4, 3))],
        )

    def test_geography_helpers_detect_inside_state_and_duplicate_coordinates(self):
        self.assertEqual(response_states({"features": [{"attributes": {"ST_NAME": "Bihar"}}]}), ["Bihar"])
        groups = duplicate_coordinate_groups([
            {"station_id": "10", "latitude": "25.12344", "longitude": "85.54321"},
            {"station_id": "11", "latitude": "25.12343", "longitude": "85.54322"},
            {"station_id": "12", "latitude": "26.0", "longitude": "86.0"},
        ])
        self.assertEqual(groups["10"], "10;11")
        self.assertEqual(groups["11"], "10;11")
        self.assertNotIn("12", groups)

    def test_inventory_labels_candidate_and_sensor_metadata(self):
        locations = [{
            "id": 7,
            "name": "Example station",
            "locality": "Example district",
            "coordinates": {"latitude": 25.0, "longitude": 85.0},
            "provider": {"name": "Example provider"},
            "country": {"code": "IN"},
        }]
        sensors = {7: [{
            "id": 70,
            "parameter": {"name": "pm25"},
            "datetimeFirst": {"utc": "2023-01-01T00:00:00Z"},
            "datetimeLast": {"utc": "2024-01-01T00:00:00Z"},
        }]}

        row = inventory_rows(locations, sensors)[0]

        self.assertEqual(row["available_pollutants"], "PM25")
        self.assertEqual(row["sensor_ids"], "70")
        self.assertEqual(row["first_measurement"], "2023-01-01T00:00:00Z")
        self.assertIn("verify Bihar boundary", row["remarks"])
        self.assertEqual(row["selected_for_training"], "no - pending validation")
        self.assertEqual(row["sensor_metadata_status"], "retrieved")

    def test_failed_sensor_lookup_is_not_reported_as_sensor_free(self):
        row = inventory_rows(
            [{"id": 42, "name": "Partial candidate", "coordinates": {}}],
            {},
            {42: "HTTP 500 from sensor endpoint"},
        )[0]

        self.assertEqual(row["hourly_data_available"], "sensor lookup failed")
        self.assertEqual(row["sensor_metadata_status"], "failed; retry")
        self.assertIn("Retry this location", row["remarks"])

    def test_missing_api_key_stops_before_network_access(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(OpenAQError, "OPENAQ_API_KEY is not set"):
                OpenAQClient(api_key=None)

    def test_server_error_includes_body_without_request_headers(self):
        client = OpenAQClient(api_key="test-key")
        response = SimpleNamespace(
            status_code=500,
            headers={"x-request-id": "request-123"},
            text="upstream service unavailable",
            url="https://api.openaq.org/v3/locations?iso=IN",
        )
        client.session.get = lambda *args, **kwargs: response

        with patch("data_pipeline.ingestion.openaq_client.time.sleep"):
            with self.assertRaisesRegex(OpenAQError, "upstream service unavailable") as error:
                client.get_page("locations", {"iso": "IN"})
        self.assertIn("request-123", str(error.exception))
        self.assertNotIn("test-key", str(error.exception))

    def test_measurement_audit_filters_by_station_and_sensor_date(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            sensors_dir = raw_dir / "sensors"
            sensors_dir.mkdir()
            (sensors_dir / "metadata.json").write_text(json.dumps({"results": [
                {"id": 10, "datetimeFirst": {"utc": "2022-01-01T00:00:00Z"}, "datetimeLast": {"utc": "2022-12-31T23:00:00Z"}},
                {"id": 20, "datetimeFirst": {"utc": "2025-01-01T00:00:00Z"}, "datetimeLast": {"utc": "2025-12-31T23:00:00Z"}},
            ]}), encoding="utf-8")

            class FakeClient:
                requested_paths = []

                def iter_results(self, path, params, page_size):
                    self.requested_paths.append(path)
                    yield 1, {"results": []}, b'{"results": []}'

            rows = [
                {"station_id": "1", "sensor_ids": "10;20", "available_pollutants": "PM25;PM10", "hourly_data_available": "pending measurement audit"},
                {"station_id": "2", "sensor_ids": "30", "available_pollutants": "PM25", "hourly_data_available": "pending measurement audit"},
            ]
            client = FakeClient()
            with patch("data_pipeline.ingestion.audit.RAW_DIR", raw_dir):
                report = audit_measurements(client, rows, date(2022, 9, 1), date(2022, 10, 1), {1})

        self.assertEqual(client.requested_paths, ["sensors/10/measurements/hourly"])
        self.assertEqual(report["sensors_skipped_outside_requested_window"], [20])
        self.assertEqual(rows[0]["hourly_data_available"], "no rows returned for requested period")
        self.assertEqual(rows[1]["hourly_data_available"], "pending measurement audit")

    def test_hourly_parser_reads_nested_period_timestamp_and_source_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            sensors_dir = raw_dir / "sensors"
            sensors_dir.mkdir()
            (sensors_dir / "metadata.json").write_text(json.dumps({"results": [{
                "id": 10,
                "datetimeFirst": {"utc": "2022-01-01T00:00:00Z"},
                "datetimeLast": {"utc": "2022-12-31T23:00:00Z"},
            }]}), encoding="utf-8")
            measurement = {
                "value": 25.0,
                "period": {"datetimeFrom": {"utc": "2022-09-13T10:30:00Z"}},
                "coverage": {"percentCoverage": 25.0},
            }

            class FakeClient:
                def iter_results(self, path, params, page_size):
                    payload = {"results": [measurement]}
                    yield 1, payload, json.dumps(payload).encode("utf-8")

            rows = [{"station_id": "1", "sensor_ids": "10", "available_pollutants": "PM25"}]
            with patch("data_pipeline.ingestion.audit.RAW_DIR", raw_dir):
                report = audit_measurements(FakeClient(), rows, date(2022, 9, 1), date(2022, 10, 1), {1})
                self.assertEqual(report["sensor_summaries"][0]["valid_unique_hour_timestamps"], 1)
                self.assertEqual(report["sensor_summaries"][0]["duplicate_rows"], 0)
                self.assertEqual(report["sensor_summaries"][0]["mean_native_hour_coverage_percent"], 25.0)
                self.assertEqual(report["monthly_summaries"][0]["expected_hours"], 720)
                self.assertEqual(report["monthly_summaries"][0]["finite_value_hours"], 1)

                replay = audit_measurements(
                    None, rows, date(2022, 9, 1), date(2022, 10, 1), {1},
                    reuse_raw_run_id=report["measurement_raw_run_id"],
                )

        self.assertEqual(replay["sensor_summaries"][0]["valid_unique_hour_timestamps"], 1)
        self.assertEqual(replay["sensor_summaries"][0]["missing_value_percentage"], 99.86)

    def test_measurement_http_error_is_recorded_without_aborting_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            sensors_dir = raw_dir / "sensors"
            sensors_dir.mkdir()
            (sensors_dir / "metadata.json").write_text(json.dumps({"results": [{
                "id": 10,
                "datetimeFirst": {"utc": "2022-01-01T00:00:00Z"},
                "datetimeLast": {"utc": "2022-12-31T23:00:00Z"},
            }]}), encoding="utf-8")

            class FailingClient:
                def iter_results(self, path, params, page_size):
                    raise OpenAQError("HTTP 500 from measurements endpoint")
                    yield  # Keep this method a generator for the mocked client contract.

            rows = [{"station_id": "1", "sensor_ids": "10", "available_pollutants": "PM25"}]
            with patch("data_pipeline.ingestion.audit.RAW_DIR", raw_dir):
                report = audit_measurements(FailingClient(), rows, date(2022, 9, 1), date(2022, 10, 1), {1})

        self.assertEqual(report["measurement_failures"][0]["sensor_id"], 10)
        self.assertEqual(report["monthly_summaries"][0]["fetch_status"], "failed")
        self.assertIsNone(report["monthly_summaries"][0]["completeness_percent"])
        self.assertEqual(rows[0]["hourly_data_available"], "measurement fetch failed")

    def test_complete_prior_snapshot_is_reused_without_api_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            sensors_dir = raw_dir / "sensors"
            measurements_dir = raw_dir / "measurements"
            sensors_dir.mkdir()
            measurements_dir.mkdir()
            (sensors_dir / "metadata.json").write_text(json.dumps({"results": [{
                "id": 10,
                "parameter": {"name": "pm25"},
                "datetimeFirst": {"utc": "2022-01-01T00:00:00Z"},
                "datetimeLast": {"utc": "2022-12-31T23:00:00Z"},
            }]}), encoding="utf-8")
            payload = {"meta": {"page": 1, "limit": 100, "found": 1}, "results": [{
                "value": 2.0,
                "period": {"datetimeFrom": {"utc": "2022-09-13T10:30:00Z"}},
            }]}
            old_page = measurements_dir / "run-old_sensor-10_2022-09-01_2022-10-01_page-0001.json"
            old_page.write_text(json.dumps(payload), encoding="utf-8")

            class NoNetworkClient:
                def iter_results(self, *args, **kwargs):
                    raise AssertionError("complete snapshot should be reused")
                    yield

            rows = [{"station_id": "1", "sensor_ids": "10", "available_pollutants": "PM25"}]
            with patch("data_pipeline.ingestion.audit.RAW_DIR", raw_dir):
                report = audit_measurements(
                    NoNetworkClient(), rows, date(2022, 9, 1), date(2022, 10, 1), {1},
                    reuse_completed_snapshot_id="old",
                )

        self.assertEqual(report["reused_completed_sensor_ids"], [10])
        self.assertEqual(report["sensor_summaries"][0]["valid_unique_hour_timestamps"], 1)

    def test_month_boundary_overlap_is_assigned_once_and_conflicts_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_dir = Path(directory)
            sensors_dir = raw_dir / "sensors"
            sensors_dir.mkdir()
            (sensors_dir / "metadata.json").write_text(json.dumps({"results": [{
                "id": 10,
                "parameter": {"name": "pm25"},
                "datetimeFirst": {"utc": "2022-01-01T00:00:00Z"},
                "datetimeLast": {"utc": "2022-12-31T23:00:00Z"},
            }]}), encoding="utf-8")
            overlap_stamp = "2022-09-30T23:30:00Z"

            class BoundaryClient:
                def iter_results(self, path, params, page_size):
                    if params["datetime_from"].startswith("2022-09-15"):
                        values = [
                            {"value": 1.0, "coverage": {"percentCoverage": 25.0, "observedCount": 1}, "period": {"datetimeFrom": {"utc": overlap_stamp}}},
                            {"value": 10.0, "period": {"datetimeFrom": {"utc": "2022-09-15T00:30:00Z"}}},
                        ]
                    else:
                        values = [
                            {"value": 2.0, "coverage": {"percentCoverage": 50.0, "observedCount": 2}, "period": {"datetimeFrom": {"utc": overlap_stamp}}},
                            {"value": 3.0, "period": {"datetimeFrom": {"utc": "2022-10-01T00:30:00Z"}}},
                        ]
                    payload = {"results": values}
                    yield 1, payload, json.dumps(payload).encode("utf-8")

            rows = [{"station_id": "1", "sensor_ids": "10", "available_pollutants": "PM25"}]
            with patch("data_pipeline.ingestion.audit.RAW_DIR", raw_dir):
                report = audit_measurements(
                    BoundaryClient(), rows, date(2022, 9, 15), date(2022, 11, 1), {1},
                )

        self.assertEqual(report["boundary_duplicate_rows_total"], 1)
        self.assertEqual(report["boundary_conflicting_values_total"], 1)
        self.assertEqual(report["sensor_summaries"][0]["duplicate_rows"], 0)
        self.assertEqual(report["sensor_summaries"][0]["mean_native_hour_coverage_percent"], 50.0)


if __name__ == "__main__":
    unittest.main()
