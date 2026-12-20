"""Geometry and ID checks shared by the preparation tools."""

import geopandas as gpd


def indexed_layer(frame: gpd.GeoDataFrame, key: str, kind: str) -> gpd.GeoDataFrame:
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
