"""
Deterministic placement picker for the Fetch.ai agent.

The picker proposes build coordinates from the server-produced maps
(GET /agent/maps) and the town state (GET /agent/state). It mirrors the
God's placement rules (app/src/lib/economy/god.ts: spotInvalid,
roadStripTiles, servingDock, placeAtCoords) so the God validates what the
picker already believes valid. The God remains the only authority: a
proposed spot can still be refused, and the caller retries with the next
deterministic candidate.

No vision, no LLM, no RNG. Pure functions over the maps + state.

Coordinate systems:
  - local tile (i, j): 0-based, (0,0) at the window's north-west corner,
    map index = j*SIZE + i.
  - God coords (x, y): 1-based, (1,1) at the plot's north-east corner;
    a footprint of local width rw anchored at (i, j) names its
    north-east corner: x = SIZE - i - rw + 1, y = j + 1.

Known limitation (mirrors labels.founding on the maps): an UNFOUNDED
town's maps describe the stored default window (originI/originJ, e.g.
-24/-24), while `build town hall at x y` always validates against the
window pinned at world origin (0,0). The picker still proposes founding
spots (shore-first, row-major) and lets the God judge them.
"""

from __future__ import annotations

from typing import Any

SIZE = 48

# Tile ids painted into roadsmap (TILE in src/lib/world/terrain.ts).
WATER = 0
SAND = 1
COAST = 2
GRASS = 3
GRAVEL = 4
CONCRETE = 5
ROAD = 6

# Footprint [width, depth] per kind (TEMPLATES in src/render/templates.ts).
FOOTPRINTS: dict[str, tuple[int, int]] = {
    "town_hall": (7, 3),
    "house": (3, 2),
    "church": (5, 5),
    "market": (9, 9),
    "yard": (2, 2),
    "car_park": (2, 2),
    "dock": (1, 1),
    "fishboat": (1, 1),
}

# Assets that demand water within reach (ASSETS[kind].needsWater).
NEEDS_WATER = {"dock", "fishboat"}

# Facing names, rot -> the side the building's front faces (facingName).
FACING = {0: "south", 1: "west", 2: "north", 3: "east"}

# Berths per dock (god.ts: max 4 boats per dock).
BOATS_PER_DOCK = 4

# Boat mooring reach: Chebyshev distance from the dock footprint.
BOAT_REACH = 5

_INF = 10**6


def rotated_footprint(kind: str, rot: int) -> tuple[int, int]:
    """[width, depth] after a 90° step swaps the axes (rotatedFootprint)."""
    w, d = FOOTPRINTS[kind]
    return (w, d) if rot % 2 == 0 else (d, w)


def front_offset(rot: int) -> tuple[int, int]:
    """The front side as an (fx, fy) step (frontOffset): 0 south, 1 west,
    2 north, 3 east."""
    return {0: (0, 1), 1: (-1, 0), 2: (0, -1), 3: (1, 0)}[rot % 4]


def front_plaza_tiles(i: int, j: int, kind: str, rot: int) -> list[tuple[int, int]]:
    """The 1-tile-deep front plaza strip (frontPlazaTiles)."""
    rw, rh = rotated_footprint(kind, rot)
    fx, fy = front_offset(rot)
    across = rh if fx != 0 else rw
    tiles: list[tuple[int, int]] = []
    for a in range(across):
        px = i + rw if fx > 0 else (i - 1 if fx < 0 else i + a)
        py = j + rh if fy > 0 else (j - 1 if fy < 0 else j + a)
        tiles.append((px, py))
    return tiles


def road_strip_tiles(i: int, j: int, kind: str, rot: int) -> list[tuple[int, int]]:
    """The road strip: ONE tile beyond the front plaza (roadStripTiles)."""
    rw, rh = rotated_footprint(kind, rot)
    fx, fy = front_offset(rot)
    across = rh if fx != 0 else rw
    strip: list[tuple[int, int]] = []
    for a in range(across):
        px = i + rw + 1 if fx > 0 else (i - 2 if fx < 0 else i + a)
        py = j + rh + 1 if fy > 0 else (j - 2 if fy < 0 else j + a)
        strip.append((px, py))
    return strip


def god_coords(i: int, j: int, kind: str, rot: int) -> tuple[int, int]:
    """Local anchor (i, j) -> God coords (x, y) for placeAtCoords:
    x = SIZE - i - rw + 1, y = j + 1 (rw from the rotated footprint)."""
    rw, _rh = rotated_footprint(kind, rot)
    return (SIZE - i - rw + 1, j + 1)


def _values(map_obj: Any) -> list[int]:
    """roadsmap/buildingsmap come as {values: [...]} from /agent/maps."""
    if isinstance(map_obj, dict):
        return list(map_obj.get("values") or [])
    return list(map_obj or [])


def _chebyshev_dt(tiles: list[int]) -> list[int]:
    """Chebyshev distance transform to the nearest ROAD tile (two-pass
    chamfer; the God's roadDist uses Chebyshev distance)."""
    dist = [0 if tiles[k] == ROAD else _INF for k in range(SIZE * SIZE)]
    for j in range(SIZE):
        for i in range(SIZE):
            k = j * SIZE + i
            if dist[k] == 0:
                continue
            best = dist[k]
            if i > 0:
                best = min(best, dist[k - 1] + 1)
            if j > 0:
                best = min(best, dist[k - SIZE] + 1)
            if i > 0 and j > 0:
                best = min(best, dist[k - SIZE - 1] + 1)
            if i < SIZE - 1 and j > 0:
                best = min(best, dist[k - SIZE + 1] + 1)
            dist[k] = best
    for j in range(SIZE - 1, -1, -1):
        for i in range(SIZE - 1, -1, -1):
            k = j * SIZE + i
            if dist[k] == 0:
                continue
            best = dist[k]
            if i < SIZE - 1:
                best = min(best, dist[k + 1] + 1)
            if j < SIZE - 1:
                best = min(best, dist[k + SIZE] + 1)
            if i < SIZE - 1 and j < SIZE - 1:
                best = min(best, dist[k + SIZE + 1] + 1)
            if i > 0 and j < SIZE - 1:
                best = min(best, dist[k + SIZE - 1] + 1)
            dist[k] = best
    return dist


def _dock_water_body(tiles: list[int], dock: dict[str, Any]) -> set[int]:
    """The water body a dock opens: flood fill from the WATER tiles in the
    ring around the dock footprint (dockWaterBody)."""
    rw, rh = rotated_footprint("dock", int(dock.get("rot") or 0))
    di, dj = int(dock["i"]), int(dock["j"])
    seen: set[int] = set()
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
    return seen


def _serving_dock(
    x: int,
    y: int,
    tiles: list[int],
    buildings: list[dict[str, Any]],
    bodies: dict[Any, set[int]],
) -> tuple[dict[str, Any], int] | None:
    """The dock that would berth a boat at local tile (x, y): on the same
    water body, within BOAT_REACH (Chebyshev), with a free berth. Nearest
    dock wins, ties keep ledger order (servingDock)."""
    berthed: dict[Any, int] = {}
    for b in buildings:
        if b.get("kind") == "fishboat":
            did = b.get("dockId")
            berthed[did] = berthed.get(did, 0) + 1
    best: dict[str, Any] | None = None
    best_dist: int | None = None
    for dock in buildings:
        if dock.get("kind") != "dock":
            continue
        if berthed.get(dock.get("id"), 0) >= BOATS_PER_DOCK:
            continue
        did = dock.get("id")
        body = bodies.get(did)
        if body is None:
            body = _dock_water_body(tiles, dock)
            bodies[did] = body
        if y * SIZE + x not in body:
            continue
        rw, rh = rotated_footprint("dock", int(dock.get("rot") or 0))
        dist = min(
            max(abs(x - (int(dock["i"]) + dx)), abs(y - (int(dock["j"]) + dy)))
            for dy in range(rh)
            for dx in range(rw)
        )
        if dist > BOAT_REACH:
            continue
        if best is not None and dist >= best_dist:
            continue
        best, best_dist = dock, dist
    return None if best is None else (best, best_dist)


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
    """Why a building cannot stand at this local spot — None if it can.
    Mirrors god.ts spotInvalid (plus foundAtCoords for founding)."""
    bodies = bodies if bodies is not None else {}
    on_water = kind == "fishboat"
    rw, rh = rotated_footprint(kind, rot)

    if kind == "town_hall" and not founded:
        # Founding: foundAtCoords checks the footprint only — in bounds
        # and dry on the founding window (world origin; see module note).
        if i < 0 or j < 0 or i + rw > SIZE or j + rh > SIZE:
            return "the town hall with its footprint does not fit at that corner"
        for y in range(j, j + rh):
            for x in range(i, i + rw):
                if tiles[y * SIZE + x] == WATER:
                    return "the town hall cannot rise on water"
        return None

    spots = [(x, y) for y in range(j, j + rh) for x in range(i, i + rw)]
    if not on_water:
        spots.extend(front_plaza_tiles(i, j, kind, rot))

    water_near = False
    for x, y in spots:
        if x < 0 or y < 0 or x >= SIZE or y >= SIZE:
            return "outside the plot with its plaza"
        k = y * SIZE + x
        t = tiles[k]
        if on_water:
            if buildings_map[k] == 1 or t != WATER:
                return "the boat needs free open water under every tile"
        elif buildings_map[k] == 1 or t in (WATER, CONCRETE, ROAD):
            return "the ground is taken (building, plaza or road) or water"
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < SIZE and 0 <= ny < SIZE and tiles[ny * SIZE + nx] == WATER:
                water_near = True
    if kind in NEEDS_WATER and not on_water and not water_near:
        return f"the {kind} demands water within reach, and none touches that spot"
    if kind == "dock":
        for x, y in road_strip_tiles(i, j, kind, rot):
            if x < 0 or y < 0 or x >= SIZE or y >= SIZE or tiles[y * SIZE + x] == WATER:
                return "the dock's road side must stand on dry land"
    if on_water:
        served = _serving_dock(i, j, tiles, buildings, bodies)
        if served is None:
            return "no dock serves this water (within 5 tiles, same water body, berth free)"
    return None


def _rots(kind: str) -> tuple[int, ...]:
    """Enumerated facings per kind: boats are rotation-invariant (1×1)."""
    return (0,) if kind == "fishboat" else (0, 1, 2, 3)


def candidates(kind: str, maps: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]]:
    """Every valid (i, j, rot) for `kind`, ordered best-first.

    Deterministic: same maps + state -> same order. Scoring mirrors the
    God's spirit: docks prefer the shore then road proximity; land
    buildings prefer road proximity; founding prefers the shore; boats
    prefer the nearest serving dock. Enumeration order (row-major, rot
    0..3) breaks ties.
    """
    tiles = _values(maps.get("roadsmap"))
    buildings_map = _values(maps.get("buildingsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    roads_present = any(t == ROAD for t in tiles)
    road_dt = _chebyshev_dt(tiles) if roads_present else None

    rots: tuple[int, ...] = (0,) if kind == "fishboat" else (0, 1, 2, 3)
    found: list[tuple[tuple[int, ...], dict[str, Any]]] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in _rots(kind):
                reason = validate(kind, i, j, rot, tiles, buildings_map, founded, buildings, bodies)
                if reason is not None:
                    continue
                x, y = god_coords(i, j, kind, rot)
                if kind == "fishboat":
                    served = _serving_dock(i, j, tiles, buildings, bodies)
                    dist = served[1] if served else _INF
                    key = (dist,)
                elif kind == "town_hall" and not founded:
                    water_near = _water_near(i, j, kind, rot, tiles)
                    key = (0 if water_near else 1,)
                else:
                    plaza = front_plaza_tiles(i, j, kind, rot)
                    prox = _INF if road_dt is None else min(
                        (road_dt[(py) * SIZE + px] for px, py in plaza if 0 <= px < SIZE and 0 <= py < SIZE),
                        default=_INF,
                    )
                    if kind in NEEDS_WATER:
                        water_near = _water_near(i, j, kind, rot, tiles)
                        key = (0 if water_near else 1, prox)
                    else:
                        key = (prox,)
                found.append((key, {"i": i, "j": j, "rot": rot, "x": x, "y": y, "facing": FACING[rot % 4]}))
    found.sort(key=lambda pair: pair[0])
    return [cand for _key, cand in found]


def _water_near(i: int, j: int, kind: str, rot: int, tiles: list[int]) -> bool:
    """Whether any footprint or plaza tile touches water (4-neighbours)."""
    rw, rh = rotated_footprint(kind, rot)
    spots = [(x, y) for y in range(j, j + rh) for x in range(i, i + rw)]
    spots.extend(front_plaza_tiles(i, j, kind, rot))
    for x, y in spots:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < SIZE and 0 <= ny < SIZE and tiles[ny * SIZE + nx] == WATER:
                return True
    return False


def find_spot(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
    skip: int = 0,
) -> dict[str, Any] | None:
    """The skip-th best valid spot for `kind`, or None with a reason.

    Returns {"i","j","rot","x","y","facing"} on success, or
    {"reason": "..."} when no (skip-th) spot exists. When nothing at all
    is valid, the reason reported is the first scanned spot's refusal —
    the most actionable diagnosis (e.g. the dock's road side is water).
    """
    cands = candidates(kind, maps, state)
    if skip < len(cands):
        return cands[skip]

    tiles = _values(maps.get("roadsmap"))
    buildings_map = _values(maps.get("buildingsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    # Diagnose by the deepest check a spot reached: a dock whose road side
    # is water, a boat with no serving dock, founding on water — more
    # actionable than "the ground is taken" at (0,0).
    priority = ("no dock serves", "road side", "cannot rise on water",
                "water within reach", "free open water")
    reasons: list[str] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in _rots(kind):
                reason = validate(kind, i, j, rot, tiles, buildings_map, founded, buildings, bodies)
                if reason is not None:
                    reasons.append(reason)
    for needle in priority:
        for reason in reasons:
            if needle in reason:
                return {"reason": f"no valid spot for {kind}: {reason}"}
    if reasons:
        return {"reason": f"no valid spot for {kind}: {reasons[0]}"}
    return {"reason": f"no valid spot for {kind} (only {len(cands)} candidate(s))"}
