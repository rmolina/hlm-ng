"""BMI arrays on a divide scalar and a point grid in link input order."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from bmipy import Bmi
from numpy.typing import NDArray

Array = NDArray[Any]


@dataclass(frozen=True)
class Variable:
    values: NDArray[np.float64]
    units: str
    grid: int


def _copy(dest: Array, src: Array) -> Array:
    if dest.shape != src.shape:
        raise ValueError(f"Expected shape {src.shape}, got {dest.shape}")
    np.copyto(dest, src)
    return dest


def _indices(inds: Array, size: int) -> Array:
    if (
        inds.ndim != 1
        or inds.dtype.kind not in "iu"
        or (inds < 0).any()
        or (inds >= size).any()
    ):
        raise IndexError("Expected valid, zero-based indices")
    return inds


class BmiData(Bmi):
    """Common BMI accessors. Subclasses supply the clock and model lifecycle."""

    _variables: dict[str, Variable]
    _coords: dict[str, list[float]]
    _count: int

    def get_input_item_count(self) -> int:
        return len(self.get_input_var_names())

    def get_output_item_count(self) -> int:
        return len(self.get_output_var_names())

    def get_var_grid(self, name: str) -> int:
        return self._variables[name].grid

    def get_var_location(self, name: str) -> str:
        self.get_var_grid(name)
        return "node"

    def get_var_units(self, name: str) -> str:
        return self._variables[name].units

    def get_var_type(self, name: str) -> str:
        return self._variables[name].values.dtype.name

    def get_var_itemsize(self, name: str) -> int:
        return self._variables[name].values.itemsize

    def get_var_nbytes(self, name: str) -> int:
        return self._variables[name].values.nbytes

    def get_value_ptr(self, name: str) -> NDArray[np.float64]:
        return self._variables[name].values

    def get_value(self, name: str, dest: Array) -> Array:
        return _copy(dest, self.get_value_ptr(name))

    def get_value_at_indices(self, name: str, dest: Array, inds: Array) -> Array:
        values = self.get_value_ptr(name)
        return _copy(dest, values[_indices(inds, values.size)])

    def set_value(self, name: str, src: Array) -> None:
        _copy(self.get_value_ptr(name), src)

    def set_value_at_indices(self, name: str, inds: Array, src: Array) -> None:
        values = self.get_value_ptr(name)
        if src.shape != inds.shape:
            raise ValueError("Expected one value per index")
        values[_indices(inds, values.size)] = src

    def get_grid_type(self, grid: int) -> str:
        return {0: "scalar", 1: "points"}[grid]

    def get_grid_rank(self, grid: int) -> int:
        self.get_grid_type(grid)
        return 0 if grid == 0 else 2

    def get_grid_size(self, grid: int) -> int:
        self.get_grid_type(grid)
        return 1 if grid == 0 else self._count

    def get_grid_node_count(self, grid: int) -> int:
        return self.get_grid_size(grid)

    def get_grid_edge_count(self, grid: int) -> int:
        self.get_grid_type(grid)
        return 0

    def get_grid_face_count(self, grid: int) -> int:
        self.get_grid_type(grid)
        return 0

    def _coordinate(self, grid: int, axis: str, dest: Array) -> Array:
        if self.get_grid_type(grid) != "points" or not self._coords:
            raise NotImplementedError("No coordinates supplied for this grid")
        return _copy(dest, np.asarray(self._coords[axis]))

    def get_grid_x(self, grid: int, x: Array) -> Array:
        return self._coordinate(grid, "x", x)

    def get_grid_y(self, grid: int, y: Array) -> Array:
        return self._coordinate(grid, "y", y)

    def get_grid_z(self, grid: int, z: Array) -> Array:
        raise NotImplementedError

    def get_grid_shape(self, grid: int, shape: Array) -> Array:
        if self.get_grid_type(grid) == "scalar":
            return shape
        raise NotImplementedError

    def get_grid_spacing(self, grid: int, spacing: Array) -> Array:
        raise NotImplementedError

    def get_grid_origin(self, grid: int, origin: Array) -> Array:
        raise NotImplementedError

    def get_grid_edge_nodes(self, grid: int, edge_nodes: Array) -> Array:
        raise NotImplementedError

    def get_grid_face_edges(self, grid: int, face_edges: Array) -> Array:
        raise NotImplementedError

    def get_grid_face_nodes(self, grid: int, face_nodes: Array) -> Array:
        raise NotImplementedError

    def get_grid_nodes_per_face(self, grid: int, nodes_per_face: Array) -> Array:
        raise NotImplementedError
