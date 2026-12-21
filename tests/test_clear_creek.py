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
                    {p.name for p in (data / "input").glob("*.nc4")},
                    {
                        f"AORC-OWP_{(expected + timedelta(hours=i)):%Y%m%d%H}.nc4"
                        for i in range(169)
                    },
                )
                with (data / "channels.csv").open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(len(rows), 34)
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
                for divide in sorted(set(divides)):
                    bmi = adapter()
                    bmi.initialize(str(data / "hlm" / f"{divide}.json"))
                    np.testing.assert_array_equal(bmi.link_ids, ids[divides == divide])
                    if model == "model400":
                        self.assertTrue(np.all(bmi.get_value_ptr("snow") > 0))
                        self.assertTrue(np.all(bmi.get_value_ptr("frost_index") > 0))
                    bmi.finalize()
