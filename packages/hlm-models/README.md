# hlm-models

Two hillslope water balances for the **hlm-ng** framework, adapted from
[ifc-hlm](https://github.com/rmolina/ifc-hlm).

- `hlm_models.model252` uses precipitation and potential evapotranspiration
  to simulate pond, topsoil and subsurface water stores.
- `hlm_models.model400` also uses air temperature to account for snow
  accumulation, melt and frozen ground.

Use `Model252` or `Model400` with `hlm_ng.Hlm` in Python, or
`BmiHlm252` or `BmiHlm400` with a Basic Model Interface driver.
The package depends on **hlm-ng** for channel routing and time integration.
Both models use named tuples for `States` and the returned `Rates`.
Use `states._replace(...)` to change a copy of a state. Parameters and
forcings remain frozen dataclasses.

See the [Python example](https://github.com/rmolina/hlm-ng#run-a-simulation)
or the [Clear Creek simulations](https://github.com/rmolina/hlm-ng/tree/main/examples/clear-creek)
for NextGen configurations and separately licensed data.

Requires Python 3.11 or later. Licensed under GPL-3.0-only.
