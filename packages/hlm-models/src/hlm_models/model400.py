"""Model 400 land rates following the ifc-hlm prototype at eaec439."""

from dataclasses import dataclass
from typing import Annotated

from hlm_ng import Geometry, HillslopeModel, Rates
from hlm_ng.bmi import BmiHlm, Input
from hlm_ng.units import Depth, DepthRate, Duration, Flag, Temperature, Units, Velocity

from ._validation import finite, nonnegative

MeltFactor = Annotated[float, Units("m s-1 K-1")]

# The reference compares stored depths with one minute of flux. Keep
# this process timescale independent of the solver's choice of step.
_MINUTE = 60.0


@dataclass(frozen=True, slots=True, kw_only=True)
class Parameters:
    """Land coefficients in metres, seconds and degrees Celsius."""

    static_capacity: Depth
    infiltration: DepthRate
    percolation: DepthRate
    surface_velocity: Velocity
    interflow_time: Duration
    baseflow_time: Duration
    melt_factor: MeltFactor
    temperature_threshold: Temperature

    def __post_init__(self) -> None:
        nonnegative(
            static_capacity=self.static_capacity,
            infiltration=self.infiltration,
            percolation=self.percolation,
            surface_velocity=self.surface_velocity,
            interflow_time=self.interflow_time,
            baseflow_time=self.baseflow_time,
            melt_factor=self.melt_factor,
        )
        finite(temperature_threshold=self.temperature_threshold)


@dataclass(frozen=True, slots=True)
class States:
    """Stored depths (m), or their derivatives (m/s) in Rates."""

    static: Depth = 0.0
    surface: Depth = 0.0
    gravitational: Depth = 0.0
    aquifer: Depth = 0.0
    snow: Depth = 0.0


@dataclass(frozen=True, slots=True, kw_only=True)
class Forcings:
    """Water rates in m/s, temperature in degrees Celsius.

    As in the prototype, exactly zero disables snow accumulation and melt.
    """

    precipitation: DepthRate
    potential_et: DepthRate
    temperature: Temperature
    frozen_ground: Flag

    def __post_init__(self) -> None:
        nonnegative(precipitation=self.precipitation, potential_et=self.potential_et)
        finite(temperature=self.temperature)
        if not isinstance(self.frozen_ground, bool):
            raise ValueError("frozen_ground must be a boolean")


class Model400(HillslopeModel[Parameters, States, Forcings]):
    """Five water stores with snow, frozen ground and three runoff pathways."""

    @staticmethod
    def equations(
        states: States, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[States]:
        temperature = forcings.temperature
        if temperature == 0.0:
            snow_change = 0.0
        elif temperature < params.temperature_threshold:
            snow_change = forcings.precipitation
        else:
            melt = max(temperature, 0.0) * params.melt_factor
            snow_change = -min(max(states.snow, 0.0) / _MINUTE, melt)
        liquid = forcings.precipitation - snow_change

        static = max(states.static, 0.0)
        et = min(forcings.potential_et, static / _MINUTE)
        if forcings.frozen_ground:
            overflow = liquid
            infiltration = 0.0
        else:
            overflow = max(0.0, liquid + (static - params.static_capacity) / _MINUTE)
            infiltration = min(overflow, params.infiltration)
        recharge = min(infiltration, params.percolation)

        k = params.surface_velocity * geometry.length_m / geometry.area_m2
        surface = max(states.surface, 0.0) * min(k, 1.0 / _MINUTE)
        interflow = _drainage(states.gravitational, params.interflow_time)
        baseflow = _drainage(states.aquifer, params.baseflow_time)

        return Rates(
            derivatives=States(
                static=liquid - overflow - et,
                surface=overflow - infiltration - surface,
                gravitational=infiltration - recharge - interflow,
                aquifer=recharge - baseflow,
                snow=snow_change,
            ),
            runoff=surface + interflow + baseflow,
            actual_et=et,
        )


def _drainage(storage: float, residence_time: float) -> float:
    """The prototype switches off drainage for residence times below one minute."""
    return max(storage, 0.0) / residence_time if residence_time >= _MINUTE else 0.0


class BmiHlm400(BmiHlm[Parameters, States, Forcings]):
    """NextGen entry point for Model 400."""

    model = Model400
    inputs = {
        "precipitation": Input("grid_rain_rate"),
        "potential_et": Input("water_potential_evaporation_flux", "divide"),
    }
