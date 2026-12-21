"""Unit discovery across formulations with different states and forcings."""

import unittest

from hlm_models.model252 import Model252
from hlm_models.model400 import Model400


class UnitsTests(unittest.TestCase):
    def test_water_stores_and_rates(self) -> None:
        for model in (Model252, Model400):
            with self.subTest(model=model.__name__):
                units = model.units()
                self.assertEqual(units["states"].keys(), units["derivatives"].keys())
                self.assertEqual(set(units["states"].values()), {"m"})
                self.assertEqual(set(units["derivatives"].values()), {"m s-1"})
                self.assertEqual(units["forcings"]["precipitation"], "m s-1")
                self.assertEqual(units["forcings"]["potential_et"], "m s-1")
                self.assertEqual(units["rates"]["runoff"], "m s-1")

    def test_model252(self) -> None:
        units = Model252.units()
        self.assertEqual(units["states"]["pond"], "m")
        self.assertEqual(units["parameters"]["v_h"], "m s-1")
        self.assertEqual(units["parameters"]["k_3"], "s-1")
        self.assertEqual(units["parameters"]["k_i_factor"], "1")

    def test_model400(self) -> None:
        units = Model400.units()
        self.assertEqual(units["states"]["snow"], "m")
        self.assertEqual(units["forcings"]["temperature"], "degC")
        self.assertNotIn("frozen_ground", units["forcings"])
        self.assertEqual(units["memory"]["frost_index"], "K d")
        self.assertEqual(units["parameters"]["melt_factor"], "m s-1 K-1")
        self.assertEqual(units["parameters"]["interflow_time"], "s")
