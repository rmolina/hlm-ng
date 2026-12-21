import os
import unittest
from dataclasses import replace
from itertools import product
from math import fsum
from unittest.mock import patch

import numpy as np
from hlm_models.model400 import (
    EquationInputs,
    Forcings,
    Memory,
    Model400,
    Parameters,
    States,
)
from hlm_ng import Geometry, Hlm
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
WARM = EquationInputs(
    precipitation=0.012 / 3600,
    potential_et=0.09 / (30 * 86400),
    temperature=5.0,
    frozen_ground=False,
)


class Model400Tests(unittest.TestCase):
    def test_compiled_and_reference_snow_and_memory(self) -> None:
        network = Network([Link(id=1, downstream=None, geometry=GEOMETRY)])
        runs = []
        for backend in ("scipy", "numba"):
            with patch.dict(os.environ, HLM_NG_SOLVER=backend):
                sim = Hlm(
                    model=Model400,
                    network=network,
                    parameters=PARAMS,
                    states=WET,
                    memory=Memory(frost_index=57),
                )
            self.assertEqual(sim.solver, backend)
            rows = []
            for temp in (-5.0, 8.0, 12.0):
                step = sim.advance(
                    forcings=Forcings(
                        precipitation=1e-6, potential_et=1e-8, temperature=temp
                    ),
                    duration=3600,
                )
                rows.append(step)
            runs.append(rows)
        for a, b in zip(*runs, strict=True):
            np.testing.assert_allclose(a.states[1], b.states[1], rtol=1e-7, atol=1e-11)
            np.testing.assert_allclose(
                [a.export_m3, a.evaporation_m3, a.channel_volumes[1]],
                [b.export_m3, b.evaporation_m3, b.channel_volumes[1]],
                rtol=1e-7,
                atol=1e-6,
            )
            self.assertEqual(a.memory, b.memory)

    def test_snow_accumulation_then_melt_through_a_channel(self) -> None:
        network = Network([Link(id=1, downstream=None, geometry=GEOMETRY)])
        sim = Hlm(
            model=Model400,
            network=network,
            parameters=PARAMS,
            states=States(),
            memory=Memory(frost_index=57),
        )
        cold = Forcings(
            precipitation=WARM.precipitation, potential_et=0, temperature=-5.0
        )
        first = sim.advance(forcings=cold, duration=3600)
        self.assertAlmostEqual(first.states[1].snow, 0.012)
        self.assertEqual(first.export_m3, 0)
        thaw = replace(cold, precipitation=0.0, temperature=5.0)
        second = sim.advance(forcings=thaw, duration=3600)
        self.assertAlmostEqual(second.states[1].snow, 0.012 - 0.015 / 24)
        self.assertGreater(second.export_m3, 0)
        self.assertAlmostEqual(
            sim.storage_m3 + second.export_m3 + second.evaporation_m3,
            0.012 * network.area_m2,
        )

    def test_melt_and_recharge_reference(self) -> None:
        rates = Model400.equations(WET, PARAMS, WARM, GEOMETRY)
        # Prototype derivatives converted from m/min to m/s.
        expected = States(
            static=-3.472222222229857e-8,
            surface=8.869444444445211e-7,
            gravitational=1.5509259259259258e-6,
            aquifer=8.024691358024692e-7,
            snow=-1.7361111111111115e-7,
        )
        for actual, ref in zip(rates.derivatives, expected, strict=True):
            self.assertAlmostEqual(actual, ref, delta=2e-19)
        self.assertAlmostEqual(rates.runoff, 2.666049382716051e-7, delta=1e-20)
        self.assertEqual(rates.actual_et, WARM.potential_et)

    def test_frozen_ground_bypasses_static_and_infiltration(self) -> None:
        forcings = replace(WARM, frozen_ground=True)
        rates = Model400.equations(States(), PARAMS, forcings, GEOMETRY)
        self.assertEqual(rates.derivatives, States(surface=forcings.precipitation))

    def test_zero_is_an_ordinary_temperature(self) -> None:
        for temperature in (-5.0, 0.0, 0.5):
            forcings = replace(WARM, temperature=temperature)
            rates = Model400.equations(States(), PARAMS, forcings, GEOMETRY)
            self.assertEqual(rates.derivatives, States(snow=forcings.precipitation))
        at_threshold = replace(WARM, temperature=1.0)
        rates = Model400.equations(States(), PARAMS, at_threshold, GEOMETRY)
        self.assertEqual(rates.derivatives, States(static=at_threshold.precipitation))

    def test_negative_threshold_cannot_create_snow_from_negative_melt(self) -> None:
        params = replace(PARAMS, temperature_threshold=-2.0)
        forcings = replace(WARM, temperature=-1.0, precipitation=0.0)
        rates = Model400.equations(WET, params, forcings, GEOMETRY)
        self.assertEqual(rates.derivatives.snow, 0.0)

    def test_one_minute_limits_and_disabled_drainage(self) -> None:
        params = replace(
            PARAMS, surface_velocity=100, interflow_time=0, baseflow_time=59
        )
        states = WET._replace(snow=1e-8, static=1e-9)
        rates = Model400.equations(states, params, WARM, GEOMETRY)
        self.assertEqual(rates.derivatives.snow, -states.snow / 60)
        self.assertEqual(rates.actual_et, states.static / 60)
        self.assertAlmostEqual(rates.runoff, states.surface / 60, delta=1e-19)

    def test_water_balance(self) -> None:
        for states, temp, frozen in product(
            (States(), WET), (-4.0, 0.0, 1.0, 5.0), (True, False)
        ):
            with self.subTest(states=states, temperature=temp, frozen=frozen):
                forcings = replace(WARM, temperature=temp, frozen_ground=frozen)
                rates = Model400.equations(states, PARAMS, forcings, GEOMETRY)
                change = fsum(rates.derivatives)
                self.assertAlmostEqual(
                    change + rates.runoff + rates.actual_et,
                    forcings.precipitation,
                    delta=1e-20,
                )

    def test_frost_memory_and_insulation(self) -> None:
        cold = Forcings(precipitation=0, potential_et=0, temperature=-12)
        bare = Model400.on_interval_start(
            States(), Memory(), PARAMS, cold, GEOMETRY, 3600
        )
        snowy = Model400.on_interval_start(WET, Memory(), PARAMS, cold, GEOMETRY, 3600)
        self.assertEqual(bare[1].frost_index, 0.5)
        self.assertTrue(0 < snowy[1].frost_index < 0.5)
        inputs, next_memory = Model400.on_interval_start(
            States(), Memory(frost_index=56), PARAMS, cold, GEOMETRY, 3600
        )
        self.assertFalse(inputs.frozen_ground)
        self.assertGreater(next_memory.frost_index, 56)
        thaw, warm_memory = Model400.on_interval_start(
            States(), next_memory, PARAMS, replace(cold, temperature=12), GEOMETRY, 3600
        )
        self.assertTrue(thaw.frozen_ground)
        self.assertLess(warm_memory.frost_index, 56)

    def test_failed_interval_does_not_commit_memory(self) -> None:
        from unittest.mock import patch

        net = Network(
            [
                Link(id=k, downstream=2 if k == 1 else None, geometry=GEOMETRY)
                for k in [1, 2]
            ]
        )
        sim = Hlm(model=Model400, network=net, parameters=PARAMS, states=States())
        initial = sim.memory
        original = Model400.on_interval_start

        def fail_second(
            states: States,
            memory: Memory,
            params: Parameters,
            forcings: Forcings,
            geometry: Geometry,
            duration: float,
        ) -> tuple[EquationInputs, Memory]:
            if forcings.temperature > 0:
                raise ValueError("failed downstream")
            return original(states, memory, params, forcings, geometry, duration)

        cold = Forcings(temperature=-12, precipitation=0, potential_et=0)
        with (
            patch.object(Model400, "on_interval_start", side_effect=fail_second),
            self.assertRaisesRegex(ValueError, "failed downstream"),
        ):
            sim.advance(
                forcings={1: cold, 2: replace(cold, temperature=12)}, duration=3600
            )
        self.assertIs(sim.memory, initial)
        self.assertEqual(sim.time_s, 0)
        self.assertEqual(
            sim.advance(forcings=cold, duration=3600).memory,
            {1: Memory(frost_index=0.5), 2: Memory(frost_index=0.5)},
        )
        self.assertEqual(sim.storage_m3, 0)
