# HLM for NextGen

This Python 3.11 workspace separates the reusable software from the Clear
Creek research runs. Model 252 and Model 400 evaluate the instantaneous
water balance of one hillslope. The routing module computes discharge
and the change in channel storage for one link. Network traversal,
time integration and the NextGen interface are planned.

| Path | Purpose |
| --- | --- |
| [packages/hlm-ng](packages/hlm-ng/src/hlm_ng/) | Shared model interface, geometry, units and channel routing |
| [packages/hlm-models](packages/hlm-models/src/hlm_models/) | Model 252 and Model 400 formulations that use the framework |
| [tests](tests/) | Checks that run without NextGen or external study data |
| [examples/clear-creek](examples/clear-creek/) | Plan for the later NGIAB demonstration |

The dependency runs from `hlm_models` to `hlm_ng`. A third-party author
should be able to install the framework alone and implement a model in a
separate package. Keep the existing research implementation independent
so it can serve as a numerical reference.

## Development

From this directory, use [uv](https://docs.astral.sh/uv/) to create the
environment, run strict type checks and tests, and build both distributions.

```sh
uv sync --locked --all-packages
uv run --locked --all-packages mypy
uv run --locked --all-packages python -m unittest discover -s tests -v
uv build --all-packages
```

The tests cover imports, typing metadata, reference rates and local water
balances. Build products go to `dist/` and stay outside version control.

## Evaluate one hillslope

After syncing the workspace, run this example with `.venv/bin/python`.

```python
from hlm_models.model252 import Forcings, Hlm252, Parameters, States
from hlm_ng import Geometry

rates = Hlm252.equations(
    states=States(pond=0.002, topsoil=0.065, subsurface=0.12),
    params=Parameters(),
    forcings=Forcings(precipitation=1e-6, potential_et=2e-7),
    geometry=Geometry(area_m2=200_000, length_m=320),
)
print(rates.runoff)  # 6.8085e-08 m/s, before channel routing
```

Each formulation defines its own `Parameters`, `States` and `Forcings` records
and implements `HlmModel.equations`. The caller supplies one set of values
per hillslope and can reuse a parameter or forcing record across a divide.
The [one-store example](tests/test_model.py) uses the framework alone.

Store depths are in metres. Each derivative, runoff and actual
evapotranspiration are in metres per second. For both formulations the
derivatives sum to precipitation minus actual evapotranspiration and
runoff. Multiplying runoff by local hillslope area gives the lateral inflow
to the link in cubic metres per second.

| Formulation | Water stores | Forcings |
| --- | --- | --- |
| [Model 252](packages/hlm-models/src/hlm_models/model252.py) | Pond, topsoil, subsurface | Precipitation and PET |
| [Model 400](packages/hlm-models/src/hlm_models/model400.py) | Static, surface, gravitational, aquifer, snow | Precipitation, PET, air temperature and a frozen-ground flag |

Model 252 defaults follow the Clear Creek study. Model 400 requires
explicit parameters. Its [reference test](tests/test_model400.py) uses
synthetic inputs and the calculations in the
[ifc-hlm prototype](https://github.com/rmolina/ifc-hlm/blob/eaec439e28fe1deba8cef7a191a9b902e11face7/ifc_hlm/models/model400.py).
We express the prototype's one-minute limits in seconds. This timescale
applies to the flux equations independently of the integration step.

Two temperature conventions need review before using measured forcings.
The prototype treats exactly 0 °C as a flag to skip snow processes, so
precipitation enters as liquid and existing snow stays in storage.
We retain that convention. We also bound melt from below at zero, which
changes the prototype when a negative temperature meets a negative melt
threshold.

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
for a fixed link. A reach that passes all inflow directly to t-route
requires a separate bypass in the network solver.

## Inspect physical units

Call `units()` on a model class without constructing inputs or evaluating
its equations. The returned dictionary groups fields by their role.

```python
from hlm_models.model252 import Hlm252

units = Hlm252.units()
print(units["states"]["pond"])  # m
print(units["derivatives"]["pond"])  # m s-1
print(units["forcings"]["precipitation"])  # m s-1
print(units["parameters"]["k_3"])  # s-1
print(units["rates"]["runoff"])  # m s-1
print(units["geometry"]["area_m2"])  # m2
```

Model authors annotate dataclass fields with aliases from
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

## Implementation order

1. Define the link network, contributing areas and routing bypasses.
2. Check the SciPy solver on one hillslope and a branching network. Compare
   Model 252 states, water balances and outlet volumes with the reference.
3. Benchmark acceleration while keeping one source for the equations.
4. Once the numerical core is tested, add the BMI adapter and the Clear
   Creek demonstration.
