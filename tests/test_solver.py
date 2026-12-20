"""Analytical reference checks that need only the framework."""

import unittest
from dataclasses import dataclass
from math import exp

from hlm_ng import Geometry, HillslopeModel, Rates
from hlm_ng._solver import solve_link
from hlm_ng.routing import Bypass, Channel, PowerLawRouting


@dataclass(frozen=True, kw_only=True)
class Store:
    water: float


class PassThrough(HillslopeModel[float, Store, float]):
    @staticmethod
    def equations(
        states: Store, params: float, forcings: float, geometry: Geometry
    ) -> Rates[Store]:
        return Rates(derivatives=Store(water=0), runoff=forcings, actual_et=0)


class IntegrationTests(unittest.TestCase):
    def test_persistent_water_deficit_still_fails(self) -> None:
        class Overdraft(PassThrough):
            @staticmethod
            def equations(
                states: Store, params: float, forcings: float, geometry: Geometry
            ) -> Rates[Store]:
                return Rates(derivatives=Store(water=-1e-6), runoff=1e-6, actual_et=0)

        with self.assertRaisesRegex(RuntimeError, "Invalid final land storage"):
            solve_link(
                Overdraft,
                ("water",),
                Store(water=0),
                0.0,
                0.0,
                Bypass(geometry=Geometry(area_m2=1000, length_m=100)),
                0.0,
                [],
                3600,
            )

    def test_two_reservoirs_and_bypass(self) -> None:
        # Each channel has a residence time of 100 s. A unit step in
        # lateral inflow at the headwater yields a known cascade response.
        geometry = Geometry(area_m2=1000, length_m=100)
        law = PowerLawRouting(v_0=1, lambda_1=0, lambda_2=0)
        first = Channel(geometry=geometry, drainage_area_m2=1000, routing=law)
        second = Channel(geometry=geometry, drainage_area_m2=2000, routing=law)
        initial = Store(water=0)
        head = solve_link(
            PassThrough, ("water",), initial, 0.0, 0.001, first, 0, [], 100
        )
        lower = solve_link(
            PassThrough, ("water",), initial, 0.0, 0.0, second, 0, [head], 100
        )
        outlet = solve_link(
            PassThrough,
            ("water",),
            initial,
            0.0,
            0.002,
            Bypass(geometry=geometry),
            0,
            [lower],
            100,
        )
        self.assertAlmostEqual(head.volume, 100 * (1 - exp(-1)), delta=1e-6)
        self.assertAlmostEqual(lower.volume, 100 * (1 - 2 * exp(-1)), delta=1e-6)
        self.assertAlmostEqual(outlet.export + head.volume + lower.volume, 300)
        self.assertIsNone(outlet.trajectory)
