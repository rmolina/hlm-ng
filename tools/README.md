# Prepare a watershed

The tools turn a single watershed into a continuous HLM network and a set
of independent NextGen divides. Use an existing discretization or build one
from Hydrography90m. The geospatial dependencies stay in the workspace's
optional `geo` group. Run these commands from the workspace root.

```sh
uv sync --locked --all-packages --group geo
.venv/bin/python -m unittest discover -s tools/tests
.venv/bin/mypy --explicit-package-bases tools
```

The tests create synthetic data in temporary directories. The workspace
ignores the top-level `data/` directory and GeoPackages. The
[Clear Creek example](../examples/clear-creek/README.md) includes its own
shared domain archive and two sets of weather and states. Run either case
without using these tools or downloading source tiles.

## Start with a prepared GeoPackage

Use three layers in a common projected coordinate system. Each hillslope
has exactly one link, and each pair belongs to one divide. Polygon and line
layers accept multipart features.

| Layer | Geometry | Required fields |
| --- | --- | --- |
| `hillslopes` | Polygon | `link_id`, `divide_id`, `area_m2` |
| `links` | LineString | `link_id`, `downstream_id`, `length_m`, `bypass` |
| `divides` | Polygon | `divide_id`, `area_m2`, `outlet_id` |

Use consistent integer or text link IDs. Use text divide IDs suitable for
filenames, such as `cat-101`. Set `downstream_id` to NULL only at the
watershed outlet. Retain all links between divides. Each `outlet_id`
identifies the last link of its divide. Use a Boolean or 0/1 for `bypass`.
A bypass must continue to the local outlet. The exporter uses the supplied
areas and lengths, so update those attributes when editing geometry.

```sh
.venv/bin/python -m tools.export_networks "$domain" "$output"
```

Set `domain` to the GeoPackage path and `output` to a **new** directory.
In Python, `NgHlmDomains.read(path)` from `tools.export_networks` builds
and validates both representations before export.

- `continuous.json` holds the complete network, including cross-divide
  connections. All links route water in HLM. Use `.continuous` to get
  this `Network` in Python.
- `nextgen/<divide_id>.json` is a [BMI configuration](../README.md#drive-a-divide-through-bmi).
  The local network stops at each divide boundary. The bypass flags reserve
  channels for t-route. The default conversion preserves the exported
  volume. To transfer mean depth over the modeled hillslopes, set
  [`runoff_conversion`](../README.md#choose-the-runoff-conversion) to
  `"preserve_depth"` in the exported JSON. Use `.local[divide_id]` to get
  this `Network` in Python.
  Configure parameters, initial conditions and the clock as
  needed. Weather data and the NextGen realization are supplied separately.

Both exports sort links by ID and include hillslope centroid coordinates
in the GeoPackage CRS. Match forcing vectors to `bmi.link_ids`. A standalone
run computes contributing areas over the full tree. NextGen runs compute
them within each divide.

## Build the GeoPackage from Hydrography90m

For the contiguous US, supply the original three-arcsecond EPSG:4326
subcatchment polygons (`ID`) and stream segments (`stream`, `next_stream`)
as separate single-layer vector files covering the upstream basin.
The hydrofabric subset must supply one `divides` feature with `areasqkm`
and one `flowpaths` feature per `divide_id`. The outlet is the Hydrography90m
stream ID selected for the watershed.

For Clear Creek, [prepare the bundled inputs](../examples/clear-creek/README.md#prepare-the-inputs)
and set `segments` and `polygons` to your regional vector files. The
[rebuild guide](../examples/clear-creek/data/rebuild.md#networks-and-rainfall-mesh-from-hydrography90m)
covers the optional source download and how to reuse the July restart.
The commands here produce a GeoPackage and networks without initial states.

```sh
domain="$work/domain.gpkg"
output="$work/export"
fabric="$work/july-2021/fabric.gpkg"
.venv/bin/python -m tools.prepare_h90m \
    --segments "$segments" --polygons "$polygons" \
    --fabric "$fabric" --outlet 252475551 --buffer-m 90 "$domain"
.venv/bin/python -m tools.export_networks "$domain" "$output"
```

The tool traces upstream IDs, reads the selected geometries, repairs rings
and aligns shared vertices before projection to EPSG:5070. It checks for
a connected footprint without holes or overlaps. Each divide needs a
distinct anchor, selected using upstream overlap area. Given those anchors,
the assignment maximizes total overlap while keeping whole hillslopes
connected within their divide. The tool records the overlap in
`hillslopes.overlap_m2` and the original downstream ID in `links.next_stream`.

The channel buffer in metres helps select the continuous path to each
outlet that best follows the hydrofabric flowpath. Inspect the resulting
bypasses in GIS. For the Clear Creek study subset, expect 1,653 units,
34 local outlets and 434 bypassed links. The assignment uses arrays sized
by the number of selected hillslopes times the number of divides. Prepare
one watershed at a time.

## Prepare the NOAA forcing mesh

Use the same GeoPackage for hillslope forcing and a separate divide-scale
comparison. Each command creates a new directory. No weather files or
running BMI components are needed for this step.

```sh
.venv/bin/python -m tools.prepare_noaa_mesh "$domain" "$work/forcing/hillslopes"
.venv/bin/python -m tools.prepare_noaa_mesh "$domain" "$work/forcing/divides" --layer divides
```

The tool triangulates each polygon in geographic coordinates, respecting
holes and grouping multipart features by their original ID. Each triangle
is a sample of the weather field. The number of HLM units stays unchanged.
The tool measures area in the input layer's projected CRS and converts
it to m². Use an appropriate equal-area projection such as EPSG:5070 for
Clear Creek.

| Output | Contents |
| --- | --- |
| `mesh.nc` | ESMF unstructured mesh with longitude and latitude in degrees, triangle centers and one-based node connectivity |
| `mapping.npz` | Element ownership, centers, areas, normalized weights, model areas and IDs |
| `config.yml` | Hourly AORC bilinear template tested with NOAA NextGen Forcings Engine revision `5c17ceb` |

Run the separately installed NOAA engine from the mesh directory. Create
`scratch/` and provide hourly AORC files in the engine's expected format in
`input/`, or change the paths in the template. Set `RefcstBDateProc` to
one hour before the first input in UTC. For example, use `"202005312300"`
for the first update at 00 UTC on 1 June 2020. Adjust
`ForecastInputHorizons` in minutes for the run length. Use separate
scratch directories for different meshes.

### Map NOAA rainfall to a divide

The following example assumes `engine` is an initialized forcing BMI
after an hourly update, and `bmi` is one initialized HLM divide. Load the
mapping and check the spatial order once. Repeat the final reduction for
each new weather field, then select the corresponding rows for each divide.

```python
import numpy as np

with np.load("mapping.npz", allow_pickle=False) as data:
    owner, weight = data["owner"], data["weight"]
    centers = data["centers"]
    rows = data["divide"] == bmi.divide_id
    np.testing.assert_array_equal(data["stream_id"][rows], bmi.link_ids)

name = "RAINRATE_ELEMENT"
grid = engine.get_var_grid(name)
n = engine.get_grid_size(grid)
xy = np.column_stack([engine.get_grid_x(grid, np.empty(n)),
                      engine.get_grid_y(grid, np.empty(n))])
np.testing.assert_allclose(xy, centers, rtol=0, atol=1e-8)
if engine.get_var_units(name) != "mm/s":
    raise ValueError("Expected rainfall in mm/s")

rain = engine.get_value(name, np.empty(n))
if not np.isfinite(rain).all() or (rain < 0).any():
    raise ValueError("Invalid rainfall")
rates = np.bincount(owner, weights=weight * rain / 1000)
bmi.set_value("grid_rain_rate", rates[rows])
```

Each zero-based `owner` indexes a row of `stream_id`, `divide` and
`hill_area`. Rows are sorted by divide ID and then by link ID, matching
the per-divide network exports. For a continuous network, align the rates
by link ID before use. For `--layer divides`, both ID arrays hold divide
IDs. Select the single rate by divide ID and configure precipitation on
the scalar grid.

The weight of a triangle is its `area` divided by the sum of triangle
areas for that owner. The supplied model area in `hill_area` is retained
separately. Bilinear sampling followed by area averaging can give a
different rainfall volume than direct raster-cell overlap.
