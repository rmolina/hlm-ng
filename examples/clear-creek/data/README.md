# Clear Creek example inputs

[Unpack](unpack.sh) a shared domain and a pair of model-specific archives
into each new case directory. Follow the [run instructions](../README.md).
The script verifies all three archive checksums before extraction.
Together the five compressed archives occupy about 1.4 MB.

| Source | Contents |
| --- | --- |
| [Shared domain](domain.tar.xz) | Hydrofabric GeoPackage, 34 network configurations, 34 PET configurations, NOAA configuration, mesh and mapping |
| [Model 252](../model252/data/) | July initial conditions and AORC weather |
| [Model 400](../model400/data/) | March initial conditions and AORC weather |

Each `initial.tar.xz` contains 34 files of hillslope and channel states
in `hlm/states/` and a t-route restart in `channels.csv`. Each
`forcings.tar.xz` contains 169 hourly AORC grids in `input/` and
one NetCDF file of divide weather, `forcings.nc`. The last time is the
additional land update at 00:00 UTC on the final day. The unpacker
copies the selected model's parameters, realization and routing settings
from the same example directory.

## Initial states

The Model 252 restart describes the basin at 00:00 UTC on 12 July 2021.

We ran Model 252 and t-route through 2019 and 2020 from dry and wet
initial conditions. We compared hourly storage and discharge to check
that the two runs had converged. We then started the 2021 simulation
from the dry run's saved states on 1 January.

To prepare the July restart, we replayed the first 4,608 hours of 2021
using the saved hillslope rainfall and divide PET. We checked each
divide's hourly runoff volume against the original run. Each
`hlm/states/cat-*.json` stores pond, topsoil and subsurface water depths and
channel volume for each hillslope–link pair. We took the flow and depth
of each of the 34 reaches from the t-route output at the same time and
saved them in `channels.csv`.

### March initialization

For Model 400 we estimated snow and frost using hourly divide-mean AORC
precipitation and temperature from 1 October 2020 at 00:00 UTC through
2 March 2021 at 23:00 UTC. We began with zero snow and frost, applied
the [frost recurrence](../model400/README.md#how-the-snow-and-frost-calculations-work)
to the initial snowpack each hour and updated snow by adding snowfall
or subtracting degree-day melt limited by available snow. We assigned
each divide's estimates to all its hillslopes. Starting snow water
equivalent ranged from 23.86 to 37.07 mm, and frost index from 49.14 to
53.60 degree-days.

We set static storage to 99 mm and aquifer storage to 2 mm. Surface
and gravitational storage, link volumes and t-route flows and depths
started at zero. These illustrative conditions permit a short example.
A full hydrological warm-up is still needed for a research comparison.

The [optional preprocessing workflows](rebuild.md) reuse these states.
They are specific to the supplied networks, model configuration and start time.

## Sources and changes

- **Hydrofabric.** The Clear Creek subset in `fabric.gpkg` comes from
  [CIROH's Community Hydrofabric](https://ngiab.ciroh.org/training-NGIAB-101/instructor/community-hydrofabric.html),
  based on [Lynker-Spatial's NextGen Hydrofabric v2.2](https://noaa-owp.github.io/hydrofabric_v2.2/).
  The hydrofabric database is available under the
  [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
  See the [CIROH processing workflow](https://github.com/CIROH-UA/community_hf_patcher)
  and [Patel et al. (2025)](https://doi.org/10.1016/j.envsoft.2025.106666).
- **Hillslopes and links.** [Hydrography90m](https://hydrography.org/hydrography90m/hydrography90m_layers/)
  by G. Amatulli, J. R. Garcia Marquez, T. Sethi, J. Kiesel, A. Grigoropoulou,
  M. Üblacker, L. Shen and S. Domisch ([2022](https://doi.org/10.5194/essd-14-4525-2022))
  is licensed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
  The Hydrography90m-derived data in this example are for noncommercial use.
  We selected 1,653 whole subcatchments, assigned each to one divide, formed
  local link networks and triangulated the polygons for the forcing mesh.
  The mapping records element weights and hillslope IDs.
- **Weather.** [Analysis of Record for Calibration (AORC)](https://registry.opendata.aws/noaa-nws-aorc/)
  data provided by NOAA/NWS/OWP, Silver Spring, Maryland, USA.
  We subset the AORC grids in space and time, repacked hourly grids for
  the forcing engine and aggregated meteorological fields by divide for PET.
  These processed files are project inputs. NOAA does not endorse this example.
  See the [NOAA dataset notice](https://hydrology.nws.noaa.gov/pub/AORC/V1.1/AORC_license_disclaimer.pdf)
  and [Fall et al. (2023)](https://doi.org/10.1111/1752-1688.13143).

Keep these source notices with the data when sharing the example.
