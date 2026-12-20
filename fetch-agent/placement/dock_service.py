"""Dock water bodies and vessel berth assignment."""

from typing import Any

from placement.constants import BOATS_PER_DOCK, BOAT_REACH, SIZE, TOURIST_SHIPS_PER_DOCK, WATER
from placement.geometry import rotated_footprint


def _dock_water_body(tiles: list[int], dock: dict[str, Any]) -> set[int]:
    """The water body a dock opens: flood fill from WATER tiles in its ring."""
    rw, rh = rotated_footprint("dock", int(dock.get("rot") or 0))
    di, dj = int(dock["i"]), int(dock["j"])
    seen: set[int] = set()
    stack = _dock_ring_seeds(tiles, di, dj, rw, rh, seen)
    _flood_water(tiles, seen, stack)
    return seen


def _dock_ring_seeds(
    tiles: list[int],
    di: int,
    dj: int,
    rw: int,
    rh: int,
    seen: set[int],
) -> list[tuple[int, int]]:
    stack: list[tuple[int, int]] = []
    for y in range(dj - 1, dj + rh + 1):
        for x in range(di - 1, di + rw + 1):
            if x < 0 or y < 0 or x >= SIZE or y >= SIZE:
                continue
            if di <= x < di + rw and dj <= y < dj + rh:
                continue
            k = y * SIZE + x
            if tiles[k] != WATER or k in seen:
                continue
            seen.add(k)
            stack.append((x, y))
    return stack


def _flood_water(
    tiles: list[int],
    seen: set[int],
    stack: list[tuple[int, int]],
) -> None:
    while stack:
        x, y = stack.pop()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if nx < 0 or ny < 0 or nx >= SIZE or ny >= SIZE:
                continue
            k = ny * SIZE + nx
            if k in seen or tiles[k] != WATER:
                continue
            seen.add(k)
            stack.append((nx, ny))


def _serving_dock(
    x: int,
    y: int,
    tiles: list[int],
    buildings: list[dict[str, Any]],
    bodies: dict[Any, set[int]],
    kind: str = "fishboat",
) -> tuple[dict[str, Any], int] | None:
    """The dock that would berth a vessel of `kind` at local tile (x, y)."""
    berthed = _berthed_by_dock(buildings, kind)
    berths_per_dock = BOATS_PER_DOCK if kind == "fishboat" else TOURIST_SHIPS_PER_DOCK
    best: dict[str, Any] | None = None
    best_dist: int | None = None
    for dock in buildings:
        if dock.get("kind") != "dock":
            continue
        if berthed.get(dock.get("id"), 0) >= berths_per_dock:
            continue
        did = dock.get("id")
        body = bodies.get(did)
        if body is None:
            body = _dock_water_body(tiles, dock)
            bodies[did] = body
        if y * SIZE + x not in body:
            continue
        dist = _dock_distance(x, y, dock)
        if dist > BOAT_REACH:
            continue
        if best is not None and dist >= best_dist:
            continue
        best, best_dist = dock, dist
    return None if best is None else (best, best_dist)


def _berthed_by_dock(buildings: list[dict[str, Any]], kind: str) -> dict[Any, int]:
    berthed: dict[Any, int] = {}
    for building in buildings:
        if building.get("kind") == kind:
            did = building.get("dockId")
            berthed[did] = berthed.get(did, 0) + 1
    return berthed


def _dock_distance(x: int, y: int, dock: dict[str, Any]) -> int:
    rw, rh = rotated_footprint("dock", int(dock.get("rot") or 0))
    di, dj = int(dock["i"]), int(dock["j"])
    return min(
        max(abs(x - (di + dx)), abs(y - (dj + dy)))
        for dy in range(rh)
        for dx in range(rw)
    )
