# hlm-ng

Build a hillslope–link simulation in Python and expose it to NextGen
through the Basic Model Interface (BMI).

Implement the water balance of one hillslope with `HillslopeModel`.
Supply a single-outlet network to `Hlm` for channel routing and time
integration. Use `BmiHlm` to let a driver advance that network and
retrieve discharge or runoff depth at the outlet.

The companion **hlm-models** package provides Models 252 and 400.
The [project guide](https://github.com/rmolina/hlm-ng#run-a-simulation)
shows how to run a simulation and define a new model.
The [Clear Creek examples](https://github.com/rmolina/hlm-ng/tree/main/examples/clear-creek)
include separate input data and NextGen configurations.

Requires Python 3.11 or later. Licensed under GPL-3.0-only.
