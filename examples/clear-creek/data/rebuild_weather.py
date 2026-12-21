# /// script
# requires-python = "==3.11.*"
# dependencies = ["ngiab-data-preprocess==5.0.0"]
# ///
"""Rebuild both Clear Creek weather inputs from AORC in a new case."""

import argparse
import json
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory

import geopandas as gpd
import numpy as np
import xarray as xr
from data_processing.dask_utils import set_n_workers, shutdown_cluster
from data_processing.dataset_utils import clip_dataset_to_bounds
from data_processing.datasets import load_aorc_zarr
from data_processing.file_paths import FilePaths
from data_processing.forcings import create_forcings


def hourly(grids: xr.Dataset, directory: Path) -> None:
    """Write one AORC file per hour for the NOAA forcing engine."""
    directory.mkdir()
    grids = grids.rename({"x": "longitude", "y": "latitude"}).drop_encoding()
    grids.time.encoding.update(units="seconds since 1970-01-01", dtype="float64")
    for i, hour in enumerate(grids.time.values.astype("datetime64[h]")):
        stamp = hour.astype(object).strftime("%Y%m%d%H")
        grids.isel(time=slice(i, i + 1)).to_netcdf(directory / f"AORC-OWP_{stamp}.nc4")


def build(base: Path, destination: Path, raw: Path | None) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    window = json.loads((base / "realization.json").read_text())["time"]
    start, end = window["start_time"], window["end_time"]
    # Include NextGen's extra land update at the end of the week.
    hours = np.arange(np.datetime64(start, "h"), np.datetime64(end, "h") + 1)
    if len(hours) != 169 or window["output_interval"] != 3600:
        raise ValueError("Expected a seven-day hourly Clear Creek case")
    divides = gpd.read_file(base / "fabric.gpkg", layer="divides")
    set_n_workers(2)
    try:
        with xr.open_dataset(raw) if raw else load_aorc_zarr(2021, 2021) as source:
            divides = divides.to_crs(source.crs)
            grids = clip_dataset_to_bounds(source, divides.total_bounds, start, end)
            if not np.array_equal(grids.time.values, hours) or (
                grids.sizes["y"],
                grids.sizes["x"],
            ) != (15, 55):
                raise ValueError(
                    "Expected 169 hourly Clear Creek grids of 15 by 55 cells"
                )
            # NGIAB normally caches this subset as float32. Only a week is needed.
            grids = grids.astype("float32", keep_attrs=True).load()
    finally:
        shutdown_cluster()

    with TemporaryDirectory(dir=destination.parent) as tmp:
        case = Path(tmp) / "case"
        case.mkdir()
        hourly(grids, case / "input")
        # Use the full NGIAB workflow for the divide file. It reverses the
        # latitude axis for zonal statistics. NOAA needs the original order.
        paths = FilePaths(str(Path(tmp).resolve() / "ngiab"))
        paths.config_dir.mkdir(parents=True)
        copy2(base / "fabric.gpkg", paths.geopackage_path)
        try:
            create_forcings(grids, str(paths.output_dir))
        finally:
            shutdown_cluster()
        paths.forcings_file.rename(case / "forcings.nc")
        with xr.open_dataset(case / "forcings.nc") as weather:
            if sorted(weather.ids.values) != sorted(divides.divide_id) or not np.all(
                weather.Time.values == hours.astype("datetime64[s]").astype("int64")
            ):
                raise ValueError("Unexpected divide IDs or timestamps in forcings.nc")
        for name in (
            "realization.json",
            "troute.yaml",
            "fabric.gpkg",
            "channels.csv",
            "config.yml",
            "mapping.npz",
            "mesh.nc",
        ):
            copy2(base / name, case / name)
        for name in ("hlm", "pet"):
            copytree(base / name, case / name)
        case.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="unpacked Clear Creek case")
    parser.add_argument("destination", type=Path, help="new case directory")
    parser.add_argument(
        "--raw", type=Path, help="use NGIAB raw_gridded_data.nc offline"
    )
    args = parser.parse_args()
    build(args.base, args.destination, args.raw)
