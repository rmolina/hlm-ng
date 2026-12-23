"""Map typed model records to a native, per-network RK45 call."""

import ctypes as ct
import math
import re
from collections import namedtuple
from collections.abc import Callable, Mapping
from functools import lru_cache
from importlib import import_module
from importlib.util import find_spec
from itertools import pairwise
from math import fsum
from operator import attrgetter
from types import MappingProxyType
from typing import Any, get_type_hints

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import RK45

from .balance import _Budget
from .model import Geometry
from .network import LinkId, Network
from .routing import PowerLawRouting
from .simulation import StepResult
from .units import _field_names


class CompilationError(RuntimeError):
    """A formulation could not be lowered to a native callback."""


def _diagnostic(exc: Exception) -> str:
    """Extract the inner error before Numba's callback and pipeline context."""
    # The exception's own location can be the adapter calling equations().
    # Numba prints the original failing expression first, when available.
    message = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    detail = type(exc).__name__
    for text in message.splitlines():
        if text.strip() and not text.startswith(("Failed in ", "During: ", 'File "')):
            detail += f": {text.strip()[:300]}"
            break
    location = re.search(r'^File "(.+?)", line (\d+):', message, re.MULTILINE)
    if location:
        detail += f" at {location[1]}:{location[2]}"
        snippet = message[location.end() :].split("\n\n", 1)[0]
        for line, marker in pairwise(snippet.splitlines()):
            if marker.lstrip().startswith("^") and line.strip():
                detail += f"\n    {line.strip()[:200]}"
                break
    return detail


def _reader(nb: Any, record: type) -> Any:
    """Compile a fixed tuple of loads from a C double buffer, preserving flags."""
    hints = get_type_hints(record)

    def append(previous: Any, i: int, flag: bool) -> Any:
        def read(row: Any) -> Any:
            if flag:
                return previous(row) + (bool(row[i]),)
            return previous(row) + (row[i],)

        return nb.njit(inline="always")(read)

    load = nb.njit(inline="always")(lambda row: ())
    for i, name in enumerate(_field_names(record)):
        kind = hints[name]
        if kind not in (float, bool):
            raise CompilationError(
                f"Expected float or bool for {record.__name__}.{name}"
            )
        load = append(load, i, kind is bool)
    return load


@lru_cache(maxsize=None)
def compile_rates(model: Any) -> Any:
    """Keep the callback alive and share it across all instances of a model."""
    nb = import_module("numba")
    hints = get_type_hints(model.equations)
    State = hints["states"]
    size = len(_field_names(State))
    if not size or not issubclass(State, tuple):
        raise CompilationError(
            "Compiled models require a nonempty NamedTuple of states"
        )

    # Validation and discrete hooks run once per interval in Python. The
    # numerical function sees only named fields, with no Python allocations.
    def view(record: type) -> Any:
        return namedtuple(record.__name__, _field_names(record))

    Params, Inputs, Geo = map(view, (hints["params"], hints["forcings"], Geometry))
    states = _reader(nb, State)
    params = _reader(nb, hints["params"])
    forcings = _reader(nb, hints["forcings"])
    equations = nb.njit(model.equations)

    # Numba 0.65 omits trailing NamedTuple defaults from its compiled
    # representation. Specialize on the returned tuple before indexing it.
    def leakage(result: Any) -> Any:
        return result[3] if len(result) == 4 else 0.0

    read_leakage = nb.njit(leakage)

    def rates(y: Any, p: Any, f: Any, g: Any, out: Any) -> int:
        try:
            result = equations(
                State(*states(y)),
                Params(*params(p)),
                Inputs(*forcings(f)),
                Geo(g[0], g[1]),
            )
            if len(result.derivatives) != size:
                return 0
            for i in range(size):
                out[i] = result.derivatives[i]
                if not math.isfinite(out[i]):
                    return 0
            out[size] = result.actual_et
            out[size + 1] = read_leakage(result)
            out[size + 2] = result.runoff
            return int(
                0 <= out[size] < math.inf
                and 0 <= out[size + 1] < math.inf
                and 0 <= out[size + 2] < math.inf
            )
        except Exception:
            # No exception may cross the native boundary.
            return 0

    ptr = nb.types.CPointer(nb.types.double)
    try:
        return nb.cfunc(nb.types.int32(ptr, ptr, ptr, ptr, ptr))(rates)
    except (nb.core.errors.NumbaError, TypeError, NotImplementedError) as exc:
        raise CompilationError(
            f"Numba could not compile {model.__name__}.equations. {_diagnostic(exc)}"
        ) from exc


@lru_cache(maxsize=2)
def _kernel(many: bool = False) -> Any:
    spec = find_spec("hlm_ng._rk45")
    if spec is None or spec.origin is None:
        raise ImportError("Install the hlm-ng wheel to use the compiled solver")
    library = ct.CDLL(spec.origin)
    advance = library.advance_many_v3 if many else library.advance_v3
    integers = np.ctypeslib.ndpointer(dtype=np.int32, ndim=1, flags="C_CONTIGUOUS")
    array = np.ctypeslib.ndpointer(dtype=np.float64, ndim=2, flags="C_CONTIGUOUS")
    advance.argtypes = [ct.c_int] * 4 + [
        ct.c_double,
        integers,
        array,
        array,
        array,
        array,
        ct.c_void_p,
    ]
    if many:
        advance.argtypes += [
            ct.c_size_t,
            np.ctypeslib.ndpointer(dtype=np.float64, ndim=3, flags="C_CONTIGUOUS"),
            np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags="C_CONTIGUOUS"),
            ct.POINTER(ct.c_size_t),
        ]
    advance.argtypes += [ct.POINTER(_Budget), ct.c_void_p]
    advance.restype = ct.c_int
    return advance


def _unpack(names: tuple[str, ...]) -> Callable[[Any], tuple[Any, ...]]:
    if not names:
        return lambda record: ()
    get = attrgetter(*names)
    if len(names) == 1:
        return lambda record: (get(record),)
    return get


_PACK_BYTES = 4 * 1024 * 1024

# Seven stages, with coefficients for error control and quartic interpolation.
_TABLE = np.zeros((7, 13))
_TABLE[:6, 0], _TABLE[6, 0] = RK45.C, 1.0
_TABLE[:6, 1:6], _TABLE[6, 1:7] = RK45.A, RK45.B
_TABLE[:, 8], _TABLE[:, 9:] = RK45.E, RK45.P


# lru_cache only retains successful calls. Save a short diagnostic for a
# rejected model, without keeping its traceback or retrying on every divide.
_rejected: dict[type, str] = {}


class Native:
    """Pack one network in topological order. Commit only successful intervals."""

    def __init__(
        self,
        model: Any,
        network: Network,
        parameters: Mapping[LinkId, Any],
        routing: PowerLawRouting,
        *,
        exchanges: dict[str, int],
        strict: bool,
    ) -> None:
        self.run = _kernel()
        if not strict and model in _rejected:
            raise CompilationError(_rejected[model])
        try:
            self.callback = compile_rates(model)
        except CompilationError as exc:
            _rejected[model] = str(exc)
            raise
        _rejected.pop(model, None)
        hints = get_type_hints(model.equations)
        state_names = _field_names(hints["states"])
        columns = _field_names(hints["params"])
        inputs = _field_names(hints["forcings"])
        records = model.records()
        self.fields = inputs
        # Array validation is an explicit opt-in. Preserve record constructors
        # (including any transformations) and interval hooks for other models.
        record = hints["forcings"]
        self.validate_arrays = (
            record.validate_arrays
            if "validate_arrays" in vars(record) and "memory" not in records
            else None
        )
        # Native arrays are only enabled for models without an interval hook.
        # Record-based calls account for the original external fields in Hlm.

        self.weights = np.array([exchanges.get(k, 0) for k in inputs], dtype=np.float64)
        self.model = model
        self.network = network
        self.parameters = parameters
        self.memory_type = records.get("memory")
        self.state_type = records["states"]
        if _field_names(self.state_type) != state_names:
            raise ValueError("Unexpected native state layout")
        self.get_state = _unpack(state_names)
        self.get_forcing = _unpack(inputs)
        get_params = _unpack(columns)
        order = network.order
        self.n = len(order)
        self.ns = len(state_names)
        self.np = len(columns)
        self.nf = len(inputs)
        index = {k: i for i, k in enumerate(order)}
        # External arrays stay in network input order, even for a reversed tree.
        positions = {k: i for i, k in enumerate(network.links)}
        self.permutation = np.array([positions[k] for k in order], dtype=np.intp)
        self.down = np.empty(self.n, dtype=np.int32)
        self.links = np.empty((self.n, 5 + len(columns)))
        self.inputs = np.empty((self.n, self.ns + 1 + len(inputs)))
        self.rows = np.empty((self.n, self.ns + 4))
        for i, k in enumerate(order):
            link = network.links[k]
            geometry = link.geometry
            self.down[i] = -1 if link.downstream is None else index[link.downstream]
            factor = (
                routing.v_0
                * (network.drainage_area_m2[k] / 1e6) ** routing.lambda_2
                / geometry.length_m
            )
            self.links[i] = (
                geometry.area_m2,
                geometry.length_m,
                factor,
                1 / (1 - routing.lambda_1),
                link.bypass,
                *get_params(parameters[k]),
            )

    def step(
        self, sim: Any, inputs: Mapping[LinkId, Any], dt: float
    ) -> StepResult[Any]:
        memory = {}
        links = self.network.links
        order = self.network.order
        for i, k in enumerate(order):
            forcing = inputs[k]
            if self.memory_type is not None:
                forcing, memory[k] = self.model.on_interval_start(
                    sim.states[k],
                    sim.memory[k],
                    self.parameters[k],
                    forcing,
                    links[k].geometry,
                    dt,
                )
                if not isinstance(memory[k], self.memory_type):
                    raise TypeError("Invalid memory returned by on_interval_start")
            self.inputs[i] = (
                *self.get_state(sim.states[k]),
                sim.channel_volumes[k],
                *self.get_forcing(forcing),
            )
        self.integrate(sim.time_s, dt)
        return self.result(sim.time_s + dt, dt, memory)

    def load(self, sim: Any) -> None:
        """Pack the initial conditions once after any parameter overrides."""
        for i, k in enumerate(self.network.order):
            self.inputs[i, : self.ns + 1] = (
                *self.get_state(sim.states[k]),
                sim.channel_volumes[k],
            )

    def replace_storage(
        self, fields: tuple[NDArray[np.float64], ...], budget: _Budget | None
    ) -> _Budget | None:
        """Replace the packed BMI state in solver order, leaving forcings intact."""
        # As in load(), the last column holds volume, the others hold depths.
        # An unsuccessful step can leave scratch rows dirty. Read the committed
        # inputs as the forecast, never the most recent integration attempt.
        current = self.inputs[:, : self.ns + 1]
        proposed = np.column_stack(fields)[self.permutation]
        if not np.isfinite(proposed).all() or np.any(proposed < 0):
            raise ValueError("Expected finite nonnegative storage")
        if np.any(proposed[self.links[:, 4] != 0, -1] != 0):
            raise ValueError("Bypassed links cannot store channel water")

        def volume(data: NDArray[np.float64]) -> float:
            return fsum(
                area * fsum(row[:-1]) + row[-1]
                for area, row in zip(self.links[:, 0], data, strict=True)
            )

        if budget is not None:
            budget = budget.corrected(volume(current), volume(proposed))
        current[:] = proposed
        return budget

    def series(
        self,
        sim: Any,
        data: Mapping[str, NDArray[np.float64]],
        dt: float,
        end: float,
        exports: NDArray[np.float64],
        budget: _Budget | None,
    ) -> StepResult[Any]:
        """Run one independent network, reconstructing records only at the end."""
        assert self.validate_arrays is not None
        self.validate_arrays(**data)
        self.load(sim)
        kernel = _kernel(many=True)
        # Avoid an expanded time x link x field copy of a multiyear input.
        # The C call releases the GIL, so independent simulations can overlap.
        block = max(1, _PACK_BYTES // (8 * self.n * self.nf))
        packed = np.empty((min(block, len(exports)), self.n, self.nf))
        for start in range(0, len(exports), block):
            target = exports[start : start + block]
            batch = packed[: len(target)]
            for j, name in enumerate(self.fields):
                x = data[name][start : start + block]
                batch[:, :, j] = x[:, None] if x.ndim == 1 else x[:, self.permutation]
            if start:
                self.inputs[:, : self.ns + 1] = self.rows[:, : self.ns + 1]
            completed = ct.c_size_t()
            error = kernel(
                self.n,
                self.ns,
                self.np,
                self.nf,
                dt,
                self.down,
                self.links,
                self.inputs,
                _TABLE,
                self.rows,
                self.callback.address,
                len(target),
                batch,
                target,
                ct.byref(completed),
                budget,
                self.weights.ctypes.data,
            )
            self.check(error, sim.time_s + (start + completed.value) * dt, budget)
        return self.result(end, dt, {})

    def integrate(self, start: float, dt: float, budget: _Budget | None = None) -> None:
        error = self.run(
            self.n,
            self.ns,
            self.np,
            self.nf,
            dt,
            self.down,
            self.links,
            self.inputs,
            _TABLE,
            self.rows,
            self.callback.address,
            budget,
            self.weights.ctypes.data,
        )
        self.check(error, start, budget)

    def check(self, error: int, start: float, budget: _Budget | None) -> None:
        if error == self.n + 1 and budget is not None:
            raise budget.error()
        if error == self.n + 2:
            raise ValueError("Expected nonnegative water exchanges")
        order = self.network.order
        if error <= -2:
            raise RuntimeError(
                f"Invalid rates on link {order[-2 - error]!r} at {start} s"
            )
        if error < 0:
            raise RuntimeError("Native solver could not allocate working storage")
        if error:
            raise RuntimeError(
                f"Native integration failed on link {order[error - 1]!r} at {start} s"
            )
        if not np.isfinite(self.rows).all() or np.any(self.rows < 0):
            raise RuntimeError("Invalid native solver result")

    def update_arrays(
        self,
        inputs: Mapping[str, NDArray[np.float64]],
        outputs: tuple[NDArray[np.float64], ...],
        start: float,
        dt: float,
        budget: _Budget | None = None,
    ) -> float:
        """Keep state in solver order and publish it through stable BMI pointers."""
        assert self.validate_arrays is not None
        self.validate_arrays(**inputs)
        for i, key in enumerate(self.fields, self.ns + 1):
            values = inputs[key]
            self.inputs[:, i] = (
                values[0] if values.size == 1 else values[self.permutation]
            )
        self.integrate(start, dt, budget)
        # Publish only a successful step. The old state remains in inputs if
        # integration fails, so the caller can correct the forcing and retry.
        self.inputs[:, : self.ns + 1] = self.rows[:, : self.ns + 1]
        for i, dest in enumerate(outputs):
            dest.flags.writeable = True
            try:
                dest[self.permutation] = self.rows[:, i]
            finally:
                dest.flags.writeable = False
        return float(self.rows[-1, -3])

    def result(
        self, end: float, dt: float, memory: Mapping[LinkId, object]
    ) -> StepResult[Any]:
        links = self.network.links
        order = self.network.order
        states, volumes = {}, {}
        for k, row in zip(order, self.rows.tolist(), strict=True):
            states[k] = self.state_type(*row[: self.ns])
            volumes[k] = row[self.ns]
        # Restore input order even when the file lists downstream links first.
        return StepResult(
            time_s=end,
            duration_s=dt,
            states=MappingProxyType({k: states[k] for k in links}),
            channel_volumes=MappingProxyType({k: volumes[k] for k in links}),
            memory=MappingProxyType({k: memory[k] for k in links} if memory else {}),
            export_m3=float(self.rows[-1, -3]),
            evaporation_m3=fsum(self.rows[:, -2]),
            leakage_m3=fsum(self.rows[:, -1]),
        )
