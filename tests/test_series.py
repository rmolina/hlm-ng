"""Standalone blocks and individual advances must share one numerical path."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import numpy as np
from hlm_models import model400
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry, Hlm, Rates, _compiled
from hlm_ng.network import Link, Network
from numpy.typing import ArrayLike, NDArray


def network() -> Network:
    # The outlet comes first in forcing arrays and last in the compiled solve.
    return Network(
        [
            Link(
                id="out", downstream=None, geometry=Geometry(area_m2=2e5, length_m=320)
            ),
            Link(id=1, downstream="out", geometry=Geometry(area_m2=1e6, length_m=410)),
        ]
    )


def simulation(model: type[Model252] = Model252) -> Hlm[Parameters, States, Forcings]:
    return Hlm(
        model=model,
        network=network(),
        parameters=Parameters(),
        states=States(pond=0.001),
        channel_volumes={"out": 1.3, 1: 0.0},
    )


class BadRate(Model252):
    @staticmethod
    def equations(
        states: States, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[States]:
        flow = -1.0 if forcings.precipitation > 0.0 else 0.0
        return Rates(States(0.0, 0.0, 0.0), flow, 0.0)


class SeriesTests(unittest.TestCase):
    def test_cross_block_and_restart(self) -> None:
        rain = np.array([[0.0, 1e-6], [2e-6, 0.0], [1e-7, 0.0], [0.0, 0.0], [0.0, 0.0]])
        pet = np.arange(5) * 1e-9
        for backend in ("numba", "scipy"):
            with (
                self.subTest(backend=backend),
                patch.dict(os.environ, HLM_NG_SOLVER=backend),
            ):
                a, b = simulation(), simulation()
                dry = Forcings(precipitation=0.0, potential_et=0.0)
                for model in (a, b):
                    model.advance(forcings=dry, duration=300)
                expected = []
                for rates, et in zip(rain, pet, strict=True):
                    step = a.advance(
                        forcings={
                            "out": Forcings(precipitation=rates[0], potential_et=et),
                            1: Forcings(precipitation=rates[1], potential_et=et),
                        },
                        duration=900,
                    )
                    expected.append(step.export_m3)
                # Two complete blocks and a one-row tail.
                with patch.object(_compiled, "_PACK_BYTES", 64):
                    got = b.advance_many(
                        forcings=dict(precipitation=rain, potential_et=pet),
                        duration=900,
                    )
                np.testing.assert_array_equal(got, expected)
                self.assertEqual(a.states, b.states)
                self.assertEqual(a.channel_volumes, b.channel_volumes)
                self.assertEqual(a.time_s, b.time_s)
                self.assertEqual(
                    a.advance(forcings=dry, duration=300),
                    b.advance(forcings=dry, duration=300),
                )

    def test_native_failure_in_later_block_rolls_back(self) -> None:
        with (
            patch.dict(os.environ, HLM_NG_SOLVER="numba"),
            patch.object(_compiled, "_PACK_BYTES", 32),
        ):
            sim = simulation(BadRate)
            before = sim.storage_m3
            with self.assertRaisesRegex(RuntimeError, "link 'out' at 600"):
                sim.advance_many(
                    forcings=dict(
                        precipitation=[[0.0, 0.0], [0.0, 0.0], [1e-6, 0.0]],
                        potential_et=[0, 0, 0],
                    ),
                    duration=300,
                )
            self.assertEqual(sim.time_s, 0)
            self.assertEqual(sim.storage_m3, before)
            dry = dict(precipitation=[0, 0], potential_et=[0, 0])
            np.testing.assert_array_equal(
                sim.advance_many(forcings=dry, duration=300),
                simulation(BadRate).advance_many(forcings=dry, duration=300),
            )

    def test_interval_memory_and_validation(self) -> None:
        def snow() -> Hlm[model400.Parameters, model400.States, model400.Forcings]:
            return Hlm(
                model=model400.Model400,
                network=network(),
                parameters=model400.Parameters(
                    static_capacity=0.1,
                    infiltration=0.009 / 3600,
                    percolation=0.003 / 3600,
                    surface_velocity=0.025,
                    interflow_time=2 * 86400,
                    baseflow_time=15 * 86400,
                    melt_factor=0.003 / 86400,
                    temperature_threshold=1.0,
                ),
                states=model400.States(),
            )

        a, b = snow(), snow()
        data = dict(
            precipitation=[1e-6, -1e-6],
            potential_et=[0.0, 0.0],
            temperature=[-5.0, 3.0],
        )
        with self.assertRaises(ValueError):
            a.advance_many(forcings=data, duration=3600)
        self.assertEqual(a.memory, b.memory)
        self.assertEqual(a.states, b.states)
        self.assertEqual(a.time_s, 0)
        data["precipitation"][1] = 0.0
        got = a.advance_many(forcings=data, duration=3600)
        for t in range(2):
            f = model400.Forcings(**{k: v[t] for k, v in data.items()})
            self.assertEqual(got[t], b.advance(forcings=f, duration=3600).export_m3)
        self.assertEqual(a.memory, b.memory)
        self.assertEqual(a.states, b.states)

    def test_invalid_series(self) -> None:
        sim = simulation()
        cases: tuple[dict[str, ArrayLike], ...] = (
            {},
            dict(precipitation=[], potential_et=[]),
            dict(precipitation=[0], potential_et=[0, 0]),
            dict(precipitation=[[0]], potential_et=[0]),
            dict(precipitation=[True], potential_et=[0]),
            dict(precipitation=[1, 0], potential_et=[0, -1]),
            dict(precipitation=[np.nan], potential_et=[0]),
        )
        for data in cases:
            with self.assertRaises(ValueError):
                sim.advance_many(forcings=data, duration=900)
        self.assertEqual(sim.time_s, 0)

    def test_independent_networks(self) -> None:
        models = [simulation() for _ in range(4)]

        def run(i: int) -> NDArray[np.float64]:
            return models[i].advance_many(
                forcings=dict(
                    precipitation=[i * 1e-6, 0.0],
                    potential_et=[[0.0, 0.0], [0.0, 1e-8]],
                ),
                duration=3600,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            parallel = list(pool.map(run, range(4)))
        models = [simulation() for _ in range(4)]
        np.testing.assert_array_equal(parallel, [run(i) for i in range(4)])
