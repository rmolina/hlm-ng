# Clear Creek example inputs

The two archives supply 243 files for the same Model 252 run. Extract them
into one new directory with [unpack.sh](unpack.sh). It verifies both
archives against [SHA256SUMS](SHA256SUMS) before writing any inputs.

| Archive | Files | Contents |
| --- | ---: | --- |
| [domain.tar.xz](domain.tar.xz) | 73 | `fabric.gpkg`, 34 HLM networks with initial states in `hlm/`, the t-route restart in `channels.csv`, 34 PET configurations in `pet/`, `config.yml`, `mesh.nc` and `mapping.npz` |
| [forcings.tar.xz](forcings.tar.xz) | 170 | 169 hourly AORC grids in `input/` and one NetCDF file of divide weather in `forcings.nc` |

Both archives are specific to this week. The forcing files include the
extra land update at 00:00 UTC on 19 July. See the [run instructions](../README.md)
for the required environment and [expected discharge](../README.md#read-the-results).

## Initial states

The domain archive supplies the state of the basin at **00:00 UTC on
12 July 2021**, just before the first update of the example.

We ran Model 252 and t-route through 2019 and 2020 from dry and wet
initial conditions. We compared hourly storage and discharge to check
that the two runs had converged. We then started the 2021 simulation
from the dry run's saved states on 1 January.

To prepare the July restart, we replayed the first 4,608 hours of 2021
using the saved hillslope rainfall and divide PET. We checked each
divide's hourly runoff volume against the original run. Each
`hlm/cat-*.json` stores pond, topsoil and subsurface water depths and
channel volume for each hillslope–link pair. We took the flow and depth
of each of the 34 reaches from the t-route output at the same time and
saved them in `channels.csv`.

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
