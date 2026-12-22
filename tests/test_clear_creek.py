"""Verify both archived cases without Docker, NOAA or optional GIS libraries."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from hlm_models.model252 import BmiHlm252
from hlm_models.model400 import BmiHlm400
from hlm_ng.bmi import CHANNEL

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "clear-creek"


@unittest.skipUnless(sys.platform == "linux", "The archive launcher uses GNU tar")
class ClearCreekTests(unittest.TestCase):
    def test_archives(self) -> None:
        cases: list[tuple[str, type[BmiHlm252] | type[BmiHlm400], datetime]] = [
            ("model252", BmiHlm252, datetime(2021, 7, 12)),
            ("model400", BmiHlm400, datetime(2021, 3, 3)),
        ]
        for model, adapter, expected in cases:
            with self.subTest(model=model), tempfile.TemporaryDirectory() as tmp:
                data = Path(tmp) / "case"
                subprocess.run(
                    [EXAMPLE / "data/unpack.sh", model, data],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                config = json.loads((data / "realization.json").read_text())
                window = config["time"]
                self.assertEqual(datetime.fromisoformat(window["start_time"]), expected)
                self.assertEqual(
                    datetime.fromisoformat(window["end_time"]),
                    expected + timedelta(days=7),
                )
                modules = config["global"]["formulations"][0]["params"]["modules"]
                self.assertEqual(
                    modules[-1]["params"]["python_type"],
                    f"{adapter.__module__}.{adapter.__name__}",
                )
                self.assertEqual(
                    modules[-1]["params"]["mass_balance"],
                    dict(check=True, frequency=1, tolerance=1e-6, fatal=True),
                )
                self.assertEqual(
                    {p.name for p in (data / "input").glob("*.nc4")},
                    {
                        f"AORC-OWP_{(expected + timedelta(hours=i)):%Y%m%d%H}.nc4"
                        for i in range(169)
                    },
                )
                with (data / "channels.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 34)
                if model == "model400":
                    self.assertTrue(any(float(row["qd0"]) > 0 for row in rows))
                    self.assertTrue(any(float(row["h0"]) > 0 for row in rows))
                self.assertEqual(
                    {datetime.fromisoformat(row["time"]) for row in rows}, {expected}
                )
                self.assertIn(
                    f"channel_restart_{expected:%Y%m%d%H%M}",
                    (data / "troute.yaml").read_text(),
                )
                with np.load(data / "mapping.npz") as mapping:
                    divides, ids = mapping["divide"], mapping["stream_id"]
                self.assertEqual(len(ids), 1653)
                self.assertEqual(len(set(divides)), 34)
                channel_count = 0
                for divide in sorted(set(divides)):
                    bmi = adapter()
                    bmi.initialize(str(data / "hlm" / f"{divide}.json"))
                    self.assertGreater(bmi.get_value_ptr("ngen::mass_stored")[0], 0)
                    self.assertEqual(bmi.get_value_ptr("ngen::mass_leaked")[0], 0)
                    np.testing.assert_array_equal(bmi.link_ids, ids[divides == divide])
                    if model == "model400":
                        channel_count += int(np.count_nonzero(bmi.get_value_ptr(CHANNEL)))
                        self.assertTrue(np.all(bmi.get_value_ptr("aquifer") > 0.015))
                        self.assertTrue(np.all(bmi.get_value_ptr("snow") > 0))
                        self.assertTrue(np.all(bmi.get_value_ptr("frost_index") > 0))
                    bmi.finalize()
                if model == "model400":
                    # Only tributary links store channel water in the March restart.
                    self.assertEqual(channel_count, 1219)

    def test_report(self) -> None:
        """Both post-run views are portable and retain the original hourly series."""
        for model in ("model252", "model400"):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config = EXAMPLE / model
                (root / "model.txt").write_text(model)
                (root / "fabric.gpkg").write_bytes(b"test fabric")
                window = json.loads((config / "realization.json").read_text())["time"]
                start = datetime.fromisoformat(window["start_time"])
                with (root / "gages.csv").open("w") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["interval_end_utc", "Oxford_m3_s", "Coralville_m3_s"])
                    for hour in range(1, 169):
                        writer.writerow([start + timedelta(hours=hour), hour, hour * 2])
                original = (root / "gages.csv").read_bytes()
                command: list[str | Path] = [sys.executable, EXAMPLE / "report.py", root, config]
                subprocess.run(command, cwd=root, check=True, stdout=subprocess.DEVNULL)
                page = (root / "discharge.html").read_text()
                data = json.loads(page.split("const run = ", 1)[1].split(";", 1)[0])
                self.assertEqual(data["start"], start.isoformat() + "Z")
                self.assertEqual(data["flows"], [[i, 2 * i] for i in range(1, 169)])
                self.assertEqual((root / "gages.csv").read_bytes(), original)
                for name in ("troute.yaml", "realization.json"):
                    self.assertEqual((root / "config" / name).read_bytes(), (config / name).read_bytes())
                self.assertEqual((root / "config/fabric.gpkg").read_bytes(), b"test fabric")
                self.assertTrue((root / "visualize.sh").is_file())
                # Refuse to label a truncated series as a complete week.
                (root / "gages.csv").write_bytes(original.splitlines(keepends=True)[0])
                result = subprocess.run(command, cwd=root, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Missing or invalid discharge", result.stderr)
