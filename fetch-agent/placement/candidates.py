"""Validity scanning, deterministic candidate ranking and spot diagnosis."""

from typing import Any

from placement.constants import (
    BOAT_REACH,
    GRASS,
    NEEDS_WATER,
    ON_WATER,
    ROAD,
    SIZE,
    WATER,
    _INF,
)
from placement.dock_service import _serving_dock
from placement.geometry import front_plaza_tiles, god_coords, rotated_footprint
from placement.map_math import _chebyshev_dt, _height_spread, _values, _water_near
from placement.validator import validate


def _rots(kind: str) -> tuple[int, ...]:
    """Enumerated facings per kind: boats are rotation-invariant (1×1)."""
    return (0,) if kind == "fishboat" else (0, 1, 2, 3)


def scan_tiles(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
) -> dict[tuple[int, int], tuple[int, ...]]:
    """One validity scan: tile -> the rots that fit there."""
    tiles = _values(maps.get("roadsmap"))
    buildings_map = _values(maps.get("buildingsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    fit: dict[tuple[int, int], tuple[int, ...]] = {}
    for j in range(SIZE):
        for i in range(SIZE):
            fit[(i, j)] = tuple(
                rot for rot in _rots(kind)
                if validate(kind, i, j, rot, tiles, buildings_map,
                            founded, buildings, bodies) is None
            )
    return fit


def candidates(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Every valid (i, j, rot) for `kind`, ordered best-first."""
    fit = scan_tiles(kind, maps, state)
    scorer = _CandidateScorer(kind, maps, state)
    found: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in fit.get((i, j), ()):
                x, y = god_coords(i, j, kind, rot)
                key = scorer.key(i, j, rot)
                candidate = {
                    "i": i, "j": j, "rot": rot, "x": x, "y": y,
                    "facing": _facing(rot),
                }
                found.append((key, candidate))
    found.sort(key=lambda pair: pair[0])
    return [candidate for _key, candidate in found]


def _facing(rot: int) -> str:
    from placement.constants import FACING

    return FACING[rot % 4]


class _CandidateScorer:
    def __init__(self, kind: str, maps: dict[str, Any], state: dict[str, Any]) -> None:
        self.kind = kind
        self.maps = maps
        self.tiles = _values(maps.get("roadsmap"))
        self.buildings = list(state.get("buildings") or [])
        self.founded = bool(state.get("founded"))
        self.bodies: dict[Any, set[int]] = {}
        roads_present = any(tile == ROAD for tile in self.tiles)
        self.road_dt = _chebyshev_dt(self.tiles) if roads_present else None

    def key(self, i: int, j: int, rot: int) -> tuple[Any, ...]:
        if self.kind in ON_WATER:
            return self._water_key(i, j, rot)
        if self.kind == "town_hall" and not self.founded:
            near = _water_near(i, j, self.kind, rot, self.tiles)
            return (0 if near else 1,)
        plaza_prox = self._plaza_road_proximity(i, j, rot)
        if self.kind in NEEDS_WATER:
            near = _water_near(i, j, self.kind, rot, self.tiles)
            return (0 if near else 1, plaza_prox)
        if self.kind == "farm":
            return self._farm_key(i, j, rot, plaza_prox)
        return (plaza_prox,)

    def _water_key(self, i: int, j: int, rot: int) -> tuple[Any, ...]:
        served = _serving_dock(i, j, self.tiles, self.buildings, self.bodies, self.kind)
        return (served[1] if served else _INF,)

    def _plaza_road_proximity(self, i: int, j: int, rot: int) -> int:
        if self.road_dt is None:
            return _INF
        plaza = front_plaza_tiles(i, j, self.kind, rot)
        return min(
            (self.road_dt[py * SIZE + px] for px, py in plaza
             if 0 <= px < SIZE and 0 <= py < SIZE),
            default=_INF,
        )

    def _farm_key(
        self,
        i: int,
        j: int,
        rot: int,
        plaza_prox: int,
    ) -> tuple[Any, ...]:
        rw, rh = rotated_footprint(self.kind, rot)
        grass = sum(
            1 for yy in range(j, j + rh) for xx in range(i, i + rw)
            if self.tiles[yy * SIZE + xx] == GRASS
        )
        spread = round(_height_spread(self.maps, i, j, rw, rh), 6)
        return (rw * rh - grass, spread, plaza_prox)


def find_spot(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
    skip: int = 0,
) -> dict[str, Any] | None:
    """The skip-th best valid spot for `kind`, or None with a reason."""
    cands = candidates(kind, maps, state)
    if skip < len(cands):
        return cands[skip]
    return _diagnose_no_spot(kind, maps, state, len(cands))


def _diagnose_no_spot(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
    candidate_count: int,
) -> dict[str, Any]:
    tiles = _values(maps.get("roadsmap"))
    buildings_map = _values(maps.get("buildingsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    reasons: list[str] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in _rots(kind):
                reason = validate(kind, i, j, rot, tiles, buildings_map,
                                  founded, buildings, bodies)
                if reason is not None:
                    reasons.append(reason)
    return _best_diagnosis(kind, reasons, candidate_count)


def _best_diagnosis(
    kind: str,
    reasons: list[str],
    candidate_count: int,
) -> dict[str, Any]:
    # Diagnose by the deepest check a spot reached: a dock whose road side
    # is water, a boat with no serving dock, founding on water.
    priority = ("no dock serves", "road side", "cannot rise on water",
                "water within reach", "free open water")
    for needle in priority:
        for reason in reasons:
            if needle in reason:
                return {"reason": f"no valid spot for {kind}: {reason}"}
    if reasons:
        return {"reason": f"no valid spot for {kind}: {reasons[0]}"}
    return {"reason": f"no valid spot for {kind} (only {candidate_count} candidate(s))"}
