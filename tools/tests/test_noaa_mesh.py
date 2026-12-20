"""Validate ESMF geometry and reduction to model inputs without weather data."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import geopandas as gpd
import netCDF4 as nc
import numpy as np
import shapely
from shapely.geometry import MultiPolygon, box

from tools.prepare_noaa_mesh import prepare


class MeshTests(TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "source.gpkg"
        self.dest = Path(tmp.name) / "forcing"
        # Two disconnected parts share one ID. The larger part encloses a hole.
        ring = box(0, 0, 500, 500).difference(box(100, 100, 200, 200))
        shapes = [
            box(500, 0, 700, 500),
            MultiPolygon([ring, box(900, 0, 1000, 100)]),
            box(700, 0, 900, 500),
        ]
        self.hills = gpd.GeoDataFrame(
            dict(
                link_id=[1, 21, 3],
                divide_id=["B", "A", "A"],
                area_m2=[s.area for s in shapes],
            ),
            geometry=shapes,
            crs=5070,
        )

    def test_elements_and_weights(self) -> None:
        self.hills.to_file(self.path, layer="hillslopes", index=False)
        prepare(self.path, self.dest)
        with (
            np.load(self.dest / "mapping.npz", allow_pickle=False) as data,
            nc.Dataset(self.dest / "mesh.nc") as mesh,
        ):
            np.testing.assert_array_equal(data["stream_id"], [3, 21, 1])
            np.testing.assert_array_equal(data["divide"], ["A", "A", "B"])
            self.assertEqual(mesh.gridType, "unstructured")
            self.assertEqual(mesh["nodeCoords"].units, "degrees")
            nodes = mesh["nodeCoords"][:].data
            edges = mesh["elementConn"][:].data
            self.assertEqual(edges.min(), 1)
            self.assertEqual(edges.max(), len(nodes))
            self.assertTrue((mesh["numElementConn"][:] == 3).all())
            vertices = nodes[edges - 1]
            np.testing.assert_array_equal(vertices.mean(axis=1), data["centers"])
            np.testing.assert_array_equal(mesh["centerCoords"][:], data["centers"])
            owner = data["owner"]
            weights = data["weight"]
            self.assertTrue((weights > 0).all())
            np.testing.assert_allclose(np.bincount(owner, weights), np.ones(3))
            np.testing.assert_allclose(
                np.bincount(owner, data["area"]), data["hill_area"], rtol=1e-5
            )
            # An element field in mm/s converts to m/s in per-divide link order.
            field = np.array([1.0, 2.0, 3.0])[owner]
            np.testing.assert_allclose(
                np.bincount(owner, weights * field / 1000), [0.001, 0.002, 0.003]
            )
            triangles = shapely.polygons(vertices)
            self.assertTrue(shapely.is_ccw(shapely.get_exterior_ring(triangles)).all())
            outline = shapely.union_all(triangles[owner == 1])
            expected = shapely.set_precision(self.hills.to_crs(4326).geometry[1], 1e-10)
            self.assertTrue(outline.equals(expected))
        config = (self.dest / "config.yml").read_text()
        self.assertIn('GeogridIn: "./mesh.nc"', config)
        with self.assertRaises(FileExistsError):
            prepare(self.path, self.dest)

    def test_divide_baseline(self) -> None:
        # Hydrofabric areas are separate from the areas used to weight triangles.
        frame = gpd.GeoDataFrame(
            dict(divide_id=["b", "a"], area_m2=[9e4, 1.1e5]),
            geometry=[box(0, 0, 200, 500), box(200, 0, 400, 500)],
            crs=5070,
        )
        frame.to_file(self.path, layer="divides", index=False)
        prepare(self.path, self.dest, layer="divides")
        with np.load(self.dest / "mapping.npz", allow_pickle=False) as data:
            np.testing.assert_array_equal(data["divide"], ["a", "b"])
            np.testing.assert_array_equal(data["hill_area"], [1.1e5, 9e4])
            np.testing.assert_allclose(
                np.bincount(data["owner"], data["area"]), [1e5, 1e5], rtol=1e-5
            )

    def test_missing_assignment(self) -> None:
        self.hills.loc[2, "divide_id"] = None
        self.hills.to_file(self.path, layer="hillslopes", index=False)
        with self.assertRaises(ValueError):
            prepare(self.path, self.dest)
        self.assertFalse(self.dest.exists())

    def test_duplicate_ids(self) -> None:
        self.hills.loc[2, "link_id"] = 1
        self.hills.to_file(self.path, layer="hillslopes", index=False)
        with self.assertRaisesRegex(ValueError, "Duplicate link_id"):
            prepare(self.path, self.dest)
