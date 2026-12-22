"""An external author can use the framework without importing hlm_models."""

import json
import unittest
from dataclasses import dataclass
from math import inf, nan
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, NamedTuple

from hlm_ng import Geometry, HillslopeModel, Rates
from hlm_ng.bmi import BmiHlm
from hlm_ng.units import Depth, DepthRate, Frequency, Units


@dataclass(frozen=True)
class Parameters:
    decay: Frequency


class Bucket(NamedTuple):
    water: Depth


@dataclass(frozen=True)
class Forcings:
    rain: DepthRate


class Reservoir(HillslopeModel[Parameters, Bucket, Forcings]):
    @staticmethod
    def equations(
        states: Bucket, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[Bucket]:
        outflow = states.water * params.decay
        return Rates(
            derivatives=Bucket(forcings.rain - outflow), runoff=outflow, actual_et=0.0
        )


class BmiReservoir(BmiHlm[Parameters, Bucket, Forcings]):
    model = Reservoir


class ModelTests(unittest.TestCase):
    def test_external_bmi_defaults(self) -> None:
        link = dict(id=1, downstream=None, area_m2=500.0, length_m=10.0, bypass=True)
        config = dict(
            divide_id="sample",
            divide_area_m2=500,
            network=dict(links=[link]),
            parameters=dict(decay=0.001),
            initial_states=dict(water=0.1),
        )
        b = BmiReservoir()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.json"
            path.write_text(json.dumps(config))
            b.initialize(str(path))
        self.assertEqual(b.get_input_var_names(), ("rain",))
        self.assertEqual(b.get_var_units("decay"), "s-1")
        self.assertEqual(b.get_var_units("rain"), "m s-1")
        b.get_value_ptr("rain")[0] = 0.0
        b.update()
        stored = b.get_value_ptr("water")[0]
        exported = b.get_value_ptr(b.get_output_var_names()[0])[0]
        self.assertGreater(exported, 0)
        self.assertAlmostEqual(stored + exported, 0.1)
        b.finalize()

    def test_one_store(self) -> None:
        geometry = Geometry(area_m2=500.0, length_m=10.0)
        rates = Reservoir.equations(
            Bucket(0.1), Parameters(0.001), Forcings(0.0), geometry
        )
        self.assertAlmostEqual(rates.runoff, 1e-4)
        self.assertEqual(rates.derivatives.water, -rates.runoff)

    def test_one_store_units(self) -> None:
        self.assertEqual(
            Reservoir.units(),
            {
                "parameters": {"decay": "s-1"},
                "states": {"water": "m"},
                "derivatives": {"water": "m s-1"},
                "forcings": {"rain": "m s-1"},
                "geometry": {"area_m2": "m2", "length_m": "m"},
                "rates": {"runoff": "m s-1", "actual_et": "m s-1", "leakage": "m s-1"},
            },
        )

    def test_undeclared_derivative_unit(self) -> None:
        @dataclass
        class Incomplete:
            water: Annotated[float, Units("mm")]

        class Model(HillslopeModel[Parameters, Incomplete, Forcings]):
            @staticmethod
            def equations(
                states: Incomplete,
                params: Parameters,
                forcings: Forcings,
                geometry: Geometry,
            ) -> Rates[Incomplete]:
                raise AssertionError("Unit lookup must never run equations")

        with self.assertRaisesRegex(ValueError, "water.*per_second"):
            Model.units()

    def test_invalid_dimensions(self) -> None:
        for value in (0.0, -1.0, nan, inf):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    Geometry(area_m2=value, length_m=1.0)
                with self.assertRaises(ValueError):
                    Geometry(area_m2=1.0, length_m=value)
