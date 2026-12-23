"""Read a single prepared divide. No spatial data processing at initialization."""

import json
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from typing import Any, Literal, TypeVar

from .balance import BalanceMode
from .model import Geometry
from .network import Link, LinkId, Network

S = TypeVar("S")
AnalysisMode = Literal["analysis", "increment", "factor"]


def _number(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
    ):
        raise ValueError(f"Expected a finite number for {name}")
    return float(value)


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _record(record_type: type[S], values: object) -> S:
    """Construct one numeric state or memory record after validating JSON."""
    return record_type(**{k: _number(v, k) for k, v in _object(values).items()})


def _link(
    *,
    id: LinkId,
    downstream: LinkId | None,
    area_m2: float,
    length_m: float,
    bypass: bool = False,
    x: float | None = None,
    y: float | None = None,
) -> Link:
    if (x is None) != (y is None):
        raise ValueError("Supply both x and y for each point")
    return Link(
        id=id,
        downstream=downstream,
        bypass=bypass,
        geometry=Geometry(
            area_m2=_number(area_m2, "area_m2"), length_m=_number(length_m, "length_m")
        ),
    )


@dataclass(kw_only=True)
class Config:
    divide_id: str
    divide_area_m2: float
    network: dict[str, Any]
    timestep_s: float = 3600.0
    runoff_conversion: Literal["preserve_volume", "preserve_depth"] = "preserve_volume"
    water_balance: BalanceMode | None = None
    balance_tolerance_mm: float = 1e-6
    forcing_grids: dict[str, str] = field(default_factory=dict)
    assimilation: dict[str, AnalysisMode] = field(default_factory=dict)
    parameters: dict[str, float] = field(default_factory=dict)
    routing: dict[str, float] = field(default_factory=dict)
    initial_memory: dict[str, float] = field(default_factory=dict)
    initial_states: dict[str, float] | list[dict[str, Any]] = field(
        default_factory=dict
    )

    @classmethod
    def read(cls, path: Path) -> "Config":
        data = _object(json.loads(path.read_text()))
        for name in (
            "network",
            "parameters",
            "routing",
            "initial_states",
            "initial_memory",
        ):
            source = data.get(name)
            if isinstance(source, str):
                data[name] = json.loads((path.parent / source).read_text())
        cfg = cls(**data)
        if not isinstance(cfg.divide_id, str) or not cfg.divide_id.strip():
            raise ValueError("Expected a nonempty divide_id")
        if cfg.runoff_conversion not in ("preserve_volume", "preserve_depth"):
            raise ValueError("runoff_conversion must be preserve_volume or preserve_depth")
        for key in ("divide_area_m2", "timestep_s"):
            if _number(getattr(cfg, key), key) <= 0:
                raise ValueError(f"{key} must be positive")
        for group in (cfg.parameters, cfg.routing):
            for key, value in _object(group).items():
                _number(value, key)
        _object(cfg.forcing_grids)
        for name, mode in _object(cfg.assimilation).items():
            if mode not in ("analysis", "increment", "factor"):
                raise ValueError(f"Unknown assimilation mode for {name}: {mode!r}")
        return cfg

    def domain(self) -> tuple[Network, dict[str, list[float]]]:
        data = _object(self.network)
        if data.keys() != {"links"} or not isinstance(data["links"], list):
            raise ValueError("Expected a network with a links list")
        rows = data["links"]
        network = Network(_link(**_object(row)) for row in rows)
        coords = {}
        if any("x" in row or "y" in row for row in rows):
            for axis in ("x", "y"):
                coords[axis] = [_number(row.get(axis), axis) for row in rows]
        return network, coords

    def initial(
        self, network: Network, record: type[S], memory_type: type[Any] | None
    ) -> tuple[dict[LinkId, S], dict[LinkId, float], dict[LinkId, object]]:
        """Expand shared land states or align a complete set of restart rows by ID."""

        memory: dict[LinkId, object] = {}
        if memory_type is None and _object(self.initial_memory):
            raise ValueError("This model has no interval memory")
        if isinstance(self.initial_states, list) and self.initial_memory:
            raise ValueError("Supply memory in each restart row")
        if not isinstance(self.initial_states, list):
            if memory_type is not None:
                memory = dict.fromkeys(
                    network.links, _record(memory_type, self.initial_memory)
                )
            return (
                dict.fromkeys(network.links, _record(record, self.initial_states)),
                dict.fromkeys(network.links, 0.0),
                memory,
            )
        states, volumes = {}, {}
        required = {"id", "states"}
        if memory_type is not None:
            required.add("memory")
        for row in self.initial_states:
            keys = _object(row).keys()
            if not required <= keys <= required | {"channel_m3"}:
                raise ValueError(
                    "Expected initial id, states, model memory if applicable and optional channel_m3"
                )
            key = row["id"]
            if (
                isinstance(key, bool)
                or not isinstance(key, (int, str))
                or key in states
            ):
                raise ValueError(f"Invalid or duplicate initial ID {key!r}")
            states[key] = _record(record, row["states"])
            if memory_type is not None:
                memory[key] = _record(memory_type, row["memory"])
            volumes[key] = _number(row.get("channel_m3", 0.0), "channel_m3")
        if states.keys() != network.links.keys():
            raise ValueError("Initial states must have exactly the network link IDs")
        return states, volumes, memory
