import json
import unittest

from data_pipeline.validation.fetch_bihar_boundary import BoundaryExportError, to_geojson


class BiharBoundaryTests(unittest.TestCase):
    def test_esri_rings_convert_to_geojson_polygon_with_hole(self):
        exterior = [[84, 24], [84, 26], [86, 26], [86, 24], [84, 24]]
        interior = [[84.5, 24.5], [85.5, 24.5], [85.5, 25.5], [84.5, 25.5], [84.5, 24.5]]
        body = json.dumps({
            "features": [{
                "attributes": {"ST_NAME": "Bihar"},
                "geometry": {"rings": [exterior, interior], "spatialReference": {"wkid": 4326}},
            }],
        }).encode()

        result = to_geojson(body)

        feature = result["features"][0]
        self.assertEqual(feature["properties"]["ST_NAME"], "Bihar")
        self.assertEqual(feature["geometry"]["type"], "Polygon")
        self.assertEqual(len(feature["geometry"]["coordinates"]), 2)

    def test_rejects_non_geographic_geometry(self):
        body = json.dumps({
            "features": [{
                "attributes": {"ST_NAME": "Bihar"},
                "geometry": {"rings": [[[1, 1], [1, 2], [2, 2], [1, 1]]], "spatialReference": {"wkid": 3857}},
            }],
        }).encode()
        with self.assertRaisesRegex(BoundaryExportError, "WKID"):
            to_geojson(body)


if __name__ == "__main__":
    unittest.main()
