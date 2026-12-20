"""Small synthetic networks exercise the complete GeoPackage to BMI path."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import geopandas as gpd
from shapely.geometry import LineString, box

from hlm_models.model252 import BmiHlm252
from tools.export_networks import NgHlmDomains


class ExportTests(TestCase):
    def setUp(self) -> None:
        self.hills = gpd.GeoDataFrame(
            dict(
                link_id=[3, 2, 1],
                divide_id=["B", "A", "A"],
                area_m2=[100.0, 100.0, 100.0],
            ),
            geometry=[box(i, 0, i + 10, 10) for i in (20, 10, 0)],
            crs=5070,
        )
        self.channels = gpd.GeoDataFrame(
            dict(
                link_id=[2, 1, 3],
                downstream_id=[3, 2, None],
                length_m=[10.0, 10.0, 10.0],
                bypass=[True, False, True],
            ),
            geometry=[LineString([(i, 5), (i + 10, 5)]) for i in (10, 0, 20)],
            crs=5070,
        )
        self.divides = gpd.GeoDataFrame(
            dict(divide_id=["A", "B"], area_m2=[210.0, 90.0], outlet_id=[2, 3]),
            geometry=[box(0, 0, 21, 10), box(21, 0, 30, 10)],
            crs=5070,
        )

    def domain(self) -> NgHlmDomains:
        return NgHlmDomains.from_layers(self.hills, self.channels, self.divides)

    def test_round_trip(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "small.gpkg"
            for name, frame in [
                ("hillslopes", self.hills),
                ("links", self.channels),
                ("divides", self.divides),
            ]:
                frame.to_file(path, layer=name, index=False)
            domain = NgHlmDomains.read(path)
            self.assertEqual(domain.continuous.area_m2, 300)
            self.assertEqual(domain.continuous.links[2].downstream, 3)
            self.assertFalse(domain.continuous.links[2].bypass)
            self.assertEqual(domain.local["A"].outlet, 2)
            self.assertTrue(domain.local["A"].links[2].bypass)
            self.assertEqual(domain.local["B"].area_m2, 100)
            dest = Path(tmp) / "configs"
            domain.export(dest)
            with self.assertRaises(FileExistsError):
                domain.export(dest)
            raw = json.loads((dest / "continuous.json").read_text())
            self.assertEqual(raw["links"][1]["downstream"], 3)
            bmi = BmiHlm252()
            bmi.initialize(str(dest / "nextgen/A.json"))
            self.assertEqual(bmi.link_ids, (1, 2))
            self.assertEqual(domain.points[1], (5, 5))
            self.assertEqual(domain.divide_areas["A"], 210)
            bmi.finalize()

    def test_text_ids(self) -> None:
        self.channels["link_id"] = ["y", "x", "z"]
        self.channels["downstream_id"] = ["z", "y", None]
        self.hills["link_id"] = ["z", "y", "x"]
        self.divides["outlet_id"] = ["y", "z"]
        self.assertEqual(self.domain().local["A"].outlet, "y")

    def test_unknown_owner(self) -> None:
        self.hills.loc[1, "divide_id"] = "missing"
        with self.assertRaises(ValueError):
            self.domain()

    def test_unknown_edge_is_not_an_outlet(self) -> None:
        self.channels.loc[0, "downstream_id"] = 4
        with self.assertRaisesRegex(ValueError, "unknown downstream"):
            self.domain()

    def test_reentry(self) -> None:
        self.hills["divide_id"] = ["A", "B", "A"]
        with self.assertRaisesRegex(ValueError, "one local outlet"):
            self.domain()

    def test_wrong_outlet(self) -> None:
        self.divides.loc[0, "outlet_id"] = 1
        with self.assertRaisesRegex(ValueError, "Wrong local outlet"):
            self.domain()

    def test_duplicate_hillslope(self) -> None:
        self.hills.loc[1, "link_id"] = 3
        with self.assertRaises(ValueError):
            self.domain()
