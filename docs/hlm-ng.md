# hlm-ng · Developing a hillslope–link model for NextGen

As a model developer, you want to integrate your hydrologic formulation
into NextGen. With `hlm-ng`, you define the processes on **one hillslope**
in Python. In NextGen, each model instance applies your equations across
the drainage network within **one hydrofabric divide**. NextGen advances
the simulation and retrieves runoff through the Basic Model Interface (BMI).

## From your equations to a running model

1. **`HillslopeModel`.** You define your model's parameters, states and
   forcings, then write the equations that relate them.
2. **`Hlm`.** You supply your model class, a network, parameters and
   initial conditions. `Hlm` integrates your equations on each hillslope,
   routes water between links and checks the network water balance.
3. **`BmiHlm`.** Your adapter identifies the formulation and its inputs.
   NextGen or another BMI driver can then supply forcings, advance the
   simulation and retrieve runoff.

## Defining your hillslope model

Suppose you want to model a hillslope as a **linear reservoir**.
Rainfall $P$ fills the reservoir. Runoff $R$ drains to the local stream
segment, or *link*, at a rate proportional to the stored water depth $S$.
With drainage coefficient $k$ and no evapotranspiration or leakage,
the model takes the following form.

$$
R = kS, \qquad \frac{dS}{dt} = P - R.
$$

Your first task is to identify which quantities are parameters, which
evolve as the model runs and which the driver supplies.

| Quantity | Role in the equations | Field you define |
| --- | --- | --- |
| $k$ | Drainage coefficient, fixed for each hillslope during a run (s⁻¹) | `Parameters.k` |
| $S$ | Water depth that the solver advances from an initial value (m) | `States.water` |
| $P$ | Rainfall rate supplied for each interval (m/s) | `Forcings.precipitation` |

Your `equations` method computes the two remaining quantities. It returns
$R$ as `runoff` and $dS/dt$ as `derivatives.water`, both in m/s. The
framework uses the first to supply the channel and the second to advance
the hillslope storage.

Here's the complete hillslope model in `reservoir.py`. The type hints
tell the framework which records to pass to your equations and which
units to report through BMI.

```python
from dataclasses import dataclass
from typing import Annotated, NamedTuple

from hlm_ng import Geometry, HillslopeModel, Rates, Water
from hlm_ng.units import Depth, DepthRate, Frequency


# You can use a dataclass or a NamedTuple for Parameters.
# frozen=True, slots=True and kw_only=True are optional.
# Here we freeze the record to prevent accidental changes to k.
@dataclass(frozen=True)
class Parameters:
    # Each hillslope can have its own drainage coefficient, fixed for the run.
    # Frequency gives k units of inverse seconds.
    k: Frequency


# With HLM_NG_SOLVER="numba", States must be a nonempty NamedTuple.
# With "scipy", you can also use a dataclass. With "auto" (the default),
# dataclass states trigger a warning and a fallback to SciPy.
class States(NamedTuple):
    # BMI needs units for both the store and its derivative.
    # Depth supplies both (m and m/s).
    water: Depth


# Forcings can also be a dataclass or a NamedTuple.
# Freezing one record still lets you supply new rainfall each interval.
@dataclass(frozen=True)
class Forcings:
    # The driver supplies a rainfall rate (m/s) for each interval.
    # Water.IN tells Hlm to count rainfall as water entering the network.
    # Keep this tag even when you disable checks with water_balance="off".
    precipitation: Annotated[DepthRate, Water.IN]


class Reservoir(HillslopeModel[Parameters, States, Forcings]):
    # Hlm looks up the record types by argument name. Keep the names
    # states, params and forcings and annotate them with your record types.
    # You can use geometry when your equations need area or link length.
    @staticmethod
    def equations(
        states: States, params: Parameters, forcings: Forcings, geometry: Geometry
    ) -> Rates[States]:
        # R = kS. This runoff enters the local channel. Hlm routes it downstream.
        runoff = params.k * states.water

        # dS/dt = P - R. Hlm integrates this derivative over the interval.
        return Rates(
            derivatives=States(water=forcings.precipitation - runoff),
            runoff=runoff,
            actual_et=0.0,  # This example assumes no evapotranspiration.
        )
```

You can check the initial rates by hand. With 50 mm in storage and a
drainage coefficient of 0.1 h⁻¹, runoff initially equals 5 mm/h.
If rain falls at 10 mm/h, storage initially increases at 5 mm/h.
`Hlm` reevaluates these rates as storage changes within the hour.

Both record formats support the same unit annotations. You can inspect
them with `Reservoir.units()`. [Model 252](../packages/hlm-models/src/hlm_models/model252.py)
uses dataclasses for parameters and forcings to validate inputs in
`__post_init__`.
The [developer notes](hlm-models.md#units-and-water-balance)
explain when to use `Water.OUT` and why some forcings need no water tag.

### Choosing a water balance check

You tag the water exchanges when you write the model. You choose how
to check them when you start a simulation. During development, you may
want to stop at the first interval where the balance fails to close.

| `water_balance` | What happens each interval |
| --- | --- |
| `"summary"` | Record the residual and count violations while continuing the run. |
| `"strict"` | Raise `WaterBalanceError` and reject the advance if the absolute residual exceeds the tolerance. |
| `"off"` | Skip accounting. The water balance report is `None`. |

The reservoir defaults to `"summary"` because rainfall carries `Water.IN`.
Models without any `Water.IN` or `Water.OUT` tags support only `"off"`.
The default tolerance is 10⁻⁶ mm over the modeled area.

In Python, you choose the mode in `Hlm(...)`, as shown below. With BMI,
you set the same options in the divide JSON file, for example
`{"water_balance": "strict", "balance_tolerance_mm": 1e-6}`.
The report is available through `sim.water_balance` or `bmi.water_balance`.

[NextGen's cumulative check](../README.md#enable-nextgens-cumulative-check)
is configured separately in the realization. If you turn local accounting
off, remove the HLM module's `mass_balance` block too. The four mass
variables are then unavailable.

## One hour on two hillslopes

A small network gives you a water balance you can check by hand. In
one hour, 10 mm of rain falls on the 80,000 m² upstream hillslope while
the downstream hillslope stays dry. With evapotranspiration set to zero,
the outlet volume and the increase in storage should add up to 800 m³.

Both hillslopes start with 50 mm of stored water. Only the
upstream channel stores water. Setting `bypass=True` on the outlet link
lets water pass through while its hillslope still generates runoff.

The following example runs alongside `reservoir.py` in the
[development workspace](../README.md#development).

```python
import reservoir
from hlm_ng import Geometry, Hlm
from hlm_ng.network import Link, Network

upstream = Geometry(area_m2=80_000, length_m=250)
outlet = Geometry(area_m2=20_000, length_m=90)
network = Network([
    Link(id=1, downstream=2, geometry=upstream),
    Link(id=2, downstream=None, geometry=outlet, bypass=True),
])
sim = Hlm(
    model=reservoir.Reservoir, network=network,
    parameters=reservoir.Parameters(k=0.1 / 3600),  # Convert h⁻¹ to s⁻¹.
    states=reservoir.States(water=0.05),
    water_balance="strict",  # Use "summary" to continue or "off" to skip checks.
)

# Compare storage before and after the storm, including water in channels.
initial = sim.storage_m3
# Convert 10 mm of rain over one hour to the rate expected by Forcings.
rain = reservoir.Forcings(precipitation=0.010 / 3600)
dry = reservoir.Forcings(precipitation=0.0)
# The keys are link IDs, so only the upstream hillslope receives rain.
step = sim.advance(forcings={1: rain, 2: dry}, duration=3600)

print(f"Outlet volume      {step.export_m3:7.2f} m³")
print(f"Change in storage  {sim.storage_m3 - initial:7.2f} m³")
if sim.water_balance is not None:
    print(f"Interval residual  {sim.water_balance.residual_mm:.2e} mm")
```

### Changing the hillslope equations

You can reuse the network with [Model 252](hlm-models.md#choosing-a-model).
It has three water stores and requires potential evapotranspiration (PET).
Here the same 50 mm of initial water goes into the topsoil.

```python
from hlm_models import model252

# Reuse the network. The parameters, states and forcings belong to Model 252.
sim252 = Hlm(
    model=model252.Model252, network=network, parameters=model252.Parameters(),
    states=model252.States(topsoil=0.05), water_balance="strict",
)
initial = sim252.storage_m3
rain252 = model252.Forcings(precipitation=0.010 / 3600, potential_et=0.0)
dry252 = model252.Forcings(precipitation=0.0, potential_et=0.0)
step252 = sim252.advance(forcings={1: rain252, 2: dry252}, duration=3600)
print(f"Outlet volume      {step252.export_m3:7.2f} m³")
print(f"Change in storage  {sim252.storage_m3 - initial:7.2f} m³")
```

| Hillslope model | Outlet volume | Change in network storage | Sum |
| --- | ---: | ---: | ---: |
| Your reservoir | 407.69 m³ | +392.31 m³ | 800.00 m³ |
| Model 252 | 23.80 m³ | +776.20 m³ | 800.00 m³ |

Both runs account for the full rainfall volume. The difference lies in
how much water leaves during the first hour. Network storage includes
water still in the channels. For example, `step252.channel_volumes[1]`
holds 20.13 m³ at the end of the Model 252 run.

## Connecting your model to NextGen

Your BMI adapter tells the driver which forcings your model needs.
For the reservoir, you only need a rainfall rate per hillslope.
The following class completes `reservoir.py`.

```python
from hlm_ng.bmi import BmiHlm, Input

class BmiReservoir(BmiHlm[Parameters, States, Forcings]):
    model = Reservoir
    # Map your Forcings field to the name the driver supplies through BMI.
    # Input defaults to one value per hillslope.
    inputs = {"precipitation": Input("grid_rain_rate")}
```

With `reservoir.py` on the Python path, NextGen can load
`reservoir.BmiReservoir` in a [BMI formulation](../README.md#drive-a-divide-through-bmi).
The divide configuration supplies `k` under `parameters` and the initial
water depth `water` under `initial_states`.

The binding for [Model 252](../packages/hlm-models/src/hlm_models/model252.py) follows
the same pattern and adds PET.

```python
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng.bmi import BmiHlm, Input

class BmiHlm252(BmiHlm[Parameters, States, Forcings]):
    model = Model252
    inputs = {
        "precipitation": Input("grid_rain_rate"),
        # All hillslopes in the divide share one PET rate.
        "potential_et": Input("water_potential_evaporation_flux", "divide"),
    }
```

You choose the spatial scale of each input independently. Here each
hillslope receives its own rainfall rate and all share one potential
evapotranspiration rate per divide.

The [preparation tools](../tools/README.md) build one network per divide
from your hillslope geometry and stream connectivity. The Clear Creek
examples use Hydrography90m, but you can supply your own discretization.

NextGen calls `update()` on each divide's BMI instance. By default the
adapter reports the outlet volume as a depth over the divide. For our
100,000 m² divide, the first hour gives **4.077 mm** with your reservoir
and **0.238 mm** with Model 252. NextGen recovers the volume for t-route
by multiplying that depth by the divide area.

## Python API at a glance

| Task | Interface |
| --- | --- |
| Update a process once per interval | `IntervalModel.on_interval_start` supplies fixed inputs to the equations and proposes the next memory record. |
| Define the drainage network | `Network` connects `Link` records by ID. `Hlm` uses [`PowerLawRouting`](../packages/hlm-ng/src/hlm_ng/routing.py) by default. |
| Advance the clock | `sim.advance` returns a `StepResult` for one interval. `sim.advance_many` returns an array of outlet volumes for a series of intervals. |
| Inspect or correct storage | `sim.states` and `sim.channel_volumes` are indexed by link ID. [State corrections](../examples/assimilation.py) are possible between advances through `sim.replace_state` or the BMI setters. |
| Check conservation | `sim.water_balance` reports interval and cumulative errors in mm over the modeled area. Strict mode rejects an advance that exceeds the tolerance. |
| Exchange values with a driver | [`BmiHlm`](../README.md#drive-a-divide-through-bmi) reads the divide configuration. Grid 0 holds a scalar. Grid 1 follows `bmi.link_ids`. The outlet output is `land_surface_water__runoff_depth` in metres. |
