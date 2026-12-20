# Regenerate Clear Creek inputs

For a first run, use the [two small archives](README.md). The optional
workflows below create new, unpacked cases for the **same week**. They
leave the original case and archives intact. Run from the repository root
with [uv](https://docs.astral.sh/uv/) installed.

```bash
example=./examples/clear-creek
work=$(mktemp -d /tmp/clear-creek.XXXXXXXX)
"$example/data/unpack.sh" "$work/base"
```

## Weather from NOAA AORC

```bash
uv run --no-project "$example/data/rebuild_weather.py" "$work/base" "$work/weather"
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

Both inputs cover 169 timestamps from 12 July through 19 July 2021 at
00:00 UTC, inclusive. The network, mesh, PET configuration and initial
states come from the base case.

If you already have NGIAB's AORC grid cache covering the basin and week,
append `--raw /path/to/forcings/raw_gridded_data.nc` to the command to
skip the AORC download. A file of divide averages alone cannot recover
the spatial rainfall field.

Use `"$work/weather"` as the data directory in the
[run instructions](../README.md), with a new results directory.
