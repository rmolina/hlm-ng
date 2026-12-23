"""Check the same external water exchanges with both numerical backends."""

import json
import os
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, NamedTuple
from unittest.mock import patch

import numpy as np
from numpy.typing import NDArray
from hlm_ng import (
    Geometry,
    HillslopeModel,
    Hlm,
    Rates,
    Water,
    WaterBalanceError,
    _compiled,
)
from hlm_ng.balance import BalanceMode
from hlm_ng.bmi import BmiHlm, RUNOFF
from hlm_ng.network import Link, Network
from hlm_ng.units import Depth, DepthRate


class Store(NamedTuple):
    water: Depth


@dataclass(frozen=True)
class Params:
    leak: DepthRate = 1e-8


@dataclass(frozen=True)
class Forcings:
    rain: Annotated[DepthRate, Water.IN]
    pumping: Annotated[DepthRate, Water.OUT]
    error: DepthRate

    @staticmethod
    def validate_arrays(**fields: NDArray[np.float64]) -> None:
        pass


class Bucket(HillslopeModel[Params, Store, Forcings]):
    @staticmethod
    def equations(
        states: Store, params: Params, forcings: Forcings, geometry: Geometry
    ) -> Rates[Store]:
        dh = forcings.rain - forcings.pumping - params.leak + forcings.error
        return Rates(Store(dh - 3e-8), 2e-8, 1e-8, params.leak)


def make(mode: BalanceMode) -> Hlm[Params, Store, Forcings]:
    link = Link(
        id=1,
        downstream=None,
        bypass=True,
        geometry=Geometry(area_m2=500.0, length_m=50.0),
    )
    return Hlm(
        network=Network([link]),
        model=Bucket,
        states=Store(0.1),
        parameters=Params(),
        water_balance=mode,
    )


class BmiBucket(BmiHlm[Params, Store, Forcings]):
    model = Bucket


class BalanceTests(unittest.TestCase):
    def test_replacement_is_one_net_correction_per_boundary(self) -> None:
        series = {"rain": [0.0, 0.0], "pumping": [0.0, 0.0], "error": [0.0, 0.0]}
        for solver in ("numba", "scipy"):
            with (
                self.subTest(solver=solver),
                patch.dict(os.environ, HLM_NG_SOLVER=solver),
            ):
                sim = make("strict")
                sim.replace_state(states={1: Store(0.12)})
                first = sim.advance(forcings=Forcings(0, 0, 0), duration=1000)
                before = sim.water_balance
                assert before is not None
                self.assertEqual(before.mass_in_mm, 120)
                self.assertEqual(before.assimilation_in_mm, 0)
                old = first.states[1].water
                sim.replace_state(states={1: Store(old - 0.004)})
                sim.replace_state(states={1: Store(old + 0.002)})
                self.assertEqual(first.states[1].water, old)
                self.assertEqual(sim.time_s, 1000)
                corrected = sim.water_balance
                assert corrected is not None
                self.assertAlmostEqual(corrected.assimilation_in_mm, 2)
                self.assertEqual(corrected.assimilation_out_mm, 0)
                self.assertAlmostEqual(corrected.mass_in_mm, 122)
                self.assertEqual(corrected.residual_mm, before.residual_mm)
                self.assertEqual(corrected.intervals, 1)
                with self.assertRaises(WaterBalanceError):
                    sim.advance_many(
                        forcings=dict(series, error=[0.0, 1e-8]), duration=1000
                    )
                self.assertEqual(sim.water_balance, corrected)
                sim.advance_many(forcings=series, duration=1000)
                sim.replace_state(states={1: Store(sim.states[1].water - 0.005)})
                final = sim.water_balance
                assert final is not None
                self.assertAlmostEqual(final.assimilation_in_mm, 2)
                self.assertAlmostEqual(final.assimilation_out_mm, 5)
                self.assertAlmostEqual(final.mass_out_mm, 5.09)
                self.assertAlmostEqual(final.mass_leaked_mm, 0.03)
                self.assertAlmostEqual(final.mass_stored_mm, 116.88)
                self.assertAlmostEqual(final.cumulative_residual_mm, 0)
                self.assertEqual(final.intervals, 3)

    def test_adjustments_cannot_hide_an_existing_error(self) -> None:
        sim = make("summary")
        sim.advance(forcings=Forcings(0.0, 0.0, 1e-8), duration=1000)
        sim.replace_state(states={1: Store(0.2)})
        report = sim.water_balance
        assert report is not None
        self.assertAlmostEqual(report.cumulative_residual_mm, -0.01)
        self.assertAlmostEqual(report.residual_mm, -0.01)
        self.assertEqual(report.violations, 1)

    def test_bmi_leakage_and_retry_after_strict_failure(self) -> None:
        config = dict(
            divide_id="cat-1",
            divide_area_m2=500.0,
            network=dict(
                links=[
                    dict(
                        id=1, downstream=None, bypass=True, area_m2=500.0, length_m=50.0
                    )
                ]
            ),
            initial_states=dict(water=0.1),
            assimilation={"water": "increment"},
            water_balance="strict",
            timestep_s=1000.0,
        )
        for solver in ("numba", "scipy"):
            with self.subTest(solver=solver), patch.dict(
                os.environ, HLM_NG_SOLVER=solver
            ), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "divide.json"
                path.write_text(json.dumps(config))
                bmi = BmiBucket()
                bmi.initialize(str(path))
                self.addCleanup(bmi.finalize)
                for key in ("rain", "pumping", "error"):
                    bmi.set_value(key, np.zeros(1))
                bmi.update()
                leaked = bmi.get_value_ptr("ngen::mass_leaked")
                self.assertAlmostEqual(leaked[0], 0.01)
                self.assertAlmostEqual(bmi.get_value_ptr("ngen::mass_out")[0], 0.03)
                before = bmi.water_balance
                store = bmi.get_value_ptr("water").copy()
                bmi.set_value("water_increment", np.array([0.002]))
                bmi.set_value("error", np.array([1e-8]))
                with self.assertRaisesRegex(WaterBalanceError, "interval 2"):
                    bmi.update()
                self.assertEqual(bmi.water_balance, before)
                self.assertEqual(bmi.get_current_time(), 1000)
                np.testing.assert_array_equal(bmi.get_value_ptr("water"), store)
                self.assertAlmostEqual(leaked[0], 0.01)
                bmi.set_value("error", np.zeros(1))
                bmi.update()
                self.assertAlmostEqual(leaked[0], 0.02)
                self.assertAlmostEqual(bmi.get_value_ptr(RUNOFF)[0], 2e-5)
                self.assertAlmostEqual(bmi.get_value_ptr("water")[0], 0.102 - 8e-5)
                self.assertAlmostEqual(bmi.get_value_ptr("ngen::mass_in")[0], 102)
                report = bmi.water_balance
                assert report is not None
                self.assertAlmostEqual(report.assimilation_in_mm, 2)
                self.assertAlmostEqual(report.cumulative_residual_mm, 0)

    def test_actual_losses_and_storage(self) -> None:
        for solver in ("numba", "scipy"):
            with self.subTest(solver=solver), patch.dict(
                os.environ, HLM_NG_SOLVER=solver
            ):
                sim = make("strict")
                sim.advance(forcings=Forcings(1e-7, 2e-8, 0.0), duration=1000)
                sim.advance_many(
                    forcings=dict(rain=[1e-7], pumping=[2e-8], error=[0.0]),
                    duration=1000,
                )
                report = sim.water_balance
                assert report is not None
                self.assertEqual(report.intervals, 2)
                self.assertAlmostEqual(report.mass_in_mm, 100.2)
                self.assertAlmostEqual(report.mass_out_mm, 0.10)
                self.assertAlmostEqual(report.mass_leaked_mm, 0.02)
                self.assertAlmostEqual(report.mass_stored_mm, 100.08)
                self.assertAlmostEqual(report.cumulative_residual_mm, 0.0)
                self.assertEqual(report.violations, 0)

    def test_offsetting_errors_and_atomic_failure(self) -> None:
        inputs = dict(rain=[0.0] * 4, pumping=[0.0] * 4, error=[0.0, 0.0, 1e-8, -1e-8])
        for solver in ("numba", "scipy"):
            with self.subTest(solver=solver), patch.dict(
                os.environ, HLM_NG_SOLVER=solver
            ), patch.object(_compiled, "_PACK_BYTES", 48):
                a, b, c = make("off"), make("summary"), make("strict")
                qa = a.advance_many(forcings=inputs, duration=3600)
                qb = b.advance_many(forcings=inputs, duration=3600)
                np.testing.assert_array_equal(qa, qb)
                self.assertEqual(a.states, b.states)
                self.assertIsNone(a.water_balance)
                report = b.water_balance
                assert report is not None
                self.assertEqual((report.intervals, report.violations), (4, 2))
                self.assertAlmostEqual(report.cumulative_residual_mm, 0.0)
                self.assertAlmostEqual(report.residual_mm, 0.036)
                self.assertIn(report.worst_interval, (3, 4))
                before = c.water_balance
                with self.assertRaisesRegex(WaterBalanceError, "interval 3"):
                    c.advance_many(forcings=inputs, duration=3600)
                with self.assertRaisesRegex(WaterBalanceError, "interval 1"):
                    c.advance(forcings=Forcings(0.0, 0.0, 1e-8), duration=3600)
                self.assertEqual(c.water_balance, before)
                self.assertEqual(c.time_s, 0.0)
                self.assertEqual(c.storage_m3, 50.0)
                c.advance(forcings=Forcings(0.0, 0.0, 0.0), duration=3600)
                assert c.water_balance is not None
                self.assertEqual(c.water_balance.intervals, 1)
