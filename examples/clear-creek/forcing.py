"""Run one local NOAA BMI and serve all 34 NextGen divides for each hour."""

import json
import logging
import os
import socket
import sys
from contextlib import chdir
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import yaml
from NextGen_Forcings_Engine.bmi_model import NWMv3_Forcing_Engine_BMI_model
from numpy.typing import NDArray


def realization_path(data: Path) -> Path:
    return Path(os.environ.get("CASE_REALIZATION", data / "realization.json"))


def needs_temperature(data: Path) -> bool:
    """Match the weather arrays to the BMI client selected in the realization."""
    realization = json.loads(realization_path(data).read_text())
    modules = realization["global"]["formulations"][0]["params"]["modules"]
    client = modules[0]["params"]["python_type"]
    if client not in ("rain.LiveRain", "rain.LiveWeather"):
        raise ValueError(f"Unrecognized weather client {client}")
    return bool(client == "rain.LiveWeather")


def start_time(data: Path) -> datetime:
    window = json.loads(realization_path(data).read_text())["time"]
    return datetime.fromisoformat(window["start_time"])


# The pinned NextGen release also updates the land models at the end time.
UPDATES = 168 + 1
RAIN = "RAINRATE_ELEMENT"


def initialize(data: Path) -> Any:
    start = start_time(data)
    for step in range(UPDATES):
        stamp = start + timedelta(hours=step)
        src = data / "input" / f"AORC-OWP_{stamp:%Y%m%d%H}.nc4"
        if not src.is_file():
            raise FileNotFoundError(src)
    scratch = Path("scratch").resolve()
    scratch.mkdir()
    cfg = yaml.safe_load((data / "config.yml").read_text())
    cfg.update(
        InputForcingDirectories=[str(data / "input")],
        ScratchDir=str(scratch),
        GeogridIn=str(data / "mesh.nc"),
        DownscalingParamDirs=[str(scratch)],
        RefcstBDateProc=(start - timedelta(hours=1)).strftime("%Y%m%d%H%M"),
    )
    config = Path("forcing.yml").resolve()
    config.write_text(yaml.safe_dump(cfg))
    engine = NWMv3_Forcing_Engine_BMI_model()
    engine.initialize(str(config))
    return engine


def load_mesh(
    engine: Any, data: Path
) -> tuple[NDArray[np.int64], NDArray[np.float64], dict[str, NDArray[np.intp]]]:
    with np.load(data / "mapping.npz") as m:
        owner, weight, centers = m["owner"], m["weight"], m["centers"]
        divides, ids = m["divide"], m["stream_id"]
    grid = engine.get_var_grid(RAIN)
    n = engine.get_grid_size(grid)
    if n != len(owner) or engine.get_var_units(RAIN) != "mm/s":
        raise ValueError("Unexpected NOAA mesh size or precipitation units")
    xy = np.column_stack(
        [engine.get_grid_x(grid, np.empty(n)), engine.get_grid_y(grid, np.empty(n))]
    )
    np.testing.assert_allclose(xy, centers, atol=1e-8, rtol=0)
    np.testing.assert_allclose(np.bincount(owner, weight), np.ones(len(ids)))
    columns = {cat: np.flatnonzero(divides == cat) for cat in np.unique(divides)}
    for cat, indices in columns.items():
        cfg = json.loads((data / "hlm" / f"{cat}.json").read_text())
        np.testing.assert_array_equal(
            ids[indices], [link["id"] for link in cfg["network"]["links"]]
        )
    return owner, weight, columns


def read_hour(
    engine: Any,
    start: datetime,
    step: int,
    owner: NDArray[np.int64],
    weight: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Convert area-weighted NOAA triangle rates from mm/s to hillslope m/s."""
    # NOAA revision 5c17ceb opens a new hourly log without retiring its predecessor.
    previous = getattr(engine._job_meta, "logHandle", None)
    engine.update()
    if previous is not None and previous is not engine._job_meta.logHandle:
        logging.getLogger("logForcing").removeHandler(previous)
        previous.close()
    stamp = start + timedelta(hours=step)
    if engine._job_meta.current_output_date != stamp:
        raise ValueError(f"Expected NOAA rainfall at {stamp}")
    values: NDArray[np.float64] = engine.get_value(RAIN, np.empty(len(owner)))
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError(f"Invalid precipitation at {stamp}")
    return np.bincount(owner, weights=weight * values / 1000).astype(
        np.float64, copy=False
    )


def air_temperature(
    engine: Any, owner: NDArray[np.int64], weight: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Convert NOAA triangle temperatures to area-weighted hillslope degrees C."""
    field = "T2D_ELEMENT"
    if (
        engine.get_var_grid(field) != engine.get_var_grid(RAIN)
        or engine.get_var_units(field) != "K"
    ):
        raise ValueError("Unexpected NOAA air temperature grid or units")
    kelvin: NDArray[np.float64] = engine.get_value(field, np.empty(len(owner)))
    if not np.isfinite(kelvin).all() or (kelvin < 180).any() or (kelvin > 340).any():
        raise ValueError("Invalid air temperature")
    return np.bincount(owner, weights=weight * (kelvin - 273.15)).astype(
        np.float64, copy=False
    )


def check(engine: Any, data: Path) -> None:
    """Check the first two hourly fields against the bundled AORC inputs."""
    owner, weight, columns = load_mesh(engine, data)
    start = start_time(data)
    if needs_temperature(data):
        np.testing.assert_equal((len(owner), len(columns)), (38242, 34))
        for hour, expected in enumerate([5.69086831, 5.10425569]):
            rates = read_hour(engine, start, hour, owner, weight)
            temp = air_temperature(engine, owner, weight)
            np.testing.assert_equal(temp.shape, (1653,))
            np.testing.assert_allclose(temp.mean(), expected, atol=1e-5, rtol=0)
            np.testing.assert_equal(np.count_nonzero(rates), 0)
        print("NOAA check passed for March precipitation and temperature.")
        return
    wet = read_hour(engine, start, 0, owner, weight)
    dry = read_hour(engine, start, 1, owner, weight)
    # Reference values for the unedited Clear Creek archives, 12 July 2021 UTC.
    np.testing.assert_equal((len(owner), len(columns), len(wet)), (38242, 34, 1653))
    np.testing.assert_allclose(
        [wet.mean(), wet.max()], [2.1701951362e-9, 2.7777778087e-8], rtol=1e-6, atol=0
    )
    np.testing.assert_equal(np.count_nonzero(wet), 245)
    np.testing.assert_array_equal(dry, np.zeros_like(wet))
    print("NOAA check passed for 38,242 triangles, 1,653 hillslopes and 34 divides.")


def serve(engine: Any, data: Path, server: socket.socket) -> None:
    owner, weight, columns = load_mesh(engine, data)
    delivered = np.empty((UPDATES, sum(map(len, columns.values()))))
    start = start_time(data)
    temperature = np.empty_like(delivered) if needs_temperature(data) else None
    server.settimeout(180)
    server.bind("rain.sock")
    server.listen()
    for step, rates in enumerate(delivered):
        rates[:] = read_hour(engine, start, step, owner, weight)
        if temperature is not None:
            temperature[step] = air_temperature(engine, owner, weight)
        pending = set(columns)
        while pending:
            with server.accept()[0] as client:
                client.settimeout(120)
                with client.makefile("rb") as stream:
                    cat, elapsed = json.loads(stream.readline(256))
                if cat not in pending or elapsed != step * 3600:
                    raise ValueError(f"Unexpected request for {cat} at {elapsed} s")
                client.sendall(rates[columns[cat]].astype("<f8").tobytes())
                if temperature is not None:
                    client.sendall(
                        temperature[step, columns[cat]].astype("<f8").tobytes()
                    )
                pending.remove(cat)
    if temperature is not None:
        np.save("temperature.npy", temperature)
    np.save("rain.npy", delivered)


def check_installation(data: Path) -> None:
    # The NOAA engine writes logs and interpolation weights in its working directory.
    with TemporaryDirectory() as tmp, chdir(tmp):
        engine = initialize(data)
        try:
            check(engine, data)
        finally:
            engine.finalize()


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ["--check"]:
        check_installation(root)
        sys.exit(0)
    model = initialize(root)
    try:
        with socket.socket(socket.AF_UNIX) as listener:
            serve(model, root, listener)
    finally:
        Path("rain.sock").unlink(missing_ok=True)
        model.finalize()
