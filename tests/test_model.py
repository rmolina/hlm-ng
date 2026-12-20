"""An external author can use the framework without importing hlm_models."""

import unittest
from dataclasses import dataclass
from math import inf, nan

from hlm_ng import Geometry, HlmModel, Rates


@dataclass(frozen=True)
class Bucket:
    water: float


class Reservoir(HlmModel[float, Bucket, float]):
    @staticmethod
    def equations(
        states: Bucket, params: float, forcings: float, geometry: Geometry
    ) -> Rates[Bucket]:
        outflow = states.water * params
        return Rates(derivatives=Bucket(forcings - outflow), runoff=outflow, actual_et=0.0)


class ModelTests(unittest.TestCase):
    def test_one_store(self) -> None:
        geometry = Geometry(area_m2=500.0, length_m=10.0)
        rates = Reservoir.equations(Bucket(0.1), 0.001, 0.0, geometry)
        self.assertAlmostEqual(rates.runoff, 1e-4)
        self.assertEqual(rates.derivatives.water, -rates.runoff)

    def test_invalid_dimensions(self) -> None:
        for value in (0.0, -1.0, nan, inf):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Geometry(area_m2=value, length_m=1.0)
                with self.assertRaises(ValueError):
                    Geometry(area_m2=1.0, length_m=value)
