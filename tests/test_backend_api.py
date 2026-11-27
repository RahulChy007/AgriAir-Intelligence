import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main


class BackendApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.inventory = self.root / "station_inventory.csv"
        self.geography = self.root / "geographic_validation.csv"
        self.boundary = self.root / "bihar_boundary.geojson"
        with self.inventory.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "station_id", "station_name", "district", "latitude", "longitude",
                "provider", "country", "available_pollutants", "selected_for_training",
            ])
            writer.writeheader()
            writer.writerow({
                "station_id": "10", "station_name": "Patna Monitor", "district": "Patna",
                "latitude": "25.6", "longitude": "85.1", "provider": "CPCB", "country": "IN",
                "available_pollutants": "PM25;PM10", "selected_for_training": "yes",
            })
            writer.writerow({
                "station_id": "11", "station_name": "Gaya Monitor", "district": "Gaya",
                "latitude": "24.8", "longitude": "85.0", "provider": "CPCB", "country": "IN",
                "available_pollutants": "PM25", "selected_for_training": "no - pending validation",
            })
        with self.geography.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["station_id", "within_bihar", "matched_state", "checked_at_utc"])
            writer.writeheader()
            writer.writerow({"station_id": "10", "within_bihar": "true", "matched_state": "Bihar", "checked_at_utc": "2026-11-24T00:00:00Z"})
            writer.writerow({"station_id": "11", "within_bihar": "false", "matched_state": "Jharkhand", "checked_at_utc": "2026-11-24T00:00:00Z"})
        self.boundary.write_text('{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"ST_NAME":"Bihar"},"geometry":{"type":"Polygon","coordinates":[[[84,24],[86,24],[86,26],[84,26],[84,24]]]}}]}', encoding="utf-8")
        self.project_patch = patch.object(main, "PROJECT_ROOT", self.root)
        self.project_patch.start()
        self.geo_paths_patch = patch.multiple(main, GEOGRAPHIC_VALIDATION=self.geography, BIHAR_BOUNDARY=self.boundary)
        self.geo_paths_patch.start()
        self.env_patch = patch.dict(os.environ, {"AGRIAIR_STATION_INVENTORY": str(self.inventory), "DATABASE_URL": ""})
        self.env_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.env_patch.stop()
        self.geo_paths_patch.stop()
        self.project_patch.stop()
        self.temp_dir.cleanup()

    def test_station_inventory_is_parsed_and_filterable(self):
        response = self.client.get("/api/v1/stations", params={"district": "patna", "pollutant": "pm10"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["station_id"], "10")
        self.assertEqual(response.json()[0]["latitude"], 25.6)
        self.assertEqual(response.json()[0]["available_pollutants"], ["PM25", "PM10"])
        self.assertEqual(response.json()[0]["geography_status"], "inside_bihar")

    def test_selected_filter_does_not_include_unvalidated_candidates(self):
        response = self.client.get("/api/v1/stations", params={"selected_only": "true"})
        self.assertEqual([row["station_id"] for row in response.json()], ["10"])

    def test_forecast_route_refuses_to_serve_unavailable_predictions(self):
        response = self.client.get("/api/v1/forecasts")
        self.assertEqual(response.status_code, 503)
        self.assertIn("No forecast values are being served", response.json()["detail"])

    def test_archived_forecast_demo_is_separate_from_live_forecast_route(self):
        demo = {
            "mode": "archived_replay", "model": "GRU (seed 42)", "station_id": "7494",
            "station_name": "Gaya monitor", "pollutant": "PM10", "issue_time_utc": "2026-11-23T00:00:00Z",
            "pm_source": "OpenAQ_CPCB_sensor", "source_consistent_window": True,
            "note": "Historical replay only", "points": [{"lead_hour": 1, "valid_time_utc": "2026-11-23T01:00:00Z", "prediction_ug_m3": 42.0}],
        }
        with patch.object(main, "generate_archived_replay", return_value=demo):
            response = self.client.get("/api/v1/forecasts/demo", params={"station_id": "7494", "pollutant": "PM10"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "archived_replay")
        self.assertEqual(response.json()["points"][0]["prediction_ug_m3"], 42.0)

    def test_data_status_reports_artifact_readiness_without_claiming_forecast_ready(self):
        (self.root / "datasets" / "intermediate").mkdir(parents=True)
        (self.root / "datasets" / "intermediate" / "forecast_training_windows_00Z.csv").write_text("header\n")
        response = self.client.get("/api/v1/data/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["inventory_station_count"], 2)
        self.assertTrue(response.json()["forecast_windows_available"])
        self.assertFalse(response.json()["forecast_service_ready"])
        self.assertTrue(response.json()["bihar_boundary_available"])
        self.assertEqual(response.json()["stations_inside_bihar"], 1)
        self.assertEqual(response.json()["stations_outside_bihar"], 1)

    def test_boundary_route_serves_local_geojson(self):
        response = self.client.get("/api/v1/geography/bihar-boundary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["type"], "FeatureCollection")
        self.assertEqual(response.json()["features"][0]["properties"]["ST_NAME"], "Bihar")

    def test_database_mode_reads_station_and_geography_records_from_repository(self):
        station = {
            "station_id": "db-10", "station_name": "Database Patna", "district": "Patna",
            "latitude": 25.6, "longitude": 85.1, "provider": "CPCB", "country": "IN",
            "available_pollutants": ["PM25"], "geography_status": "inside_bihar",
            "boundary_matched_state": "Bihar", "geography_checked_at": "2026-11-24T00:00:00+00:00",
        }
        summary = {
            "station_count": 46, "boundary_count": 1, "geography_count": 46,
            "inside_count": 44, "outside_count": 2, "unknown_count": 0,
        }
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://unused"}):
            with patch.object(main.db_repository, "read_stations", return_value=[station]) as read_stations:
                response = self.client.get("/api/v1/stations")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()[0]["station_id"], "db-10")
                read_stations.assert_called_once()
            with patch.object(main.db_repository, "read_data_summary", return_value=summary):
                status = self.client.get("/api/v1/data/status").json()
                self.assertEqual(status["inventory_station_count"], 46)
                self.assertEqual(status["stations_inside_bihar"], 44)
            with patch.object(main.db_repository, "read_boundary", return_value=self.boundary_payload()):
                boundary = self.client.get("/api/v1/geography/bihar-boundary")
                self.assertEqual(boundary.status_code, 200)

    def test_candidate_history_requires_database_and_returns_provenance_page(self):
        unavailable = self.client.get("/api/v1/observation-candidates")
        self.assertEqual(unavailable.status_code, 503)
        row = {
            "station_id": "7494", "station_name": "Gaya", "station_role": "core",
            "pollutant": "PM10", "timestamp_utc": "2022-01-01T00:00:00Z",
            "period_end": "2022-01-01T01:00:00Z", "timestamp_ist": "2022-01-01T05:30:00+05:30",
            "value_ug_m3": 45.82, "source": "XKDR_CPCB_CAAQM", "source_station_id": "site_5338",
            "source_unit": "ug/m3", "source_sample_count": 1, "source_coverage_percent": None,
            "source_period_start": "2022-01-01 05:30:00", "t2m": None, "rh2m": None,
            "ws10m": None, "prectotcorr": None, "t2m_time_coverage_fraction": None,
            "rh2m_time_coverage_fraction": None, "ws10m_time_coverage_fraction": None,
            "prectotcorr_time_coverage_fraction": None, "source_dataset": "air_quality_multiyear_weather_candidate",
        }
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://unused"}):
            with patch.object(main.db_repository, "read_observation_candidates", return_value=([row], 1)) as read_rows:
                response = self.client.get("/api/v1/observation-candidates", params={
                    "station_id": "7494", "pollutant": "PM10", "from": "2022-01-01T00:00:00Z",
                    "to": "2022-01-02T00:00:00Z", "limit": 10, "offset": 0,
                })
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["source"], "XKDR_CPCB_CAAQM")
        self.assertIn("not validated forecast output", payload["note"])
        self.assertEqual(read_rows.call_args.kwargs["station_id"], "7494")

    def test_candidate_history_rejects_unbounded_pages_and_naive_times(self):
        too_many = self.client.get("/api/v1/observation-candidates", params={"limit": 2001})
        self.assertEqual(too_many.status_code, 422)
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql+psycopg://unused"}):
            naive = self.client.get("/api/v1/observation-candidates", params={"from": "2022-01-01T00:00:00"})
            self.assertEqual(naive.status_code, 422)
            reversed_range = self.client.get("/api/v1/observation-candidates", params={
                "from": "2023-01-01T00:00:00Z", "to": "2022-01-01T00:00:00Z",
            })
            self.assertEqual(reversed_range.status_code, 422)

    def boundary_payload(self):
        return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"ST_NAME": "Bihar"}, "geometry": {"type": "Polygon", "coordinates": []}}]}


if __name__ == "__main__":
    unittest.main()
