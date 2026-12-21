"""NextGen BMI client for one divide of the shared NOAA fields."""

import json
import socket
from pathlib import Path

import numpy as np

from hlm_ng._bmi_data import BmiData, Variable

RAIN = "grid_rain_rate"
TEMP = "temperature"


class LiveRain(BmiData):
    fields = {RAIN: "m s-1"}

    def initialize(self, config_file: str) -> None:
        cfg = json.loads(Path(config_file).read_text())
        self._divide = cfg["divide_id"]
        links = cfg["network"]["links"]
        self._count = len(links)
        self._coords = {axis: [row[axis] for row in links] for axis in ("x", "y")}
        self._variables = {
            k: Variable(np.zeros(self._count), unit, 1)
            for k, unit in self.fields.items()
        }
        self._time = 0.0

    def update(self) -> None:
        request = json.dumps([self._divide, self._time]).encode() + b"\n"
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(120)
            client.connect("outputs/rain.sock")
            client.sendall(request)
            with client.makefile("rb") as stream:
                rates = np.frombuffer(stream.read(), dtype="<f8")
        for name, values in zip(
            self.fields, rates.reshape(len(self.fields), self._count), strict=True
        ):
            self.set_value(name, values)
        self._time += self.get_time_step()

    def update_until(self, time: float) -> None:
        if not np.isfinite(time) or time < self._time or time % self.get_time_step():
            raise ValueError("Expected an hourly boundary at or after the current time")
        while self._time < time:
            self.update()

    def finalize(self) -> None:
        self._variables.clear()

    def get_component_name(self) -> str:
        return "LiveRain"

    def get_input_var_names(self) -> tuple[()]:  # type: ignore[override]
        return ()

    def get_output_var_names(self) -> tuple[str, ...]:  # type: ignore[override]
        return tuple(self.fields)

    def get_current_time(self) -> float:
        return self._time

    def get_start_time(self) -> float:
        return 0.0

    def get_end_time(self) -> float:
        return 169 * self.get_time_step()

    def get_time_step(self) -> float:
        return 3600.0

    def get_time_units(self) -> str:
        return "s"


class LiveWeather(LiveRain):
    """Serve the same mesh order for both precipitation and air temperature."""

    fields = {RAIN: "m s-1", TEMP: "degC"}
