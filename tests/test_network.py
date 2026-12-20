"""Connectivity, ordering and contributing areas for one HLM domain."""

import unittest
from graphlib import CycleError

from hlm_ng import Geometry
from hlm_ng.network import Link, LinkId, Network
from hlm_ng.routing import Bypass, Channel, PowerLawRouting


def link(
    key: LinkId, downstream: LinkId | None, area: float = 100, *, bypass: bool = False
) -> Link:
    return Link(
        id=key,
        downstream=downstream,
        geometry=Geometry(area_m2=area, length_m=10),
        bypass=bypass,
    )


class NetworkTests(unittest.TestCase):
    def test_single_link(self) -> None:
        network = Network([link("wb-42", None, bypass=True)])
        self.assertEqual(network.outlet, "wb-42")
        self.assertEqual(network.order, ("wb-42",))
        self.assertEqual(network.upstream["wb-42"], ())
        self.assertEqual(network.area_m2, 100)

    def test_input_order_and_solving_order(self) -> None:
        links = [link(7, None, 50), link(90, 7, 200), link(14, 90, 10), link(0, 90, 30)]
        network = Network(iter(links))
        self.assertEqual(tuple(network.links), (7, 90, 14, 0))
        self.assertEqual(network.order, (14, 0, 90, 7))
        self.assertEqual(network.upstream, {7: (90,), 90: (14, 0), 14: (), 0: ()})
        self.assertEqual(network.drainage_area_m2, {14: 10, 0: 30, 90: 240, 7: 290})
        self.assertEqual(network.outlet, 7)
        self.assertEqual(network.area_m2, 290)
        self.assertEqual(
            Network(reversed(links)).drainage_area_m2, network.drainage_area_m2
        )

    def test_long_path(self) -> None:
        network = Network(link(i, i - 1 if i else None) for i in range(2000))
        self.assertEqual(network.order, tuple(reversed(range(2000))))
        self.assertEqual(network.area_m2, 200_000)

    def test_duplicate_and_missing_ids(self) -> None:
        with self.assertRaisesRegex(ValueError, "Duplicate.*2"):
            Network([link(2, 1), link(2, None)])
        with self.assertRaisesRegex(ValueError, "unknown downstream ID 9"):
            Network([link(2, 9), link(3, None)])
        for key in (" ", True):
            with self.assertRaises(ValueError):
                link(key, None)

    def test_empty_or_multiple_outlets(self) -> None:
        with self.assertRaisesRegex(ValueError, "one local outlet"):
            Network([])
        with self.assertRaisesRegex(ValueError, "one local outlet"):
            Network([link(1, None), link(2, None)])

    def test_cycles_even_with_an_outlet(self) -> None:
        with self.assertRaises(CycleError):
            Network([link(1, 1)])
        with self.assertRaises(CycleError):
            Network([link(1, 2), link(2, 1), link(3, None)])

    def test_bypass_cannot_feed_a_stored_channel(self) -> None:
        with self.assertRaisesRegex(ValueError, "Bypass.*continue"):
            Network([link(1, 2, bypass=True), link(2, None)])


class NetworkRoutingTests(unittest.TestCase):
    def test_mixed_tree_balance(self) -> None:
        # One routed tributary and an upstream bypass meet at the outlet.
        network = Network(
            [
                link("out", None, 50, bypass=True),
                link("head", "branch", 80),
                link("branch", "out", 20),
                link("pass", "out", 100, bypass=True),
            ]
        )
        channels = network.channels(PowerLawRouting(v_0=1, lambda_1=0, lambda_2=0))
        branch = channels["branch"]
        assert isinstance(branch, Channel)
        self.assertEqual(branch.drainage_area_m2, 100)
        self.assertEqual(branch.geometry.area_m2, 20)
        self.assertIsInstance(channels["out"], Bypass)

        discharge: dict[LinkId, float] = {}
        storage_rate = 0.0
        volumes: dict[LinkId, float] = {"head": 2.0, "branch": 5.0}
        for key in network.order:
            incoming = sum(discharge[parent] for parent in network.upstream[key])
            rates = channels[key].rates(
                volumes.get(key, 0.0), runoff=0.001, upstream=incoming
            )
            discharge[key] = rates.discharge
            storage_rate += rates.storage_rate
        self.assertAlmostEqual(discharge[network.outlet], 0.5 + 0.1 + 0.05)
        self.assertAlmostEqual(
            storage_rate + discharge[network.outlet], 0.001 * network.area_m2
        )

    def test_bypass_volumes_at_a_confluence(self) -> None:
        network = Network(
            [
                link(1, 3, 50, bypass=True),
                link(2, 3, 20, bypass=True),
                link(3, 4, 100, bypass=True),
                link(4, None, 10, bypass=True),
            ]
        )
        channels = network.channels(PowerLawRouting())
        exports: dict[LinkId, float] = {}
        for key in network.order:
            channel = channels[key]
            assert isinstance(channel, Bypass)
            incoming = sum(exports[parent] for parent in network.upstream[key])
            exports[key] = channel.export_volume(
                runoff_depth=0.002, upstream_volume=incoming
            )
        self.assertAlmostEqual(exports[network.outlet], 0.002 * network.area_m2)

    def test_bypass_rejects_stored_water_or_invalid_inputs(self) -> None:
        bypass = Bypass(geometry=Geometry(area_m2=20, length_m=5))
        with self.assertRaisesRegex(ValueError, "storage"):
            bypass.rates(1, runoff=0)
        for bad in (float("nan"), float("inf"), -1.0):
            with self.assertRaises(ValueError):
                bypass.export_volume(runoff_depth=bad)
            with self.assertRaises(ValueError):
                bypass.export_volume(runoff_depth=0.1, upstream_volume=bad)
            with self.assertRaises(ValueError):
                bypass.rates(0, runoff=0, upstream=bad)
