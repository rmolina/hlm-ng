"""Exercise H90 preparation on a few synthetic three-arcsecond cells."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString, Polygon, box

from tools.export_networks import NgHlmDomains
from tools.prepare_h90m import (
    connected_owners,
    prepare,
    repair_hillslopes,
    upstream_ids,
)


class HydrographyTests(TestCase):
    def test_upstream_selection(self) -> None:
        self.assertEqual(upstream_ids([4, 2, 3, 1], [5, 3, 4, 3], 3), [1, 2, 3])
        with self.assertRaises(ValueError):
            upstream_ids([1, 2], [2, 1], 1)
        with self.assertRaises(ValueError):
            upstream_ids([1, 2], [2, 3], 3)

    def test_connected_assignment(self) -> None:
        # Independent maximum overlap would send the stream A -> B -> A -> B.
        owners, _, exits = connected_owners(
            [[100, 0], [4, 6], [8, 2], [0, 100]], [1, 2, 3, -1]
        )
        np.testing.assert_array_equal(owners, [0, 0, 0, 1])
        np.testing.assert_array_equal(exits, [False, False, True, True])
        with self.assertRaises(ValueError):
            connected_owners([[10, 0], [10, 0]], [1, -1])

    def test_outlying_ring(self) -> None:
        d = 1 / 1200
        left, middle, right = [box(i * d, 0, (i + 1) * d, d) for i in range(3)]
        raw = gpd.GeoDataFrame(
            geometry=[Polygon(left.exterior, [right.exterior]), middle], crs=4326
        )
        repaired = repair_hillslopes(raw)
        expected = gpd.GeoSeries([left, right], crs=4326).to_crs(5070)
        self.assertTrue(repaired.geometry[0].equals(expected.union_all()))

    def test_prepare(self) -> None:
        d = 1 / 1200
        cells = [box(-92 + i * d, 41, -92 + (i + 1) * d, 41 + d) for i in range(4)]
        channels = [
            LineString([(-92 + i * d, 41 + d / 2), (-92 + (i + 1) * d, 41 + d / 2)])
            for i in range(4)
        ]
        names = ["A", "B"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            polygons = root / "sub.gpkg"
            lines = root / "seg.gpkg"
            fabric = root / "fabric.gpkg"
            output = root / "domain.gpkg"
            # The fourth segment continues outside the selected watershed.
            gpd.GeoDataFrame(dict(ID=[1, 2, 3, 4]), geometry=cells, crs=4326).to_file(
                polygons
            )
            gpd.GeoDataFrame(
                dict(stream=[1, 2, 3, 4], next_stream=[3, 3, 4, 5]),
                geometry=channels,
                crs=4326,
            ).to_file(lines)
            gpd.GeoDataFrame(
                dict(divide_id=names, areasqkm=[0.006, 0.013]),
                geometry=[cells[0], cells[1].union(cells[2])],
                crs=4326,
            ).to_file(fabric, layer="divides")
            gpd.GeoDataFrame(
                dict(divide_id=names), geometry=[channels[0], channels[2]], crs=4326
            ).to_file(fabric, layer="flowpaths")
            prepare(lines, polygons, fabric, 3, 20, output)
            domain = NgHlmDomains.read(output)
            self.assertEqual(domain.continuous.outlet, 3)
            self.assertEqual(domain.local["A"].outlet, 1)
            self.assertEqual(tuple(domain.local["B"].links), (2, 3))
            self.assertEqual(domain.continuous.links[1].downstream, 3)
            self.assertEqual(domain.divide_areas["B"], 13000)
            with self.assertRaises(FileExistsError):
                prepare(lines, polygons, fabric, 3, 20, output)
