"""Checks performed when constructing inputs, outside the integration loop."""

from math import isfinite


def finite(**values: float) -> None:
    for name, value in values.items():
        if isinstance(value, bool) or not isfinite(value):
            raise ValueError(f"{name} must be a finite number")


def nonnegative(**values: float) -> None:
    finite(**values)
    for name, value in values.items():
        if value < 0:
            raise ValueError(f"{name} cannot be negative")
