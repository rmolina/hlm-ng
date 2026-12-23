"""Use the BMI as a driver would, with input order opposite to routing order."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
from bmipy import Bmi

from hlm_models.model252 import BmiHlm252, Forcings, Model252, Parameters, States
from hlm_models.model400 import BmiHlm400
from hlm_ng import Geometry, Hlm
from hlm_ng.network import Link, Network
from hlm_ng.routing import PowerLawRouting

RAIN = "grid_rain_rate"
PET = "water_potential_evaporation_flux"
RUNOFF = "land_surface_water__runoff_depth"


class BmiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "divide.json"
        self.links: list[dict[str, Any]] = [
            dict(
                id="out",
                downstream=None,
                area_m2=50000,
                length_m=120,
                bypass=True,
                x=20,
                y=30,
            ),
            dict(id=7, downstream="out", area_m2=200000, length_m=300, x=10, y=50),
        ]
        self.config: dict[str, Any] = dict(
            divide_id="cat-1", divide_area_m2=260000, network=dict(links=self.links)
        )
        self.bmi = BmiHlm252()
        self.addCleanup(self.bmi.finalize)

    def initialize(self) -> None:
        self.path.write_text(json.dumps(self.config))
        self.bmi.initialize(str(self.path))

    def test_metadata(self) -> None:
        self.initialize()
        b = self.bmi
        self.assertIsInstance(b, Bmi)
        self.assertEqual(b.get_component_name(), "Model252")
        self.assertEqual(b.divide_id, "cat-1")
        self.assertEqual(b.link_ids, ("out", 7))
        self.assertEqual(b.get_input_var_names(), (RAIN, PET))
        self.assertEqual(b.get_output_var_names(), (RUNOFF,))
        self.assertEqual((b.get_input_item_count(), b.get_output_item_count()), (2, 1))
        self.assertEqual((b.get_time_step(), b.get_time_units()), (3600, "s"))
        self.assertEqual(b.get_start_time(), 0)
        self.assertGreater(b.get_end_time(), b.get_time_step())
        self.assertEqual(b.get_grid_type(1), "points")
        self.assertEqual(b.get_grid_type(0), "scalar")
        self.assertEqual((b.get_grid_rank(0), b.get_grid_rank(1)), (0, 2))
        self.assertEqual(
            (
                b.get_grid_node_count(1),
                b.get_grid_edge_count(1),
                b.get_grid_face_count(1),
            ),
            (2, 0, 0),
        )
        for name, grid, unit in [
            (RAIN, 1, "m s-1"),
            (PET, 0, "m s-1"),
            (RUNOFF, 0, "m"),
            ("v_h", 0, "m s-1"),
            ("v_0", 0, "m s-1"),
            ("pond", 1, "m"),
            ("channel_volume", 1, "m3"),
        ]:
            self.assertEqual(b.get_var_type(name), "float64")
            self.assertEqual(b.get_var_units(name), unit)
            self.assertEqual(b.get_var_grid(name), grid)
            self.assertEqual(b.get_var_location(name), "node")
            self.assertEqual(b.get_var_itemsize(name), 8)
            self.assertEqual(b.get_var_nbytes(name), 8 * b.get_grid_size(grid))
        np.testing.assert_array_equal(b.get_grid_x(1, np.empty(2)), [20, 10])
        np.testing.assert_array_equal(b.get_grid_y(1, np.empty(2)), [30, 50])
        with self.assertRaises(KeyError):
            b.get_var_grid("unknown")
        with self.assertRaises(KeyError):
            b.get_grid_size(2)

    def test_restart_and_nextgen_overrides_match_simulation(self) -> None:
        states = [
            dict(id=7, states=dict(pond=0.002), channel_m3=0.4),
            dict(id="out", states=dict(topsoil=0.03)),
        ]
        self.config.update(
            initial_states=states,
            parameters=dict(k_i_factor=0.03),
            routing=dict(lambda_2=-0.05),
        )
        for field in ("network", "parameters", "routing", "initial_states"):
            other = self.path.with_name(field + ".json")
            other.write_text(json.dumps(self.config[field]))
            self.config[field] = other.name
        self.initialize()
        b = self.bmi
        network = Network(
            [
                Link(
                    id="out",
                    downstream=None,
                    geometry=Geometry(area_m2=50000, length_m=120),
                    bypass=True,
                ),
                Link(
                    id=7,
                    downstream="out",
                    geometry=Geometry(area_m2=200000, length_m=300),
                ),
            ]
        )
        sim = Hlm(
            model=Model252,
            network=network,
            parameters=Parameters(k_i_factor=0.03, v_h=0.04),
            states={"out": States(topsoil=0.03), 7: States(pond=0.003)},
            channel_volumes={"out": 0, 7: 0.4},
            routing=PowerLawRouting(v_0=0.4, lambda_2=-0.05),
        )
        pond = b.get_value_ptr("pond")
        output = b.get_value_ptr(RUNOFF)
        mass = {
            name: b.get_value_ptr("ngen::mass_" + name)
            for name in ("in", "out", "stored", "leaked")
        }
        for name, values in mass.items():
            key = "ngen::mass_" + name
            self.assertEqual(b.get_var_units(key), "mm")
            self.assertEqual(b.get_var_grid(key), 0)
            self.assertFalse(values.flags.writeable)
            with self.assertRaises(ValueError):
                b.set_value(key, np.ones(1))
        # Initial channel water is already available. Diagnostics use the
        # 250000 m² of land, while the coupling depth uses the 260000 m² divide.
        self.assertAlmostEqual(mass["in"][0], (1500 + 400 + 0.4) / 250)
        self.assertEqual(mass["in"][0], mass["stored"][0])
        np.testing.assert_array_equal(pond, [0, 0.002])
        b.set_value("v_h", np.array([0.04]))
        b.get_value_ptr("v_0")[0] = 0.4
        b.set_value_at_indices("pond", np.array([1]), np.array([0.003]))
        b.set_value(PET, np.array([1e-8]))
        losses = 0.0
        for rain in (1e-6, 0.0):
            b.set_value(RAIN, np.array([0.0, rain]))
            b.update()
            step = sim.advance(
                duration=3600,
                forcings={
                    "out": Forcings(precipitation=0, potential_et=1e-8),
                    7: Forcings(precipitation=rain, potential_et=1e-8),
                },
            )
            self.assertEqual(output[0], step.export_m3 / 260000)
            losses += step.export_m3 + step.evaporation_m3
            self.assertAlmostEqual(mass["in"][0], (1500 + 600 + 0.4 + 720) / 250)
            self.assertAlmostEqual(mass["out"][0], losses / 250)
            self.assertAlmostEqual(mass["stored"][0], sim.storage_m3 / 250)
            self.assertEqual(mass["leaked"][0], 0.0)
            for name, values in mass.items():
                self.assertIs(values, b.get_value_ptr("ngen::mass_" + name))
            report = b.water_balance
            assert report is not None
            self.assertEqual(report.violations, 0)
            self.assertAlmostEqual(report.cumulative_residual_mm, 0)
            self.assertEqual(b.get_current_time(), step.time_s)
            self.assertIs(output, b.get_value_ptr(RUNOFF))
            self.assertIs(pond, b.get_value_ptr("pond"))
            self.assertEqual(pond[1], step.states[7].pond)
            self.assertEqual(
                b.get_value_ptr("channel_volume")[1], step.channel_volumes[7]
            )
        for key in ("v_h", "v_0", RUNOFF):
            with self.assertRaises(ValueError):
                b.set_value(key, np.zeros_like(b.get_value_ptr(key)))

    def test_balance_configuration(self) -> None:
        self.config["water_balance"] = "off"
        self.initialize()
        b = self.bmi
        b.set_value(RAIN, np.array([1e-6, 0]))
        b.set_value(PET, np.zeros(1))
        b.update()
        self.assertIsNone(b.water_balance)
        with self.assertRaises(KeyError):
            b.get_value_ptr("ngen::mass_in")
        b.finalize()
        for mode, tolerance in (("bad", 1e-6), ("strict", -1), ("summary", True)):
            self.config.update(water_balance=mode, balance_tolerance_mm=tolerance)
            with self.assertRaises(ValueError):
                self.initialize()
        self.config.update(water_balance="strict", balance_tolerance_mm=1e-6)
        self.initialize()
        self.assertEqual(b.get_value_ptr("ngen::mass_in")[0], 0.0)

    def test_boundary_writes_match_a_restart_on_both_solvers(self) -> None:
        for adapter, field in ((BmiHlm252, "topsoil"), (BmiHlm400, "snow")):
            if adapter is BmiHlm400:
                self.setup_model400()
            for solver in ("scipy", "numba"):
                with (
                    self.subTest(adapter=adapter, solver=solver),
                    patch.dict(os.environ, HLM_NG_SOLVER=solver),
                ):
                    self.config["water_balance"] = "strict"
                    self.path.write_text(json.dumps(self.config))
                    b, restart, control = adapter(), adapter(), adapter()
                    for model in (b, restart, control):
                        model.initialize(str(self.path))
                        self.addCleanup(model.finalize)
                        model.set_value(RAIN, np.zeros(2))
                        model.set_value(PET, np.zeros(1))
                        if adapter is BmiHlm400:
                            model.set_value("temperature", np.full(2, 4.0))
                    # First advance from dry stores. The restart starts later
                    # from the same corrected values, entered as initial data.
                    b.update()
                    control.update()
                    ptr = b.get_value_ptr(field)
                    stored = b.get_value_ptr("ngen::mass_stored")
                    for model in (b, restart):
                        model.set_value_at_indices(
                            field, np.array([1]), np.array([0.01])
                        )
                        model.set_value("channel_volume", np.array([0.0, 10.0]))
                    # 10 mm over 80% of the modeled area plus ten cubic metres.
                    self.assertAlmostEqual(stored[0], 8.04)
                    if adapter is BmiHlm400:
                        for model in (b, restart):
                            model.set_value("frost_index", np.array([20.0, 57.0]))
                        self.assertAlmostEqual(stored[0], 8.04)
                        with self.assertRaises(ValueError):
                            b.set_value("frost_index", np.array([0.0, 58.0]))
                    self.assertIs(ptr, b.get_value_ptr(field))
                    self.assertFalse(ptr.flags.writeable)
                    np.testing.assert_array_equal(ptr, [0.0, 0.01])
                    self.assertEqual(b.get_current_time(), 3600)
                    self.assertEqual(b.get_value_ptr(RUNOFF)[0], 0)
                    self.assertAlmostEqual(b.get_value_ptr("ngen::mass_in")[0], 8.04)
                    self.assertEqual(b.get_value_ptr("ngen::mass_leaked")[0], 0)
                    b.update_until(14400)
                    restart.update_until(10800)
                    control.update_until(14400)
                    fields = adapter.model.units()
                    for key in (
                        *fields["states"],
                        *fields.get("memory", {}),
                        "channel_volume",
                        RUNOFF,
                    ):
                        np.testing.assert_array_equal(
                            b.get_value_ptr(key), restart.get_value_ptr(key)
                        )
                    self.assertNotEqual(ptr[1], control.get_value_ptr(field)[1])
                    report = b.water_balance
                    assert report is not None
                    self.assertAlmostEqual(report.assimilation_in_mm, 8.04)
                    self.assertEqual(report.intervals, 4)
                    self.assertAlmostEqual(report.cumulative_residual_mm, 0)
                    self.assertEqual(report.violations, 0)

    def test_boundary_edits_are_atomic_and_use_net_storage(self) -> None:
        for solver in ("scipy", "numba"):
            with (
                self.subTest(solver=solver),
                patch.dict(os.environ, HLM_NG_SOLVER=solver),
            ):
                self.initialize()
                b = self.bmi
                b.set_value(RAIN, np.zeros(2))
                b.set_value(PET, np.zeros(1))
                b.update()
                b.set_value("topsoil", np.array([0.01, 0.0]))
                b.update()
                before = b.water_balance
                assert before is not None
                old = b.get_value_ptr("topsoil").copy()
                for bad in (-1.0, np.inf, np.nan):
                    with self.assertRaises(ValueError):
                        b.set_value("topsoil", np.array([0.0, bad]))
                with self.assertRaises(ValueError):
                    b.set_value_at_indices("channel_volume", np.array([0]), np.ones(1))
                with self.assertRaises(IndexError):
                    b.set_value_at_indices("topsoil", np.array([2]), np.ones(1))
                np.testing.assert_array_equal(b.get_value_ptr("topsoil"), old)
                self.assertEqual(b.water_balance, before)
                # Transfer 1 mm of domain water to a different hillslope.
                b.set_value("topsoil", old - np.array([0.005, 0.0]))
                self.assertAlmostEqual(
                    b.get_value_ptr("ngen::mass_out")[0], before.mass_out_mm + 1
                )
                b.set_value("pond", np.array([0.0, 0.00125]))
                report = b.water_balance
                assert report is not None
                self.assertAlmostEqual(report.assimilation_in_mm, 2)
                self.assertAlmostEqual(report.assimilation_out_mm, 0)
                self.assertAlmostEqual(report.mass_out_mm, before.mass_out_mm)
                self.assertAlmostEqual(report.mass_stored_mm, before.mass_stored_mm)
                b.update()
                b.finalize()

    def test_state_writes_are_rejected_during_update(self) -> None:
        self.initialize()
        b = self.bmi

        def edit() -> None:
            b.set_value("topsoil", np.ones(2))

        with (
            patch.object(b, "_initial_simulation", side_effect=edit),
            self.assertRaisesRegex(RuntimeError, "during integration"),
        ):
            b.update()
        np.testing.assert_array_equal(b.get_value_ptr("topsoil"), np.zeros(2))
        b.set_value("topsoil", np.ones(2))

    def test_initial_analysis_sets_storage_without_an_assimilation_flux(self) -> None:
        self.config.update(
            water_balance="strict", assimilation={"topsoil": "increment"}
        )
        for solver in ("numba", "scipy"):
            with (
                self.subTest(solver=solver),
                patch.dict(os.environ, HLM_NG_SOLVER=solver),
            ):
                self.initialize()
                b = self.bmi
                b.set_value(RAIN, np.zeros(2))
                b.set_value(PET, np.zeros(1))
                b.set_value("topsoil", np.full(2, 0.02))
                b.set_value("topsoil_increment", np.array([-0.01, 0.005]))
                b.update()
                report = b.water_balance
                assert report is not None
                # 10 mm and 25 mm on 20% and 80% of the modeled area.
                self.assertAlmostEqual(report.mass_in_mm, 22)
                self.assertEqual(report.assimilation_in_mm, 0)
                self.assertEqual(report.assimilation_out_mm, 0)
                self.assertAlmostEqual(report.cumulative_residual_mm, 0)
                b.finalize()

    def test_optional_analysis_inputs_are_equivalent_and_apply_only_once(self) -> None:
        for solver in ("numba", "scipy"):
            with (
                self.subTest(solver=solver),
                patch.dict(os.environ, HLM_NG_SOLVER=solver),
            ):
                self.config.update(
                    water_balance="strict", initial_states={"topsoil": 0.02}
                )
                results = []
                for mode in ("analysis", "increment", "factor"):
                    key = "topsoil_" + mode
                    self.config["assimilation"] = {"topsoil": mode}
                    self.initialize()
                    b = self.bmi
                    self.assertEqual(b.get_input_var_names(), (RAIN, PET, key))
                    self.assertEqual(b.get_output_var_names(), (RUNOFF, "topsoil"))
                    self.assertEqual(b.get_var_grid(key), 1)
                    self.assertEqual(
                        b.get_var_units(key), "1" if mode == "factor" else "m"
                    )
                    b.set_value(RAIN, np.zeros(2))
                    b.set_value(PET, np.zeros(1))
                    b.update()
                    prior = b.get_value_ptr("topsoil").copy()
                    before = b.water_balance
                    values = {
                        "analysis": prior * 2,
                        "increment": prior,
                        "factor": np.full(2, 2.0),
                    }[mode]
                    b.set_value(key, values)
                    b.set_value(PET, np.array([-1.0]))
                    with self.assertRaises(ValueError):
                        b.update()
                    self.assertEqual(b.water_balance, before)
                    np.testing.assert_array_equal(b.get_value_ptr("topsoil"), prior)
                    b.set_value(PET, np.zeros(1))
                    b.update_until(14400)
                    report = b.water_balance
                    assert report is not None
                    self.assertAlmostEqual(
                        report.assimilation_in_mm,
                        1000 * (0.2 * prior[0] + 0.8 * prior[1]),
                    )
                    self.assertAlmostEqual(report.cumulative_residual_mm, 0)
                    np.testing.assert_array_equal(b.get_value_ptr(key), values)
                    results.append(b.get_value_ptr("topsoil").copy())
                    # First indexed correction of a new hour must leave the
                    # unselected link alone even when the last one was dense.
                    forecast = results[-1][0]
                    new = {"analysis": 0.0, "increment": -forecast, "factor": 0.0}[mode]
                    b.set_value_at_indices(key, np.array([0]), np.array([new]))
                    b.update()
                    report = b.water_balance
                    assert report is not None
                    self.assertAlmostEqual(report.assimilation_out_mm, forecast * 200)
                    self.assertAlmostEqual(report.cumulative_residual_mm, 0)
                    b.finalize()
                np.testing.assert_array_equal(results[0], results[1])
                np.testing.assert_array_equal(results[0], results[2])

    def test_model400_analysis_precedes_frost_hook_and_is_atomic(self) -> None:
        self.setup_model400()
        self.config.update(
            water_balance="strict",
            assimilation={
                "snow": "increment",
                "frost_index": "analysis",
                "channel_volume": "increment",
            },
        )
        self.path.write_text(json.dumps(self.config))
        for solver in ("numba", "scipy"):
            with (
                self.subTest(solver=solver),
                patch.dict(os.environ, HLM_NG_SOLVER=solver),
            ):
                b = BmiHlm400()
                b.initialize(str(self.path))
                self.addCleanup(b.finalize)
                b.set_value(RAIN, np.zeros(2))
                b.set_value(PET, np.zeros(1))
                b.set_value("temperature", np.full(2, -5.0))
                b.update()
                before = b.water_balance
                b.set_value("snow_increment", np.array([0.01, 0.0]))
                b.set_value("frost_index_analysis", np.array([57.0, 58.0]))
                b.set_value("channel_volume_increment", np.array([0.0, 10.0]))
                with self.assertRaises(ValueError):
                    b.update()
                self.assertEqual(b.water_balance, before)
                np.testing.assert_array_equal(b.get_value_ptr("snow"), np.zeros(2))
                b.set_value_at_indices(
                    "frost_index_analysis", np.array([1]), np.array([30.0])
                )
                b.update()
                self.assertEqual(b.get_value_ptr("frost_index")[0], 57)
                self.assertGreater(b.get_value_ptr("frost_index")[1], 30)
                self.assertAlmostEqual(b.get_value_ptr("ngen::mass_in")[0], 2.04)
                report = b.water_balance
                assert report is not None
                self.assertAlmostEqual(report.assimilation_in_mm, 2.04)
                self.assertAlmostEqual(report.cumulative_residual_mm, 0)

    def test_analysis_with_balance_off_and_invalid_inputs(self) -> None:
        self.config.update(
            water_balance="off", assimilation={"pond": "increment", "topsoil": "factor"}
        )
        self.initialize()
        b = self.bmi
        b.set_value(RAIN, np.zeros(2))
        b.set_value(PET, np.zeros(1))
        b.update()
        for invalid in (np.nan, -0.5, np.inf):
            with self.assertRaises(ValueError):
                b.set_value("topsoil_factor", np.array([1.0, invalid]))
        b.set_value("pond_increment", np.array([0.0, -0.01]))
        with self.assertRaises(ValueError):
            b.update()
        self.assertEqual(b.get_current_time(), 3600)
        b.set_value("pond_increment", np.array([0.0, 0.01]))
        b.update()
        self.assertGreater(b.get_value_ptr(RUNOFF)[0], 0.0)
        self.assertIsNone(b.water_balance)

    def test_array_access(self) -> None:
        self.initialize()
        b = self.bmi
        inds = np.array([1, 0])
        data = np.array([3e-6, 2e-6])
        b.set_value_at_indices(RAIN, inds, data)
        dest = np.empty(2)
        self.assertIs(b.get_value(RAIN, dest), dest)
        np.testing.assert_array_equal(dest, data[::-1])
        self.assertIs(b.get_value_at_indices(RAIN, dest, inds), dest)
        np.testing.assert_array_equal(dest, data)
        dest.fill(0)
        np.testing.assert_array_equal(b.get_value_ptr(RAIN), data[::-1])
        with self.assertRaises(IndexError):
            b.set_value_at_indices(RAIN, np.array([-1]), np.ones(1))
        with self.assertRaises(ValueError):
            b.set_value_at_indices(RAIN, inds, np.ones(1))
        with self.assertRaises(ValueError):
            b.set_value(RAIN, np.ones(1))
        with self.assertRaises(ValueError):
            b.get_value(PET, dest)

    def test_clock_grids_and_lifecycle(self) -> None:
        for row in self.links:
            del row["x"], row["y"]
        self.config.update(
            timestep_s=300,
            forcing_grids={"precipitation": "divide", "potential_et": "hillslope"},
        )
        self.initialize()
        b = self.bmi
        with self.assertRaises(RuntimeError):
            self.initialize()
        self.assertEqual(b.get_var_grid(RAIN), 0)
        self.assertEqual(b.get_var_grid(PET), 1)
        with self.assertRaises(NotImplementedError):
            b.get_grid_x(1, np.empty(2))
        b.set_value(RAIN, np.array([1e-6]))
        b.set_value(PET, np.array([0, 1e-8]))
        b.update_until(600)
        b.update_until(600)
        self.assertEqual(b.get_current_time(), 600)
        for target in [0, 605, float("nan")]:
            with self.assertRaises(ValueError):
                b.update_until(target)
        b.finalize()
        with self.assertRaises(RuntimeError):
            b.update()
        self.initialize()
        self.assertEqual(b.get_current_time(), 0)
        self.assertTrue(np.isnan(b.get_value_ptr(RAIN)).all())

    def test_failed_updates_keep_previous_state(self) -> None:
        self.initialize()
        b = self.bmi
        b.set_value(RAIN, np.array([1e-6, 0]))
        with self.assertRaisesRegex(ValueError, PET):
            b.update()
        b.set_value(PET, np.zeros(1))
        b.set_value("channel_volume", np.array([1, 0]))
        with self.assertRaises(ValueError):
            b.update()
        self.assertEqual(b.get_current_time(), 0)
        b.set_value("channel_volume", np.zeros(2))
        b.update()
        before = b.get_value_ptr("pond").copy()
        q = b.get_value_ptr(RUNOFF).copy()
        b.set_value(RAIN, np.array([1e-6, -1e-6]))
        with self.assertRaises(ValueError):
            b.update()
        np.testing.assert_array_equal(b.get_value_ptr("pond"), before)
        np.testing.assert_array_equal(b.get_value_ptr(RUNOFF), q)
        self.assertEqual(b.get_current_time(), 3600)

    def test_retry_preserves_distributed_pet_and_scalar_rain(self) -> None:
        self.config["forcing_grids"] = {
            "precipitation": "divide",
            "potential_et": "hillslope",
        }
        self.initialize()
        b = self.bmi
        b.set_value(RAIN, np.array([1e-6]))
        b.set_value(PET, np.array([1e-8, 2e-8]))
        b.update()
        pond = b.get_value_ptr("pond")
        before = pond.copy()
        b.set_value_at_indices(PET, np.array([1]), np.array([-1.0]))
        with self.assertRaises(ValueError):
            b.update()
        np.testing.assert_array_equal(pond, before)
        b.set_value_at_indices(PET, np.array([1]), np.array([2e-8]))
        b.update()
        self.assertIs(pond, b.get_value_ptr("pond"))
        self.assertEqual(b.get_current_time(), 7200)
        expected = pond.copy()
        b.finalize()
        self.initialize()
        b.set_value(RAIN, np.array([1e-6]))
        b.set_value(PET, np.array([1e-8, 2e-8]))
        b.update_until(7200)
        np.testing.assert_array_equal(b.get_value_ptr("pond"), expected)

    def test_runoff_conversion_changes_only_the_depth_sent_to_nextgen(self) -> None:
        # With zero PET the first hour's mass_out is entirely outlet runoff.
        # Its diagnostic depth always includes both hillslopes (250,000 m²).
        for adapter in (BmiHlm252, BmiHlm400):
            if adapter is BmiHlm400:
                self.setup_model400()
                self.config["initial_states"] = dict(aquifer=0.1)
            else:
                self.config["initial_states"] = dict(subsurface=0.1)
            for solver in ("numba", "scipy"):
                with self.subTest(adapter=adapter, solver=solver), patch.dict(
                    os.environ, HLM_NG_SOLVER=solver
                ):
                    b = adapter()
                    for rule in (None, "preserve_volume", "preserve_depth"):
                        config = dict(self.config, water_balance="strict")
                        if rule is not None:
                            config["runoff_conversion"] = rule
                        self.path.write_text(json.dumps(config))
                        b.initialize(str(self.path))
                        b.set_value(RAIN, np.zeros(2))
                        b.set_value(PET, np.zeros(1))
                        if adapter is BmiHlm400:
                            b.set_value("temperature", np.full(2, 5.0))
                        depth = b.get_value_ptr(RUNOFF)
                        b.update()
                        self.assertGreater(depth[0], 0)
                        export = b.get_value_ptr("ngen::mass_out")[0] * 250000 / 1000
                        area = 250000 if rule == "preserve_depth" else 260000
                        self.assertAlmostEqual(depth[0] * area, export)
                        if rule is None:
                            default = depth[0]
                            balance = b.water_balance
                            channels = b.get_value_ptr("channel_volume").copy()
                        else:
                            self.assertEqual(b.water_balance, balance)
                            np.testing.assert_array_equal(
                                b.get_value_ptr("channel_volume"), channels
                            )
                            if rule == "preserve_volume":
                                self.assertEqual(depth[0], default)
                        b.finalize()

    def test_invalid_configuration(self) -> None:
        original = self.config.copy()
        row = dict(id=7, states={})
        changes: list[dict[str, Any]] = [
            {"assimilation": ["topsoil"]},
            {"assimilation": {"topsoil": "unknown"}},
            {"assimilation": {"v_h": "analysis"}},
            {"assimilation": {RUNOFF: "increment"}},
            dict(initial_states=[row]),
            dict(initial_states=[row, row]),
            dict(initial_states={"pond": -1}),
            dict(timestep_s=0),
            dict(divide_area_m2=0),
            dict(runoff_conversion="unknown"),
            dict(runoff_conversion=None),
            dict(runoff_conversion=True),
            dict(network={"links": [dict(self.links[0], downstream=999)]}),
            dict(network={"links": [self.links[0], dict(self.links[1], x=None)]}),
            dict(forcing_grids=dict(unknown="divide")),
            dict(forcing_grids=dict(precipitation="unknown")),
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.config = original | change
                self.initialize()

    def setup_model400(self) -> None:
        self.config["parameters"] = dict(
            static_capacity=0.1,
            infiltration=0.009 / 3600,
            percolation=0.003 / 3600,
            surface_velocity=0.025,
            interflow_time=172800,
            baseflow_time=15 * 86400,
            melt_factor=0.003 / 86400,
            temperature_threshold=1,
        )

    def test_model400_memory_and_snow(self) -> None:
        self.setup_model400()
        self.path.write_text(json.dumps(self.config))
        b = BmiHlm400()
        self.addCleanup(b.finalize)
        b.initialize(str(self.path))
        self.assertEqual(b.get_component_name(), "Model400")
        self.assertEqual(b.get_input_var_names(), (RAIN, PET, "temperature"))
        self.assertEqual(b.get_var_units("temperature"), "degC")
        b.set_value(RAIN, np.array([0.012 / 3600, 0.0]))
        b.set_value(PET, np.zeros(1))
        b.set_value("temperature", np.array([-5, -5]))
        self.assertEqual(b.get_var_units("frost_index"), "K d")
        index = b.get_value_ptr("frost_index")
        b.update()
        np.testing.assert_allclose(index, [5 / 24, 5 / 24])
        np.testing.assert_allclose(b.get_value_ptr("snow"), [0.012, 0])
        # The 12 mm snowfall covers one fifth of the network. Frost index
        # is diagnostic memory, and contributes no water.
        self.assertAlmostEqual(b.get_value_ptr("ngen::mass_in")[0], 2.4)
        self.assertAlmostEqual(b.get_value_ptr("ngen::mass_stored")[0], 2.4)
        self.assertEqual(b.get_value_ptr("ngen::mass_leaked")[0], 0)
        self.assertEqual(b.get_value_ptr(RUNOFF)[0], 0)
        self.assertFalse(index.flags.writeable)
        self.config["initial_states"] = [
            dict(
                id=k,
                states=dict(snow=float(b.get_value_ptr("snow")[i])),
                memory=dict(frost_index=float(index[i])),
            )
            for i, k in reversed(list(enumerate(b.link_ids)))
        ]
        self.path.write_text(json.dumps(self.config))
        other = BmiHlm400()
        self.addCleanup(other.finalize)
        other.initialize(str(self.path))
        for name in b.get_input_var_names():
            other.set_value(name, b.get_value_ptr(name))
        b.update_until(10800)
        other.update()
        other.update()
        for name in ("snow", "frost_index", RUNOFF):
            np.testing.assert_array_equal(
                b.get_value_ptr(name), other.get_value_ptr(name)
            )
        self.assertLess(index[0], index[1])

    def test_initial_memory_validation(self) -> None:
        self.config["initial_memory"] = {"frost_index": 15}
        with self.assertRaisesRegex(ValueError, "no interval memory"):
            self.initialize()
        self.setup_model400()
        b = BmiHlm400()
        self.addCleanup(b.finalize)
        for value in (-1, 58, True):
            self.config["initial_memory"] = {"frost_index": value}
            self.path.write_text(json.dumps(self.config))
            with self.subTest(value=value), self.assertRaises(ValueError):
                b.initialize(str(self.path))
        self.config.pop("initial_memory")
        self.config["initial_states"] = [
            dict(id=row["id"], states={}) for row in self.links
        ]
        self.path.write_text(json.dumps(self.config))
        with self.assertRaisesRegex(ValueError, "memory"):
            b.initialize(str(self.path))

    def test_initial_memory_per_link_controls_first_thaw(self) -> None:
        self.setup_model400()
        self.config.update(
            initial_states=dict(snow=0.01), initial_memory=dict(frost_index=57)
        )
        self.path.write_text(json.dumps(self.config))
        b = BmiHlm400()
        self.addCleanup(b.finalize)
        b.initialize(str(self.path))
        np.testing.assert_array_equal(b.get_value_ptr("frost_index"), [57, 57])
        b.set_value("frost_index", np.array([57.0, 0.0]))
        b.set_value(RAIN, np.zeros(2))
        b.set_value(PET, np.zeros(1))
        b.set_value("temperature", np.array([4.0, 4.0]))
        b.update()
        self.assertEqual(b.get_value_ptr("static")[0], 0)
        self.assertGreater(b.get_value_ptr("static")[1], 0)
        self.assertGreater(b.get_value_ptr("surface")[0], 0)
        self.assertEqual(b.get_value_ptr("surface")[1], 0)
        np.testing.assert_allclose(b.get_value_ptr("snow"), [0.0095, 0.0095])
