"""Topology of one local hillslope–link drainage network."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from graphlib import TopologicalSorter
from math import isfinite
from types import MappingProxyType
from typing import TypeAlias

from .model import Geometry
from .routing import Bypass, Channel, Routing
from .units import Area

LinkId: TypeAlias = int | str


def _check_id(value: LinkId) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"Expected an integer or string link ID, got {value!r}")
    if isinstance(value, str) and not value.strip():
        raise ValueError("Link IDs cannot be blank")


@dataclass(frozen=True, slots=True, kw_only=True)
class Link:
    """A hillslope and its link. Only the local outlet has downstream=None."""

    id: LinkId
    downstream: LinkId | None
    geometry: Geometry
    bypass: bool = False

    def __post_init__(self) -> None:
        _check_id(self.id)
        if self.downstream is not None:
            _check_id(self.downstream)
        if not isinstance(self.bypass, bool):
            raise ValueError(f"Link {self.id!r} needs a boolean bypass flag")


@dataclass(frozen=True, slots=True, init=False)
class Network:
    """A single-outlet tree indexed by link ID.

    Iterating links preserves the input order for forcing and restart data.
    Use order for upstream-first calculations. Both sequences contain IDs.
    """

    links: Mapping[LinkId, Link]
    upstream: Mapping[LinkId, tuple[LinkId, ...]]
    order: tuple[LinkId, ...]
    outlet: LinkId
    drainage_area_m2: Mapping[LinkId, Area]

    def __init__(self, links: Iterable[Link]) -> None:
        by_id: dict[LinkId, Link] = {}
        for link in links:
            if link.id in by_id:
                raise ValueError(f"Duplicate link ID {link.id!r}")
            by_id[link.id] = link

        parents: dict[LinkId, list[LinkId]] = {key: [] for key in by_id}
        outlets: list[LinkId] = []
        for link in by_id.values():
            target = link.downstream
            if target is None:
                outlets.append(link.id)
            elif target not in by_id:
                raise ValueError(
                    f"Link {link.id!r} has unknown downstream ID {target!r}"
                )
            elif link.bypass and not by_id[target].bypass:
                raise ValueError(
                    f"Bypass at {link.id!r} must continue through {target!r} to the outlet"
                )
            else:
                parents[target].append(link.id)

        # A disconnected cycle can coexist with a valid outlet. Check every
        # component before accumulating each local hillslope exactly once.
        order = tuple(TopologicalSorter(parents).static_order())
        if len(outlets) != 1:
            raise ValueError(f"Expected one local outlet, found {len(outlets)}")

        areas: dict[LinkId, Area] = {}
        for key in order:
            local = by_id[key].geometry.area_m2
            areas[key] = local + sum(areas[parent] for parent in parents[key])
            if not isfinite(areas[key]):
                raise ValueError(f"Nonfinite drainage area at link {key!r}")

        upstream = {key: tuple(ids) for key, ids in parents.items()}
        object.__setattr__(self, "links", MappingProxyType(by_id))
        object.__setattr__(self, "upstream", MappingProxyType(upstream))
        object.__setattr__(self, "order", order)
        object.__setattr__(self, "outlet", outlets[0])
        object.__setattr__(self, "drainage_area_m2", MappingProxyType(areas))

    @property
    def area_m2(self) -> Area:
        """Total area of the hillslopes in this network."""
        return self.drainage_area_m2[self.outlet]

    def channels(self, routing: Routing) -> dict[LinkId, Channel | Bypass]:
        """Prepare a storage law only where the network routes internally."""
        return {
            key: Bypass(geometry=link.geometry)
            if link.bypass
            else Channel(
                geometry=link.geometry,
                drainage_area_m2=self.drainage_area_m2[key],
                routing=routing,
            )
            for key, link in self.links.items()
        }
