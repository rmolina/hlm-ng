"""Channel water balance with a routing law supplied by a model author."""

import unittest
from dataclasses import dataclass
from math import inf, nan

from hlm_ng import Geometry
from hlm_ng.routing import Channel, Outflow, PowerLawRouting, Routing
from hlm_ng.units import Area, Duration


@dataclass(frozen=True)
class LinearReservoir(Routing):
    residence_time: Duration

    def prepare(self, geometry: Geometry, *, drainage_area_m2: Area) -> Outflow:
        return lambda volume: volume / self.residence_time


GEOMETRY = Geometry(area_m2=200_000, length_m=320)


class ChannelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.channel = Channel(
            geometry=GEOMETRY,
            drainage_area_m2=1_000_000,
            routing=LinearReservoir(100.0),
        )

    def test_external_routing_law(self) -> None:
        self.assertEqual(LinearReservoir.units(), {"residence_time": "s"})
        self.assertEqual(self.channel.discharge(500), 5.0)
        self.assertEqual(self.channel.discharge(300), 3.0)

    def test_local_runoff_and_upstream_discharge_enter_once(self) -> None:
        # 5e-6 m/s over the local area contributes 1 m³/s, even though
        # the entire upstream tree covers five times that area.
        rates = self.channel.rates(500, runoff=5e-6, upstream=3.0)
        self.assertEqual(rates.discharge, 5.0)
        self.assertEqual(rates.storage_rate, -1.0)

    def test_dry_channel_can_fill(self) -> None:
        rates = self.channel.rates(0, runoff=5e-6, upstream=3.0)
        self.assertEqual(rates.discharge, 0.0)
        self.assertEqual(rates.storage_rate, 4.0)
        self.assertEqual(self.channel.discharge(-1e-14), 0.0)

    def test_invalid_area(self) -> None:
        for area in (GEOMETRY.area_m2 - 1, inf, nan):
            with self.assertRaises(ValueError):
                Channel(
                    geometry=GEOMETRY,
                    drainage_area_m2=area,
                    routing=LinearReservoir(10),
                )

    def test_invalid_inputs(self) -> None:
        for bad in (inf, nan):
            with self.assertRaises(ValueError):
                self.channel.discharge(bad)
        for bad in (-1.0, inf, nan):
            with self.assertRaises(ValueError):
                self.channel.rates(0, runoff=bad)
            with self.assertRaises(ValueError):
                self.channel.rates(0, runoff=0, upstream=bad)

    def test_invalid_outflow_from_external_law(self) -> None:
        for time in (-1.0, nan):
            channel = Channel(
                geometry=GEOMETRY,
                drainage_area_m2=200_000,
                routing=LinearReservoir(time),
            )
            with self.assertRaises(ValueError):
                channel.discharge(5)


class PowerLawTests(unittest.TestCase):
    def test_reference_discharge(self) -> None:
        # Research Hlm252._solve_link at the initial stage with 850 m³.
        # A 1.2 km² tributary joins the 0.2 km² local hillslope.
        for law, expected in (
            (PowerLawRouting(), 0.8132285268338312),
            (
                PowerLawRouting(v_0=0.42, lambda_1=0.15, lambda_2=-0.18),
                1.05915384870012,
            ),
        ):
            with self.subTest(law=law):
                channel = Channel(
                    geometry=GEOMETRY, drainage_area_m2=1_400_000, routing=law
                )
                self.assertAlmostEqual(channel.discharge(850), expected, delta=1e-14)

    def test_linear_limit_and_headwater_area(self) -> None:
        channel = Channel(
            geometry=GEOMETRY,
            drainage_area_m2=GEOMETRY.area_m2,
            routing=PowerLawRouting(v_0=0.5, lambda_1=0.0, lambda_2=0.0),
        )
        self.assertEqual(channel.discharge(0.0), 0.0)
        self.assertEqual(channel.discharge(640.0), 1.0)
        self.assertEqual(channel.rates(640.0, runoff=0).storage_rate, -1.0)

    def test_parameter_units(self) -> None:
        self.assertEqual(
            PowerLawRouting.units(), {"v_0": "m s-1", "lambda_1": "1", "lambda_2": "1"}
        )

    def test_invalid_coefficients(self) -> None:
        for value in (0.0, -0.1, inf, nan, True):
            with self.assertRaises(ValueError):
                PowerLawRouting(v_0=value)
        for value in (-0.1, 1.0, inf, nan):
            with self.assertRaises(ValueError):
                PowerLawRouting(lambda_1=value)
        for value in (inf, nan):
            with self.assertRaises(ValueError):
                PowerLawRouting(lambda_2=value)
