"""Spot validity mirroring god.ts spotInvalid and foundAtCoords."""

from typing import Any

from placement.constants import CONCRETE, NEEDS_WATER, ON_WATER, ROAD, SIZE, WATER
from placement.dock_service import _serving_dock
from placement.geometry import front_plaza_tiles, road_strip_tiles, rotated_footprint


def validate(
    kind: str,
    i: int,
    j: int,
    rot: int,
    tiles: list[int],
    buildings_map: list[int],
    founded: bool,
    buildings: list[dict[str, Any]],
    bodies: dict[Any, set[int]] | None = None,
) -> str | None:
    """Why a building cannot stand at this local spot — None if it can."""
    bodies = bodies if bodies is not None else {}
    on_water = kind in ON_WATER
    rw, rh = rotated_footprint(kind, rot)

    if kind == "town_hall" and not founded:
        return _validate_founding(i, j, rw, rh, tiles)

    spots = _checked_spots(i, j, kind, rot, rw, rh, on_water)
    water_near = False
    for x, y in spots:
        reason, touches_water = _tile_refusal(x, y, tiles, buildings_map, on_water)
        if reason is not None:
            return reason
        water_near = water_near or touches_water
    return _validate_water_and_berth(
        kind, i, j, rot, tiles, buildings, bodies, on_water, water_near)


def _validate_founding(i: int, j: int, rw: int, rh: int, tiles: list[int]) -> str | None:
    if i < 0 or j < 0 or i + rw > SIZE or j + rh > SIZE:
        return "the town hall with its footprint does not fit at that corner"
    for y in range(j, j + rh):
        for x in range(i, i + rw):
            if tiles[y * SIZE + x] == WATER:
                return "the town hall cannot rise on water"
    return None


def _checked_spots(
    i: int,
    j: int,
    kind: str,
    rot: int,
    rw: int,
    rh: int,
    on_water: bool,
) -> list[tuple[int, int]]:
    spots = [(x, y) for y in range(j, j + rh) for x in range(i, i + rw)]
    if not on_water:
        spots.extend(front_plaza_tiles(i, j, kind, rot))
    return spots


def _tile_refusal(
    x: int,
    y: int,
    tiles: list[int],
    buildings_map: list[int],
    on_water: bool,
) -> tuple[str | None, bool]:
    if x < 0 or y < 0 or x >= SIZE or y >= SIZE:
        return "outside the plot with its plaza", False
    k = y * SIZE + x
    tile = tiles[k]
    if on_water:
        if buildings_map[k] == 1 or tile != WATER:
            return "the boat needs free open water under every tile", False
    elif buildings_map[k] == 1 or tile in (WATER, CONCRETE, ROAD):
        return "the ground is taken (building, plaza or road) or water", False
    touches_water = any(
        0 <= nx < SIZE and 0 <= ny < SIZE and tiles[ny * SIZE + nx] == WATER
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
    )
    return None, touches_water


def _validate_water_and_berth(
    kind: str,
    i: int,
    j: int,
    rot: int,
    tiles: list[int],
    buildings: list[dict[str, Any]],
    bodies: dict[Any, set[int]],
    on_water: bool,
    water_near: bool,
) -> str | None:
    if kind in NEEDS_WATER and not on_water and not water_near:
        return f"the {kind} demands water within reach, and none touches that spot"
    if kind == "dock":
        for x, y in road_strip_tiles(i, j, kind, rot):
            if x < 0 or y < 0 or x >= SIZE or y >= SIZE or tiles[y * SIZE + x] == WATER:
                return "the dock's road side must stand on dry land"
    if on_water and _serving_dock(i, j, tiles, buildings, bodies, kind) is None:
        return "no dock serves this water (within 5 tiles, same water body, berth free)"
    return None
