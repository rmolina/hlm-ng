"""The single-hillslope interface shared by HLM formulations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from math import isfinite
from typing import Generic, TypeVar

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")


@dataclass(frozen=True, slots=True, kw_only=True)
class Geometry:
    """Local hillslope area and the length of its associated link."""

    area_m2: float
    length_m: float

    def __post_init__(self) -> None:
        for value in (self.area_m2, self.length_m):
            if not isfinite(value) or value <= 0:
                raise ValueError("Hillslope area and link length must be finite and positive")


@dataclass(frozen=True, slots=True, kw_only=True)
class Rates(Generic[S]):
    """Instantaneous rates in m/s, all relative to the local hillslope area.

    The derivatives use the same fields as the water stores. Runoff is
    lateral input to the channel before routing. Both fluxes are positive
    out of the hillslope.
    """

    derivatives: S
    runoff: float
    actual_et: float


class HlmModel(ABC, Generic[P, S, F]):
    """Model authors supply parameters, a storage record and forcing values."""

    @staticmethod
    @abstractmethod
    def equations(states: S, params: P, forcings: F, geometry: Geometry) -> Rates[S]:
        """Evaluate one instantaneous water balance without advancing time."""
