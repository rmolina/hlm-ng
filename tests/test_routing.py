"""Channel water balance with a routing law supplied by a model author."""

import unittest
from dataclasses import dataclass
from math import inf, nan

from hlm_ng import Geometry
from hlm_ng.routing import Channel, Outflow, Routing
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
