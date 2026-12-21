"""Rebuild the Clear Creek networks and NOAA mesh from Hydrography90m."""

import argparse
import json
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory

import geopandas as gpd

from tools.export_networks import NgHlmDomains
from tools.prepare_h90m import prepare as prepare_domain
from tools.prepare_noaa_mesh import prepare as prepare_mesh


def subset(source: Path, columns: list[str], destination: Path) -> None:
    """Read whole features in a window enclosing the known Clear Creek tree."""
    features = gpd.read_file(
        source, engine="pyogrio", columns=columns, bbox=(-92.1, 41.6, -91.5, 41.85)
    )
    if features.crs.to_epsg() != 4326 or features.empty:
        raise ValueError(f"Expected Clear Creek features in EPSG:4326 in {source}")
    features.to_file(destination, engine="pyogrio", index=False)


def restore_states(base: Path, rebuilt: Path) -> None:
    """Require identical divide membership, topology, geometry and link order."""
    files = sorted(p.name for p in rebuilt.glob("cat-*.json"))
    if len(files) != 34 or files != sorted(p.name for p in base.glob("cat-*.json")):
        raise ValueError("Expected the same 34 Clear Creek divides")
    for name in files:
        old = json.loads((base / name).read_text())
        state_path = old.pop("initial_states")
        params = old.pop("parameters")
        states = json.loads((base / state_path).read_text())
        new = json.loads((rebuilt / name).read_text())
        if old != new or [s["id"] for s in states] != [
            link["id"] for link in new["network"]["links"]
        ]:
            raise ValueError(f"Cannot reuse the restart for changed network {name}")
        new.update(initial_states=state_path, parameters=params)
        (rebuilt / name).write_text(json.dumps(new, indent=2, allow_nan=False) + "\n")
    copytree(base / "states", rebuilt / "states")
    copy2(base / "parameters.json", rebuilt / "parameters.json")


def build(base: Path, destination: Path, segments: Path, polygons: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp)
        # Limit the regional ID index in prepare_h90m to a few thousand rows.
        lines, hills = work / "segments.gpkg", work / "polygons.gpkg"
        subset(segments, ["stream", "next_stream"], lines)
        subset(polygons, ["ID"], hills)
        domain = work / "domain.gpkg"
        prepare_domain(lines, hills, base / "fabric.gpkg", 252475551, 90, domain)
        networks = work / "export"
        NgHlmDomains.read(domain).export(networks)
        restore_states(base / "hlm", networks / "nextgen")
        case = work / "case"
        prepare_mesh(domain, case)
        (networks / "nextgen").rename(case / "hlm")
        for name in (
            "fabric.gpkg",
            "channels.csv",
            "forcings.nc",
            "realization.json",
            "troute.yaml",
        ):
            copy2(base / name, case / name)
        for name in ("input", "pet"):
            copytree(base / name, case / name)
        case.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="unpacked Clear Creek case")
    parser.add_argument("destination", type=Path, help="new case directory")
    parser.add_argument("--segments", type=Path, required=True)
    parser.add_argument("--polygons", type=Path, required=True)
    args = parser.parse_args()
    build(args.base, args.destination, args.segments, args.polygons)
