"""A synthetic observation provider for the Clear Creek NextGen examples."""

import json
import sys
from copy import deepcopy
from pathlib import Path
from shutil import copytree

import numpy as np

from rain import RAIN, TEMP, LiveRain


class Dry(LiveRain):
    """Keep the weather simple so the example needs no external forcing server."""

    def update(self) -> None:
        self.get_value_ptr(RAIN).fill(0.0)
        if TEMP in self.fields:
            self.get_value_ptr(TEMP).fill(3.0)
        self._time += self.get_time_step()


class Thaw(Dry):
    fields = {RAIN: "m s-1", TEMP: "degC"}


class Analysis(LiveRain):
    """Read the previous forecast and nudge alternate hillslopes halfway to a target."""

    def initialize(self, config_file: str) -> None:
        cfg = json.loads(Path(config_file).read_text())
        (self.state,) = cfg["assimilation"]
        self.increment = self.state + "_increment"
        self.fields = {self.state: "m", self.increment: "m"}
        super().initialize(config_file)

    def get_component_name(self) -> str:
        return "Analysis"

    def get_input_var_names(self) -> tuple[str]:  # type: ignore[override]
        return (self.state,)

    def get_output_var_names(self) -> tuple[str]:
        return (self.increment,)

    def update(self) -> None:
        forecast = self.get_value_ptr(self.state)
        increment = self.get_value_ptr(self.increment)
        increment.fill(0.0)
        hour = int(self._time / self.get_time_step())
        # Leave the initial conditions alone. Targets are synthetic depths in m.
        target = {1: 0.045, 2: 0.005}.get(hour)
        if target is not None:
            if not np.isfinite(forecast).all():
                raise ValueError("Expected the previous HLM forecast")
            increment[::2] = 0.5 * (target - forecast[::2])
        if hour and self._divide == "cat-1091172":
            print(
                f"{self._divide} {self.state}[0] at hour {hour}: "
                f"forecast {1000 * forecast[0]:.3f} mm, "
                f"increment {1000 * increment[0]:+.3f} mm",
                flush=True,
            )
        self._time += self.get_time_step()


def prepare(model: str) -> None:
    """Run inside a disposable container. Keep the original case intact."""
    state = {"model252": "topsoil", "model400": "snow"}[model]
    data = copytree(Path("/cases") / model / "data", "data")
    Path("outputs/ngen").mkdir(parents=True)
    path = Path(data) / "realization.json"
    case = json.loads(path.read_text())
    case.pop("routing")  # No downstream discharge is needed for this test.
    case["time"]["end_time"] = case["time"]["start_time"][:10] + " 03:00:00"
    stack = case["global"]["formulations"][0]["params"]
    rain, pet, hlm = stack["modules"]
    rain["params"]["python_type"] = (
        "feedback.Dry" if model == "model252" else "feedback.Thaw"
    )
    analysis = deepcopy(rain)
    analysis["params"].update(
        python_type="feedback.Analysis",
        model_type_name="Analysis",
        main_output_variable=state + "_increment",
    )
    # NextGen passes HLM's previous output to Analysis before advancing HLM.
    stack["modules"] = [rain, pet, analysis, hlm]
    path.write_text(json.dumps(case, indent=2))
    for config in path.parent.glob("hlm/cat-*.json"):
        cfg = json.loads(config.read_text())
        cfg.update(water_balance="strict", assimilation={state: "increment"})
        config.write_text(json.dumps(cfg))


if __name__ == "__main__":
    prepare(sys.argv[1])
