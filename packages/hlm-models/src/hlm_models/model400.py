"""Model 400 land rates following the ifc-hlm prototype at eaec439."""

from dataclasses import dataclass
from math import exp
from typing import Annotated, NamedTuple

from hlm_ng import Geometry, IntervalModel, Rates, Water
from hlm_ng.bmi import BmiHlm, Input
from hlm_ng.units import (
    Depth,
    DepthRate,
    Dimensionless,
    Duration,
    Flag,
    Temperature,
    Units,
    Velocity,
)

from ._validation import finite, nonnegative

DegreeDays = Annotated[float, Units("K d")]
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
    frost_threshold: DegreeDays = 56.0
    snow_density_ratio: Dimensionless = 0.45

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
        finite(
            temperature_threshold=self.temperature_threshold,
            frost_threshold=self.frost_threshold,
            snow_density_ratio=self.snow_density_ratio,
        )
        if not 0 <= self.frost_threshold < 57:
            raise ValueError("Expected a frost threshold in [0, 57) degree-days")
        if not 0 < self.snow_density_ratio <= 1:
            raise ValueError("Expected a snow/water density ratio in (0, 1]")


class States(NamedTuple):
    """Stored depths (m), or their derivatives (m/s) in Rates."""

    static: Depth = 0.0
    surface: Depth = 0.0
    gravitational: Depth = 0.0
    aquifer: Depth = 0.0
    snow: Depth = 0.0


@dataclass(frozen=True, slots=True, kw_only=True)
class Forcings:
    """Water rates in m/s and air temperature in degrees Celsius."""

    precipitation: Annotated[DepthRate, Water.IN]
    potential_et: DepthRate
    temperature: Temperature

    def __post_init__(self) -> None:
        nonnegative(precipitation=self.precipitation, potential_et=self.potential_et)
        finite(temperature=self.temperature)


@dataclass(frozen=True, slots=True, kw_only=True)
class Memory:
    frost_index: DegreeDays = 0.0

    def __post_init__(self) -> None:
        finite(frost_index=self.frost_index)
        if not 0 <= self.frost_index <= 57:
            raise ValueError("Expected a frost index in [0, 57] degree-days")


@dataclass(frozen=True, slots=True, kw_only=True)
class EquationInputs(Forcings):
    frozen_ground: Flag


class Model400(IntervalModel[Parameters, States, Forcings, Memory, EquationInputs]):
    """Five water stores with snow, a frost index and three runoff pathways."""

    @staticmethod
    def on_interval_start(
        states: States,
        memory: Memory,
        params: Parameters,
        forcings: Forcings,
        geometry: Geometry,
        duration: Duration,
    ) -> tuple[EquationInputs, Memory]:
        """Hold the current freeze status fixed and propose next interval's index.

        Adapt the daily frost balance (Follum et al. 2018, Eq. 10) to
        hourly forcing. Use the initial SWE to estimate snow depth in cm.
        """
        t = forcings.temperature
        snow_cm = 100 * states.snow / params.snow_density_ratio
        insulation = exp(-0.4 * (0.08 if t < 0 else 0.5) * snow_cm)
        index = memory.frost_index
        change = (-0.03 * index - t * insulation) * (duration / 86400)
        inputs = EquationInputs(
            precipitation=forcings.precipitation,
            potential_et=forcings.potential_et,
            temperature=t,
            frozen_ground=index > params.frost_threshold,
        )
        return inputs, Memory(frost_index=min(57.0, max(0.0, index + change)))

    @staticmethod
    def equations(
        states: States, params: Parameters, forcings: EquationInputs, geometry: Geometry
    ) -> Rates[States]:
        def _drainage(storage: float, residence_time: float) -> float:
            """The prototype switches off drainage for residence times below one minute."""
            return (
                max(storage, 0.0) / residence_time if residence_time >= _MINUTE else 0.0
            )

        temperature = forcings.temperature
        if temperature < params.temperature_threshold:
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


class BmiHlm400(BmiHlm[Parameters, States, Forcings]):
    """NextGen entry point for Model 400."""

    model = Model400
    inputs = {
        "precipitation": Input("grid_rain_rate"),
        "potential_et": Input("water_potential_evaporation_flux", "divide"),
    }
