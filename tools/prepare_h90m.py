"""Assign whole Hydrography90m units to a NextGen hydrofabric in the contiguous US."""

import argparse
from collections.abc import Iterator
from graphlib import TopologicalSorter
from pathlib import Path
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import pyogrio
import shapely
from numpy.typing import ArrayLike, NDArray

from tools.export_networks import NgHlmDomains


def upstream_ids(stream: ArrayLike, downstream: ArrayLike, outlet: int) -> list[int]:
    """Index the two integer attribute columns without loading regional geometry."""
    ids = np.asarray(stream)
    targets = np.asarray(downstream)
    if (
        ids.ndim != 1
        or ids.shape != targets.shape
        or ids.dtype.kind not in "iu"
        or targets.dtype.kind not in "iu"
        or outlet not in ids
        or len(np.unique(ids)) != len(ids)
    ):
        raise ValueError(
            "Expected unique integer stream IDs including the outlet and integer downstream IDs"
        )
    order = targets.argsort()
    sorted_targets = targets[order]
    stack = [outlet]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current in seen:
            raise ValueError("Cycle in upstream tree")
        seen.add(current)
        start = sorted_targets.searchsorted(current)
        end = sorted_targets.searchsorted(current, side="right")
        stack.extend(ids[order[start:end]].tolist())
    return sorted(seen)


def select(
    path: Path, key: str, ids: list[int], columns: list[str], index: gpd.GeoDataFrame
) -> gpd.GeoDataFrame:
    """Read only the selected geometries, in a reproducible stream ID order."""
    if not index[key].is_unique:
        raise ValueError(f"Duplicate {key} in {path}")
    fids = index.index[index[key].isin(ids)].tolist()
    if len(fids) != len(ids):
        raise ValueError(f"Missing upstream features in {path}")
    data = (
        gpd.read_file(path, engine="pyogrio", fids=fids, columns=[key, *columns])
        .set_index(key)
        .sort_index()
    )
    if data.index.tolist() != ids:
        raise ValueError(f"Unexpected feature selection in {path}")
    return data.rename_axis("link_id")


def check_coverage(geometry: gpd.GeoSeries) -> None:
    """Check that the selected upstream tree tiles a single hole-free basin."""
    if not geometry.is_valid.all() or not geometry.is_valid_coverage():
        raise ValueError("Invalid or overlapping H90 polygons or mismatched edges")
    basin = geometry.union_all(method="coverage")
    if basin.geom_type != "Polygon" or basin.interiors:
        raise ValueError(
            "Disconnected H90 footprint or interior gaps in the selected tree"
        )


def repair_hillslopes(raw: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Recover whole polygons from the original three-arcsecond H90 rings."""
    if raw.crs.to_epsg() != 4326:
        raise ValueError("Expected original geographic H90 polygons")
    # Some rings tagged as holes actually lie outside the shell. Use their
    # linework to recover the components under the same original ID.
    repaired = raw.geometry.make_valid(method="linework")
    if not repaired.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise ValueError("Expected polygonal H90 hillslopes")
    # Supply identical vertices on both sides of every shared edge before
    # projection. Otherwise long edges and short edges project to different
    # chords. Remove floating point noise only on verified grid coordinates.
    cells_per_degree = 1200
    dense = repaired.segmentize(1.000001 / cells_per_degree)
    coords = shapely.get_coordinates(dense.array) * cells_per_degree
    if not np.allclose(coords, np.rint(coords), rtol=0, atol=1e-7):
        raise ValueError("Unexpected vertices off the H90 three-arcsecond grid")
    geometry = shapely.set_coordinates(
        dense.array.copy(), np.rint(coords) / cells_per_degree
    )
    parts = raw.set_geometry(geometry).to_crs(5070)
    check_coverage(parts.geometry)
    return parts


def connected_owners(
    overlap: ArrayLike, targets: ArrayLike
) -> tuple[NDArray[np.int64], list[int], NDArray[np.bool_]]:
    """Maximize assigned overlap on a rooted tree given one fixed anchor per divide.

    Rows are whole hillslopes, columns are divides. downstream contains row
    indices, with -1 at the basin outlet. Return one column index per row.
    """
    weights = np.asarray(overlap, dtype=float)
    downstream = np.asarray(targets, dtype=np.int64)
    n, m = weights.shape
    if (
        not n
        or not m
        or downstream.shape != (n,)
        or (downstream < -1).any()
        or (downstream >= n).any()
        or not np.isfinite(weights).all()
        or (weights < 0).any()
    ):
        raise ValueError("Invalid overlap weights or downstream indices")
    children: list[list[int]] = [[] for _ in range(n)]
    for i, j in enumerate(downstream):
        if j != -1:
            children[j].append(i)
    order = list(TopologicalSorter(dict(enumerate(children))).static_order())
    if len(order) != n or np.count_nonzero(downstream == -1) != 1:
        raise ValueError("Expected one H90 outlet")
    root = order[-1]
    # Tree median for each divide, weighted by its overlap with each polygon.
    totals = weights.copy()
    for i in order[:-1]:
        totals[downstream[i]] += totals[i]
    anchors = np.take(order, np.argmax(totals[order] >= totals[root] / 2, axis=0))
    if np.any(totals[root] <= 0) or len(set(anchors)) != m:
        raise ValueError(
            "Each divide needs a distinct anchor with positive basin overlap"
        )

    # score[i,j] is the best subtree score if node i belongs to divide j.
    # A branch may split off only if it contains its new owner's anchor
    # and the existing owner's anchor stays on the other side of the cut.
    score = weights.copy()
    contains = np.zeros_like(weights, dtype=bool)
    labels = np.arange(m)
    contains[anchors, labels] = True
    score[anchors] = -np.inf
    score[anchors, labels] = weights[anchors, labels]
    choice = np.empty((n, m), dtype=int)
    for i in order:
        for c in children[i]:
            contains[i] |= contains[c]
            choice[c] = labels
            if contains[c].any():
                best = np.argmax(np.where(contains[c], score[c], -np.inf))
                cut = ~contains[c] & (score[c, best] > score[c])
                choice[c, cut] = best
            score[i] += score[c, choice[c]]

    owner = np.empty(n, dtype=np.int64)
    owner[root] = np.argmax(score[root])
    for i in reversed(order[:-1]):
        owner[i] = choice[i, owner[downstream[i]]]
    exits = (downstream == -1) | (owner != owner[downstream])
    if not np.array_equal(np.sort(owner[exits]), labels):
        raise ValueError("Each divide must be connected with exactly one local outlet")
    return owner, order, exits


def channel_path(
    lines: gpd.GeoSeries,
    flowpath: shapely.Geometry,
    downstream: dict[int, int],
    order: list[int],
    radius: float,
) -> Iterator[int]:
    """Reserve the continuous outlet path best matching the t-route reach."""
    near = lines.intersection(flowpath.buffer(radius)).length
    score = (2 * near - lines.length).to_dict()
    for i in reversed(order):
        if downstream[i] in score:
            score[i] += score[downstream[i]]
    i = max(score, key=score.__getitem__)
    while i in score:
        yield i
        i = downstream[i]


def prepare(
    segments: Path,
    polygons: Path,
    fabric: Path,
    outlet: int,
    buffer_m: float,
    destination: Path,
) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    if not np.isfinite(buffer_m) or buffer_m <= 0:
        raise ValueError("Expected a positive channel buffer in metres")
    edges = pyogrio.read_dataframe(
        segments,
        columns=["stream", "next_stream"],
        read_geometry=False,
        fid_as_index=True,
    )
    ids = upstream_ids(edges["stream"], edges["next_stream"], outlet)
    lines = select(segments, "stream", ids, ["next_stream"], edges).to_crs(5070)
    polygon_ids = pyogrio.read_dataframe(
        polygons, columns=["ID"], read_geometry=False, fid_as_index=True
    )
    hills = repair_hillslopes(select(polygons, "ID", ids, [], polygon_ids))
    divides, paths = [
        gpd.read_file(fabric, layer=name, engine="pyogrio")
        .set_index("divide_id")
        .sort_index()
        .to_crs(5070)
        for name in ("divides", "flowpaths")
    ]
    if not divides.index.is_unique or not divides.index.equals(paths.index):
        raise ValueError("Expected one flowpath per divide")
    if (
        paths.geometry.is_empty.any()
        or not paths.is_valid.all()
        or not paths.geom_type.isin(["LineString", "MultiLineString"]).all()
    ):
        raise ValueError("Invalid hydrofabric flowpath geometry")
    i, j = divides.sindex.query(hills.geometry, predicate="intersects")
    overlap = np.zeros((len(ids), len(divides)))
    overlap[i, j] = shapely.area(
        shapely.intersection(hills.geometry.array[i], divides.geometry.array[j])
    )
    downstream = lines.index.get_indexer(lines.next_stream)
    owners, order, exits = connected_owners(overlap, downstream)
    hills["divide_id"] = divides.index[owners]
    hills["area_m2"] = hills.area
    hills["overlap_m2"] = overlap[np.arange(len(hills)), owners]
    lines["length_m"] = lines.length
    lines["bypass"] = False
    # Keep next_stream for provenance, including the first segment outside the basin.
    lines["downstream_id"] = lines.next_stream.astype("Int64")
    lines.loc[outlet, "downstream_id"] = None
    divides["area_m2"] = divides.areasqkm * 1e6
    divides["outlet_id"] = 0
    targets = lines.next_stream.to_dict()
    for index, name in enumerate(divides.index):
        local_order = [ids[k] for k in order if owners[k] == index]
        reserved = list(
            channel_path(
                lines.loc[local_order].geometry,
                paths.at[name, "geometry"],
                targets,
                local_order,
                buffer_m,
            )
        )
        lines.loc[reserved, "bypass"] = True
        (exit_id,) = lines.index[(owners == index) & exits]
        divides.at[name, "outlet_id"] = exit_id
    layers = {
        "hillslopes": hills.reset_index(),
        "links": lines.reset_index(),
        "divides": divides[["area_m2", "outlet_id", "geometry"]].reset_index(),
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "domain.gpkg"
        for name, layer in layers.items():
            layer.to_file(
                path, layer=name, driver="GPKG", engine="pyogrio", index=False
            )
        domain = NgHlmDomains.read(path)
        check_coverage(gpd.read_file(path, layer="hillslopes").geometry)
        path.rename(destination)
    print(
        f"{len(ids)} links in {len(domain.local)} divides, "
        f"{lines.bypass.sum()} bypasses, {hills.overlap_m2.sum() / hills.area_m2.sum():.2%} inside owner"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--polygons", type=Path, required=True)
    parser.add_argument("--fabric", type=Path, required=True)
    parser.add_argument("--outlet", type=int, required=True)
    parser.add_argument("--buffer-m", type=float, default=90)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare(
        args.segments,
        args.polygons,
        args.fabric,
        args.outlet,
        args.buffer_m,
        args.destination,
    )


if __name__ == "__main__":
    main()
