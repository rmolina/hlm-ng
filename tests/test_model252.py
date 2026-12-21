import unittest
from math import fsum, inf, nan

from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry

GEOMETRY = Geometry(area_m2=200_000, length_m=320)


class Model252Tests(unittest.TestCase):
    def test_clear_creek_reference(self) -> None:
        # First RHS evaluation of the research implementation on a single
        # bypass link. Divide its volume rate by the local area for runoff.
        result = Model252.equations(
            States(0.002, 0.065, 0.12),
            Parameters(),
            Forcings(precipitation=1e-6, potential_et=2e-7),
            GEOMETRY,
        )
        self.assertAlmostEqual(
            result.derivatives.pond, 6.639238319327731e-7, delta=1e-20
        )
        self.assertAlmostEqual(
            result.derivatives.topsoil, 9.350137815126042e-8, delta=1e-20
        )
        self.assertAlmostEqual(
            result.derivatives.subsurface, -2.551021008403361e-8, delta=1e-20
        )
        self.assertAlmostEqual(result.runoff, 6.8085e-8, delta=1e-20)
        self.assertEqual(result.actual_et, 2e-7)

    def test_dry_store_limits_et_to_precipitation(self) -> None:
        forcings = Forcings(precipitation=1e-8, potential_et=2e-7)
        result = Model252.equations(States(), Parameters(), forcings, GEOMETRY)
        self.assertEqual(result.actual_et, forcings.precipitation)
        self.assertEqual(result.derivatives, States())
        self.assertEqual(result.runoff, 0.0)

    def test_balance_including_trace_pond_and_saturated_topsoil(self) -> None:
        for states in (States(), States(1e-320), States(0.004, 0.14, 0.1)):
            for pet in (0.0, 2e-7):
                with self.subTest(states=states, pet=pet):
                    forcings = Forcings(precipitation=1e-6, potential_et=pet)
                    rates = Model252.equations(states, Parameters(), forcings, GEOMETRY)
                    change = fsum(rates.derivatives)
                    self.assertAlmostEqual(
                        change + rates.runoff + rates.actual_et,
                        forcings.precipitation,
                        delta=1e-20,
                    )

    def test_invalid_inputs(self) -> None:
        for value in (-0.1, nan, inf):
            with self.assertRaises(ValueError):
                Parameters(v_h=value)
            with self.assertRaises(ValueError):
                Forcings(precipitation=value, potential_et=0.0)
        with self.assertRaises(ValueError):
            Parameters(s_l=0.5, h_b=0.5)
