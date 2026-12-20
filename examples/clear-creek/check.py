"""Compare the completed NGIAB run with the same week of the continuous simulation."""

import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import netCDF4 as nc
import numpy as np
from numpy.typing import NDArray

START = datetime(2021, 7, 12)
HOURS = 168
GAGES = {"Oxford": 1091166, "Coralville": 1091169}


def check_land(data: Path, output: Path) -> None:
    # NextGen writes land output at the terminal timestamp too.
    stamps = [str(START + timedelta(hours=h)) for h in range(HOURS + 1)]
    with np.load(data / "reference.npz") as ref:
        rain = np.load(output / "rain.npy")
        np.testing.assert_equal(rain.shape, (HOURS + 1, 1653))
        np.testing.assert_array_equal(rain, ref["rain"])
        print(f"All {rain.size:,} NOAA hillslope rates match the archive")
        pet = np.empty((HOURS + 1, 34))
        volume = np.empty_like(pet)
        divides = ref["divides"]
        np.testing.assert_array_equal(
            sorted(p.stem for p in (output / "ngen").glob("cat-*.csv")), divides
        )
        for j, cat in enumerate(divides):
            cfg = json.loads((data / "hlm" / f"{cat}.json").read_text())
            with (output / "ngen" / f"{cat}.csv").open() as f:
                rows = list(csv.DictReader(f))
            np.testing.assert_array_equal([row["Time"] for row in rows], stamps)
            pet[:, j] = [float(row["water_potential_evaporation_flux"]) for row in rows]
            depth = np.array(
                [float(row["land_surface_water__runoff_depth"]) for row in rows]
            )
            volume[:, j] = depth * cfg["divide_area_m2"]
        # NextGen CSV fields have nine significant digits. The two RK45
        # implementations also differ slightly in their integration errors.
        np.testing.assert_allclose(pet, ref["pet"], rtol=5e-9, atol=0)
        error = np.max(np.abs(volume - ref["volume"]))
        print(f"Maximum hourly divide export difference {1000 * error:.4g} L")
        np.testing.assert_allclose(volume, ref["volume"], rtol=0, atol=0.001)


def check_routing(data: Path, output: Path) -> None:
    (source,) = (output / "troute").glob("*.nc")
    with nc.Dataset(source) as ds, np.load(data / "reference.npz") as ref:
        reaches = ds["feature_id"][:]
        np.testing.assert_array_equal(np.sort(reaches), np.sort(ref["reaches"]))
        order = [list(reaches).index(k) for k in ref["reaches"]]
        stamps = [str(START + timedelta(hours=h)) for h in range(1, HOURS + 1)]
        times = nc.num2date(ds["time"][:], ds["time"].units)
        np.testing.assert_array_equal([str(t) for t in np.asarray(times)], stamps)
        flow: NDArray[np.float64] = ds["flow"][:].filled(np.nan)[order].astype(float)
        np.testing.assert_equal(flow.shape, (34, HOURS))
        expected = ref["flow"]
        print(
            f"Maximum hourly reach difference {np.max(np.abs(flow - expected)):.4g} m³/s"
        )
        np.testing.assert_allclose(flow, expected, rtol=0, atol=1e-5)
        series = {}
        for site, reach in GAGES.items():
            j = list(ref["reaches"]).index(reach)
            peak = int(np.argmax(flow[j]))
            np.testing.assert_equal(peak, int(np.argmax(expected[j])))
            print(f"{site} peak {flow[j, peak]:.6f} m³/s at {stamps[peak]} UTC")
            series[f"{site}_m3_s"] = flow[j]
            series[f"{site}_archive_m3_s"] = expected[j]
    with (output / "gages.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["interval_end_utc", *series])
        writer.writerows(zip(stamps, *series.values(), strict=True))


if __name__ == "__main__":
    case, results = map(Path, sys.argv[1:])
    check_land(case, results)
    check_routing(case, results)
