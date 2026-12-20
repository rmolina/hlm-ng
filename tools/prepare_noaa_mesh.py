"""Build an unstructured NOAA forcing target from a prepared GeoPackage."""

import argparse
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Any

import geopandas as gpd
import netCDF4 as nc
import numpy as np
import shapely
from numpy.typing import NDArray

from tools._spatial import indexed_layer


@dataclass(frozen=True)
class Mesh:
    nodes: NDArray[np.float64]
    connectivity: NDArray[np.int32]
    centers: NDArray[np.float64]
    owner: NDArray[np.int64]
    area: NDArray[np.float64]
    weights: NDArray[np.float64]


def triangulate(polygons: gpd.GeoSeries) -> Mesh:
    """Use geographic element centers and projected triangle areas in m²."""
    # Align vertices affected by round-trip projection noise before meshing.
    outlines = shapely.set_precision(polygons.to_crs(4326).to_numpy(), 1e-10)
    if shapely.is_empty(outlines).any():
        raise ValueError("Polygon collapsed at mesh precision")
    parts, parent = shapely.get_parts(outlines, return_index=True)
    triangles, part = shapely.get_parts(
        shapely.constrained_delaunay_triangles(parts), return_index=True
    )
    owner = parent[part]
    triangles = shapely.orient_polygons(triangles)
    projected = gpd.GeoSeries(triangles, crs=4326).to_crs(polygons.crs)
    scale = polygons.crs.axis_info[0].unit_conversion_factor ** 2
    area = projected.area.to_numpy() * scale
    totals = np.bincount(owner, weights=area, minlength=len(polygons))
    if (
        not np.isfinite(area).all()
        or (area <= 0).any()
        or (totals <= 0).any()
        or not np.allclose(totals, polygons.area.to_numpy() * scale, atol=0, rtol=1e-5)
    ):
        raise ValueError(
            "Triangles must cover each polygon with positive, finite areas"
        )
    vertices = shapely.get_coordinates(triangles).reshape(-1, 4, 2)[:, :3]
    nodes, indices = np.unique(vertices.reshape(-1, 2), axis=0, return_inverse=True)
    if len(nodes) > np.iinfo(np.int32).max or not np.isfinite(nodes).all():
        raise ValueError("Invalid node coordinates or too many nodes for ESMF")
    return Mesh(
        nodes=nodes,
        connectivity=(indices.reshape(-1, 3) + 1).astype(np.int32),
        centers=vertices.mean(axis=1),
        owner=owner,
        area=area,
        weights=area / totals[owner],
    )


def write_mesh(mesh: Mesh, path: Path) -> None:
    """Write ESMF v0.9 coordinates and one-based triangular connectivity."""
    with nc.Dataset(path, "w") as ds:
        ds.gridType = "unstructured"
        ds.version = "0.9"
        ds.createDimension("nodeCount", len(mesh.nodes))
        ds.createDimension("elementCount", len(mesh.owner))
        ds.createDimension("maxNodePElement", 3)
        ds.createDimension("coordDim", 2)
        for var, dim, data in [
            ("nodeCoords", "nodeCount", mesh.nodes),
            ("centerCoords", "elementCount", mesh.centers),
        ]:
            coord = ds.createVariable(var, "f8", (dim, "coordDim"))
            coord.units = "degrees"
            coord[:] = data
        ds.createVariable(
            "elementConn", "i4", ("elementCount", "maxNodePElement"), fill_value=-1
        )[:] = mesh.connectivity
        ds.createVariable("numElementConn", "i1", ("elementCount",))[:] = 3


def _ids(values: list[Any]) -> NDArray[Any]:
    if all(type(v) is int for v in values):
        return np.asarray(values, dtype=np.int64)
    if all(isinstance(v, str) and v.strip() for v in values):
        return np.asarray(values, dtype=str)
    raise ValueError("Expected consistently typed integer or text IDs")


def prepare(domain: Path, destination: Path, *, layer: str = "hillslopes") -> None:
    """Group by divide, then match the exported BMI link order within each divide."""
    if destination.exists():
        raise FileExistsError(destination)
    if layer not in ("hillslopes", "divides"):
        raise ValueError("Expected hillslopes or divides")
    key = "link_id" if layer == "hillslopes" else "divide_id"
    units = indexed_layer(
        gpd.read_file(domain, layer=layer, engine="pyogrio"), key, "Polygon"
    )
    units = units.reset_index().sort_values(
        ["divide_id", key] if key == "link_id" else ["divide_id"]
    )
    ids = _ids(units[key].tolist())
    divides = _ids(units["divide_id"].tolist())
    if divides.dtype.kind != "U":
        raise ValueError("Expected text divide IDs")
    model_area = units["area_m2"].to_numpy(dtype=np.float64)
    if not np.isfinite(model_area).all() or (model_area <= 0).any():
        raise ValueError("Expected positive model areas")
    mesh = triangulate(units.geometry)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp)
        write_mesh(mesh, work / "mesh.nc")
        np.savez(
            work / "mapping.npz",
            owner=mesh.owner,
            area=mesh.area,
            centers=mesh.centers,
            weight=mesh.weights,
            stream_id=ids,
            divide=divides,
            hill_area=model_area,
            layer=layer,
        )
        copyfile(Path(__file__).with_name("aorc.yml"), work / "config.yml")
        work.rename(destination)
    print(f"{len(ids)} {layer}, {len(mesh.nodes)} nodes, {len(mesh.owner)} triangles")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain", type=Path, help="Prepared GeoPackage")
    parser.add_argument(
        "output", type=Path, help="New folder for mesh, mapping and template"
    )
    parser.add_argument(
        "--layer", choices=("hillslopes", "divides"), default="hillslopes"
    )
    args = parser.parse_args()
    prepare(args.domain, args.output, layer=args.layer)


if __name__ == "__main__":
    main()
