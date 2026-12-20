"""Validate a prepared GeoPackage and export continuous and per-divide HLM networks."""

import argparse
import json
import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any

import geopandas as gpd

from hlm_ng import Geometry
from hlm_ng.network import Link, LinkId, Network


def _layer(frame: gpd.GeoDataFrame, key: str, kind: str) -> gpd.GeoDataFrame:
    if frame.empty or frame[key].isna().any():
        raise ValueError(f"Missing {key} values")
    if (
        frame.crs is None
        or not frame.crs.is_projected
        or frame.geometry.is_empty.any()
        or not frame.geometry.is_valid.all()
        or not frame.geom_type.isin([kind, "Multi" + kind]).all()
    ):
        raise ValueError(f"Expected valid, projected {kind} geometries for {key}")
    if not frame[key].is_unique:
        raise ValueError(f"Duplicate {key} values")
    return frame.set_index(key).sort_index()


def _downstream(value: object) -> LinkId | None:
    if value is None or isinstance(value, str):
        return value
    if type(value) is int:
        return value
    # A GeoPackage integer column with NULLs can arrive as float64.
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    raise ValueError(f"Invalid downstream ID {value!r}")


@dataclass
class Domain:
    continuous: Network
    local: dict[str, Network]
    divide_areas: dict[str, float]
    points: dict[LinkId, tuple[float, float]]

    @classmethod
    def read(cls, path: Path) -> "Domain":
        layers = [
            gpd.read_file(path, layer=layer, engine="pyogrio")
            for layer in ("hillslopes", "links", "divides")
        ]
        return cls.from_layers(*layers)

    @classmethod
    def from_layers(
        cls,
        hillslopes: gpd.GeoDataFrame,
        links: gpd.GeoDataFrame,
        divides: gpd.GeoDataFrame,
    ) -> "Domain":
        hills = _layer(hillslopes, "link_id", "Polygon")
        lines = _layer(links, "link_id", "LineString")
        fabric = _layer(divides, "divide_id", "Polygon")
        if not hills.crs == lines.crs == fabric.crs:
            raise ValueError("Use the same projected CRS for all layers")
        if not hills.index.equals(lines.index):
            raise ValueError("Hillslope and channel IDs must match")
        owners = hills["divide_id"].to_dict()
        if set(owners.values()) != set(fabric.index):
            raise ValueError(
                "Every hillslope needs one known divide and every divide needs hillslopes"
            )
        groups: dict[str, list[Link]] = {}
        areas: dict[str, float] = {}
        for name, area in fabric["area_m2"].items():
            if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", name
            ):
                raise ValueError(f"Invalid divide filename stem {name!r}")
            if not isfinite(area) or area <= 0:
                raise ValueError(f"Invalid area for {name}")
            groups[name] = []
            areas[name] = float(area)

        downstream = lines["downstream_id"].astype(object)
        downstream = downstream.where(downstream.notna(), None).to_dict()
        bypass = lines["bypass"].to_dict()
        lengths = lines["length_m"].to_dict()
        full = []
        for key, area in hills["area_m2"].to_dict().items():
            target = _downstream(downstream[key])
            geom = Geometry(area_m2=area, length_m=lengths[key])
            full.append(Link(id=key, downstream=target, geometry=geom))
            owner = owners[key]
            if bypass[key] not in (True, False):
                raise ValueError(f"Invalid bypass for {key!r}")
            local = target if owners.get(target) == owner else None
            groups[owner].append(
                Link(id=key, downstream=local, geometry=geom, bypass=bool(bypass[key]))
            )

        continuous = Network(full)
        networks = {name: Network(group) for name, group in groups.items()}
        for name, outlet in fabric["outlet_id"].to_dict().items():
            if networks[name].outlet != outlet:
                raise ValueError(f"Wrong local outlet for {name}")
        points = {k: (p.x, p.y) for k, p in hills.centroid.to_dict().items()}
        return cls(continuous, networks, areas, points)

    def _records(self, network: Network) -> dict[str, list[dict[str, Any]]]:
        return {
            "links": [
                dict(
                    id=k,
                    downstream=link.downstream,
                    area_m2=link.geometry.area_m2,
                    length_m=link.geometry.length_m,
                    bypass=link.bypass,
                    x=self.points[k][0],
                    y=self.points[k][1],
                )
                for k, link in network.links.items()
            ]
        }

    def export(self, directory: Path) -> None:
        """Write to a new directory so existing run settings cannot be overwritten."""
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "nextgen").mkdir()
        (directory / "continuous.json").write_text(
            json.dumps(self._records(self.continuous), indent=2, allow_nan=False) + "\n"
        )
        for name, network in self.local.items():
            config = dict(
                divide_id=name,
                divide_area_m2=self.divide_areas[name],
                network=self._records(network),
            )
            (directory / "nextgen" / f"{name}.json").write_text(
                json.dumps(config, indent=2, allow_nan=False) + "\n"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain", type=Path)
    parser.add_argument("output", type=Path, help="New directory for JSON files")
    args = parser.parse_args()
    domain = Domain.read(args.domain)
    domain.export(args.output)
    print(
        f"Exported {len(domain.continuous.links)} links and {len(domain.local)} divides"
    )


if __name__ == "__main__":
    main()
