"""Instantaneous routing through one channel with water volume as its state."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from math import isfinite
from typing import TypeAlias

from .model import Geometry
from .units import (
    Area,
    Depth,
    DepthRate,
    Dimensionless,
    Discharge,
    Velocity,
    Volume,
    _field_units,
)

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
class PowerLawRouting(Routing):
    """HLM storage–discharge law with the Clear Creek reference coefficients.

    v_0 is the velocity at 1 m³/s and 1 km². The two exponents describe
    the dependence of velocity on discharge and contributing area.
    """

    v_0: Velocity = 0.33
    lambda_1: Dimensionless = 0.2
    lambda_2: Dimensionless = -0.1

    def __post_init__(self) -> None:
        for value in (self.v_0, self.lambda_1, self.lambda_2):
            if isinstance(value, bool) or not isfinite(value):
                raise ValueError("Routing coefficients must be finite numbers")
        if self.v_0 <= 0:
            raise ValueError("v_0 must be positive")
        if not 0 <= self.lambda_1 < 1:
            raise ValueError("Expected 0 <= lambda_1 < 1")

    def prepare(self, geometry: Geometry, *, drainage_area_m2: Area) -> Outflow:
        """Compute the link coefficients once, outside the integration loop."""
        area_km2 = drainage_area_m2 / 1e6
        factor = self.v_0 * area_km2**self.lambda_2 / geometry.length_m
        power = 1.0 / (1.0 - self.lambda_1)
        return lambda volume: (factor * volume) ** power


@dataclass(frozen=True, slots=True, kw_only=True)
class ChannelRates:
    """Instantaneous water balance. Positive storage rate fills the channel."""

    discharge: Discharge
    storage_rate: Discharge


def _inflow(geometry: Geometry, runoff: DepthRate, upstream: Discharge) -> Discharge:
    if not isfinite(runoff) or not isfinite(upstream) or min(runoff, upstream) < 0:
        raise ValueError("Runoff and upstream flow must be finite and nonnegative")
    return upstream + runoff * geometry.area_m2


@dataclass(frozen=True, slots=True, kw_only=True)
class Bypass:
    """Pass local and upstream water through a link without channel storage."""

    geometry: Geometry

    def rates(
        self, volume: Volume, *, runoff: DepthRate, upstream: Discharge = 0.0
    ) -> ChannelRates:
        """Use the same inputs as Channel while requiring zero stored water."""
        if volume != 0.0:
            raise ValueError("A bypass cannot hold channel storage")
        return ChannelRates(
            discharge=_inflow(self.geometry, runoff, upstream), storage_rate=0.0
        )

    def export_volume(
        self, *, runoff_depth: Depth, upstream_volume: Volume = 0.0
    ) -> Volume:
        """Combine integrated local depth and upstream exports for one interval."""
        if (
            not isfinite(runoff_depth)
            or not isfinite(upstream_volume)
            or min(runoff_depth, upstream_volume) < 0
        ):
            raise ValueError(
                "Runoff depth and upstream volume must be finite and nonnegative"
            )
        return upstream_volume + runoff_depth * self.geometry.area_m2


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
        inflow = _inflow(self.geometry, runoff, upstream)
        q = self.discharge(volume)
        return ChannelRates(discharge=q, storage_rate=inflow - q)
