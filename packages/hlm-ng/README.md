# hlm-ng

Build a hillslope–link simulation in Python and expose it to NextGen
through the Basic Model Interface (BMI).

Implement the water balance of one hillslope with `HillslopeModel`.
Supply a single-outlet network to `Hlm` for channel routing and time
integration. Use `BmiHlm` to let a driver advance that network and
retrieve runoff depth at the outlet. The default BMI conversion preserves
the exported volume in NextGen. Set `"runoff_conversion": "preserve_depth"`
in the divide JSON to transfer the mean depth over the modeled hillslopes.
See [Choose the runoff conversion](https://github.com/rmolina/hlm-ng#choose-the-runoff-conversion).

The companion **hlm-models** package provides Models 252 and 400.
The [project guide](https://github.com/rmolina/hlm-ng#run-a-simulation)
shows how to run a simulation and define a new model.
The [Clear Creek examples](https://github.com/rmolina/hlm-ng/tree/main/examples/clear-creek)
include separate input data and NextGen configurations.

For standalone time series, `Hlm.advance_many` accepts forcing arrays
by field name and returns the outlet volume for each interval in m³.
See the [independent divides example](https://github.com/rmolina/hlm-ng/blob/main/examples/parallel.py)
for running separate networks concurrently.

Models with tagged water inputs can check conservation every interval.
Inspect `Hlm.water_balance` or `BmiHlm.water_balance` for the largest
residual and its interval. The [water accounting guide](https://github.com/rmolina/hlm-ng#check-water-conservation)
also explains how to enable NextGen's cumulative check through BMI.

The default solver combines C++ RK45 integration with Numba-compiled
Python equations. Set `HLM_NG_SOLVER=scipy` for the reference solver.
Building from source requires a C++17 compiler and CMake.

Requires Python 3.11 or later. Licensed under GPL-3.0-only.
