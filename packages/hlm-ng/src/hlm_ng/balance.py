"""Water accounting at the boundary of one HLM network."""

import ctypes as ct
from enum import Enum
from math import isfinite
from typing import Literal, NamedTuple, get_args, get_type_hints

from .units import Units, _field_names

BalanceMode = Literal["off", "summary", "strict"]


class Water(Enum):
    """Direction of a realized external forcing in metres per second."""

    IN = 1
    OUT = -1


class WaterBalanceError(RuntimeError):
    """A strict interval check failed before the simulation was advanced."""


class WaterBalance(NamedTuple):
    """Depths over modeled land area. Interval numbers start at one."""

    mass_in_mm: float
    mass_out_mm: float
    mass_stored_mm: float
    mass_leaked_mm: float
    intervals: int
    residual_mm: float
    worst_residual_mm: float
    worst_interval: int
    violations: int
    assimilation_in_mm: float = 0.0
    assimilation_out_mm: float = 0.0

    @property
    def cumulative_residual_mm(self) -> float:
        return (
            self.mass_in_mm
            - self.mass_out_mm
            - self.mass_stored_mm
            - self.mass_leaked_mm
        )


def _exchanges(record: type) -> tuple[tuple[str, int], ...]:
    """Only external forcings can supply prescribed additions and withdrawals."""
    hints = get_type_hints(record, include_extras=True)
    pairs = []
    for name in _field_names(record):
        meta = get_args(hints[name])[1:]
        tags = [tag for tag in meta if isinstance(tag, Water)]
        if not tags:
            continue
        units = [u.symbol for u in meta if isinstance(u, Units)]
        if len(tags) != 1 or units != ["m s-1"]:
            raise ValueError(
                f"{record.__name__}.{name} needs one water tag and units m s-1"
            )
        pairs.append((name, tags[0].value))
    return tuple(pairs)


class _NativeBudget(ct.Structure):
    """Prefix shared with Budget in _rk45.cpp."""

    stored: float
    worst: float

    _fields_ = [
        ("scale", ct.c_double),
        ("tolerance", ct.c_double),
        ("incoming", ct.c_double),
        ("outgoing", ct.c_double),
        ("stored", ct.c_double),
        ("leaked", ct.c_double),
        ("residual", ct.c_double),
        ("worst", ct.c_double),
        ("count", ct.c_size_t),
        ("peak", ct.c_size_t),
        ("failed", ct.c_size_t),
        ("strict", ct.c_int),
    ]


class _Budget(_NativeBudget):
    """The solver sees only the prefix. Corrections happen between calls."""

    _fields_ = [("added", ct.c_double), ("removed", ct.c_double)]
    _forecast: tuple["_Budget", float] | None = None

    def next_interval(self) -> "_Budget":
        # Copy all numerical totals, leaving the Python-only forecast behind.
        # A failed advance discards this copy and keeps the current boundary.
        return _Budget.from_buffer_copy(self)

    def corrected(self, before_m3: float, after_m3: float) -> "_Budget":
        """Measure the net storage edit independently of any solver residual."""
        # BMI may replace several fields at the same model time. Always
        # compare to the original forecast, so transfers cancel and repeated
        # writes cannot inflate the cumulative additions and withdrawals.
        base, original = self._forecast or (self, before_m3)
        trial = base.next_interval()
        if base.count == 0:
            trial.incoming = trial.stored = after_m3 * self.scale
        else:
            trial._forecast = (base, original)
            change = (after_m3 - original) * self.scale
            trial.stored += change
            trial.incoming += max(change, 0.0)
            trial.outgoing += max(-change, 0.0)
            trial.added += max(change, 0.0)
            trial.removed += max(-change, 0.0)
        if not all(map(isfinite, (trial.stored, trial.incoming, trial.outgoing))):
            raise ValueError("Nonfinite water balance after state replacement")
        return trial

    def snapshot(self) -> WaterBalance:
        return WaterBalance(
            self.incoming,
            self.outgoing,
            self.stored,
            self.leaked,
            self.count,
            self.residual,
            self.worst,
            self.peak,
            self.failed,
            self.added,
            self.removed,
        )

    def error(self) -> WaterBalanceError:
        return WaterBalanceError(
            f"Water balance failed at interval {self.count}: "
            f"{self.residual:.9g} mm (tolerance {self.tolerance:g} mm)"
        )

    def record(
        self, incoming: float, outgoing: float, stored: float, leaked: float
    ) -> None:
        """Record independently measured volumes in m³. Never infer a sink from error."""
        # Check the interval separately so previous discrepancies cannot cancel it.
        residual = (incoming - outgoing - leaked) * self.scale - (
            stored * self.scale - self.stored
        )
        if not isfinite(residual):
            raise ValueError("Nonfinite water balance")
        self.incoming += incoming * self.scale
        self.outgoing += outgoing * self.scale
        self.leaked += leaked * self.scale
        self.stored = stored * self.scale
        self.residual = residual
        self.count += 1
        if self.count == 1 or abs(residual) > abs(self.worst):
            self.worst = residual
            self.peak = self.count
        if abs(residual) > self.tolerance:
            self.failed += 1
            if self.strict:
                raise self.error()


def _start(
    mode: BalanceMode | None,
    tolerance: float,
    tagged: bool,
    area: float,
    initial: float,
) -> _Budget | None:
    if mode not in (None, "off", "summary", "strict"):
        raise ValueError("water_balance must be off, summary or strict")
    if (
        not isinstance(tolerance, (float, int))
        or isinstance(tolerance, bool)
        or not isfinite(tolerance)
        or tolerance < 0
    ):
        raise ValueError("Expected a finite nonnegative balance_tolerance_mm")
    if mode == "off":
        return None
    if not tagged:
        if mode is not None:
            raise ValueError(
                "Water balance requires at least one tagged external forcing"
            )
        return None  # Preserve existing models without declared external exchanges.
    scale = 1000.0 / area
    return _Budget(
        scale=scale,
        tolerance=tolerance,
        incoming=initial * scale,
        stored=initial * scale,
        strict=int(mode == "strict"),
    )
