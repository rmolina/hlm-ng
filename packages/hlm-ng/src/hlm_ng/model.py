"""The single-hillslope interface shared by HLM formulations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite
from typing import Any, Generic, NamedTuple, TypeVar, get_type_hints

from .units import Area, DepthRate, Duration, Length, _derivatives, _field_units

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")
E = TypeVar("E")
M = TypeVar("M")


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


class Rates(NamedTuple, Generic[S]):
    """Instantaneous rates in m/s, all relative to the local hillslope area.

    The derivatives use the same fields as the water stores. Runoff is
    lateral input to the channel before routing. Leakage is a known loss from
    the modeled domain, such as drainage into an unmodeled aquifer.
    All fluxes are positive out of the hillslope.
    """

    derivatives: S
    runoff: DepthRate
    actual_et: DepthRate
    leakage: DepthRate = 0.0


class _Formulation(ABC, Generic[P, S, F, E]):
    """Define the water balance of one hillslope.

    Hlm handles time integration and routing through the network.
    """

    @classmethod
    def records(cls) -> dict[str, type[Any]]:
        """Resolve external data types independently of internal equation inputs."""
        hints = get_type_hints(cls.equations)
        if issubclass(cls, IntervalModel):
            hook = get_type_hints(cls.on_interval_start)
            hints.update(forcings=hook["forcings"], memory=hook["memory"])
        return hints

    @classmethod
    def units(cls) -> dict[str, dict[str, str]]:
        """Read physical units by role from the concrete equation signature."""
        hints = cls.records()
        groups = {
            "parameters": _field_units(hints["params"]),
            "states": _field_units(hints["states"]),
            "forcings": _field_units(hints["forcings"]),
            "geometry": _field_units(Geometry),
            "rates": _field_units(Rates, skip="derivatives"),
        }
        if "memory" in hints:
            groups["memory"] = _field_units(hints["memory"])
        result = {
            role: {name: unit.symbol for name, unit in group.items()}
            for role, group in groups.items()
        }
        result["derivatives"] = _derivatives(groups["states"])
        return result

    @staticmethod
    @abstractmethod
    def equations(states: S, params: P, forcings: E, geometry: Geometry) -> Rates[S]:
        """Evaluate one instantaneous water balance without advancing time."""


class HillslopeModel(_Formulation[P, S, F, F]):
    """Pass external forcings directly to the water balance."""


class IntervalModel(_Formulation[P, S, F, E], Generic[P, S, F, M, E]):
    """Optional discrete memory, separate from continuously integrated water.

    Use immutable dataclasses for memory and inputs. The memory constructor
    supplies the default initial condition. Only external forcings reach BMI.
    """

    @staticmethod
    @abstractmethod
    def on_interval_start(
        states: S,
        memory: M,
        params: P,
        forcings: F,
        geometry: Geometry,
        duration: Duration,
    ) -> tuple[E, M]:
        """Return fixed equation inputs and proposed memory without side effects."""
