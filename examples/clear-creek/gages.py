"""Export simulated hourly discharge at the two Clear Creek gage reaches."""

import csv
import sys
from pathlib import Path

import netCDF4 as nc
import numpy as np

GAGES = {"Oxford": 1091166, "Coralville": 1091169}


def export_gages(output: Path) -> None:
    (source,) = (output / "troute").glob("*.nc")
    with nc.Dataset(source) as ds:
        reaches = list(ds["feature_id"][:])
        time = ds["time"]
        stamps = np.asarray(nc.num2date(time[:], time.units))
        series = {}
        for site, reach in GAGES.items():
            flow = ds["flow"][reaches.index(reach), :].filled(np.nan).astype(float)
            if not np.isfinite(flow).all():
                raise ValueError(f"Missing discharge at {site}")
            peak = int(np.argmax(flow))
            print(f"{site} peak {flow[peak]:.6f} m³/s at {stamps[peak]} UTC")
            series[f"{site}_m3_s"] = flow

    with (output / "gages.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["interval_end_utc", *series])
        writer.writerows(zip(stamps, *series.values(), strict=True))


if __name__ == "__main__":
    export_gages(Path(sys.argv[1]))
