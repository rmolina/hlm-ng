"""BMI adapter for one local HLM network driven by NextGen."""

from collections.abc import Mapping
from copy import copy
from dataclasses import dataclass
from math import isclose, isfinite
from pathlib import Path
from sys import float_info
from typing import Any, Generic, Literal, TypeVar, get_type_hints

import numpy as np
from numpy.typing import NDArray

from ._assimilation import AnalysisInput
from ._bmi_config import Config
from ._bmi_data import Array, BmiData, Variable, _copy, _indices
from ._compiled import Native
from .balance import WaterBalance, _Budget
from .model import _Formulation
from .network import LinkId
from .routing import PowerLawRouting
from .simulation import Hlm

P = TypeVar("P")
S = TypeVar("S")
F = TypeVar("F")

RUNOFF = "land_surface_water__runoff_depth"
CHANNEL = "channel_volume"
_MASS = ("ngen::mass_in", "ngen::mass_out", "ngen::mass_stored", "ngen::mass_leaked")


@dataclass(frozen=True, slots=True)
class Input:
    """External name and default spatial support for one model forcing."""

    name: str
    grid: Literal["hillslope", "divide"] = "hillslope"


class BmiHlm(BmiData, Generic[P, S, F]):
    """Bind a model class and its forcing names. NextGen constructs with no arguments."""

    model: type[_Formulation[P, S, F, Any]]
    inputs: Mapping[str, Input] = {}

    def __init__(self) -> None:
        self._variables = {}
        self._array_inputs: dict[str, NDArray[np.float64]] = {}
        self._array_outputs: tuple[NDArray[np.float64], ...] = ()
        self._simulation: Hlm[P, S, F] | Native | None = None
        self._budget: _Budget | None = None
        self._advancing = False
        self._analysis: dict[str, AnalysisInput] = {}

    @property
    def water_balance(self) -> WaterBalance | None:
        """Snapshot of the local checks, independent of NextGen's check frequency."""
        self._active()
        return self._budget.snapshot() if self._budget is not None else None

    def _publish(self, budget: _Budget | None) -> None:
        self._budget = budget
        if budget is not None:
            # Drivers can retain pointers across updates. Change only the values.
            self._mass[:] = (
                budget.incoming,
                budget.outgoing,
                budget.stored,
                budget.leaked,
            )

    @property
    def link_ids(self) -> tuple[LinkId, ...]:
        """IDs in the exact order used by every hillslope array."""
        self._active()
        return tuple(self._network.links)

    @property
    def divide_id(self) -> str:
        self._active()
        return self._divide_id

    def get_component_name(self) -> str:
        return self.model.__name__

    def initialize(self, config_file: str) -> None:
        if self._simulation is not None:
            raise RuntimeError("Finalize before reinitializing")
        cfg = Config.read(Path(config_file))
        self._network, self._coords = cfg.domain()
        self._count = len(self._network.links)
        self._divide_id = cfg.divide_id
        # NextGen always multiplies the reported depth by the fabric area.
        # Choose the denominator once. The local solver and water balance
        # always use the original network, including hillslopes on bypasses.
        self._runoff_area_m2 = (
            cfg.divide_area_m2
            if cfg.runoff_conversion == "preserve_volume"
            else self._network.area_m2
        )
        self._dt = float(cfg.timestep_s)
        self._balance_mode = cfg.water_balance
        self._tolerance = cfg.balance_tolerance_mm
        self._steps = 0
        records = self.model.records()
        self._memory = records.get("memory")
        self._parameters: type[P] = records["params"]
        self._states: type[S] = records["states"]
        self._forcings: type[F] = records["forcings"]
        types = get_type_hints(self._forcings)
        self._flags = {key for key, hint in types.items() if hint is bool}
        units = self.model.units()
        routing = PowerLawRouting(**cfg.routing)
        params = self._parameters(**cfg.parameters)
        states, volumes, memory = cfg.initial(self._network, self._states, self._memory)
        variables: dict[str, Variable] = {}

        def register(name: str, unit: str, grid: int, values: list[float]) -> None:
            if not name or name in variables:
                raise ValueError(f"Empty or duplicate BMI name: {name!r}")
            variables[name] = Variable(np.asarray(values, dtype=np.float64), unit, grid)

        configured = self.inputs.keys() | cfg.forcing_grids.keys()
        unknown = configured - units["forcings"].keys()
        if unknown:
            raise ValueError(f"Unknown forcing fields: {unknown}")
        self._names = {}
        for field, unit in units["forcings"].items():
            spec = self.inputs.get(field, Input(field))
            grid = cfg.forcing_grids.get(field, spec.grid)
            if grid not in ("divide", "hillslope"):
                raise ValueError(f"Unknown forcing grid for {field}: {grid}")
            self._names[field] = spec.name
            index = int(grid == "hillslope")
            register(spec.name, unit, index, [np.nan] * self.get_grid_size(index))

        self._land_keys = tuple(units["parameters"])
        self._routing_keys = tuple(routing.units())
        self._state_keys = tuple(units["states"])
        for key, unit in units["parameters"].items():
            register(key, unit, 0, [getattr(params, key)])
        for key, unit in routing.units().items():
            register(key, unit, 0, [getattr(routing, key)])
        for key, unit in units["states"].items():
            register(
                key, unit, 1, [getattr(states[k], key) for k in self._network.links]
            )
        self._memory_keys = tuple(units.get("memory", {}))
        self._editable = (*self._state_keys, CHANNEL, *self._memory_keys)
        for key, unit in units.get("memory", {}).items():
            register(
                key, unit, 1, [getattr(memory[k], key) for k in self._network.links]
            )
        register(CHANNEL, "m3", 1, [volumes[k] for k in self._network.links])
        self._runoff = np.zeros(1)
        output = self._runoff.view()
        output.flags.writeable = False
        if RUNOFF in variables:
            raise ValueError(f"Reserved name: {RUNOFF}")
        variables[RUNOFF] = Variable(output, "m", 0)
        # NextGen requires distinct published names for inputs and outputs.
        # Ordinary realizations should never need a source for corrections.
        analysis = {}
        for key, mode in cfg.assimilation.items():
            if key not in self._editable:
                raise ValueError(f"Unknown assimilation state: {key}")
            name = f"{key}_{mode}"
            if name in variables:
                raise ValueError(f"Duplicate BMI name: {name}")
            analysis[name] = AnalysisInput(key, variables[key], mode)
            variables[name] = analysis[name].variable
        sim = Hlm(
            model=self.model,
            network=self._network,
            parameters=params,
            routing=routing,
            states=states,
            channel_volumes=volumes,
            memory=memory or None,
            water_balance=self._balance_mode,
            balance_tolerance_mm=self._tolerance,
        )
        # NextGen queries these reserved names directly, outside the ordinary
        # coupling outputs. They describe the modeled network area in mm.
        if sim._budget is not None:
            self._mass = np.zeros(len(_MASS))
            for i, name in enumerate(_MASS):
                if name in variables:
                    raise ValueError(f"Reserved name: {name}")
                value = self._mass[i : i + 1]
                value.flags.writeable = False
                variables[name] = Variable(value, "mm", 0)
        self._publish(sim._budget)
        self._simulation = sim
        self._variables = variables
        self._analysis = analysis

    def finalize(self) -> None:
        self._simulation = None
        self._budget = None
        self._variables.clear()
        self._analysis.clear()
        self._array_inputs = {}
        self._array_outputs = ()

    def _active(self) -> Hlm[P, S, F] | Native:
        if self._simulation is None:
            raise RuntimeError("Initialize the BMI before advancing")
        return self._simulation

    def _records(
        self, fields: Mapping[str, Array]
    ) -> tuple[dict[LinkId, S], dict[LinkId, float], dict[LinkId, object] | None]:
        states, volumes = {}, {}
        memory: dict[LinkId, object] | None = None
        if self._memory is not None:
            memory = {}
        for i, k in enumerate(self._network.links):
            states[k] = self._states(
                **{f: float(fields[f][i]) for f in self._state_keys}
            )
            volumes[k] = float(fields[CHANNEL][i])
            if memory is not None and self._memory is not None:
                memory[k] = self._memory(
                    **{f: float(fields[f][i]) for f in self._memory_keys}
                )
        return states, volumes, memory

    def _initial_simulation(self) -> Hlm[P, S, F]:
        # NextGen applies model_params after initialize. Validate the complete
        # parameter set together, independent of the order of BMI writes.
        def record(keys: tuple[str, ...]) -> dict[str, float]:
            return {key: float(self.get_value_ptr(key)[0]) for key in keys}

        states, volumes, memory = self._records(
            {key: self.get_value_ptr(key) for key in self._editable}
        )
        return Hlm(
            model=self.model,
            network=self._network,
            parameters=self._parameters(**record(self._land_keys)),
            states=states,
            routing=PowerLawRouting(**record(self._routing_keys)),
            channel_volumes=volumes,
            memory=memory,
            water_balance=self._balance_mode,
            balance_tolerance_mm=self._tolerance,
        )

    def _replace(
        self,
        sim: Hlm[P, S, F] | Native,
        budget: _Budget | None,
        changes: Mapping[str, Array],
    ) -> _Budget | None:
        fields = {key: self.get_value_ptr(key) for key in self._editable}
        fields.update(changes)
        if isinstance(sim, Native):
            # Packed models have no interval memory. Match Native.load order.
            return sim.replace_storage(tuple(fields.values()), budget)
        states, volumes, memory = self._records(fields)
        sim.replace_state(states=states, channel_volumes=volumes, memory=memory)
        return sim._budget

    def _write_state(self, name: str, values: Array) -> None:
        if not np.isfinite(values).all():
            raise ValueError(f"Nonfinite state: {name}")
        budget = self._replace(self._active(), self._budget, {name: values})
        # The solver accepted the replacement. Keep any retained BMI pointers
        # live without exposing a writable alias to the state between advances.
        dest = self.get_value_ptr(name)
        dest.flags.writeable = True
        try:
            dest[:] = values
        finally:
            dest.flags.writeable = False
        self._publish(budget)

    def set_value(self, name: str, src: Array) -> None:
        """Replace an absolute value. State changes take effect at the current time."""
        self._active()
        if self._advancing:
            raise RuntimeError("Cannot write BMI values during integration")
        if name in self._analysis:
            self._analysis[name].write(src)
        elif self._steps and name in self._editable:
            self._write_state(name, _copy(np.empty_like(self.get_value_ptr(name)), src))
        else:
            super().set_value(name, src)

    def set_value_at_indices(self, name: str, inds: Array, src: Array) -> None:
        self._active()
        if self._advancing:
            raise RuntimeError("Cannot write BMI values during integration")
        if name in self._analysis:
            self._analysis[name].write(src, inds)
        elif self._steps and name in self._editable:
            values = self.get_value_ptr(name).copy()
            if src.shape != inds.shape:
                raise ValueError("Expected one value per index")
            values[_indices(inds, values.size)] = src
            self._write_state(name, values)
        else:
            super().set_value_at_indices(name, inds, src)

    def _inputs(self) -> dict[LinkId, F]:
        rows: list[dict[str, float]] = [{} for _ in range(self._count)]
        for key, name in self._names.items():
            var = self._variables[name]
            if not np.isfinite(var.values).all():
                raise ValueError(f"Missing or nonfinite input: {name}")
            for i, row in enumerate(rows):
                value = float(var.values[i if var.grid else 0])
                if key in self._flags:
                    if value not in (0.0, 1.0):
                        raise ValueError(f"{name} must be 0 or 1")
                    row[key] = bool(value)
                else:
                    row[key] = value
        return {k: self._forcings(**row) for k, row in zip(self._network.links, rows)}

    def update(self) -> None:
        if self._advancing:
            raise RuntimeError("Already integrating")
        self._advancing = True
        try:
            self._update()
        finally:
            self._advancing = False

    def _update(self) -> None:
        sim = self._active()
        budget = self._budget
        if not self._steps:
            sim = self._initial_simulation()
            # BMI writes before the first update can change the initial storage.
            budget = sim._budget
            native = sim._native
            if native is not None and native.validate_arrays is not None:
                # BMI exposes arrays already. Retain just the packed solver for
                # subsequent intervals, avoiding a Python record per link-hour.
                native.load(sim)
                self._array_inputs = {
                    k: self.get_value_ptr(name) for k, name in self._names.items()
                }
                self._array_outputs = tuple(
                    self.get_value_ptr(k) for k in (*self._state_keys, CHANNEL)
                )
                sim = native
        if self._analysis:
            changes = {}
            for item in self._analysis.values():
                if item.pending:
                    proposed = item.proposed()
                    if not np.array_equal(proposed, item.forecast):
                        changes[item.name] = proposed
            if changes:
                # Accept the analysis and the integration together. Failed
                # steps keep the forecast and pending inputs for a retry.
                sim = copy(sim)
                if isinstance(sim, Native):
                    sim.inputs = sim.inputs.copy()
                budget = self._replace(sim, budget, changes)
        if isinstance(sim, Native):
            pending = budget.next_interval() if budget is not None else None
            try:
                volume = sim.update_arrays(
                    self._array_inputs,
                    self._array_outputs,
                    self.get_current_time(),
                    self._dt,
                    pending,
                )
            except ValueError as exc:
                # Name the BMI field that the forcing provider must populate.
                for key, values in self._array_inputs.items():
                    if not np.isfinite(values).all():
                        raise ValueError(
                            f"Missing or nonfinite input: {self._names[key]}"
                        ) from exc
                raise
            self._runoff[0] = volume / self._runoff_area_m2
            self._publish(pending)
        else:
            self._update_records(sim)
            self._publish(sim._budget)
        if not self._steps:
            for key in (*self._land_keys, *self._routing_keys):
                self.get_value_ptr(key).flags.writeable = False
        self._simulation = sim
        self._steps += 1
        for item in self._analysis.values():
            item.pending = False

    def _update_records(self, sim: Hlm[P, S, F]) -> None:
        step = sim.advance(forcings=self._inputs(), duration=self._dt)
        self._runoff[0] = step.runoff_depth(area_m2=self._runoff_area_m2)
        for key in (*self._state_keys, *self._memory_keys, CHANNEL):
            values = self.get_value_ptr(key)
            values.flags.writeable = True
            if key == CHANNEL:
                values[:] = list(step.channel_volumes.values())
            else:
                records = step.memory if key in self._memory_keys else step.states
                values[:] = [getattr(row, key) for row in records.values()]
            values.flags.writeable = False

    def update_until(self, time: float) -> None:
        """Advance whole intervals, holding the current forcings constant."""
        now = self.get_current_time()
        if not isfinite(time) or time < now:
            raise ValueError("Expected a finite target at or after the current time")
        target = round(time / self._dt)
        if not isclose(time, target * self._dt, rel_tol=0, abs_tol=1e-9 * self._dt):
            raise ValueError("Target must be a timestep boundary")
        while self._steps < target:
            self.update()

    def get_current_time(self) -> float:
        self._active()
        return self._steps * self._dt

    def get_start_time(self) -> float:
        return 0.0

    def get_end_time(self) -> float:
        # The realization owns the run window.
        return float_info.max

    def get_time_step(self) -> float:
        return self._dt

    def get_time_units(self) -> str:
        return "s"

    # bmipy 2.0.1 annotates a tuple of exactly one name even for multiple inputs.
    def get_input_var_names(self) -> tuple[str, ...]:  # type: ignore[override]
        return (*self._names.values(), *self._analysis)

    def get_output_var_names(self) -> tuple[str, ...]:  # type: ignore[override]
        return (RUNOFF, *(item.name for item in self._analysis.values()))
