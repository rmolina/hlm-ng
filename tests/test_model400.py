import unittest
from dataclasses import astuple, replace
from itertools import product
from math import fsum

from hlm_models.model400 import Forcings, Hlm400, Parameters, States
from hlm_ng import Geometry, Simulation
from hlm_ng.network import Link, Network

GEOMETRY = Geometry(area_m2=200_000, length_m=320)
# Synthetic inputs for comparison with ifc-hlm eaec439.
PARAMS = Parameters(
    static_capacity=0.1,
    infiltration=0.009 / 3600,
    percolation=0.003 / 3600,
    surface_velocity=0.025,
    interflow_time=2 * 86400,
    baseflow_time=15 * 86400,
    melt_factor=0.003 / 86400,
    temperature_threshold=1.0,
)
WET = States(static=0.1, surface=0.003, gravitational=0.02, aquifer=0.04, snow=0.05)
WARM = Forcings(
    precipitation=0.012 / 3600,
    potential_et=0.09 / (30 * 86400),
    temperature=5.0,
    frozen_ground=False,
)


class Model400Tests(unittest.TestCase):
    def test_snow_accumulation_then_melt_through_a_channel(self) -> None:
        network = Network([Link(id=1, downstream=None, geometry=GEOMETRY)])
        sim = Simulation(
            model=Hlm400, network=network, parameters=PARAMS, states=States()
        )
        cold = replace(WARM, temperature=-5.0, frozen_ground=True)
        first = sim.advance(forcings=cold, duration=3600)
        self.assertAlmostEqual(first.states[1].snow, 0.012)
        self.assertEqual(first.export_m3, 0)
        thaw = replace(WARM, precipitation=0.0, frozen_ground=True)
        second = sim.advance(forcings=thaw, duration=3600)
        self.assertAlmostEqual(second.states[1].snow, 0.012 - 0.015 / 24)
        self.assertGreater(second.export_m3, 0)
        self.assertAlmostEqual(
            sim.storage_m3 + second.export_m3 + second.evaporation_m3,
            0.012 * network.area_m2,
        )

    def test_melt_and_recharge_reference(self) -> None:
        rates = Hlm400.equations(WET, PARAMS, WARM, GEOMETRY)
        # Prototype derivatives converted from m/min to m/s.
        expected = States(
            static=-3.472222222229857e-8,
            surface=8.869444444445211e-7,
            gravitational=1.5509259259259258e-6,
            aquifer=8.024691358024692e-7,
            snow=-1.7361111111111115e-7,
        )
        for actual, ref in zip(
            astuple(rates.derivatives), astuple(expected), strict=True
        ):
            self.assertAlmostEqual(actual, ref, delta=2e-19)
        self.assertAlmostEqual(rates.runoff, 2.666049382716051e-7, delta=1e-20)
        self.assertEqual(rates.actual_et, WARM.potential_et)

    def test_frozen_ground_bypasses_static_and_infiltration(self) -> None:
        forcings = replace(WARM, frozen_ground=True)
        rates = Hlm400.equations(States(), PARAMS, forcings, GEOMETRY)
        self.assertEqual(rates.derivatives, States(surface=forcings.precipitation))

    def test_snow_and_zero_temperature_flag(self) -> None:
        for temperature in (-5.0, 0.5):
            forcings = replace(WARM, temperature=temperature)
            rates = Hlm400.equations(States(), PARAMS, forcings, GEOMETRY)
            self.assertEqual(rates.derivatives, States(snow=forcings.precipitation))
        disabled = replace(WARM, temperature=0.0)
        rates = Hlm400.equations(States(), PARAMS, disabled, GEOMETRY)
        self.assertEqual(rates.derivatives, States(static=disabled.precipitation))

    def test_negative_threshold_cannot_create_snow_from_negative_melt(self) -> None:
        params = replace(PARAMS, temperature_threshold=-2.0)
        forcings = replace(WARM, temperature=-1.0, precipitation=0.0)
        rates = Hlm400.equations(WET, params, forcings, GEOMETRY)
        self.assertEqual(rates.derivatives.snow, 0.0)

    def test_one_minute_limits_and_disabled_drainage(self) -> None:
        params = replace(
            PARAMS, surface_velocity=100, interflow_time=0, baseflow_time=59
        )
        states = replace(WET, snow=1e-8, static=1e-9)
        rates = Hlm400.equations(states, params, WARM, GEOMETRY)
        self.assertEqual(rates.derivatives.snow, -states.snow / 60)
        self.assertEqual(rates.actual_et, states.static / 60)
        self.assertAlmostEqual(rates.runoff, states.surface / 60, delta=1e-19)

    def test_water_balance(self) -> None:
        for states, temp, frozen in product(
            (States(), WET), (-4.0, 0.0, 1.0, 5.0), (True, False)
        ):
            with self.subTest(states=states, temperature=temp, frozen=frozen):
                forcings = replace(WARM, temperature=temp, frozen_ground=frozen)
                rates = Hlm400.equations(states, PARAMS, forcings, GEOMETRY)
                change = fsum(astuple(rates.derivatives))
                self.assertAlmostEqual(
                    change + rates.runoff + rates.actual_et,
                    forcings.precipitation,
                    delta=1e-20,
                )
