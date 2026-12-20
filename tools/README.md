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

The tests create synthetic data in temporary directories. Keep source
tiles and generated files outside version control. The workspace ignores
`data/` and GeoPackages.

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
The tool validates both representations before exporting.

- `continuous.json` holds the complete network, including cross-divide
  connections. All links route water in HLM. In Python, use
  `Domain.read(path).continuous` from `tools.export_networks` to obtain
  the same `Network` directly.
- `nextgen/<divide_id>.json` is a [BMI configuration](../README.md#drive-a-divide-through-bmi).
  The local network stops at each divide boundary. The bypass flags reserve
  channels for t-route. Each configuration uses the hydrofabric area for
  runoff depth. Configure parameters, initial conditions and the clock as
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

For Clear Creek, set `h90` to the directory with the regional vector files,
`fabric` to the hydrofabric GeoPackage and `work` to a fresh output directory.

```sh
domain="$work/domain.gpkg"
output="$work/export"
.venv/bin/python -m tools.prepare_h90m \
    --segments "$h90/order_vect_segment_iowa.gpkg" \
    --polygons "$h90/sub_catchment_iowa.gpkg" \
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
