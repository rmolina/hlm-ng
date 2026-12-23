# HLM for NextGen

**Development release.** We welcome [feedback and bug reports](https://github.com/rmolina/hlm-ng/issues)
on the hillslope interface, routing and integration with NextGen.

This Python 3.11 workspace separates the reusable software from the Clear
Creek research runs. A simulation advances Model 252 or Model 400 on a
single-outlet network to an externally requested time. It returns the
water volume exported over the interval and the final state of every
link. The [BMI adapter](packages/hlm-ng/src/hlm_ng/bmi.py) exposes a
single network per NextGen divide.

[Run either Clear Creek example with Docker](docker/README.md) using the
[published image](https://hub.docker.com/r/rdmolina/hlm-ng). The image
includes the NOAA forcing engine, patched PET and seven days of data.
Choose summer rainfall with Model 252 or spring snowmelt with Model 400.
Both start from warmed states and save [offline hydrographs and a map launcher](examples/clear-creek/README.md#read-the-results).

To try both models in a Python 3.11 environment, install
[hlm-models](https://pypi.org/project/hlm-models/). It also installs the
[hlm-ng framework](https://pypi.org/project/hlm-ng/). The Clear Creek
input files and NextGen runtime are separate from the Python packages.

```sh
python -m pip install "hlm-models==0.1.0.dev10"
```

The compiled wheel targets Linux x86-64. Building from source requires
a C++17 compiler. See [Run a simulation](#run-a-simulation) for a
single-link example.

| Path | Purpose |
| --- | --- |
| [packages/hlm-ng](packages/hlm-ng/src/hlm_ng/) | Shared model interface, geometry, units, networks, channel routing and time integration |
| [packages/hlm-models](packages/hlm-models/src/hlm_models/) | Model 252 and Model 400 formulations that use the framework |
| [tools](tools/README.md) | Optional GeoPackage preparation, network export and NOAA forcing meshes |
| [docker](docker/README.md) | Self-contained NGIAB image for the Clear Creek example |
| [tests](tests/) | Checks that run without NextGen or external study data |
| [examples/confluence.py](examples/confluence.py) | Eight-hour Model 252 simulation with a storm on one tributary |
| [examples/assimilation.py](examples/assimilation.py) | Correct one hillslope between BMI updates and track the water added and removed |
| [examples/parallel.py](examples/parallel.py) | Standalone forcing series on two independent divides |
| [examples/clear-creek](examples/clear-creek/README.md) | Two offline NGIAB cases with one shared network, live NOAA forcing and t-route |

`Model252` and `Model400` each define the water balance of one hillslope. Pass either class to `Hlm` to simulate a network. For BMI,
`BmiHlm252` and `BmiHlm400` bind those same equations to the shared `BmiHlm`
adapter. Model authors can install `hlm-ng` alone and supply their own
formulations in a separate package.

## Development

From this directory, use [uv](https://docs.astral.sh/uv/) to create the
environment, run strict type checks and tests, and build both distributions.
Building `hlm-ng` from source requires a C++17 compiler. The build backend
can install CMake and Ninja in its isolated environment.

```sh
uv sync --locked --all-packages
uv run --locked --all-packages mypy
uv run --locked --all-packages python -m unittest discover -s tests -v
uv build --all-packages
```

The tests cover imports, typing metadata, reference rates and local water
balances. Build products go to `dist/` and stay outside version control.
See the [release guide](RELEASING.md) for PyPI, Zenodo and Docker Hub.

## Run a simulation

Try the synthetic storm from the workspace root. The first line shows
the selected solver. To compare the same storm using SciPy, run the
second command.

```sh
uv run --locked --all-packages python examples/confluence.py
HLM_NG_SOLVER=scipy uv run --locked --all-packages python examples/confluence.py
```

For the smallest possible divide, use a single link and leave its channel
routing to the receiving model.

```python
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry, Hlm
from hlm_ng.network import Link, Network

geometry = Geometry(area_m2=200_000, length_m=320)
link = Link(id=1, downstream=None, geometry=geometry, bypass=True)
network = Network([link])
sim = Hlm(
    model=Model252,
    network=network,
    parameters=Parameters(),
    states=States(),
)
step = sim.advance(
    forcings=Forcings(precipitation=1e-6, potential_et=2e-7),
    duration=3600,
)
print(step.export_m3, step.mean_discharge_m3_s)
print(step.runoff_depth(area_m2=200_000))
print(sim.water_balance)
```

Supply one record per domain or a mapping keyed by every link ID for
parameters, initial states and forcings. Each call holds the supplied
rates constant for `duration` seconds. The default routing law is
`PowerLawRouting()`. A bypassed link still generates local runoff.

The outlet discharge is an interval mean. To match the default BMI output,
pass the hydrofabric divide area to `runoff_depth`. For the mean depth
over the modeled hillslopes, pass `network.area_m2` instead. See
[Choose the runoff conversion](#choose-the-runoff-conversion).

The simulation retains the last successful interval if any link fails.
To start a new run from a previous result, pass `states=step.states`
and `channel_volumes=step.channel_volumes` to the constructor with the
same link IDs. Elapsed time starts at zero for the new run. The caller
must resume the forcing series at the corresponding instant.

### Check water conservation

`Hlm` checks the water balance of one network at each forcing interval,
including every interval inside `advance_many`. Water can move between
hillslopes and channels without crossing the network boundary. Only the
outlet export enters the balance as discharge. The interval residual is

```text
external inputs − withdrawals − actual ET − outlet export − leakage − change in storage
```

The solver accounts for volumes in m³. It reports equivalent depths in mm
over the total modeled hillslope area. The choice of runoff conversion
affects only the depth sent to NextGen.

Set `water_balance` and `balance_tolerance_mm` in the `Hlm` constructor or
the divide's BMI JSON file. The default absolute tolerance is 1e-6 mm.

| Mode | Behavior |
| --- | --- |
| `"summary"` | Continue and count intervals above tolerance. Default for Models 252 and 400. |
| `"strict"` | Raise `WaterBalanceError` and reject the failed advance. A failed `advance_many` leaves the entire batch uncommitted. |
| `"off"` | Skip the balance checks. The snapshot is `None` and the NextGen mass variables are unavailable. |

`sim.water_balance` and `bmi.water_balance` provide immutable snapshots.
Use `residual_mm` for the last interval, `worst_residual_mm` and
`worst_interval` for the largest absolute error with its sign and one-based
interval number, and `violations` for the count above tolerance. Check
`cumulative_residual_mm` separately. Errors in successive intervals can
cancel. A restart begins a new balance with the supplied storage.

### Standalone forcing series

Call `sim.advance_many` for a series of equal intervals. Supply a mapping
from the model's forcing field names to arrays. Each field can have one
value per interval or one per interval and link. Columns follow the input
order of `network.links`. For example, continue the preceding simulation
with three hourly rates in m/s.

```python
volume = sim.advance_many(
    forcings={
        "precipitation": [1e-6, 0.0, 0.0],
        "potential_et": [1e-8, 1e-8, 1e-8],
    },
    duration=3600,
)
print(volume / 3600)  # Mean outlet discharge for each hour in m³/s
```

The return value is a one-dimensional array of interval exports in m³.
The simulation retains the final states, channel volumes, memory and time.
A failed call leaves the simulation at its starting point. Use shorter
calls to save intermediate checkpoints or `advance` to inspect each step.

The [parallel example](examples/parallel.py) assigns each independent
divide to a worker. Select the pool size to fit your CPU allocation.
Never advance the same simulation concurrently. NextGen already manages
its own BMI instances and uses the usual single-interval interface.

```sh
uv run --locked --all-packages python examples/parallel.py
```

### Time integration

Each link takes adaptive RK45 steps. Continuous interpolation supplies
cumulative upstream exports at the times needed by downstream links.
Land stores are nonnegative depths in metres. Channel volume is tracked
separately in cubic metres.

By default, C++ integrates the network and Numba compiles the Python
`equations` function once per model per process. All divides reuse it.
The optional `on_interval_start` hook runs in Python once per hillslope
per interval. Inspect `sim.solver` to see which backend was selected.

Model 252 passes arrays directly to the compiled solver. In a standalone
series it packs bounded blocks of intervals and releases the Python GIL
while solving each block. Models with an interval hook, including Model
400, call `advance` once per row so that memory updates at every boundary.
The SciPy backend also advances one interval at a time.

Model authors may opt into the array path for models without an interval
hook. Define a static `validate_arrays` method directly on the forcing
record, as in [Model 252](packages/hlm-models/src/hlm_models/model252.py).
It receives one keyword per forcing, must raise on invalid values and
must leave the arrays unchanged. It replaces constructing individual
records, so use it only if those constructors perform validation alone.
Other models continue to use their usual forcing constructors.

Set `HLM_NG_SOLVER` before constructing a simulation or initializing BMI.

| Value | Behavior |
| --- | --- |
| `auto` (default) | Try the compiled path for named tuple states and `PowerLawRouting`. Warn and explain the reason whenever SciPy is selected. |
| `numba` | Require the compiled path. Raise an error if unavailable. |
| `scipy` | Use the Python equations and SciPy RK45 for reference runs or debugging. |

If Numba rejects the equations, the warning includes the compiler's
diagnosis and, when available, the source file, line and expression.
Automatic mode remembers the failure for the other divides in this process.
Rerun with `HLM_NG_SOLVER=numba` to see the full traceback. Explicitly
selecting `scipy` suppresses the fallback warning.

An integration error stops the interval on either backend. The solver
never changes during a simulation.

### Define states for the compiled solver

Use a `NamedTuple` for water stores. For example, Model 252 declares
three depths in metres.

```python
from typing import NamedTuple
from hlm_ng.units import Depth

class States(NamedTuple):
    pond: Depth = 0.0
    topsoil: Depth = 0.0
    subsurface: Depth = 0.0

initial = States(topsoil=0.065)
wetter = initial._replace(pond=0.001)
```

Both `States` and the framework's `Rates` are immutable named tuples.
Use `tuple(initial)` for values in field order or `initial._asdict()` for
a mapping. Parameters, forcings and interval memory can remain frozen
dataclasses with validation in `__post_init__`.

Keep `equations` compatible with Numba's nopython mode. Read fields by
name, use numeric or Boolean inputs, and return
`Rates(derivatives=States(...), runoff=..., actual_et=...)`. The adapter
supplies named views of the validated parameters, forcings and geometry.
No C++ model registration is needed.

### Declare water exchanges in a new model

Tag prescribed external rates in the **forcing** record. Supply each as a
nonnegative magnitude in m/s. The tags describe the exchanges for the
independent balance check. The model equations still implement them.

```python
from dataclasses import dataclass
from typing import Annotated
from hlm_ng import Water
from hlm_ng.units import DepthRate

@dataclass(frozen=True)
class Forcings:
    precipitation: Annotated[DepthRate, Water.IN]
    withdrawal: Annotated[DepthRate, Water.OUT]
    potential_et: DepthRate
```

Leave PET untagged. Its realized loss comes from `Rates.actual_et`.
Use `Water.OUT` only for a prescribed withdrawal that actually leaves the
network. For a loss computed by the equations, such as drainage to an
unmodeled aquifer, subtract it from the relevant store and return its
rate through `Rates.leakage`. Count each loss once. The solver integrates
leakage independently and reports `step.leakage_m3`. Both supplied models
use the default zero leakage. Transfers to another modeled store stay
inside the network.

Checking defaults to `"summary"` when a forcing is tagged. Models without
tags default to `"off"` and must declare their exchanges before enabling
checks. For interval models, the check reads the original forcings before
the hook prepares the equation inputs.

## Drive a divide through BMI

Save the following as `divide.json`. The network lists the outlet first.
The two hillslopes cover 250,000 m² and the hydrofabric divide covers
260,000 m². By default, the adapter uses the divide area to report runoff depth.

```json
{
  "divide_id": "cat-1",
  "divide_area_m2": 260000,
  "runoff_conversion": "preserve_volume",
  "timestep_s": 3600,
  "network": {
    "links": [
      {"id": 30, "downstream": null, "area_m2": 50000, "length_m": 120, "bypass": true},
      {"id": 10, "downstream": 30, "area_m2": 200000, "length_m": 300}
    ]
  }
}
```

Run a single hour with rain on the tributary and uniform PET.

```python
import numpy as np
from hlm_models.model252 import BmiHlm252

bmi = BmiHlm252()
bmi.initialize("divide.json")
print(bmi.link_ids)  # (30, 10)
bmi.set_value("grid_rain_rate", np.array([0.0, 1e-6]))
bmi.set_value("water_potential_evaporation_flux", np.array([1e-8]))
bmi.update()
depth = bmi.get_value_ptr("land_surface_water__runoff_depth")[0]
print(depth, depth * 260000)  # runoff depth in m and exported volume in m³
bmi.finalize()
```

For NextGen, set the `bmi_python` module's `python_type` to
`hlm_models.model252.BmiHlm252`, `init_config` to a per-divide path such
as `./config/hlm/{{id}}.json` and `main_output_variable` to
`land_surface_water__runoff_depth`. Supply the following through the
realization's forcing provider or preceding BMI modules.

| BMI input | Default grid | Units |
| --- | --- | --- |
| `grid_rain_rate` | 1, one point per hillslope | m/s |
| `water_potential_evaporation_flux` | 0, one scalar per divide | m/s |
| `temperature` (Model 400 only) | 1 | °C |

All arrays are one-dimensional `float64` buffers. Supply every input before
the first update. The driver replaces the forcing values as time advances.
`update_until` holds them constant through whole timesteps and leaves the
last interval's runoff in the output buffer. Time starts at zero seconds.
Match `timestep_s` (default 3600) to the realization.

### Choose the runoff conversion

Set `runoff_conversion` in each divide's BMI JSON file. Always supply the
actual hydrofabric area in `divide_area_m2`. NextGen multiplies the reported
depth by that area to recover the volume sent to routing.

| Setting | Area used to compute depth | Volume supplied to NextGen for a 250 m³ export in the example above |
| --- | --- | ---: |
| `"preserve_volume"` (default when omitted) | Hydrofabric divide, 260,000 m² | 250 m³ |
| `"preserve_depth"` | All assigned hillslopes, 250,000 m² | 260 m³ |

Choose `"preserve_depth"` when the mean depth over the modeled hillslopes
represents the entire divide. This scales the exported volume by the ratio
of divide area to modeled area. Include the difference in a water budget
that spans the handoff to t-route. Both settings use the same hillslope
states, channel storage, bypass paths and local water balance. They agree
when the two areas match.

### Enable NextGen's cumulative check

When local accounting is active, NextGen can query four read-only scalars
directly through BMI. All four use grid 0 and mm over the modeled area.

| BMI name | Quantity |
| --- | --- |
| `ngen::mass_in` | Initial storage plus cumulative external inputs and water added by state corrections |
| `ngen::mass_out` | Cumulative outlet export, actual ET, prescribed withdrawals and water removed by state corrections |
| `ngen::mass_stored` | Current hillslope water, including snow, plus channel water. The frost index is excluded. |
| `ngen::mass_leaked` | Cumulative physical leakage reported by the model |

NextGen checks `mass_in − mass_out − mass_stored − mass_leaked` for
each HLM instance. The check ends at the local outlet, before t-route.
Add the following object inside the HLM module's `params` in the
realization. Leave `output_variables` and the runoff coupling unchanged.

```json
{
  "mass_balance": {
    "check": true,
    "frequency": 1,
    "tolerance": 1e-6,
    "fatal": true
  }
}
```

Both Clear Creek examples use this setting. NextGen stops if the cumulative
error exceeds the tolerance after an update. Set `fatal` to `false` to warn
and continue, or use `frequency: -1` to check only at the end. Remove this
block if local accounting is disabled. The local interval checks run
independently of NextGen's check frequency.

### Configure the network and initial conditions

- Use the order of `network.links` for every hillslope array. Supply optional
  `x` and `y` on every link to enable point coordinate queries. The driver
  and provider must agree on link order and the coordinate system.
- Set `forcing_grids` by model field name to change spatial resolution.
  For example, `"forcing_grids": {"potential_et": "hillslope"}` requires
  one PET rate per link. The other choice is `"divide"`.
- Set `parameters` for land coefficients and `routing` for the power law.
  Both apply across the divide. Model 252 has defaults. For
  `hlm_models.model400.BmiHlm400` supply the eight required coefficients. The frost threshold and snow density ratio have defaults. See [example parameters](examples/clear-creek/model400/parameters.json).
- Set `initial_states` to a shared record such as `{"pond": 0.002}`, or
  provide one row per link, in any order. For example, the following
  array initializes channel storage on the tributary only.

```json
[
  {"id": 10, "states": {"pond": 0.002}, "channel_m3": 0.4},
  {"id": 30, "states": {"topsoil": 0.03}}
]
```

For Model 400, a shared `initial_memory` record such as
`{"frost_index": 40.0}` sets the initial frost index in degree-days.
With shared states the index defaults to zero. For a restart, include
`memory` alongside `states` in **each** row, for example

```json
{"id": 10, "states": {"snow": 0.03}, "memory": {"frost_index": 45.0}, "channel_m3": 0.4}
```

Each of `network`, `parameters`, `routing`, `initial_memory` and `initial_states` accepts
inline JSON or a path to a JSON file relative to the configuration file.
Omitted stores in Models 252 and 400 start dry. The caller aligns the
initial conditions with the first forcing interval.

Before the first successful update, BMI clients can also set coefficients
and initial stores by field name, including `channel_volume` in m³. After
that, coefficients are fixed. The default output is the divide runoff depth.

### Correct a state between updates

Use a source checkout for this feature. The `0.1.0.dev10` wheels predate it.
Try the [standalone example](examples/assimilation.py) from the repository root.

```sh
uv run --locked --all-packages python examples/assimilation.py
```

Once `update()` returns, read the forecast and pass the **new state value**
to `set_value` or `set_value_at_indices`. The change is visible immediately
and supplies the next interval's initial state. The last runoff depth stays
unchanged. Use the setters for hillslope stores, channel volume and interval
memory such as the frost index. The state arrays are read-only after the
first update. In standalone Python, `Hlm.replace_state` accepts complete
records for selected links. State writes during integration raise an error.

The balance uses the net change in stored water across the network at each
model time. Moving water between stores cancels. Adding 10 mm on a hillslope
covering 80% of the modeled area adds 8 mm to `ngen::mass_in`. A net removal
increases `ngen::mass_out`. The Python snapshot tracks these contributions
separately as `assimilation_in_mm` and `assimilation_out_mm`. Physical leakage
and earlier integration errors stay unchanged. Edits at time zero set initial
storage. The frost index carries no water.

### Connect an analysis provider through BMI (experimental)

When NextGen drives the model, opt in by adding an `assimilation` entry
to the divide JSON. Each selected state becomes an extra BMI output.
A separate provider reads the forecast and supplies a distinct input on
the same grid. Choose one format per field.

```json
{"assimilation": {"topsoil": "increment", "pond": "analysis", "channel_volume": "factor"}}
```

| Provider output | How HLM obtains the new state | Send for no change |
| --- | --- | --- |
| `topsoil_increment` (m) | Add the signed increment | 0 |
| `pond_analysis` (m) | Replace the depth | Current depth |
| `channel_volume_factor` (dimensionless) | Multiply by a nonnegative factor | 1 |

The provider computes the correction from observations. HLM applies each
write once at the start of the next update, before the model's interval
hook. If the step fails, the pending correction remains available for retry.
NextGen supplies inputs every step, so the provider must send neutral values
between observations. Storage must stay finite and nonnegative, with zero
channel volume on bypassed links. Omit `assimilation` to keep the original
BMI inputs and outputs. See [Clear Creek state feedback](examples/clear-creek/README.md#experimental-state-feedback)
for a running NextGen example.

### Bind another formulation

Subclass `hlm_ng.bmi.BmiHlm[Parameters, States, Forcings]` and assign the
equation class to `model`. The adapter reads units from the model. Each
forcing defaults to its field name on the hillslope grid. Override individual
names and grids with the `inputs` mapping, as in
[Model 252](packages/hlm-models/src/hlm_models/model252.py).
The [one-store test](tests/test_model.py) shows the complete formulation
and its default BMI binding using only `hlm-ng`.

## Evaluate one hillslope

After syncing the workspace, run this example with `.venv/bin/python`.

```python
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry

rates = Model252.equations(
    states=States(pond=0.002, topsoil=0.065, subsurface=0.12),
    params=Parameters(),
    forcings=Forcings(precipitation=1e-6, potential_et=2e-7),
    geometry=Geometry(area_m2=200_000, length_m=320),
)
print(rates.runoff)  # 6.8085e-08 m/s, before channel routing
```

Each formulation defines its own `Parameters`, `States` and `Forcings` records
and implements `HillslopeModel.equations`. The caller supplies one set of values
per hillslope and can reuse a parameter or forcing record across a divide.

Store depths are in metres. Each derivative, runoff and actual
evapotranspiration are in metres per second. For both formulations the
derivatives sum to precipitation minus actual evapotranspiration and
runoff. Multiplying runoff by local hillslope area gives the lateral inflow
to the link in cubic metres per second.

| Formulation | Water stores | Forcings |
| --- | --- | --- |
| [Model 252](packages/hlm-models/src/hlm_models/model252.py) | Pond, topsoil, subsurface | Precipitation and PET |
| [Model 400](packages/hlm-models/src/hlm_models/model400.py) | Static, surface, gravitational, aquifer, snow | Precipitation, PET and air temperature |

Model 252 defaults follow the Clear Creek study. Model 400 requires
explicit parameters. Its [reference test](tests/test_model400.py) uses
synthetic inputs and the calculations in the
[ifc-hlm prototype](https://github.com/rmolina/ifc-hlm/blob/eaec439e28fe1deba8cef7a191a9b902e11face7/ifc_hlm/models/model400.py).
We express the prototype's one-minute limits in seconds. This timescale
applies to the flux equations independently of the integration step.

Model 400 treats 0 °C as an ordinary temperature. Below the configured
threshold precipitation accumulates as snow. At and above the threshold
precipitation is liquid and any melt is limited by available snow and
positive air temperature. The [spring example](examples/clear-creek/model400/README.md)
describes how the model estimates frozen ground.

### Add a discrete state to a hillslope model

Use `HillslopeModel[Parameters, States, Forcings]` when the equations use
the supplied forcings directly. For a process that updates once per forcing
interval, follow `Model400` and implement
`IntervalModel[Parameters, States, Forcings, Memory, EquationInputs]`.
Use frozen, unit-annotated dataclasses for parameters, inputs and memory
and a named tuple for the water stores. `Memory()` must supply a
valid default. Keep water depths in `States`. Discrete memory has its own
units and contributes nothing to water storage or its derivatives.

1. `on_interval_start(states, memory, params, forcings, geometry, duration)`
   returns the inputs for this interval and a candidate memory record for
   the next interval. The duration is in seconds. Use a pure function.
2. `equations(states, params, forcings, geometry)` takes the prepared
   `EquationInputs` in its `forcings` argument. RK45 can call it repeatedly
   with different water stores. The prepared inputs remain fixed.
3. `Hlm.advance` commits all hillslopes together on success. Use `memory=`
   at construction for a shared record or an ID-to-record mapping. Read
   `sim.memory` or `step.memory` to save the next restart.

The BMI adapter discovers the external forcing names from the hook.
Model 400 exposes `frost_index` as a hillslope array in `K d`, accessible
through `get_value_ptr`. The internal `frozen_ground` decision stays within
the model. Each hourly call from NextGen advances the index once.

## Route runoff through one link

Both formulations return a local runoff rate. The channel uses the
**local hillslope area** to convert that rate to lateral inflow. The HLM
power law uses the **total contributing area** of the link, including its
upstream hillslopes within the same domain. In a divide simulation this
area stops at the divide boundary.

```python
from hlm_ng import Geometry
from hlm_ng.routing import Channel, PowerLawRouting

channel = Channel(
    geometry=Geometry(area_m2=200_000, length_m=320),
    drainage_area_m2=1_400_000,
    routing=PowerLawRouting(v_0=0.33, lambda_1=0.2, lambda_2=-0.1),
)
flow = channel.rates(volume=850.0, runoff=5e-6, upstream=3.0)
print(flow.discharge)     # about 0.813 m³/s
print(flow.storage_rate)  # about 3.187 m³/s
```

Here 1 m³/s arrives from the hillslope and 3 m³/s from upstream.
Pass `rates.runoff` from the hillslope example in place of `5e-6` to
couple the two. A dry channel can fill from either source while its
discharge starts at zero.

The solver supplies the current water volume and advances time. Calling
`channel.discharge(volume)` evaluates only the storage law. For volume
`V` in m³, length `L` in metres and contributing area `A` in km², the
Clear Creek law gives

```text
Q = (v_0 * A**lambda_2 * V / L)**(1 / (1 - lambda_1))
```

The caller supplies both areas in m². `PowerLawRouting.prepare` converts
the contributing area to km² once per link.

### Supply another storage law

Implement `Routing.prepare` to return a function of positive channel
volume. The framework handles dry channels and the water balance. A
linear reservoir with a one-hour residence time can use the same channel
interface by passing `routing=LinearReservoir(3600.0)`.

```python
from dataclasses import dataclass
from hlm_ng import Geometry
from hlm_ng.routing import Outflow, Routing
from hlm_ng.units import Area, Duration

@dataclass(frozen=True)
class LinearReservoir(Routing):
    residence_time: Duration

    def prepare(self, geometry: Geometry, *, drainage_area_m2: Area) -> Outflow:
        if self.residence_time <= 0:
            raise ValueError("Residence time must be positive")
        return lambda volume: volume / self.residence_time
```

This interface covers laws where current storage determines discharge
for a fixed link. Use a bypass where another component handles routing.
Custom routing laws currently use the SciPy solver. Select
`HLM_NG_SOLVER=scipy` explicitly when running this example through `Hlm`.

## Build a local network

Create one [network](packages/hlm-ng/src/hlm_ng/network.py) per HLM
domain. In this example two tributaries join a link reserved for
t-route. All three hillslopes generate runoff. Only the tributaries
store water in HLM channels.

```python
from hlm_ng import Geometry
from hlm_ng.network import Link, LinkId, Network
from hlm_ng.routing import PowerLawRouting

tributary = Geometry(area_m2=200_000, length_m=320)
outlet = Geometry(area_m2=100_000, length_m=150)
network = Network(links=[
    Link(id=30, downstream=None, geometry=outlet, bypass=True),
    Link(id=10, downstream=30, geometry=tributary),
    Link(id=20, downstream=30, geometry=tributary),
])
channels = network.channels(PowerLawRouting())

print(tuple(network.links))           # (30, 10, 20) in input order
print(network.order)                  # (10, 20, 30) upstream first
print(network.upstream[30])           # (10, 20) immediate tributaries
print(network.area_m2)                # 500000

# Evaluate a single instant with the same runoff rate on every hillslope.
volumes: dict[LinkId, float] = {10: 320.0, 20: 640.0, 30: 0.0}  # m³
discharge: dict[LinkId, float] = {}
for key in network.order:
    inflow = sum(discharge[parent] for parent in network.upstream[key])
    flow = channels[key].rates(volumes[key], runoff=1e-6, upstream=inflow)
    discharge[key] = flow.discharge

print(discharge[network.outlet])  # m³/s
```

Use unique integer or string IDs. Set `downstream=None` explicitly on
the local outlet, including when the original stream continues into
another divide. The network rejects unknown downstream IDs, cycles,
duplicate IDs and multiple outlets. Keep the input order when matching
forcing rows to links. Use `network.order` to evaluate each tributary
before its downstream neighbor.

Once a path enters a bypass, it must remain bypassed to the outlet.
Each bypass adds its own hillslope runoff to upstream flows and holds
zero channel volume. For integrated quantities, use
`Bypass.export_volume(runoff_depth=..., upstream_volume=...)` with
local runoff depth in metres and upstream water volume in cubic metres
over the same interval. A single bypassed link represents a divide
with no internal channel routing.

## Inspect physical units

Call `units()` on a model class without constructing inputs or evaluating
its equations. The returned dictionary groups fields by their role.

```python
from hlm_models.model252 import Model252

units = Model252.units()
print(units["states"]["pond"])  # m
print(units["derivatives"]["pond"])  # m s-1
print(units["forcings"]["precipitation"])  # m s-1
print(units["parameters"]["k_3"])  # s-1
print(units["rates"]["runoff"])  # m s-1
print(units["geometry"]["area_m2"])  # m2
```

Model authors annotate record fields with aliases from
[`hlm_ng.units`](packages/hlm-ng/src/hlm_ng/units.py). For example,
`pond: Depth = 0.0` declares both the stored depth and the corresponding
derivative unit. The same field names appear in `States` and
`Rates.derivatives`. Use the appropriate group above when reading units.

To define a custom quantity, use Python's `Annotated` with one `Units`
annotation. For a state, include `per_second` to specify the derivative
unit explicitly. For example, `Annotated[float, Units("m3", per_second="m3 s-1")]`
describes a volume. Dimensionless values use `"1"`. Model 400 uses
`degC` for air temperature and `m s-1 K-1` for melt per degree of
temperature difference.

These annotations describe ordinary numerical values. They perform no
conversion or dimensional checks on arithmetic. The model reports its
internal units independently of any BMI variable names or grids.

## Citation and licensing

Use [CITATION.cff](CITATION.cff) to cite this software. The original code
in the packages, tools and examples is distributed under the
[GNU General Public License, version 3 only](LICENSE). The hillslope
formulations draw on [ifc-hlm](https://github.com/rmolina/ifc-hlm).

Third-party software and data retain their own terms. The
[Clear Creek data notices](examples/clear-creek/data/README.md#sources-and-changes)
also apply to data in the Docker image. In particular, Hydrography90m
derivatives are for noncommercial use. Neither Python distribution
includes the Clear Creek data.
