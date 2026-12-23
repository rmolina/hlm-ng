"""Correct one hillslope between BMI updates and inspect the water balance."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from hlm_models.model252 import BmiHlm252


def main() -> None:
    links = [
        {
            "id": 30,
            "downstream": None,
            "area_m2": 50_000,
            "length_m": 120,
            "bypass": True,
        },
        {"id": 10, "downstream": 30, "area_m2": 200_000, "length_m": 300},
    ]
    config = {
        "divide_id": "cat-1",
        "divide_area_m2": 250_000,
        "network": {"links": links},
        "initial_states": {"topsoil": 0.020},
        "water_balance": "strict",
    }
    bmi = BmiHlm252()
    with TemporaryDirectory() as directory:
        path = Path(directory) / "divide.json"
        path.write_text(json.dumps(config))
        bmi.initialize(str(path))

    bmi.set_value("grid_rain_rate", np.zeros(2))
    bmi.set_value("water_potential_evaporation_flux", np.zeros(1))
    bmi.update()  # The first forecast is now available.

    index = np.array([bmi.link_ids.index(10)])
    print("Hillslope 10 (mm)       Cumulative changes over the whole divide (mm)")
    print("Forecast   Analysis     Added    Removed    Balance residual")
    for observation in (0.045, 0.005):  # Synthetic topsoil water depths in m.
        prior = bmi.get_value_at_indices("topsoil", np.empty(1), index)
        # Move halfway toward the observation. The setter takes the new depth.
        analysis = prior + 0.5 * (observation - prior)
        bmi.set_value_at_indices("topsoil", index, analysis)
        bmi.update()

        report = bmi.water_balance
        assert report is not None
        print(
            f"{1000 * prior[0]:8.3f}   {1000 * analysis[0]:8.3f}"
            f"   {report.assimilation_in_mm:7.3f}    {report.assimilation_out_mm:7.3f}"
            f"    {report.cumulative_residual_mm:+.2e}"
        )
    bmi.finalize()


if __name__ == "__main__":
    main()
