"""Advance two independent divides with a caller-selected pool of workers."""

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry, Hlm
from hlm_ng.network import Link, Network
from numpy.typing import NDArray


def divide(area: float) -> Hlm[Parameters, States, Forcings]:
    links = [
        Link(id=1, downstream=2, geometry=Geometry(area_m2=area, length_m=300)),
        Link(
            id=2,
            downstream=None,
            bypass=True,
            geometry=Geometry(area_m2=100_000, length_m=150),
        ),
    ]
    return Hlm(
        model=Model252,
        network=Network(links),
        parameters=Parameters(),
        states=States(),
    )


def main() -> None:
    # Construct one simulation per network. The model callback compiles once.
    models = {"west": divide(200_000), "east": divide(350_000)}
    # Rows are hours and columns follow the input link order (1, 2).
    rain = {
        "west": np.array([[12, 4], [2, 0], [0, 0]]) / 3_600_000,
        "east": np.array([[0, 0], [8, 6], [0, 0]]) / 3_600_000,
    }
    pet = np.full(3, 1e-8)  # One rate per hour shared by both links, in m/s.

    def simulate(name: str) -> NDArray[np.float64]:
        return models[name].advance_many(
            forcings={"precipitation": rain[name], "potential_et": pet},
            duration=3600,
        )

    # This standalone driver owns the pool. NextGen schedules its own BMI
    # instances. Each worker here has exclusive access to its simulation.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for name, volume in zip(models, pool.map(simulate, models), strict=True):
            print(f"{name} mean discharge by hour (m³/s): {volume / 3600}")


if __name__ == "__main__":
    main()
