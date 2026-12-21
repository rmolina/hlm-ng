# Clear Creek · Model 252 · Summer rainfall

Run the 12–19 July 2021 week with [Docker menu option 1](../../../docker/README.md)
or the [host launcher](../README.md#run-from-the-archived-inputs).
Precipitation drives a three-store hillslope water balance with no snow
processes. HLM routes tributary flow within each divide and t-route
connects the 34 reaches. The [July restart](../data/README.md#initial-states)
was prepared from a continuous run.

See the [realization](realization.json), [parameters](parameters.json)
and [routing configuration](troute.yaml). An empty parameter object
uses the Model 252 defaults.

## Expected results

With the supplied initial states and weather, the pinned NGIAB image,
the [pinned NOAA engine](../noaa/README.md) and patched PET, expect these simulated
values over the 168 hourly intervals in `gages.csv`.

| Gage | Weekly mean (m³/s) | Peak (m³/s) | Peak time (UTC) |
| --- | ---: | ---: | --- |
| Oxford | 1.28831 | 13.78551 | 15 July 2021, 14:00 |
| Coralville | 1.99228 | 15.51306 | 15 July 2021, 18:00 |

Compare values at the precision shown. Repeated t-route runs with identical
inflows and restart files differed by up to 1.17 × 10⁻⁷ m³/s in our tests.
Both peak magnitudes and times agreed. If the peaks differ, check that `pet-mode.txt`
contains `patched` and that you used the unedited inputs.
See [how to inspect the hydrographs and map](../README.md#read-the-results).
