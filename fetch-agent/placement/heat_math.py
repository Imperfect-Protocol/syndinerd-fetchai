"""The specified heat/cold spatial map pipeline (pure math)."""

import math

from placement.constants import (
    HEAT_K,
    HEAT_WIDTH,
    MAP_SIZE,
    MAX_RADIUS,
    MERGE_SENSITIVITY,
    NO_FEATURE_DISTANCE,
)


def square_outline_coords(r: int) -> list[tuple[int, int]]:
    """Every offset (u, v) satisfying max(abs(u), abs(v)) == r."""
    return [
        (du, dv)
        for du in range(-r, r + 1)
        for dv in range(-r, r + 1)
        if max(abs(du), abs(dv)) == r
    ]


def scan_nearest(i: int, j: int, map_values: list, predicate) -> int:
    """Nearest-feature search: square perimeters 1..MAX_RADIUS."""
    for r in range(1, MAX_RADIUS + 1):
        for du, dv in square_outline_coords(r):
            u, v = i + du, j + dv
            if 0 <= u < MAP_SIZE and 0 <= v < MAP_SIZE:
                if predicate(map_values[v * MAP_SIZE + u]):
                    return r
    return NO_FEATURE_DISTANCE


def building_predicate(value) -> bool:
    """Building occupancy predicate over the indexmap (value > 0)."""
    return value > 0


def invalid_predicate(value) -> bool:
    """The binary invalid-map predicate (value == 1)."""
    return value == 1


def relu_heat(d: float) -> float:
    """H(d) = ReLU(1 - |d-K|/W), peaking at K with width W."""
    if d <= 0 or d == NO_FEATURE_DISTANCE:
        return 0.0
    return max(0.0, 1.0 - abs(d - HEAT_K) / HEAT_WIDTH)


def relu_cold(d: float) -> float:
    """C(d) = ReLU(1 - d/R), decaying from 0 to R=MAX_RADIUS."""
    if d <= 0 or d == NO_FEATURE_DISTANCE:
        return 0.0
    return max(0.0, 1.0 - d / MAX_RADIUS)


def generate_maps(
    invalidmap: list[int],
    buildings_map: list,
) -> tuple[list[float], list[float], list[float]]:
    """Steps 4-7: raw maps, distributions and sigmoid merge."""
    heatmap, coldmap = _raw_feature_maps(invalidmap, buildings_map)
    heat_influence = [
        0.0 if invalidmap[idx] == 1 else relu_heat(raw)
        for idx, raw in enumerate(heatmap)
    ]
    cold_influence = [
        1.0 if invalidmap[idx] == 1 else relu_cold(raw)
        for idx, raw in enumerate(coldmap)
    ]
    weightmap = [
        1.0 / (1.0 + math.exp(-MERGE_SENSITIVITY * (heat - cold)))
        for heat, cold in zip(heat_influence, cold_influence)
    ]
    return heat_influence, cold_influence, weightmap


def _raw_feature_maps(
    invalidmap: list[int],
    buildings_map: list,
) -> tuple[list[float], list[float]]:
    heatmap = [0.0] * (MAP_SIZE * MAP_SIZE)
    coldmap = [0.0] * (MAP_SIZE * MAP_SIZE)
    for i in range(MAP_SIZE):
        for j in range(MAP_SIZE):
            idx = j * MAP_SIZE + i
            if invalidmap[idx] == 0:
                heatmap[idx] = scan_nearest(i, j, buildings_map, building_predicate)
                coldmap[idx] = scan_nearest(i, j, invalidmap, invalid_predicate)
            else:
                heatmap[idx] = 0
                coldmap[idx] = 1
    return heatmap, coldmap


def export_uint8(map_data: list[float]) -> bytes:
    """Clip to [0, 1], scale by 255, rint, clamp, uint8."""
    return bytes(
        min(255, max(0, round(min(max(value, 0.0), 1.0) * 255.0)))
        for value in map_data
    )


def normalise_minmax(height_values: list[float]) -> list[float]:
    """Terrain heightmap min-max normalisation to [0, 1]."""
    if not height_values:
        return []
    lo, hi = min(height_values), max(height_values)
    if hi <= lo:
        return [0.0] * len(height_values)
    span = hi - lo
    return [(value - lo) / span for value in height_values]
