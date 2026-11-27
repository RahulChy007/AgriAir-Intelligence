"""Fetch the Bihar state polygon from the state GIS boundary layer."""

from __future__ import annotations

import json
import argparse
import sys
import time
from pathlib import Path
from typing import Any

import requests


ROOT = Path(__file__).resolve().parents[2]
QUERY_URL = "https://gis.fmiscwrdbihar.gov.in/arcgis/rest/services/BEAMS/BASE/MapServer/13/query"
RAW_PATH = ROOT / "datasets" / "raw" / "geography" / "bihar-state-layer" / "bihar-boundary-response.json"
OUTPUT_PATH = ROOT / "datasets" / "intermediate" / "bihar_boundary.geojson"


class BoundaryExportError(RuntimeError):
    """Raised when the GIS service cannot provide a validated Bihar polygon."""


def request_boundary(session: requests.Session | None = None) -> bytes:
    session = session or requests.Session()
    params = {
        "where": "ST_NAME='Bihar'",
        "outFields": "ST_NAME",
        "returnGeometry": "true",
        "outSR": "4326",
        "f": "json",
    }
    for attempt in range(4):
        try:
            response = session.get(QUERY_URL, params=params, timeout=(10, 60))
        except requests.RequestException as exc:
            if attempt == 3:
                raise BoundaryExportError(f"GIS request failed after retries: {exc}") from exc
            time.sleep(min(2**attempt, 8))
            continue
        if response.status_code == 429 or response.status_code >= 500:
            if attempt == 3:
                raise BoundaryExportError(f"GIS returned HTTP {response.status_code} after retries")
            time.sleep(min(2**attempt, 8))
            continue
        if response.status_code >= 400:
            raise BoundaryExportError(f"GIS returned HTTP {response.status_code}: {response.text[:300]}")
        return response.content
    raise BoundaryExportError("GIS request did not complete")


def signed_area(ring: list[list[float]]) -> float:
    return sum(
        ring[index][0] * ring[index + 1][1] - ring[index + 1][0] * ring[index][1]
        for index in range(len(ring) - 1)
    ) / 2


def point_in_ring(point: list[float], ring: list[list[float]]) -> bool:
    x, y = point[:2]
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = current[:2]
        x2, y2 = previous[:2]
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
        previous = current
    return inside


def to_geojson(body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BoundaryExportError("GIS response is not valid JSON") from exc
    if payload.get("error"):
        raise BoundaryExportError(f"GIS error: {payload['error']}")
    features = payload.get("features") or []
    bihar_features = [
        feature for feature in features
        if str((feature.get("attributes") or {}).get("ST_NAME", "")).casefold() == "bihar"
    ]
    if len(bihar_features) != 1:
        raise BoundaryExportError(f"Expected one Bihar polygon feature; received {len(bihar_features)}")
    feature = bihar_features[0]
    geometry = feature.get("geometry") or {}
    spatial_reference = geometry.get("spatialReference") or payload.get("spatialReference") or {}
    wkid = spatial_reference.get("latestWkid", spatial_reference.get("wkid"))
    if wkid not in {4326, 4269}:
        raise BoundaryExportError(f"Expected geographic coordinates from outSR=4326; received WKID {wkid!r}")
    rings = geometry.get("rings") or []
    if not rings:
        raise BoundaryExportError("Bihar polygon has no rings")

    outers: list[list[list[float]]] = []
    holes: list[list[list[float]]] = []
    for ring in rings:
        if len(ring) < 4 or ring[0][:2] != ring[-1][:2]:
            raise BoundaryExportError("Bihar polygon contains an invalid or unclosed ring")
        for point in ring:
            if len(point) < 2 or not all(isinstance(value, (int, float)) for value in point[:2]):
                raise BoundaryExportError("Bihar polygon contains invalid coordinates")
            longitude, latitude = point[:2]
            if not 80 <= longitude <= 90 or not 22 <= latitude <= 30:
                raise BoundaryExportError("Boundary coordinates fall outside expected Bihar-region geographic ranges")
        area = signed_area(ring)
        if area < 0:
            outers.append(ring)
        elif area > 0:
            holes.append(ring)
        else:
            raise BoundaryExportError("Bihar polygon contains a zero-area ring")
    if not outers:
        raise BoundaryExportError("Bihar boundary has no clockwise exterior ring")

    polygons = [[outer] for outer in outers]
    outer_areas = [abs(signed_area(outer)) for outer in outers]
    for hole in holes:
        owner = [
            index for index, outer in enumerate(outers)
            if point_in_ring(hole[0], outer)
        ]
        if not owner:
            raise BoundaryExportError("A Bihar polygon interior ring has no containing exterior ring")
        smallest_owner = min(owner, key=lambda index: outer_areas[index])
        polygons[smallest_owner].append(hole)

    geojson_geometry: dict[str, Any]
    if len(polygons) == 1:
        geojson_geometry = {"type": "Polygon", "coordinates": polygons[0]}
    else:
        geojson_geometry = {"type": "MultiPolygon", "coordinates": polygons}
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"ST_NAME": "Bihar"},
            "geometry": geojson_geometry,
        }],
    }


def export_boundary(body: bytes | None = None) -> tuple[Path, Path, dict[str, Any]]:
    body = body if body is not None else request_boundary()
    payload = to_geojson(body)
    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_bytes(body)
    OUTPUT_PATH.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    return RAW_PATH, OUTPUT_PATH, payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay-raw",
        action="store_true",
        help="regenerate GeoJSON from the preserved ArcGIS JSON response without a network request",
    )
    args = parser.parse_args()
    try:
        raw_body = RAW_PATH.read_bytes() if args.replay_raw else None
        raw_path, output_path, payload = export_boundary(raw_body)
    except (OSError, BoundaryExportError) as exc:
        print(f"Bihar boundary export stopped: {exc}", file=sys.stderr)
        return 1
    geometry_type = payload["features"][0]["geometry"]["type"]
    print(f"Source layer: {QUERY_URL}")
    print(f"Geometry: {geometry_type}; features: {len(payload['features'])}")
    print(f"Raw response: {raw_path.relative_to(ROOT)}")
    print(f"Frontend/API GeoJSON: {output_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
