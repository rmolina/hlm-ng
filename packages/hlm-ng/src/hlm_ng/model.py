"""The single-hillslope interface shared by HLM formulations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite
from typing import Generic, TypeVar, get_type_hints

from .units import Area, DepthRate, Length, _derivatives, _field_units

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")


@dataclass(frozen=True, slots=True, kw_only=True)
class Geometry:
    """Local hillslope area and the length of its associated link."""

    area_m2: Area
    length_m: Length

    def __post_init__(self) -> None:
        for value in (self.area_m2, self.length_m):
            if not isfinite(value) or value <= 0:
                raise ValueError(
                    "Hillslope area and link length must be finite and positive"
                )


@dataclass(frozen=True, slots=True, kw_only=True)
class Rates(Generic[S]):
    """Instantaneous rates in m/s, all relative to the local hillslope area.

    The derivatives use the same fields as the water stores. Runoff is
    lateral input to the channel before routing. Both fluxes are positive
    out of the hillslope.
    """

    derivatives: S
    runoff: DepthRate
    actual_et: DepthRate


class HillslopeModel(ABC, Generic[P, S, F]):
    """Define the water balance of one hillslope.

    Hlm handles time integration and routing through the network.
    """

    @classmethod
    def units(cls) -> dict[str, dict[str, str]]:
        """Read physical units by role from the concrete equation signature."""
        hints = get_type_hints(cls.equations, include_extras=True)
        groups = {
            "parameters": _field_units(hints["params"]),
            "states": _field_units(hints["states"]),
            "forcings": _field_units(hints["forcings"]),
            "geometry": _field_units(Geometry),
            "rates": _field_units(Rates, skip="derivatives"),
        }
        result = {
            role: {name: unit.symbol for name, unit in group.items()}
            for role, group in groups.items()
        }
        result["derivatives"] = _derivatives(groups["states"])
        return result

    @staticmethod
    @abstractmethod
    def equations(states: S, params: P, forcings: F, geometry: Geometry) -> Rates[S]:
        """Evaluate one instantaneous water balance without advancing time."""
