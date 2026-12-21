"""Write t-route's pandas restart using the exact libraries inside NGIAB."""

import json
from pathlib import Path
from datetime import datetime

import numpy as np
import pandas as pd


def main() -> None:
    window = json.loads(Path("data/realization.json").read_text())["time"]
    start = datetime.fromisoformat(window["start_time"])
    channels = pd.read_csv("data/channels.csv", index_col="id", parse_dates=["time"])
    if (
        len(channels) != 34
        or not channels.index.is_unique
        or not (channels.time == start).all()
    ):
        raise ValueError("Expected all 34 t-route states at the start of the week")
    values = channels[["qu0", "qd0", "h0"]].to_numpy()
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Expected finite nonnegative flow and depth")
    channels.index.name = None
    channels.astype(dict.fromkeys(["qu0", "qd0", "h0"], "float32")).to_pickle(
        f"outputs/channel_restart_{start:%Y%m%d%H%M}"
    )


if __name__ == "__main__":
    main()
