"""Model 252 hillslope equations with the Clear Creek land parameters."""

from dataclasses import dataclass
from typing import Annotated, NamedTuple

import numpy as np
from numpy.typing import NDArray

from hlm_ng import Geometry, HillslopeModel, Rates, Water
from hlm_ng.bmi import BmiHlm, Input
from hlm_ng.units import Depth, DepthRate, Dimensionless, Frequency, Velocity

from ._validation import finite, nonnegative


@dataclass(frozen=True, slots=True, kw_only=True)
class Parameters:
    """Land coefficients in metres and seconds. Channel routing is separate."""

    v_h: Velocity = 0.02  # Surface velocity
    k_3: Frequency = 2.0425e-6 / 60  # Subsurface drainage rate
    k_i_factor: Dimensionless = 0.02  # Ratio of percolation to surface drainage rates
    h_b: Depth = 0.5  # Total soil depth
    s_l: Depth = 0.1  # Topsoil depth
    a: Dimensionless = 0.0
    b: Dimensionless = 99.0
    exponent: Dimensionless = 3.0

    def __post_init__(self) -> None:
        nonnegative(k_3=self.k_3, k_i_factor=self.k_i_factor, a=self.a, b=self.b)
        finite(v_h=self.v_h, exponent=self.exponent, s_l=self.s_l, h_b=self.h_b)
        if self.v_h <= 0 or self.exponent <= 0:
            raise ValueError("v_h and exponent must be positive")
        if not 0 < self.s_l < self.h_b:
            raise ValueError("Expected 0 < s_l < h_b")


class States(NamedTuple):
    """Stored depths (m), or their derivatives (m/s) in Rates."""

    pond: Depth = 0.0
    topsoil: Depth = 0.0
    subsurface: Depth = 0.0


@dataclass(frozen=True, slots=True, kw_only=True)
class Forcings:
    """Precipitation and potential evapotranspiration rates (m/s)."""

    precipitation: Annotated[DepthRate, Water.IN]
    potential_et: DepthRate

    def __post_init__(self) -> None:
        nonnegative(precipitation=self.precipitation, potential_et=self.potential_et)

    @staticmethod
    def validate_arrays(
        *, precipitation: NDArray[np.float64], potential_et: NDArray[np.float64]
    ) -> None:
        """Apply the record checks to whole fields before native integration."""
        for name, values in (("precipitation", precipitation), ("potential_et", potential_et)):
            if not np.isfinite(values).all() or np.any(values < 0):
                raise ValueError(f"{name} must be finite and nonnegative")


class Model252(HillslopeModel[Parameters, States, Forcings]):
    """Three water stores with surface runoff and subsurface drainage."""

    @staticmethod
    def equations(
        states: States, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[States]:
        # Trial integration stages can overshoot a drying store.
        pond = max(states.pond, 0.0)
        top = max(states.topsoil, 0.0)
        deep = max(states.subsurface, 0.0)

        k2 = params.v_h * geometry.length_m / geometry.area_m2
        surface = k2 * pond
        deficit = max(0.0, 1.0 - top / params.s_l)
        infiltration = (params.a + params.b * deficit**params.exponent) * surface
        percolation = params.k_i_factor * k2 * top
        baseflow = params.k_3 * deep

        # Pond weight uses a reference depth of 1 m. Compute fractions
        # before multiplying by PET to avoid overflow near depletion.
        w_top = top / params.s_l
        w_deep = deep / (params.h_b - params.s_l)
        total = pond + w_top + w_deep
        if total > 0:
            et = forcings.potential_et
            pond_et = et * (pond / total)
            top_et = et * (w_top / total)
            deep_et = et * (w_deep / total)
        else:
            et = min(forcings.potential_et, forcings.precipitation)
            pond_et, top_et, deep_et = et, 0.0, 0.0

        return Rates(
            derivatives=States(
                pond=forcings.precipitation - surface - infiltration - pond_et,
                topsoil=infiltration - percolation - top_et,
                subsurface=percolation - baseflow - deep_et,
            ),
            runoff=surface + baseflow,
            actual_et=et,
        )


class BmiHlm252(BmiHlm[Parameters, States, Forcings]):
    """NextGen entry point for Model 252."""

    model = Model252
    inputs = {
        "precipitation": Input("grid_rain_rate"),
        "potential_et": Input("water_potential_evaporation_flux", "divide"),
    }
