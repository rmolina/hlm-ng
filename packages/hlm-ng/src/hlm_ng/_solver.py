"""Private single-interval integration for storage-based HLM routing."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import fsum, inf, isfinite
from typing import Any, Generic, TypeVar

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import solve_ivp

from .model import _Formulation
from .routing import Bypass, Channel
from .units import Duration, Volume

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")


@dataclass(frozen=True, slots=True)
class LinkResult(Generic[S]):
    states: S
    volume: Volume
    export: Volume
    evaporation: Volume
    leakage: Volume
    # Cumulative exported water since the start of this interval.
    trajectory: Callable[[Duration], Volume] | None


class _NeedsLeakage(Exception):
    """Repeat this link with an additional quadrature for an active sink."""


def solve_link(
    model: type[_Formulation[P, S, Any, F]],
    names: tuple[str, ...],
    states: S,
    params: P,
    forcings: F,
    channel: Channel | Bypass,
    volume: Volume,
    parents: Sequence[LinkResult[S]],
    duration: Duration,
) -> LinkResult[S]:
    """Advance one link after all immediate upstream trajectories are ready."""
    geometry = channel.geometry
    area = geometry.area_m2
    state_type = type(states)

    def unpack(y: NDArray[np.float64]) -> S:
        # Construct by name so that keyword-only state records also work.
        return state_type(**{name: float(y[i]) for i, name in enumerate(names)})

    # Integrate ET depth, local runoff volume and channel export alongside
    # the land stores. This requires no model-specific precipitation field.
    initial = [float(getattr(states, name)) for name in names] + [0.0, 0.0, 0.0]
    track_leakage = False
    upstream = [p.trajectory for p in parents if p.trajectory is not None]

    def rhs(t: float, y: NDArray[np.float64]) -> list[float]:
        land = model.equations(unpack(y), params, forcings, geometry)
        if (
            not isfinite(land.runoff)
            or not isfinite(land.actual_et)
            or not isfinite(land.leakage)
            or min(land.runoff, land.actual_et, land.leakage) < 0
        ):
            raise ValueError("Expected finite, nonnegative runoff, actual ET and leakage")
        q = 0.0
        if isinstance(channel, Channel):
            inflow = fsum(history(t) for history in upstream)
            q = channel.discharge(volume + inflow + y[-2] - y[-1])
        derivatives = [float(getattr(land.derivatives, name)) for name in names]
        if not all(map(isfinite, derivatives)):
            raise ValueError("Nonfinite storage derivative")
        if track_leakage:
            derivatives.append(land.leakage)
        elif land.leakage:
            raise _NeedsLeakage
        return [*derivatives, land.actual_et, land.runoff * area, q]

    # A long adaptive step can overshoot a nearly dry store even when its
    # local error estimate passes. Retry this link from the same initial
    # conditions with a smaller step limit before rejecting the interval.
    # Near complete depletion, the ET rate can change abruptly within
    # even a short step. Tighten depth accuracy only if both attempts
    # fail the same nonnegativity check.
    for max_step, depth_atol in (
        (inf, 1e-14),
        (duration / 64, 1e-14),
        (duration / 64, 1e-16),
    ):
        # SciPy normalizes error by vector length. Keep the original system
        # for zero leakage, even if a rate only becomes active mid-interval.
        while True:
            try:
                result = solve_ivp(
                    rhs,
                    (0.0, duration),
                    initial,
                    method="RK45",
                    dense_output=isinstance(channel, Channel),
                    rtol=1e-8,
                    atol=[depth_atol] * (len(initial) - 2) + [1e-9, 1e-9],
                    max_step=max_step,
                )
                break
            except _NeedsLeakage:
                initial.append(0.0)
                track_leakage = True
        if not result.success:
            raise RuntimeError(result.message)
        end = result.y[:, -1].copy()
        if not np.isfinite(end).all():
            raise RuntimeError("Nonfinite final water balance")
        if end[:-2].min() >= -1e-12:
            break
    else:
        raise RuntimeError(f"Invalid final land storage or evaporation: {end[:-2]}")
    # Return roundoff-sized deficits to zero without creating water.
    depths = end[:-2]  # stores and ET are all in metres
    if depths.min() < 0:
        deficit = -depths[depths < 0].sum()
        depths[depths < 0] = 0.0
        i = depths.argmax()
        depths[i] = max(0.0, depths[i] - deficit)

    et = float(end[-3]) * area
    leakage = float(end[-4]) * area if track_leakage else 0.0
    local = float(end[-2])
    incoming = fsum(p.export for p in parents)
    if isinstance(channel, Bypass):
        export = channel.export_volume(
            runoff_depth=local / area, upstream_volume=incoming
        )
        return LinkResult(unpack(end), 0.0, export, et, leakage, None)

    export = float(end[-1])
    remaining = volume + incoming + local - export
    if remaining < -1e-8 or export < 0:
        raise RuntimeError("Invalid final channel storage or export")
    dense = result.sol
    assert dense is not None

    def trajectory(t: Duration) -> Volume:
        return float(dense(t)[-1])

    return LinkResult(unpack(end), max(remaining, 0.0), export, et, leakage, trajectory)
