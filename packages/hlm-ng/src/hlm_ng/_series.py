"""Time series use model field names and network input order, independent of BMI."""

from collections.abc import Mapping
from typing import Any, get_type_hints

import numpy as np
from numpy.typing import ArrayLike, NDArray

from .units import _field_names


def columns(
    record: type[Any], forcings: Mapping[str, ArrayLike], count: int
) -> dict[str, NDArray[np.float64]]:
    names = _field_names(record)
    if not names or set(names) != forcings.keys():
        raise ValueError(f"Expected forcing fields {names}")
    hints = get_type_hints(record)
    steps: int | None = None
    data = {}
    for name in names:
        values = np.asarray(forcings[name])
        if values.ndim not in (1, 2) or (values.ndim == 2 and values.shape[1] != count):
            raise ValueError(f"Expected {name} with shape (time,) or (time, {count})")
        if steps is None:
            steps = len(values)
        if not steps or len(values) != steps:
            raise ValueError("Expected equal, nonempty forcing series")
        if hints[name] is bool:
            if values.dtype.kind not in "biuf" or not np.isin(values, (0, 1)).all():
                raise ValueError(f"Expected flags for {name}")
        elif values.dtype.kind not in "iuf":
            raise ValueError(f"Expected numeric values for {name}")
        data[name] = np.asarray(values, dtype=np.float64)
        if not np.isfinite(data[name]).all():
            raise ValueError(f"Expected finite values for {name}")
    return data
