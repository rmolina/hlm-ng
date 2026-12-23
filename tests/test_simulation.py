"""End-to-end interval tests without an external driver or case files."""

import os
import unittest
import warnings
from math import inf, nan
from unittest.mock import patch

import numpy as np
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry, Hlm, Rates, _compiled
from hlm_ng.network import Link, LinkId, Network
from hlm_ng.routing import PowerLawRouting

DRY = Forcings(precipitation=0, potential_et=1e-8)
STORM: dict[LinkId, Forcings] = {
    1: Forcings(precipitation=1.2e-5, potential_et=1e-8),
    2: Forcings(precipitation=2.1e-6, potential_et=1e-8),
    3: Forcings(precipitation=3e-6, potential_et=1e-8),
}


def confluence(bypass: bool = False) -> Network:
    return Network(
        [
            Link(
                id=3,
                downstream=None,
                geometry=Geometry(area_m2=200000, length_m=320),
                bypass=bypass,
            ),
            Link(id=1, downstream=3, geometry=Geometry(area_m2=1200000, length_m=410)),
            Link(id=2, downstream=3, geometry=Geometry(area_m2=300000, length_m=180)),
        ]
    )


class HlmTests(unittest.TestCase):
    def test_replace_state_validates_all_edits_before_commit(self) -> None:
        sim = Hlm(
            model=Model252,
            network=confluence(bypass=True),
            parameters=Parameters(),
            states=States(),
        )
        step = sim.advance(forcings=STORM, duration=900)
        before = sim.water_balance
        bad_volumes: list[dict[LinkId, float]] = [
            {3: 1.0},
            {1: nan},
            {2: -1.0},
            {77: 0.0},
        ]
        for invalid in bad_volumes:
            with self.assertRaises(ValueError):
                sim.replace_state(states={1: States()}, channel_volumes=invalid)
        with self.assertRaises(ValueError):
            sim.replace_state(states={1: States(pond=-1)})
        with self.assertRaises(ValueError):
            sim.replace_state(memory={1: object()})
        self.assertEqual(sim.states, step.states)
        self.assertEqual(sim.channel_volumes, step.channel_volumes)
        self.assertEqual(sim.water_balance, before)
        sim.replace_state(states={1: States(pond=0.003)}, channel_volumes={2: 15.0})
        self.assertEqual(sim.states[1].pond, 0.003)
        self.assertEqual(sim.channel_volumes[2], 15)
        self.assertEqual(sim.states[2], step.states[2])
        self.assertEqual(sim.time_s, step.time_s)

    def test_replace_state_inside_an_advance_is_rejected(self) -> None:
        sim = Hlm(
            model=Model252,
            network=confluence(),
            parameters=Parameters(),
            states=States(),
        )

        def edit(*args: object) -> None:
            sim.replace_state(states={1: States(pond=0.01)})

        with (
            patch.object(sim, "_advance", side_effect=edit),
            self.assertRaisesRegex(RuntimeError, "during integration"),
        ):
            sim.advance(forcings=DRY, duration=900)
        self.assertEqual(sim.storage_m3, 0)
        sim.replace_state(states={1: States(pond=0.01)})
        self.assertEqual(sim.states[1].pond, 0.01)

    def test_compiled_and_reference_confluence(self) -> None:
        for bypass in (False, True):
            network = confluence(bypass)
            runs = []
            for backend in ("scipy", "numba"):
                with patch.dict(os.environ, HLM_NG_SOLVER=backend):
                    sim = Hlm(
                        model=Model252,
                        network=network,
                        parameters={
                            k: Parameters(v_h=0.01 * i)
                            for i, k in enumerate(network.links, 1)
                        },
                        states=States(pond=0.001, topsoil=0.03),
                    )
                self.assertEqual(sim.solver, backend)
                runs.append(
                    [
                        sim.advance(forcings=STORM, duration=900),
                        sim.advance(forcings=DRY, duration=3600),
                    ]
                )
            for a, b in zip(*runs, strict=True):
                self.assertEqual(tuple(b.states), tuple(network.links))
                np.testing.assert_allclose(
                    [a.export_m3, a.evaporation_m3, *a.channel_volumes.values()],
                    [b.export_m3, b.evaporation_m3, *b.channel_volumes.values()],
                    rtol=1e-7,
                    atol=1e-6,
                )
                for k in network.links:
                    np.testing.assert_allclose(
                        a.states[k], b.states[k], rtol=1e-7, atol=1e-11
                    )

    def test_invalid_compiled_rates_do_not_commit_headwaters(self) -> None:
        # Finite parameters, but velocity times length overflows at the outlet.
        network = confluence()
        params = dict.fromkeys(network.links, Parameters())
        params[3] = Parameters(v_h=1e308)
        with patch.dict(os.environ, HLM_NG_SOLVER="numba"):
            sim = Hlm(
                model=Model252, network=network, parameters=params, states=States()
            )
        with self.assertRaisesRegex(RuntimeError, "Invalid rates on link 3"):
            sim.advance(forcings=STORM, duration=3600)
        self.assertEqual(sim.time_s, 0)
        self.assertEqual(sim.storage_m3, 0)

    def test_dry_start_with_depletion_below_a_confluence(self) -> None:
        # Clear Creek, 1 June 2020. Keep both parent trajectories because
        # the channel also affects RK45 step selection on the drying link.
        records = (
            # ID, downstream ID, area (m²), length (m), third-hour rain (m/s)
            (
                252438696,
                252445722,
                192602.79196247712,
                440.9902079654249,
                1.2416861491813028e-7,
            ),
            (
                252439704,
                252445722,
                211862.67783682584,
                418.3262933610755,
                1.3292408828155736e-7,
            ),
            (
                252445722,
                None,
                19261.197059025835,
                93.25029247064074,
                1.275177283468653e-7,
            ),
        )
        network = Network(
            [
                Link(
                    id=k,
                    downstream=to,
                    geometry=Geometry(area_m2=area, length_m=length),
                )
                for k, to, area, length, _ in records
            ]
        )
        sim = Hlm(
            model=Model252, network=network, parameters=Parameters(), states=States()
        )
        pet = (
            3.8137072133004385e-8,
            5.599863611575541e-8,
            6.403349270710325e-8,
            7.196149651285975e-8,
        )
        for hour, rate in enumerate(pet):
            inputs: dict[LinkId, Forcings] = {
                k: Forcings(precipitation=rain if hour == 2 else 0, potential_et=rate)
                for k, _, _, _, rain in records
            }
            rain_m3 = sum(
                inputs[k].precipitation * link.geometry.area_m2 * 3600
                for k, link in network.links.items()
            )
            before = sim.storage_m3
            step = sim.advance(forcings=inputs, duration=3600)
            self.assertEqual(step.time_s, 3600 * (hour + 1))
            self.assertAlmostEqual(
                before + rain_m3,
                sim.storage_m3 + step.export_m3 + step.evaporation_m3,
                delta=1e-8,
            )
            for s in step.states.values():
                self.assertGreaterEqual(min(s.pond, s.topsoil, s.subsurface), 0)
            self.assertGreaterEqual(min(step.channel_volumes.values()), 0)
            if hour == 2:
                self.assertGreater(step.channel_volumes[252445722], 0)
        end = sim.states[252445722]
        self.assertLess(max(end.pond, end.topsoil, end.subsurface), 1e-12)

    def test_four_hours_against_clear_creek_implementation(self) -> None:
        # Hourly outlet volumes from the original runoff/hlm252.py with
        # two wet hours followed by two dry hours on this confluence.
        for bypass, expected in (
            (False, [69.4012997861, 537.232929082, 1015.15745775, 923.37646317]),
            (True, [186.650939244, 743.877749415, 1064.83237762, 864.700032452]),
        ):
            network = confluence(bypass)
            sim = Hlm(
                model=Model252,
                network=network,
                parameters=Parameters(),
                states=States(),
            )
            for hour, reference in enumerate(expected):
                with self.subTest(hour=hour, bypass=bypass):
                    before = sim.storage_m3
                    step = sim.advance(
                        forcings=STORM if hour < 2 else DRY, duration=3600
                    )
                    rain = (
                        sum(
                            STORM[k].precipitation * link.geometry.area_m2 * 3600
                            for k, link in network.links.items()
                        )
                        if hour < 2
                        else 0.0
                    )
                    self.assertAlmostEqual(
                        step.export_m3, reference, delta=1e-6 * reference
                    )
                    self.assertAlmostEqual(
                        before + rain,
                        sim.storage_m3 + step.evaporation_m3 + step.export_m3,
                        delta=1e-7,
                    )
                    self.assertEqual(step.time_s, 3600 * (hour + 1))
                    self.assertEqual(tuple(step.states), (3, 1, 2))
                    self.assertAlmostEqual(
                        step.mean_discharge_m3_s * 3600, step.export_m3
                    )
                    self.assertAlmostEqual(
                        step.runoff_depth(area_m2=1.8e6) * 1.8e6, step.export_m3
                    )
                    self.assertEqual(step.channel_volumes[3] == 0, bypass)
            self.assertAlmostEqual(sim.states[3].topsoil, 0.021006651067, delta=1e-9)

    def test_restart_after_distributed_parameters(self) -> None:
        network = confluence()
        params: dict[LinkId, Parameters] = {
            1: Parameters(v_h=0.03),
            2: Parameters(),
            3: Parameters(),
        }
        sim = Hlm(model=Model252, network=network, parameters=params, states=States())
        first = sim.advance(forcings=STORM, duration=1800)
        later = sim.advance(forcings=DRY, duration=600)
        restarted = Hlm(
            model=Model252,
            network=Network(reversed(tuple(network.links.values()))),
            parameters=params,
            states=first.states,
            channel_volumes=first.channel_volumes,
        )
        replay = restarted.advance(forcings=DRY, duration=600)
        self.assertEqual(replay.export_m3, later.export_m3)
        self.assertEqual(replay.channel_volumes, later.channel_volumes)
        self.assertEqual(replay.states, later.states)
        self.assertEqual(restarted.time_s, 600)
        self.assertEqual(sim.time_s, 2400)

    def test_failure_after_headwater_leaves_time_and_states_intact(self) -> None:
        class FailingModel(Model252):
            @staticmethod
            def equations(
                states: States,
                params: Parameters,
                forcings: Forcings,
                geometry: Geometry,
            ) -> Rates[States]:
                if geometry.length_m == 320 and forcings.precipitation:
                    raise RuntimeError("outlet failure")
                return Model252.equations(states, params, forcings, geometry)

        def make_simulation() -> Hlm[Parameters, States, Forcings]:
            return Hlm(
                model=FailingModel,
                network=confluence(),
                parameters=Parameters(),
                states=States(pond=0.001),
            )

        # A failed compilation should cost one attempt across multiple divides.
        with (
            patch.dict(os.environ, HLM_NG_SOLVER="auto"),
            patch.object(
                _compiled, "compile_rates", wraps=_compiled.compile_rates
            ) as compile_model,
            warnings.catch_warnings(record=True) as caught,
        ):
            warnings.simplefilter("default", RuntimeWarning)
            sim = make_simulation()
            self.assertEqual(make_simulation().solver, "scipy")
            compile_model.assert_called_once_with(FailingModel)
        self.assertEqual(len(caught), 1)
        warning = str(caught[0].message)
        self.assertIn("will use SciPy", warning)
        self.assertIn("FailingModel.equations", warning)
        self.assertIn("TypingError", warning)
        self.assertRegex(warning, r"test_simulation\.py:\d+")
        self.assertIn("Model252.equations(", warning)
        self.assertIn("HLM_NG_SOLVER=numba", warning)
        self.assertNotIn("CPUDispatcher", warning)
        with patch.dict(os.environ, HLM_NG_SOLVER="numba"):
            with self.assertRaises(_compiled.CompilationError) as failure:
                make_simulation()
            self.assertIsNotNone(failure.exception.__cause__)
        self.assertEqual(sim.solver, "scipy")
        before = sim.advance(forcings=DRY, duration=60)
        with self.assertRaisesRegex(RuntimeError, "outlet failure"):
            sim.advance(forcings=STORM, duration=3600)
        self.assertEqual(sim.time_s, 60)
        self.assertEqual(sim.states, before.states)
        self.assertEqual(sim.channel_volumes, before.channel_volumes)
        self.assertEqual(sim.advance(forcings=DRY, duration=60).time_s, 120)

    def test_only_automatic_scipy_selection_warns(self) -> None:
        class CustomRouting(PowerLawRouting):
            pass

        def make_simulation() -> Hlm[Parameters, States, Forcings]:
            return Hlm(
                model=Model252,
                network=confluence(),
                parameters=Parameters(),
                states=States(),
                routing=CustomRouting(),
            )

        with patch.dict(os.environ, HLM_NG_SOLVER="auto"):
            with self.assertWarnsRegex(RuntimeWarning, "will use SciPy.*CustomRouting"):
                self.assertEqual(make_simulation().solver, "scipy")
        with patch.dict(os.environ, HLM_NG_SOLVER="scipy"), warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertEqual(make_simulation().solver, "scipy")
        with patch.dict(os.environ, HLM_NG_SOLVER="numba"):
            with self.assertRaisesRegex(TypeError, "CustomRouting"):
                make_simulation()

    def test_invalid_inputs(self) -> None:
        network = confluence(True)
        with self.assertRaises(ValueError):
            Hlm(
                model=Model252,
                network=network,
                parameters=Parameters(),
                states=States(),
                channel_volumes={1: 0, 2: 0, 3: 1},
            )
        sim = Hlm(
            model=Model252, network=network, parameters=Parameters(), states=States()
        )
        for duration in (0, -1, inf, nan):
            with self.assertRaises(ValueError):
                sim.advance(forcings=DRY, duration=duration)
        with self.assertRaises(ValueError):
            sim.advance(forcings={1: DRY, 2: DRY}, duration=3600)
        self.assertEqual(sim.time_s, 0)

    def test_trace_pond_in_clear_creek_recession(self) -> None:
        # Link 252452823 at 2021-07-13 00 UTC. An unrestricted RK45 step
        # can overshoot the last picometres of surface water on this link.
        link = Link(
            id=252452823,
            downstream=None,
            geometry=Geometry(area_m2=64210.73681246716, length_m=186.50198979553977),
            bypass=True,
        )
        sim = Hlm(
            model=Model252,
            network=Network([link]),
            parameters=Parameters(),
            states=States(
                4.8429463963539115e-11, 0.016942562991271046, 0.006064126907728961
            ),
        )
        initial = sim.storage_m3
        step = sim.advance(
            forcings=Forcings(precipitation=0, potential_et=4.222410600479686e-8),
            duration=3600,
        )
        self.assertGreaterEqual(step.states[link.id].pond, 0)
        self.assertLess(step.states[link.id].pond, 1e-14)
        self.assertAlmostEqual(
            sim.storage_m3 + step.export_m3 + step.evaporation_m3, initial, delta=1e-9
        )

    def test_depletion(self) -> None:
        sim = Hlm(
            model=Model252,
            network=confluence(),
            parameters=Parameters(),
            states=States(pond=1e-7),
        )
        initial = sim.storage_m3
        step = sim.advance(forcings=DRY, duration=3600)
        self.assertAlmostEqual(
            sim.storage_m3 + step.export_m3 + step.evaporation_m3, initial, delta=1e-9
        )
        for state in step.states.values():
            self.assertEqual(state, States())
