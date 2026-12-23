"""Advance a single HLM domain between externally requested times."""

import os
import warnings
from collections.abc import Mapping
from copy import copy
from dataclasses import dataclass
from math import fsum, isfinite
from types import MappingProxyType
from typing import Any, Generic, TypeVar, get_type_hints

import numpy as np
from numpy.typing import ArrayLike, NDArray

from ._series import columns
from ._solver import LinkResult, solve_link
from .balance import BalanceMode, WaterBalance, _exchanges, _start
from .model import IntervalModel, _Formulation
from .network import LinkId, Network, _check_id
from .routing import PowerLawRouting, Routing
from .units import Area, Depth, Discharge, Duration, Volume, _field_names

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")
T = TypeVar("T")


def _by_link(
    network: Network, values: T | Mapping[LinkId, T], record: type[T], name: str
) -> dict[LinkId, T]:
    """Expand one shared record or align an exact set of records by ID."""
    if isinstance(values, Mapping):
        if values.keys() != network.links.keys():
            raise ValueError(f"{name} must have exactly the network link IDs")
        records = {key: values[key] for key in network.links}
    else:
        records = dict.fromkeys(network.links, values)
    for key, value in records.items():
        if not isinstance(value, record):
            raise TypeError(f"Expected {record.__name__} for {name} on link {key!r}")
    return records


@dataclass(frozen=True, slots=True, kw_only=True)
class StepResult(Generic[S]):
    """Endpoint records and volumes integrated over one forcing interval."""

    time_s: Duration
    duration_s: Duration
    states: Mapping[LinkId, S]
    memory: Mapping[LinkId, object]
    channel_volumes: Mapping[LinkId, Volume]
    export_m3: Volume
    evaporation_m3: Volume
    leakage_m3: Volume = 0.0

    @property
    def mean_discharge_m3_s(self) -> Discharge:
        return self.export_m3 / self.duration_s

    def runoff_depth(self, *, area_m2: Area) -> Depth:
        """Express the outlet volume as a depth over the supplied area."""
        if not isfinite(area_m2) or area_m2 <= 0:
            raise ValueError("Expected a finite, positive receiving area")
        return self.export_m3 / area_m2


class Hlm(Generic[P, S, F]):
    """Integrate a hillslope formulation and route runoff through one network."""

    def __init__(
        self,
        *,
        model: type[_Formulation[P, S, F, Any]],
        memory: object | None = None,
        network: Network,
        parameters: P | Mapping[LinkId, P],
        states: S | Mapping[LinkId, S],
        routing: Routing = PowerLawRouting(),
        channel_volumes: Mapping[LinkId, Volume] | None = None,
        water_balance: BalanceMode | None = None,
        balance_tolerance_mm: float = 1e-6,
    ) -> None:
        self._model = model
        self._network = network
        self._channels = network.channels(routing)
        hints = model.records()
        self._memory_type = hints.get("memory")
        if self._memory_type is None:
            if memory is not None:
                raise ValueError("This model has no interval memory")
            initial_memory: dict[LinkId, object] = {}
        else:
            initial_memory = _by_link(
                network,
                self._memory_type() if memory is None else memory,
                self._memory_type,
                "memory",
            )
        self._memory: Mapping[LinkId, object] = MappingProxyType(initial_memory)
        self._forcing_type: type[F] = hints["forcings"]
        self._state_type: type[S] = hints["states"]
        self._names = _field_names(hints["states"])
        self._parameters = _by_link(network, parameters, hints["params"], "parameters")
        initial = _by_link(network, states, hints["states"], "states")
        volumes = (
            dict.fromkeys(network.links, 0.0)
            if channel_volumes is None
            else dict(channel_volumes)
        )
        if volumes.keys() != network.links.keys():
            raise ValueError("Channel volumes must have exactly the network link IDs")
        self._validate_storage(initial, volumes)

        self._states: Mapping[LinkId, S] = MappingProxyType(initial)
        self._volumes: Mapping[LinkId, Volume] = MappingProxyType(volumes)
        self._time = 0.0
        self._advancing = False
        self._tags = _exchanges(hints["forcings"]) if water_balance != "off" else ()
        self._budget = _start(
            water_balance,
            balance_tolerance_mm,
            bool(self._tags),
            network.area_m2,
            self.storage_m3,
        )
        self._native = None
        backend = os.environ.get("HLM_NG_SOLVER", "auto")
        if backend not in {"auto", "scipy", "numba"}:
            raise ValueError("HLM_NG_SOLVER must be auto, scipy or numba")
        if backend == "scipy":
            return

        reason = ""
        if type(routing) is not PowerLawRouting:
            reason = f"Numba requires PowerLawRouting, got {type(routing).__name__}"
        elif not issubclass(hints["states"], tuple):
            reason = f"Numba requires NamedTuple states, got {hints['states'].__name__}"
        if reason:
            if backend == "numba":
                raise TypeError(reason)
        else:
            from ._compiled import CompilationError, Native

            assert isinstance(routing, PowerLawRouting)
            try:
                self._native = Native(
                    model,
                    network,
                    self._parameters,
                    routing,
                    exchanges=dict(self._tags),
                    strict=backend == "numba",
                )
                return
            except (CompilationError, ImportError, OSError) as exc:
                if backend == "numba":
                    raise
                reason = str(exc)

        # Keep one warning site so Python's default filter also deduplicates
        # BMI initialization and the first update, across all divides.
        warnings.warn(
            f"{model.__name__} will use SciPy: {reason}\n"
            "Set HLM_NG_SOLVER=numba to require compilation and see the full error.",
            RuntimeWarning,
        )

    @property
    def solver(self) -> str:
        """Backend selected for this simulation."""
        return "numba" if self._native is not None else "scipy"

    @property
    def time_s(self) -> Duration:
        return self._time

    @property
    def states(self) -> Mapping[LinkId, S]:
        return self._states

    @property
    def memory(self) -> Mapping[LinkId, object]:
        return self._memory

    @property
    def channel_volumes(self) -> Mapping[LinkId, Volume]:
        return self._volumes

    @property
    def water_balance(self) -> WaterBalance | None:
        """Cumulative accounting and interval checks since initialization."""
        return self._budget.snapshot() if self._budget is not None else None

    def _account(self, inputs: Mapping[LinkId, F], step: StepResult[S]) -> None:
        if self._budget is None:
            return
        # Read original external forcings, even when a hook transforms the
        # data for the equations. Internal transfers cancel within the network.
        incoming: list[float] = []
        outgoing: list[float] = []
        stored = []
        for key, link in self._network.links.items():
            area = link.geometry.area_m2
            for name, sign in self._tags:
                rate = getattr(inputs[key], name)
                if not isfinite(rate) or rate < 0:
                    raise ValueError("Expected finite nonnegative water exchanges")
                (incoming if sign > 0 else outgoing).append(
                    area * step.duration_s * rate
                )
            depth = fsum(getattr(step.states[key], n) for n in self._names)
            stored.append(area * depth + step.channel_volumes[key])
        trial = self._budget.next_interval()
        trial.record(
            fsum(incoming),
            fsum(outgoing) + step.evaporation_m3 + step.export_m3,
            fsum(stored),
            step.leakage_m3,
        )
        self._budget = trial

    @property
    def storage_m3(self) -> Volume:
        """Water in hillslope stores and channels across the domain."""
        return self._storage(self._states, self._volumes)

    def _storage(
        self, states: Mapping[LinkId, S], volumes: Mapping[LinkId, Volume]
    ) -> Volume:
        return fsum(
            link.geometry.area_m2 * fsum(getattr(states[k], n) for n in self._names)
            + volumes[k]
            for k, link in self._network.links.items()
        )

    def _validate_storage(
        self, states: Mapping[LinkId, S], volumes: Mapping[LinkId, Volume]
    ) -> None:
        for key, link in self._network.links.items():
            depths = (getattr(states[key], name) for name in self._names)
            if any(not isfinite(d) or d < 0 for d in depths):
                raise ValueError(f"Invalid hillslope storage on link {key!r}")
            v = volumes[key]
            if not isfinite(v) or v < 0 or (link.bypass and v != 0):
                raise ValueError(f"Invalid channel volume on link {key!r}")

    def replace_state(
        self,
        *,
        states: Mapping[LinkId, S] | None = None,
        channel_volumes: Mapping[LinkId, Volume] | None = None,
        memory: Mapping[LinkId, object] | None = None,
    ) -> None:
        """Replace complete records for selected links at the current boundary.

        Calls before the first advance set initial conditions. Subsequent
        changes at the same time count as one net adjustment to storage.
        """
        if self._advancing:
            raise RuntimeError("Cannot replace state during integration")
        if memory is not None and self._memory_type is None:
            raise ValueError("This model has no interval memory")
        for changes in (states, channel_volumes, memory):
            if changes is not None:
                for key in changes:
                    _check_id(key)
        land = _by_link(
            self._network,
            {**self._states, **(states or {})},
            self._state_type,
            "states",
        )
        volumes = {**self._volumes, **(channel_volumes or {})}
        if volumes.keys() != self._network.links.keys():
            raise ValueError("Unknown channel ID")
        self._validate_storage(land, volumes)
        updated_memory = self._memory
        if memory is not None and self._memory_type is not None:
            updated_memory = MappingProxyType(
                _by_link(
                    self._network,
                    {**self._memory, **memory},
                    self._memory_type,
                    "memory",
                )
            )
        # Validate everything before publishing. Previous StepResult records
        # remain valid. Both solvers load the new records on the next advance.
        if self._budget is not None:
            self._budget = self._budget.corrected(
                self.storage_m3, self._storage(land, volumes)
            )
        self._states = MappingProxyType(land)
        self._volumes = MappingProxyType(volumes)
        self._memory = updated_memory

    def advance_many(
        self, *, forcings: Mapping[str, ArrayLike], duration: Duration
    ) -> NDArray[np.float64]:
        """Advance a series and return each interval's outlet volume in m³.

        Supply each forcing by field name as (time,) for a shared rate or
        (time, link) in network input order. Duration is seconds per row.
        Commit only after the entire series succeeds.
        """
        if self._advancing:
            raise RuntimeError("Already integrating")
        self._advancing = True
        try:
            return self._advance_many(forcings, duration)
        finally:
            self._advancing = False

    def _advance_many(
        self, forcings: Mapping[str, ArrayLike], duration: Duration
    ) -> NDArray[np.float64]:
        data = columns(self._forcing_type, forcings, len(self._network.links))
        exports = np.empty(len(next(iter(data.values()))))
        if self._native is not None and self._native.validate_arrays is not None:
            # Match repeated calls even for fractional durations. A failed
            # block only dirties native scratch space, never public state.
            end = self._time
            for _ in range(len(exports)):
                if not isfinite(end + duration) or end + duration <= end:
                    raise ValueError("Expected a finite positive time increment")
                end += duration
            budget = self._budget.next_interval() if self._budget is not None else None
            final: StepResult[S] = self._native.series(
                self, data, duration, end, exports, budget
            )
            self._budget = budget
            self._states, self._volumes, self._time = (
                final.states,
                final.channel_volumes,
                final.time_s,
            )
        else:
            # A shallow copy shares immutable records and the solver workspace.
            # advance replaces snapshots, so even a later failure rolls back
            # interval memory, stores and time together.
            trial = copy(self)
            hints = get_type_hints(self._forcing_type)
            for t in range(len(exports)):
                inputs = {}
                for i, key in enumerate(self._network.links):
                    row = {}
                    for name, values in data.items():
                        value = values[t] if values.ndim == 1 else values[t, i]
                        row[name] = bool(value) if hints[name] is bool else float(value)
                    inputs[key] = self._forcing_type(**row)
                exports[t] = trial._advance(inputs, duration).export_m3
            self._states, self._volumes = trial.states, trial.channel_volumes
            self._memory, self._time = trial.memory, trial.time_s
            self._budget = trial._budget
        return exports

    def advance(
        self, *, forcings: F | Mapping[LinkId, F], duration: Duration
    ) -> StepResult[S]:
        """Hold forcings constant for duration seconds and commit on success."""
        if self._advancing:
            raise RuntimeError("Already integrating")
        self._advancing = True
        try:
            return self._advance(forcings, duration)
        finally:
            self._advancing = False

    def _advance(
        self, forcings: F | Mapping[LinkId, F], duration: Duration
    ) -> StepResult[S]:
        end = self._time + duration
        if not isfinite(end) or end <= self._time:
            raise ValueError("Duration must advance time by a finite positive interval")
        network = self._network
        inputs = _by_link(network, forcings, self._forcing_type, "forcings")
        if self._native is not None:
            step: StepResult[S] = self._native.step(self, inputs, duration)
            self._account(inputs, step)
            self._memory = step.memory
            self._states, self._volumes, self._time = (
                step.states,
                step.channel_volumes,
                end,
            )
            return step
        memory: dict[LinkId, object] = {}
        pending: dict[LinkId, LinkResult[S]] = {}
        states: dict[LinkId, S] = {}
        volumes: dict[LinkId, Volume] = {}
        evaporation: list[Volume] = []
        leakage: list[Volume] = []

        for key in network.order:
            # Each trajectory has just one consumer in a single-outlet tree.
            parents = [pending.pop(parent) for parent in network.upstream[key]]
            try:
                # Run once per forcing interval, outside RK stages and retries.
                forcing = inputs[key]
                if issubclass(self._model, IntervalModel):
                    forcing, memory[key] = self._model.on_interval_start(
                        self._states[key],
                        self._memory[key],
                        self._parameters[key],
                        forcing,
                        network.links[key].geometry,
                        duration,
                    )
                    if self._memory_type is None or not isinstance(
                        memory[key], self._memory_type
                    ):
                        raise TypeError("Invalid memory returned by on_interval_start")
                result = solve_link(
                    self._model,
                    self._names,
                    self._states[key],
                    self._parameters[key],
                    forcing,
                    self._channels[key],
                    self._volumes[key],
                    parents,
                    duration,
                )
            except Exception as exc:
                exc.add_note(f"Link {key!r}, interval {self._time} to {end} seconds")
                raise
            pending[key] = result
            states[key] = result.states
            volumes[key] = result.volume
            evaporation.append(result.evaporation)
            leakage.append(result.leakage)

        step = StepResult(
            time_s=end,
            memory=MappingProxyType(
                {k: memory[k] for k in network.links} if memory else {}
            ),
            duration_s=duration,
            states=MappingProxyType({key: states[key] for key in network.links}),
            channel_volumes=MappingProxyType(
                {key: volumes[key] for key in network.links}
            ),
            export_m3=pending[network.outlet].export,
            evaporation_m3=fsum(evaporation),
            leakage_m3=fsum(leakage),
        )
        self._account(inputs, step)
        self._memory = step.memory
        self._states, self._volumes, self._time = step.states, step.channel_volumes, end
        return step
