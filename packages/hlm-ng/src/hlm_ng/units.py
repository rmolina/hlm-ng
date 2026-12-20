"""Physical metadata for model authors. Numerical values stay plain scalars."""

from dataclasses import dataclass, fields, is_dataclass
from typing import Annotated, get_args, get_origin, get_type_hints


@dataclass(frozen=True, slots=True)
class Units:
    """A physical unit and, for a state, the unit of its time derivative."""

    symbol: str
    per_second: str | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip() or (
            self.per_second is not None and not self.per_second.strip()
        ):
            raise ValueError(
                "Use '1' for a dimensionless quantity instead of a blank unit"
            )


Depth = Annotated[float, Units("m", per_second="m s-1")]
DepthRate = Annotated[float, Units("m s-1")]
Length = Annotated[float, Units("m", per_second="m s-1")]
Area = Annotated[float, Units("m2", per_second="m2 s-1")]
Volume = Annotated[float, Units("m3", per_second="m3 s-1")]
Velocity = Annotated[float, Units("m s-1", per_second="m s-2")]
Discharge = Annotated[float, Units("m3 s-1", per_second="m3 s-2")]
Duration = Annotated[float, Units("s", per_second="1")]
Frequency = Annotated[float, Units("s-1")]
Temperature = Annotated[float, Units("degC", per_second="K s-1")]
Dimensionless = Annotated[float, Units("1", per_second="s-1")]
Flag = Annotated[bool, Units("1")]


def _field_units(record: type, *, skip: str | None = None) -> dict[str, Units]:
    """Read only dataclass fields, allowing unrelated annotation metadata."""
    if not is_dataclass(record):
        raise TypeError(f"Expected a dataclass with unit annotations, got {record!r}")
    hints = get_type_hints(record, include_extras=True)
    result: dict[str, Units] = {}
    for field in fields(record):
        if field.name == skip:
            continue
        hint = hints[field.name]
        metadata = get_args(hint)[1:] if get_origin(hint) is Annotated else ()
        units = [item for item in metadata if isinstance(item, Units)]
        if len(units) != 1:
            raise ValueError(
                f"{record.__name__}.{field.name} needs exactly one Units annotation"
            )
        result[field.name] = units[0]
    return result


def _derivatives(states: dict[str, Units]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, unit in states.items():
        if unit.per_second is None:
            raise ValueError(f"State {name!r} needs a per_second unit")
        result[name] = unit.per_second
    return result
