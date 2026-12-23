# hlm-models · Choosing and extending a hillslope model

With `hlm-models` you can run two hillslope–link models on the same
drainage network in Python or NextGen. If your application involves
snowmelt, the choice between them matters.

If you're writing your own model, the [developer notes](#developer-notes)
explain how both formulations use [`hlm-ng`](hlm-ng.md).

## Choosing a model

In the [framework example](hlm-ng.md#one-hour-on-two-hillslopes), 10 mm
of rain falls on the upstream hillslope in one hour. Suppose the same
amount of water falls at an air temperature of −10 °C.

[Model 252](../packages/hlm-models/src/hlm_models/model252.py) treats
all precipitation as rain. Water in the surface pond can drain into
the channel or infiltrate the topsoil. Percolation feeds a deeper store
that supplies baseflow. Air temperature plays no part in this calculation.

[Model 400](../packages/hlm-models/src/hlm_models/model400.py) uses air
temperature to distinguish rain from snow. With the Clear Creek parameters,
the cold hour adds 10 mm of snow water equivalent. When that snow melts,
the condition of the ground matters. On thawed ground, meltwater can
replenish soil storage and infiltrate. On frozen ground, it goes directly
to surface storage, where it can drain into the channel.

| | Model 252 | Model 400 |
| --- | --- | --- |
| Required inputs | Precipitation and potential evapotranspiration (PET) | Precipitation, PET and air temperature |
| Water stores | Pond, topsoil, subsurface | Static, surface, gravitational, aquifer, snow |
| Runoff to the channel | Surface runoff and baseflow | Surface runoff, interflow and baseflow |
| Python and BMI classes | `Model252`, `BmiHlm252` | `Model400`, `BmiHlm400` |
| Clear Creek example | [Summer rainfall](../examples/clear-creek/model252/README.md) | [Spring snowmelt](../examples/clear-creek/model400/README.md) |

### Where to find the original formulations

- **Model 252.** The [Asynch model list](https://asynch.readthedocs.io/en/latest/builtin_models.html)
  identifies Model 252 as the IFC top-layer model. If you're comparing
  state variables, Asynch includes channel discharge alongside the three
  hillslope stores. Here `Hlm` handles channel routing separately.
- **Model 400.** [Quintero and Velásquez (2022), Sections 2.2–2.3](https://doi.org/10.3390/w14172610)
  describe the HLM–TETIS stores and fluxes. Their formulation takes a
  frozen-ground flag as input. This implementation estimates it from air
  temperature, snow cover and a frost index.

## Developer notes

### What belongs in your equations

The [one-store example](hlm-ng.md#defining-your-hillslope-model) introduces
the three records you define for a new model. In Model 252, `Parameters`
contains eight coefficients, `States` holds three water depths and
`Forcings` supplies precipitation and PET. Your `equations` method returns
one derivative per store, runoff to the local channel and actual
evapotranspiration, all in m/s.

### Units and water balance

Your water balance should record the 10 mm when the snow falls.
Counting meltwater as another input would count the same water twice.
You identify external exchanges by tagging the relevant forcings.

Precipitation and PET have the same units, but PET describes demand.
Here's how you express that distinction in the forcing record.

```python
from dataclasses import dataclass
from typing import Annotated

from hlm_ng import Water
from hlm_ng.units import DepthRate

# Forcings can be a dataclass or a NamedTuple. These settings are optional.
# We freeze each record, use slots and require callers to name each input.
@dataclass(frozen=True, slots=True, kw_only=True)
class Forcings:
    precipitation: Annotated[DepthRate, Water.IN]
    potential_et: DepthRate
```

`DepthRate` gives BMI the units (m/s). `Model252.units()` shows the units
for every field. The balance check counts `Water.IN` as a prescribed input
and `Water.OUT` as a withdrawal. Both rates are nonnegative. Your equations
determine how they affect storage.

The balance check counts the actual loss through `Rates.actual_et`, so PET
stays untagged. If your model drains to an unmodeled aquifer, you can
report that loss through `Rates.leakage`. You can [enable or disable the
check](hlm-ng.md#choosing-a-water-balance-check) for each run without
changing the model.

### When your model needs an interval hook

Suppose you want to update a frost index once per hour. The solver may
evaluate your equations many times during that hour. Updating the index
inside `equations` would make it depend on how many steps the solver took.

Model 400 uses `IntervalModel.on_interval_start` for this calculation.
The hook runs once per hillslope at the start of each forcing interval.
It determines whether the ground is frozen and estimates the next frost
index using an hourly adaptation of [Follum et al. (2018), Eq. 10](https://doi.org/10.5194/hess-22-2669-2018).
Snow already on the ground insulates the soil from changes in air temperature.

You can test the hook in isolation. This example starts at the Clear Creek
threshold of 56 degree-days and reads the parameters from the repository root.

```python
import json
from pathlib import Path

from hlm_models.model400 import Forcings, Memory, Model400, Parameters, States
from hlm_ng import Geometry

path = Path("examples/clear-creek/model400/parameters.json")
params = Parameters(**json.loads(path.read_text()))
inputs, proposed = Model400.on_interval_start(
    states=States(snow=0.0),
    memory=Memory(frost_index=56.0),
    params=params,
    forcings=Forcings(precipitation=0.010 / 3600, potential_et=0.0, temperature=-10.0),
    geometry=Geometry(area_m2=80_000, length_m=250),
    duration=3600,
)
print(inputs.frozen_ground, round(proposed.frost_index, 3))
```

The result is `False 56.347`. Model 400 classifies the ground as frozen
only when the index exceeds 56. The `EquationInputs` record therefore
keeps the ground thawed for this hour. After a successful advance,
`Hlm` saves the proposed `Memory` record, so the next hour starts frozen.
The index contributes no water to storage. Model 400 declares its units
with `DegreeDays = Annotated[float, Units("K d")]`.

Because the hook supplies the frozen-ground flag, your [BMI adapter](hlm-ng.md#connecting-your-model-to-nextgen)
only needs to request one extra forcing for Model 400, air temperature.
