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

import hashlib
import math
import random
from pathlib import Path
from typing import Any, Iterable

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
    # nexus-phase-1-industry
    "farm": (9, 9),
    "factory": (5, 5),
    "shopping_mall": (7, 3),
    # nexus-phase-2-services
    "dentist": (2, 2),
    "hospital": (7, 3),
    "fire_services": (4, 2),
    "police": (2, 2),
    # nexus-phase-3-leisure
    "park": (3, 3),
    "cinema": (3, 2),
    "stadium": (7, 7),
    # nexus-phase-4-waterfront
    "tourist_ship": (1, 2),
    "car_mechanic": (2, 2),
}

# Assets that demand water within reach (ASSETS[kind].needsWater).
NEEDS_WATER = {"dock", "fishboat", "tourist_ship"}

# Vessels that float ON water (footprint only, no plaza, dock-served).
ON_WATER = {"fishboat", "tourist_ship"}

# Facing names, rot -> the side the building's front faces (facingName).
FACING = {0: "south", 1: "west", 2: "north", 3: "east"}

# Berths per dock: 4 fishing boats, 2 tourist ships (independent counters).
BOATS_PER_DOCK = 4
TOURIST_SHIPS_PER_DOCK = 2

# Boat mooring reach: Chebyshev distance from the dock footprint.
BOAT_REACH = 5

# Heat factors (NO_AUTOPLACE v1.1): how strongly each feature pushes the
# next placement's accumulated score — distance to the feature × factor.
# Roads count as features with their own factor; every other kind is 0.5.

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
    kind: str = "fishboat",
) -> tuple[dict[str, Any], int] | None:
    """The dock that would berth a vessel of `kind` at local tile (x, y):
    on the same water body, within BOAT_REACH (Chebyshev), with a free
    berth of that kind (4 fishboats or 2 tourist ships per dock,
    independent counters). Nearest dock wins, ties keep ledger order."""
    berthed: dict[Any, int] = {}
    for b in buildings:
        if b.get("kind") == kind:
            did = b.get("dockId")
            berthed[did] = berthed.get(did, 0) + 1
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
    on_water = kind in ON_WATER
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
        served = _serving_dock(i, j, tiles, buildings, bodies, kind)
        if served is None:
            return "no dock serves this water (within 5 tiles, same water body, berth free)"
    return None


def _rots(kind: str) -> tuple[int, ...]:
    """Enumerated facings per kind: boats are rotation-invariant (1×1)."""
    return (0,) if kind == "fishboat" else (0, 1, 2, 3)


def scan_tiles(kind: str, maps: dict[str, Any], state: dict[str, Any]) -> dict[tuple[int, int], tuple[int, ...]]:
    """One validity scan: tile -> the rots that would fit there (empty
    tuple = the tile is forbidden for this kind). Shared by the
    deterministic reference (candidates) and the weighted picker."""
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
                if validate(kind, i, j, rot, tiles, buildings_map, founded, buildings, bodies) is None
            )
    return fit


def candidates(kind: str, maps: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]]:
    """Every valid (i, j, rot) for `kind`, ordered best-first.

    Deterministic: same maps + state -> same order. Scoring mirrors the
    God's spirit: docks prefer the shore then road proximity; land
    buildings prefer road proximity; farm prefers grass then flat ground
    then road proximity; founding prefers the shore; boats prefer the
    nearest serving dock. Enumeration order (row-major, rot 0..3) breaks
    ties.
    """
    fit = scan_tiles(kind, maps, state)
    tiles = _values(maps.get("roadsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    roads_present = any(t == ROAD for t in tiles)
    road_dt = _chebyshev_dt(tiles) if roads_present else None

    found: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in fit.get((i, j), ()):
                x, y = god_coords(i, j, kind, rot)
                if kind in ON_WATER:
                    served = _serving_dock(i, j, tiles, buildings, bodies, kind)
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
                    elif kind == "farm":
                        # dry land, preferring grass (plains) then flat
                        # ground (small height spread), then road frontage
                        rw, rh = rotated_footprint(kind, rot)
                        grass = sum(
                            1 for yy in range(j, j + rh) for xx in range(i, i + rw)
                            if tiles[yy * SIZE + xx] == GRASS
                        )
                        key = (rw * rh - grass,
                               round(_height_spread(maps, i, j, rw, rh), 6),
                               prox)
                    else:
                        key = (prox,)
                found.append((key, {"i": i, "j": j, "rot": rot, "x": x, "y": y, "facing": FACING[rot % 4]}))
    found.sort(key=lambda pair: pair[0])
    return [cand for _key, cand in found]


def _height_spread(maps: dict[str, Any], i: int, j: int, rw: int, rh: int) -> float:
    """Max-min terrain height across a footprint's (rw+1)×(rh+1) vertices
    (the 49×49 per-vertex serverheightmap). 0 when the map is absent."""
    height = _values(maps.get("serverheightmap"))
    span = SIZE + 1
    if len(height) < span * span:
        return 0.0
    values = [
        float(height[(j + dv) * span + (i + du)])
        for dv in range(rh + 1) for du in range(rw + 1)
        if 0 <= i + du < span and 0 <= j + dv < span
    ]
    return max(values) - min(values) if values else 0.0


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


def _pick_seed(maps: dict[str, Any], state: dict[str, Any], kind: str, attempt: int) -> int:
    """Deterministic RNG seed from observable state: the same maps, day,
    kind and attempt always produce the same pick, while consecutive
    attempts (and later days/builds) walk different spots."""
    payload = f"{maps.get('seed')}|{maps.get('day', state.get('day'))}|{kind}|{attempt}"
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest()[:8], "big")


# The spatial heat/cold map constants (the specified pipeline).
MAP_SIZE = 48
MAX_RADIUS = 12
NO_FEATURE_DISTANCE = 49

HEAT_K = 6.0
HEAT_WIDTH = 4.0
MERGE_SENSITIVITY = 8.0


def square_outline_coords(r: int) -> list[tuple[int, int]]:
    """Every offset (u, v) satisfying max(abs(u), abs(v)) == r — the
    perimeter of the square of radius r."""
    return [
        (du, dv)
        for du in range(-r, r + 1)
        for dv in range(-r, r + 1)
        if max(abs(du), abs(dv)) == r
    ]


def scan_nearest(i: int, j: int, map_values: list, predicate) -> int:
    """Nearest-feature search: square perimeters in increasing radius,
    1 through MAX_RADIUS; coordinates outside the map are ignored; return
    the first matching radius; NO_FEATURE_DISTANCE when nothing is found.
    No distances are accumulated."""
    for r in range(1, MAX_RADIUS + 1):
        for du, dv in square_outline_coords(r):
            u, v = i + du, j + dv
            if 0 <= u < MAP_SIZE and 0 <= v < MAP_SIZE:
                if predicate(map_values[v * MAP_SIZE + u]):
                    return r
    return NO_FEATURE_DISTANCE


def building_predicate(value) -> bool:
    """The building occupancy predicate over the building map — the
    server's `bids` array (indexmap: 0 = empty, 1+ = building id):
    `value > 0` finds every building, including building id 1."""
    return value > 0


def invalid_predicate(value) -> bool:
    """The binary invalid-map predicate (value == 1)."""
    return value == 1


def relu_heat(d: float) -> float:
    """The heat influence over the raw distance to the nearest building:
    H(d) = ReLU(1 - |d-K|/W), peaking at K with width W.
    d <= 0 and the no-feature sentinel carry zero influence."""
    if d <= 0 or d == NO_FEATURE_DISTANCE:
        return 0.0
    return max(0.0, 1.0 - abs(d - HEAT_K) / HEAT_WIDTH)


def relu_cold(d: float) -> float:
    """The cold influence over the raw distance to the nearest invalid
    location: C(d) = ReLU(1 - d/R), decaying from 0 to R=MAX_RADIUS.
    d <= 0 and the no-feature sentinel carry zero influence; invalid cells
    are explicitly set to coldmap = 1.0 by the caller."""
    if d <= 0 or d == NO_FEATURE_DISTANCE:
        return 0.0
    return max(0.0, 1.0 - d / MAX_RADIUS)


def generate_maps(
    invalidmap: list[int],
    buildings_map: list,
) -> tuple[list[float], list[float], list[float]]:
    """Steps 4-7: the raw maps, the distributions and the sigmoid merge.

    For every cell:
        if invalidmap[i, j] == 0:
            heatmap[i, j] = scan_nearest(i, j, buildings_map, building_predicate)
            coldmap[i, j] = scan_nearest(i, j, invalidmap, invalid_predicate)
        else:
            heatmap[i, j] = 0
            coldmap[i, j] = 1
    then heatmap = ReLU heat(raw), coldmap = ReLU cold(raw),
    weightmap = 1 / (1 + exp(-MERGE_SENSITIVITY * (heat - cold)))."""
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


def export_uint8(map_data: list[float]) -> bytes:
    """The specified export: clip to [0, 1], scale by 255, rint, clamp,
    uint8 (numpy-free equivalent of the given np.clip/np.rint chain)."""
    return bytes(
        min(255, max(0, round(min(max(value, 0.0), 1.0) * 255.0)))
        for value in map_data
    )


def normalise_minmax(height_values: list[float]) -> list[float]:
    """The terrain heightmap's min-max normalisation to [0, 1] (unchanged
    by the heat/cold spec: the heightmap generation stays as it is)."""
    if not height_values:
        return []
    lo, hi = min(height_values), max(height_values)
    if hi <= lo:
        return [0.0] * len(height_values)
    span = hi - lo
    return [(value - lo) / span for value in height_values]


def maps_hex(picker: "HeatPicker") -> str:
    """The picker's maps as `name=0x…` uint8 hex tokens, for visual
    debugging (see tools/maptopng.py): the heatmap, the coldmap, the
    merged weightmap, the binary invalidmap (0/255) and the terrain
    heightmap (min-max normalised to [0, 1]; bright = high)."""
    parts = [
        "heat=0x" + export_uint8(picker.heat).hex(),
        "cold=0x" + export_uint8(picker.cold).hex(),
        "weight=0x" + export_uint8(picker.weights).hex(),
        "invalid=0x" + export_uint8(picker.invalidmap).hex(),
    ]
    if picker.height:
        parts.append("height=0x" + export_uint8(picker.height).hex())
    return " ".join(parts)


def _jitter(i: int, j: int) -> float:
    """Deterministic tie-break flavour in [0, 1) — the same hashableJitter
    shape the God uses — so the roll's slope never plateaus."""
    h = (i * 374761393 + j * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) / 4294967296.0


def _distance_to(sources: set[tuple[int, int]]) -> list[int]:
    """4-connected BFS distance field from the given tiles (SIZE² when
    unreachable)."""
    from collections import deque

    dist = [SIZE * SIZE] * (SIZE * SIZE)
    queue: deque[tuple[int, int]] = deque()
    for i, j in sources:
        dist[j * SIZE + i] = 0
        queue.append((i, j))
    while queue:
        i, j = queue.popleft()
        d = dist[j * SIZE + i] + 1
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ni, nj = i + di, j + dj
            if 0 <= ni < SIZE and 0 <= nj < SIZE and dist[nj * SIZE + ni] > d:
                dist[nj * SIZE + ni] = d
                queue.append((ni, nj))
    return dist


_MAPS_SEQ = [1]


def write_maps_file(directory: str, kind: str, picker: "HeatPicker") -> Path:
    """Write the placement maps as one `name=0x…` bundle file into
    `directory` (created if needed), named `<kind>-<seq>.txt` per process.
    tools/maptopng.py reads such a file directly."""
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    seq = _MAPS_SEQ[0]
    _MAPS_SEQ[0] += 1
    path = folder / f"{kind}-{seq:04d}.txt"
    header = f"# SyndiNERD placement maps kind={kind}\n"
    path.write_text(header + maps_hex(picker) + "\n", encoding="utf-8")
    return path


# The roll: the weightmap, inverted upside down, is a terrain — high
# weight is low ground. ROLL_BALLS balls drop on uniformly random squares
# and roll downhill (greedy steepest ascent on weight, the discrete
# gradient) until each rests in a local maximum; the pick is one of the
# ROLL_K_BEST best resting spots.
ROLL_BALLS = 10
ROLL_K_BEST = 3
# The wilderness slope under the balls: -(distance to the nearest
# drawable tile) plus this jitter (in [0, SLOPE_JITTER)).
_SLOPE_JITTER = 0.05

# The roll's neighbour order (8-connected); ties keep the first best.
_ROLL_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


DOCK_SAMPLE_POINTS = 3
DOCK_SAMPLE_BUILDINGS = 3


class HeatPicker:
    """Spot picker over the God-mirrored validity rules.

    The spatial maps follow the specified pipeline exactly:
      1. constants: MAP_SIZE 48, MAX_RADIUS 12, NO_FEATURE_DISTANCE 49,
         HEAT_K 6.0, HEAT_WIDTH 4.0, MERGE_SENSITIVITY 8.0;
      2. invalidmap[i, j] = 0 if valid(i, j) else 1 (uint8 file: 0/255);
      3. scan_nearest searches square perimeters (max(|du|, |dv|) == r)
         from radius 1 through MAX_RADIUS and returns the first matching
         radius — NO_FEATURE_DISTANCE (49) when nothing matches;
      4. valid cells scan for the nearest building (the building map,
         predicate value > 0) and the nearest invalid cell; invalid cells
         get heat = 0 and cold = 1;
      5. heatmap = ReLU(1 - |d - K|/W) — a tent peak at K, width W;
      6. coldmap = ReLU(1 - d/R) — a linear ramp decaying from 0 to R;
      7. weightmap = 1 / (1 + exp(-MERGE_SENSITIVITY * (heat - cold))) —
         heat-dominated → 1, cold-dominated → 0, equal → 0.5;
      then the picker draws on the weightmap: even attempts roll the
      terrain (balls seeking local maxima), odd attempts draw from the
      weightmap as a weighted distribution; whichever comes up empty, the
      other covers.

    Randomness is seeded from observable state (town seed, day, kind,
    attempt), so the same input always yields the same pick, while the
    caller's refusal ladder walks different spots per attempt.
    """

    def __init__(self, kind: str, maps: dict[str, Any], state: dict[str, Any]):
        self.kind = kind
        self.maps = maps
        self.state = state
        self.fit = scan_tiles(kind, maps, state)
        self.forbidden = frozenset(t for t, rots in self.fit.items() if not rots)
        # §2: the invalid map — binary, per this kind's validity
        self.invalidmap = [1 if (i, j) in self.forbidden else 0
                           for j in range(SIZE) for i in range(SIZE)]
        # the picker's drawable domain: every tile with a valid facing
        self.by_tile: dict[tuple[int, int], tuple[int, ...]] = {
            tile: rots for tile, rots in self.fit.items() if rots
        }
        # §4-§7: the specified spatial maps — the raw nearest-feature
        # scans over the building map (the server's indexmap: building id
        # per tile) and the invalid map, then the ReLU heat/cold and the
        # sigmoid merge. Docks and boats use cheaper special-case picking
        # and don't need the full heat/cold/weight fields.
        if kind == "dock" or kind in ON_WATER:
            self.heat = [0.0] * (SIZE * SIZE)
            self.cold = [float(v) for v in self.invalidmap]
            self.weights = [0.0] * (SIZE * SIZE)
        else:
            self.heat, self.cold, self.weights = generate_maps(
                self.invalidmap, _values(maps.get("indexmap")))
        # the terrain heightmap (the server's 49×49 per-vertex map),
        # normalised to [0, 1] for the visual bundle (unchanged)
        height_values = [float(v) for v in _values(maps.get("serverheightmap"))]
        self.height = normalise_minmax(height_values)

    def pick(
        self,
        exclude: Iterable[tuple[int, int, int]] = (),
        attempt: int = 0,
        rng: Any | None = None,
    ) -> dict[str, Any] | None:
        """One spot. Docks/boats use cheap special-case rules; other kinds
        use the 50-50 mix (roll / weighted draw) over the weightmap.
        None means nothing drawable remains at all."""
        if rng is None:
            rng = random.Random(_pick_seed(self.maps, self.state, self.kind, attempt))
        tried = frozenset((int(i), int(j), int(r)) for i, j, r in exclude)
        if self.kind == "dock":
            return self._pick_dock(rng, tried=tried)
        if self.kind in ON_WATER:
            return self._pick_boat(rng, tried=tried)
        primary, secondary = (self.roll_spots, self.draw_spots) if attempt % 2 == 0 \
            else (self.draw_spots, self.roll_spots)
        for technique in (primary, secondary):
            spots = technique(rng, tried=tried)
            if spots:
                return spots[rng.randrange(len(spots))]
        return None

    def _pick_dock(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> dict[str, Any] | None:
        """Dock: only the invalid map matters. Sample L random valid points,
        sample M random buildings, pick the valid point closest to one of
        those buildings (ties random). Falls back to any valid point."""
        valid_tiles = [
            (i, j, rots)
            for (i, j), rots in self.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        ]
        if not valid_tiles:
            return None
        points = [valid_tiles[rng.randrange(len(valid_tiles))] for _ in range(DOCK_SAMPLE_POINTS)]
        buildings = [
            b for b in (self.state.get("buildings") or [])
            if isinstance(b, dict) and "i" in b and "j" in b
        ]
        if not buildings:
            i, j, rots = points[0]
            usable = [rot for rot in rots if (i, j, rot) not in tried]
            return self._spot(i, j, usable[0])
        refs = [buildings[rng.randrange(len(buildings))] for _ in range(DOCK_SAMPLE_BUILDINGS)]

        def best_dist(tile: tuple[int, int, tuple[int, ...]]) -> int:
            i, j, _rots = tile
            return min(max(abs(i - int(b["i"])), abs(j - int(b["j"]))) for b in refs)

        best = min(best_dist(tile) for tile in points)
        choices = [tile for tile in points if best_dist(tile) == best]
        i, j, rots = choices[rng.randrange(len(choices))]
        usable = [rot for rot in rots if (i, j, rot) not in tried]
        return self._spot(i, j, usable[0])

    def _pick_boat(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> dict[str, Any] | None:
        """Boat/tourist ship: pick a random valid point (water served by a dock)."""
        valid_tiles = [
            (i, j) for (i, j), rots in self.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        ]
        if not valid_tiles:
            return None
        i, j = valid_tiles[rng.randrange(len(valid_tiles))]
        usable = [rot for rot in self.by_tile[(i, j)] if (i, j, rot) not in tried]
        return self._spot(i, j, usable[0])

    def roll_spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        """The roll (v1.5): drop ROLL_BALLS balls on uniformly random
        squares and roll each to a local maximum of the weightmap (the
        discrete gradient: move to the best 8-connected neighbour while it
        weighs more). Resting spots are deduped and ranked best-first;
        only drawable tiles (legal facing, not excluded) are returned, at
        most ROLL_K_BEST.

        The terrain under the balls: the weightmap on drawable tiles;
        everywhere else a slope of `-(distance to the nearest drawable
        tile) plus a tiny deterministic jitter` — legal weights always
        sit above the slope, so balls dropped in forbidden wilderness
        roll toward the town instead of stalling."""
        drawable = {
            (i, j) for (i, j), rots in self.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        }
        if not drawable:
            return []
        dist = _distance_to(drawable)
        terrain = list(self.weights)
        for k in range(SIZE * SIZE):
            i, j = k % SIZE, k // SIZE
            if (i, j) not in drawable:
                terrain[k] = -float(dist[k]) + _SLOPE_JITTER * _jitter(i, j)
        resting: dict[tuple[int, int], float] = {}
        for _ in range(ROLL_BALLS):
            k = rng.randrange(SIZE * SIZE)
            i, j = k % SIZE, k // SIZE
            w = terrain[j * SIZE + i]
            while True:
                best_i, best_j, best_w = i, j, w
                for di, dj in _ROLL_NEIGHBOURS:
                    ni, nj = i + di, j + dj
                    if not (0 <= ni < SIZE and 0 <= nj < SIZE):
                        continue
                    nw = terrain[nj * SIZE + ni]
                    if nw > best_w:
                        best_i, best_j, best_w = ni, nj, nw
                if (best_i, best_j) == (i, j):
                    break  # local maximum reached
                i, j, w = best_i, best_j, best_w
            if w > resting.get((i, j), -1e18):
                resting[(i, j)] = w
        ranked = sorted(resting.items(), key=lambda kv: (-kv[1], kv[0][1], kv[0][0]))
        spots: list[dict[str, Any]] = []
        for (i, j), _w in ranked:
            if (i, j) not in drawable:
                continue  # rested on a slope plateau (rare with the jitter)
            rots = [rot for rot in self.by_tile[(i, j)] if (i, j, rot) not in tried]
            spots.append(self._spot(i, j, rots[0]))
            if len(spots) >= ROLL_K_BEST:
                break
        return spots

    def draw_spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        """The weighted draw (v1.4): one spot sampled from the weightmap
        as a distribution (weights clamped at 0 — all-negative landscapes
        draw nothing and the roll covers instead). Excluded (i, j, rot)
        never drawn."""
        items: list[tuple[tuple[int, int], float, int]] = []
        for (i, j), rots in self.by_tile.items():
            usable = [rot for rot in rots if (i, j, rot) not in tried]
            if not usable:
                continue
            w = self.weights[j * SIZE + i]
            if w <= 0:
                continue
            items.append(((i, j), w, usable[0]))
        if not items:
            return []
        items.sort(key=lambda item: (item[0][1], item[0][0]))  # row-major
        r = rng.random() * sum(w for _tile, w, _rot in items)
        acc = 0.0
        for (i, j), w, rot in items:
            acc += w
            if r < acc:
                return [self._spot(i, j, rot)]
        return [self._spot(*items[-1][0], items[-1][2])]

    def _spot(self, i: int, j: int, rot: int) -> dict[str, Any]:
        x, y = god_coords(i, j, self.kind, rot)
        return {"i": i, "j": j, "rot": rot, "x": x, "y": y, "facing": FACING[rot % 4]}


def pick_spot(
    kind: str,
    maps: dict[str, Any],
    state: dict[str, Any],
    exclude: Iterable[tuple[int, int, int]] = (),
    attempt: int = 0,
) -> dict[str, Any] | None:
    """One weighted-random spot for `kind` (see HeatPicker). Convenience
    wrapper that builds the picker per call; the loop should reuse a
    HeatPicker across a step's attempts."""
    return HeatPicker(kind, maps, state).pick(exclude, attempt)
