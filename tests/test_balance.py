"""Check the same external water exchanges with both numerical backends."""

import os
import unittest
from dataclasses import dataclass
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


class BalanceTests(unittest.TestCase):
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
