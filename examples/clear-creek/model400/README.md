# Clear Creek · Model 400 · Spring snowmelt

Run the 3–10 March 2021 week with [Docker menu option 2](../../../docker/README.md)
or the [host launcher](../README.md#run-from-the-archived-inputs).
The example demonstrates how a different hillslope formulation can use
the same networks, routing and BMI interface. We used illustrative
[parameters](parameters.json) without calibration or sensitivity analysis.

The [realization](realization.json) adds hillslope air temperature to
the precipitation and divide PET inputs. The NOAA engine provides both
fields on the same mesh. The weather client converts kelvin to °C.
`temperature.npy` and `rain.npy` use the same columns, in the order of
`stream_id` in `mapping.npz`. Each row describes an hour beginning at
the corresponding UTC timestamp. The final row is the extra land update.

## How the snow and frost calculations work

Precipitation accumulates as snow below 1 °C. At warmer temperatures
the model can release stored water at 3 mm per positive degree-day,
limited by the snow available. Air temperature at exactly 0 °C follows
the same threshold rule as any other input.

The [interval hook](../../../packages/hlm-models/src/hlm_models/model400.py)
uses the frost index at the start of the hour. Above 56 degree-days,
liquid input bypasses static storage and infiltration. For an interval
of length Δt in days, the proposed next index is

```text
snow_cm = 100 × snow_water_equivalent_m / 0.45
k       = 0.08 cm⁻¹ below 0 °C, otherwise 0.5 cm⁻¹
F_next  = clip(F + Δt × (−0.03 F − T × exp(−0.4 k snow_cm)), 0, 57)
```

This hourly adaptation of the daily balance in
[Follum et al. (2018), Eq. 10](https://doi.org/10.5194/hess-22-2669-2018)
uses the temperature-dependent snow insulation option described in
[CWatM](https://github.com/iiasa/CWatM/blob/fc35ef67f306b31b8bac2178f5ce8c60384bbf7a/cwatm/hydrological_modules/snow_frost.py#L846-L867)
and the upper limit in [LISFLOOD](https://github.com/ec-jrc/lisflood-code/blob/f3a5a5153ed189eb4e8b856e893ef101ffd1c1ae/src/lisflood/hydrological_modules/frost.py#L64-L78).
The index is an empirical proxy for frozen ground. Its parameters
have not been evaluated for Clear Creek.

## Initial conditions

The [March restart](../data/README.md#march-initialization) includes
warmed water stores, frost memory and channel states at both routing
scales. The week continues a simulation that began on 1 January 2019.
The first hour starts at 00:00 UTC on 3 March 2021.

## Expected results

The supplied weather has zero precipitation during the 168 routed
intervals. Rising temperatures release water stored earlier as snow.
The frost index evolves throughout the week and stays below 56 degree-days
on every hillslope. This case demonstrates snowmelt. The
[freeze and thaw tests](../../../tests/test_model400.py) exercise the
frozen-ground branch separately.

With the archived data, default example parameters and patched PET,
look for the following simulated values in `gages.csv`. Times are
UTC interval ends.

| Gage | Weekly mean (m³/s) | Peak (m³/s) | Peak time (UTC) |
| --- | ---: | ---: | --- |
| Oxford | 3.23312 | 3.72204 | 7 March 2021, 11:00 |
| Coralville | 6.42780 | 7.42658 | 7 March 2021, 12:00 |

These values check the simulation against the corresponding week of
the continuous run. Assessing predictive skill would require observations.
See [how to inspect the hydrographs and map](../README.md#read-the-results).
