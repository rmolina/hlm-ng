# Regenerate Clear Creek inputs

To reproduce the example, use the [bundled archives](README.md). The optional
workflows below create new, unpacked cases for the **same week**. They
leave the original case and archives intact. Install [uv](https://docs.astral.sh/uv/)
and [prepare the inputs](../README.md#prepare-the-inputs) once. Continue
from the repository root in the same shell. Both workflows use the
unpacked case in `$work/july-2021`. For the spring case replace
`july-2021` with `march-2021` and `model252` with `model400` throughout.
The scripts select the period from the case realization. Use fresh output
directories for each rebuild. You can rebuild the inputs before
building PET or running the example.

## Weather from NOAA AORC

```bash
uv run --no-project "$example/data/rebuild_weather.py" "$work/july-2021" "$work/weather"
```

The script uses [NGIAB Data Preprocess 5.0.0](https://pypi.org/project/ngiab-data-preprocess/5.0.0/)
in its own Python 3.11 environment. Allow internet access for the first
installation and NOAA data, and local worker sockets for Dask. The script
uses the bundled `fabric.gpkg` to select a 15 × 55 cell subset of the
[2021 AORC grids](https://registry.opendata.aws/noaa-nws-aorc/). It skips
the national hydrofabric download.

- In `input/`, each NetCDF file contains one hour of gridded weather.
  The NOAA forcing engine interpolates precipitation to the mesh during
  the run. The example combines those values into one rate per hillslope.
- In `forcings.nc`, NGIAB's `create_forcings` computes area-weighted
  weather for each of the 34 divides. The PET module uses these series.
  NGIAB reverses the latitude axis for this aggregation. The hourly files
  retain AORC's original latitude order.

Both inputs cover 169 timestamps, including midnight at each end of the week. The network, mesh, PET configuration and initial
states come from the base case.

If you already have NGIAB's AORC grid cache covering the basin and week,
append `--raw /path/to/forcings/raw_gridded_data.nc` to the command to
skip the AORC download. A file of divide averages alone cannot recover
the spatial rainfall field.

To run with the regenerated weather after [building PET](../README.md#build-pet-and-run),
use a separate results directory.

```bash
"$example/model252/run.sh" "$work/weather" "$work/weather-results"
```

## Networks and rainfall mesh from Hydrography90m

> **We recommend skipping this download for the Clear Creek example.**
> The two Hydrography90m layers total **15.0 GB**. The script extracts
> about **6.4 MB** of streams and polygons around Clear Creek, then builds
> a **1.69 MB** watershed GeoPackage. The **0.74 MB** compressed
> [domain archive](README.md) already includes the resulting networks,
> forcing mesh and mapping. The [initial states](README.md#initial-states)
> are stored separately.

Download tile `h08v04` (100°W to 80°W, 25°N to 45°N) if you want to
repeat the spatial preprocessing and lack local copies of the layers.
Review the [source and noncommercial use terms](README.md#sources-and-changes)
before downloading.

Choose a persistent directory on a drive with enough space. The downloader
uses curl and GNU stat. Run it again to resume an interrupted download.
It checks the file sizes published by the [Hydrography90m server](https://hydrography.org/hydrography90m/hydrography90m_layers/#tile-map).

```bash
tiles=/path/to/large/drive/hydrography90m
"$example/data/fetch_h90m.sh" "$tiles"
segments="$tiles/order_vect_segment_h08v04.gpkg"
polygons="$tiles/sub_catchment_h08v04.gpkg"
```

If you already have the original EPSG:4326 stream and subcatchment layers
or regional subsets covering the entire basin, skip the download and set
`segments` and `polygons` to those files. Use the original `stream` and
`next_stream` attributes for links and `ID` for subcatchments.

```bash
uv sync --locked --all-packages --group geo
.venv/bin/python -m examples.clear-creek.data.rebuild_domain \
    "$work/july-2021" "$work/domain" --segments "$segments" --polygons "$polygons"
```

The script selects whole features in a window around Clear Creek and calls
the [watershed tools](../../../tools/README.md) with outlet `252475551`
and a 90 m channel buffer. It assigns 1,653 hillslopes to 34 divides,
reserves 434 links for t-route and builds the 38,242-triangle NOAA mesh.

The tile describes geometry and connectivity. The model-specific initial conditions come from the selected case. The script checks
the exported networks and the order of the restart IDs against the base
case before attaching those states. A mismatch stops the build. It reuses
the base hydrofabric, t-route restart, PET configurations and weather.

To regenerate **both** inputs, use `"$work/weather"` in place of
`"$work/july-2021"` in the domain command. After [building PET](../README.md#build-pet-and-run),
run the resulting case with

```bash
"$example/model252/run.sh" "$work/domain" "$work/domain-results"
```
