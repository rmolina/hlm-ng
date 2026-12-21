"""Build portable views from a completed Clear Creek run, without a running model."""

import csv
import json
import math
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent


def prepare(results: Path, data: Path, config: Path) -> None:
    model = (results / "model.txt").read_text().strip()
    if model not in {"model252", "model400"}:
        raise ValueError("Expected model252 or model400 in model.txt")
    realization = (config / "realization.json").read_text()
    if f"hlm_models.{model}.BmiHlm" not in realization:
        raise ValueError("The configuration does not match the selected model")
    window = json.loads(realization)["time"]
    start = datetime.fromisoformat(window["start_time"])
    end = datetime.fromisoformat(window["end_time"])
    with (results / "gages.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    flows = [[float(row[key]) for key in ("Oxford_m3_s", "Coralville_m3_s")] for row in rows]
    if not rows or not all(math.isfinite(q) for pair in flows for q in pair):
        raise ValueError("Missing or invalid discharge in gages.csv")
    if end != start + timedelta(hours=len(rows)) or any(
        datetime.fromisoformat(row["interval_end_utc"]) != start + timedelta(hours=i)
        for i, row in enumerate(rows, 1)
    ):
        raise ValueError("The hourly gage record does not cover the configured period")

    # Insert only numbers and a normalized UTC date into the offline page.
    payload = dict(model=int(model[5:]), start=start.isoformat() + "Z", flows=flows)
    template = (HERE / "discharge.html").read_text()
    (results / "discharge.html").write_text(template.replace("/*RUN_DATA*/", json.dumps(payload)))
    print("Open discharge.html in your browser for the two gage hydrographs.")

    # Tethys needs the fabric and configuration after the model container exits.
    # Keep these separate from the simulation outputs so the latter stay reusable.
    target = results / "config"
    target.mkdir(exist_ok=True)
    for path in [data / "fabric.gpkg", config / "realization.json", config / "troute.yaml"]:
        shutil.copyfile(path, target / path.name)
    shutil.copyfile(HERE / "data/README.md", target / "sources.md")
    shutil.copyfile(HERE / "visualize.sh", results / "visualize.sh")
    print("For the NGIAB map, run 'bash visualize.sh' in the results directory on the host.")


if __name__ == "__main__":
    prepare(Path.cwd(), Path(sys.argv[1]), Path(sys.argv[2]))
