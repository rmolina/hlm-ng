"""Instantaneous routing through one channel with water volume as its state."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from math import isfinite
from typing import TypeAlias

from .model import Geometry
from .units import Area, DepthRate, Discharge, Volume, _field_units

Outflow: TypeAlias = Callable[[Volume], Discharge]


class Routing(ABC):
    """A storage law prepares one discharge function for each link."""

    @abstractmethod
    def prepare(self, geometry: Geometry, *, drainage_area_m2: Area) -> Outflow:
        """Return Q(V) for positive volume in m³, with discharge in m³/s."""

    @classmethod
    def units(cls) -> dict[str, str]:
        """Read the parameters of a dataclass routing law."""
        return {name: unit.symbol for name, unit in _field_units(cls).items()}


@dataclass(frozen=True, slots=True, kw_only=True)
class ChannelRates:
    """Instantaneous water balance. Positive storage rate fills the channel."""

    discharge: Discharge
    storage_rate: Discharge


@dataclass(frozen=True, slots=True, kw_only=True)
class Channel:
    """One routed link. The caller owns the evolving channel volume."""

    geometry: Geometry
    drainage_area_m2: Area
    routing: Routing
    _outflow: Outflow = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (
            not isfinite(self.drainage_area_m2)
            or self.drainage_area_m2 < self.geometry.area_m2
        ):
            raise ValueError(
                "Drainage area must be finite and include the local hillslope"
            )
        outflow = self.routing.prepare(
            self.geometry, drainage_area_m2=self.drainage_area_m2
        )
        object.__setattr__(self, "_outflow", outflow)

    def discharge(self, volume: Volume) -> Discharge:
        """Evaluate outflow without mutating storage during solver trials."""
        if not isfinite(volume):
            raise ValueError("Channel volume must be finite")
        # A trial stage can cross zero while a channel drains. The solver
        # remains responsible for checking storage when accepting the step.
        if volume <= 0.0:
            return 0.0
        q = self._outflow(volume)
        if not isfinite(q) or q < 0:
            raise ValueError("Channel discharge must be finite and nonnegative")
        return q

    def rates(
        self, volume: Volume, *, runoff: DepthRate, upstream: Discharge = 0.0
    ) -> ChannelRates:
        """Combine local runoff in m/s with total upstream discharge in m³/s."""
        if not isfinite(runoff) or not isfinite(upstream) or min(runoff, upstream) < 0:
            raise ValueError("Runoff and upstream flow must be finite and nonnegative")
        lateral = runoff * self.geometry.area_m2
        q = self.discharge(volume)
        return ChannelRates(discharge=q, storage_rate=upstream + lateral - q)
