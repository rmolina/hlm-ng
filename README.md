# HLM for NextGen

This Python 3.11 workspace separates the reusable software from the Clear
Creek research runs. Model 252 and Model 400 currently evaluate the
instantaneous water balance of one hillslope. Time integration, channel
routing and the NextGen interface are planned.

| Path | Purpose |
| --- | --- |
| [packages/hlm-ng](packages/hlm-ng/src/hlm_ng/) | Shared model interface, hillslope geometry and output rates |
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

## Implementation order

1. Review the shared interface against both formulations.
2. Check the SciPy solver on one hillslope and a branching network. Compare
   Model 252 states, water balances and outlet volumes with the reference.
3. Benchmark acceleration while keeping one source for the equations.
4. Once the numerical core is tested, add the BMI adapter and the Clear
   Creek demonstration.
