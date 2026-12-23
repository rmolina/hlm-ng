"""Optional BMI inputs for a single analysis at an exchange boundary."""

import numpy as np
from numpy.typing import NDArray

from ._bmi_config import AnalysisMode
from ._bmi_data import Array, Variable, _copy, _indices


class AnalysisInput:
    """Keep the last input readable while consuming it only once."""

    def __init__(self, name: str, state: Variable, mode: AnalysisMode) -> None:
        self.name = name
        self.mode = mode
        self.forecast = state.values
        self.pending = False
        self._values = self._neutral()
        view = self._values.view()
        view.flags.writeable = False
        self.variable = Variable(
            view, "1" if mode == "factor" else state.units, state.grid
        )

    def _neutral(self) -> NDArray[np.float64]:
        if self.mode == "analysis":
            return self.forecast.copy()
        return np.full_like(self.forecast, 1.0 if self.mode == "factor" else 0.0)

    def write(self, src: Array, inds: Array | None = None) -> None:
        if not np.isfinite(src).all() or (self.mode == "factor" and np.any(src < 0)):
            raise ValueError(f"Invalid {self.mode} for {self.name}")
        if inds is None:
            _copy(self._values, src)
        else:
            # Successive indexed writes compose at one boundary. Never replay
            # an earlier hour's corrections on the other hillslopes.
            selected = _indices(inds, self.forecast.size)
            if src.shape != selected.shape:
                raise ValueError("Expected one value per index")
            values = self._values.copy() if self.pending else self._neutral()
            values[selected] = src
            self._values[:] = values
        self.pending = True

    def proposed(self) -> NDArray[np.float64]:
        if self.mode == "increment":
            return self.forecast + self._values
        if self.mode == "factor":
            return self.forecast * self._values
        return self._values
