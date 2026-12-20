# HLM for NextGen

This Python 3.11 workspace separates the reusable software from the Clear
Creek research runs. The packages currently build and import. The model
equations, solver and NextGen interface are still to come.

| Path | Purpose |
| --- | --- |
| [packages/hlm-ng](packages/hlm-ng/src/hlm_ng/) | Shared model interfaces, network traversal and numerical integration |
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

The first tests cover imports and typing metadata. Build products go to
`dist/` and stay outside version control.

## Implementation order

1. Design the model interface using [Model 252](packages/hlm-models/src/hlm_models/model252.py)
   and [Model 400](packages/hlm-models/src/hlm_models/model400.py) side by side.
2. Check the SciPy solver on one hillslope and a branching network. Compare
   Model 252 states, water balances and outlet volumes with the reference.
3. Benchmark acceleration while keeping one source for the equations.
4. Once the numerical core is tested, add the BMI adapter and the Clear
   Creek demonstration.
