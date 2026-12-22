"""Exercise the general RK buffers outside the common three- and five-store sizes."""

import os
import unittest
from math import exp
from typing import NamedTuple
from unittest.mock import patch

from hlm_models.model252 import Forcings, Parameters
from hlm_ng import Geometry, HillslopeModel, Hlm, Rates
from hlm_ng.network import Link, Network
from hlm_ng.units import Depth


class Store(NamedTuple):
    water: Depth


class Reservoir(HillslopeModel[Parameters, Store, Forcings]):
    @staticmethod
    def equations(
        states: Store, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[Store]:
        flow = params.k_3 * states.water
        return Rates(Store(-flow), flow, 0.0)


class StageTests(unittest.TestCase):
    def test_one_store_uses_dynamic_buffers(self) -> None:
        area = 1000.0
        link = Link(
            id=1, downstream=None, bypass=True,
            geometry=Geometry(area_m2=area, length_m=10.0),
        )
        with patch.dict(os.environ, HLM_NG_SOLVER="numba"):
            sim = Hlm(
                model=Reservoir, network=Network([link]),
                parameters=Parameters(k_3=1 / 3600), states=Store(0.1),
            )
        for hour in (1, 2):
            step = sim.advance(
                forcings=Forcings(precipitation=0, potential_et=0), duration=3600
            )
            self.assertAlmostEqual(step.states[1].water, 0.1 * exp(-hour), places=9)
            self.assertAlmostEqual(
                step.export_m3, 0.1 * area * (exp(1 - hour) - exp(-hour)), places=6
            )


class Leaky(Reservoir):
    @staticmethod
    def equations(
        states: Store, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[Store]:
        lost = params.k_3 * states.water
        return Rates(Store(forcings.precipitation - lost), 0.0, 0.0, leakage=lost)


class LeakageTests(unittest.TestCase):
    def test_leakage_turns_on_after_initially_dry_store_wets(self) -> None:
        area = 1000.0
        link = Link(id=1, downstream=None, bypass=True,
                    geometry=Geometry(area_m2=area, length_m=10.0))
        for backend in ("numba", "scipy"):
            with self.subTest(backend=backend), patch.dict(os.environ, HLM_NG_SOLVER=backend):
                sim = Hlm(
                    model=Leaky, network=Network([link]),
                    parameters=Parameters(k_3=1 / 3600), states=Store(0.0),
                )
                step = sim.advance(
                    forcings=Forcings(precipitation=0.001 / 3600, potential_et=0.0),
                    duration=3600,
                )
                self.assertAlmostEqual(step.leakage_m3, exp(-1), places=8)
                self.assertEqual(step.export_m3, 0.0)
                self.assertEqual(step.evaporation_m3, 0.0)
                self.assertAlmostEqual(sim.storage_m3 + step.leakage_m3, 1.0, places=12)
