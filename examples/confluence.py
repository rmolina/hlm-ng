"""Two hours of rainfall followed by recession at a three-link confluence."""

from hlm_models.model252 import Forcings, Model252, Parameters, States
from hlm_ng import Geometry, Hlm
from hlm_ng.network import Link, LinkId, Network


def main() -> None:
    tributary = Geometry(area_m2=200_000, length_m=320)
    outlet = Geometry(area_m2=100_000, length_m=150)
    network = Network(
        [
            Link(id=10, downstream=30, geometry=tributary),
            Link(id=20, downstream=30, geometry=tributary),
            Link(id=30, downstream=None, geometry=outlet, bypass=True),
        ]
    )
    sim = Hlm(model=Model252, network=network, parameters=Parameters(), states=States())
    print(f"Solver: {sim.solver}")

    # The storm wets only one tributary. PET is uniform throughout the domain.
    dry = Forcings(precipitation=0, potential_et=1e-8)
    storm: dict[LinkId, Forcings] = {
        10: Forcings(precipitation=0.020 / 3600, potential_et=dry.potential_et),
        20: dry,
        30: dry,
    }
    print("Hour   Mean Q (m³/s)   Export (m³)   ET (m³)   Storage (m³)")
    for hour in range(1, 9):
        step = sim.advance(forcings=storm if hour <= 2 else dry, duration=3600)
        print(
            f"{hour:4}   {step.mean_discharge_m3_s:13.6f}   {step.export_m3:11.3f}"
            f"   {step.evaporation_m3:7.3f}   {sim.storage_m3:12.3f}"
        )


if __name__ == "__main__":
    main()
