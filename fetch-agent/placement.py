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

import hashlib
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
}

# Assets that demand water within reach (ASSETS[kind].needsWater).
NEEDS_WATER = {"dock", "fishboat"}

# Facing names, rot -> the side the building's front faces (facingName).
FACING = {0: "south", 1: "west", 2: "north", 3: "east"}

# Berths per dock (god.ts: max 4 boats per dock).
BOATS_PER_DOCK = 4

# Boat mooring reach: Chebyshev distance from the dock footprint.
BOAT_REACH = 5

# Heat factors (NO_AUTOPLACE v1.1): how strongly each feature pushes the
# next placement's accumulated score — distance to the feature × factor.
# Roads count as features with their own factor; every other kind is 0.5.
HEAT_FACTORS = {"house": 1.0, "town_hall": 2.0, "market": 1.5, "road": 0.5}
DEFAULT_HEAT_FACTOR = 0.5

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
    buildings prefer road proximity; founding prefers the shore; boats
    prefer the nearest serving dock. Enumeration order (row-major, rot
    0..3) breaks ties.
    """
    fit = scan_tiles(kind, maps, state)
    tiles = _values(maps.get("roadsmap"))
    buildings = list(state.get("buildings") or [])
    founded = bool(state.get("founded"))
    bodies: dict[Any, set[int]] = {}
    roads_present = any(t == ROAD for t in tiles)
    road_dt = _chebyshev_dt(tiles) if roads_present else None

    found: list[tuple[tuple[int, ...], dict[str, Any]]] = []
    for j in range(SIZE):
        for i in range(SIZE):
            for rot in fit.get((i, j), ()):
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


def heat_field(maps: dict[str, Any], state: dict[str, Any]) -> list[float]:
    """Step 1 of the heat pipeline: the 48×48 accumulated score (x).

    Every building contributes `distance × factor(kind)` and every road
    tile `distance × 0.5` — Manhattan distance in tiles to the feature's
    footprint (an axis-aligned interval per axis, so the field is exact
    and separable) — accumulated over the whole plot. The picker then
    normalises by the plot's mean heat (step 2) and curves it (step 3).
    When the plot holds no buildings at all (an unfounded town), the
    field is the distance from the plot's centre.

    Computed separably: x(i, j) = Σ_f f_factor·(dx_f(i) + dy_f(j)).
    """
    tiles = _values(maps.get("roadsmap"))
    buildings = list(state.get("buildings") or [])
    col_term = [0.0] * SIZE
    row_term = [0.0] * SIZE
    any_feature = False

    def add_interval(term: list[float], lo: int, hi: int, factor: float) -> None:
        nonlocal any_feature
        lo = max(0, lo)
        hi = min(SIZE - 1, hi)
        if lo > hi:
            return
        any_feature = True
        for x in range(SIZE):
            if x < lo:
                term[x] += factor * (lo - x)
            elif x > hi:
                term[x] += factor * (x - hi)

    for b in buildings:
        rw, rh = FOOTPRINTS.get(str(b.get("kind") or ""), (1, 1))
        rot = int(b.get("rot") or 0)
        rw, rh = (rw, rh) if rot % 2 == 0 else (rh, rw)
        i, j = int(b.get("i") or 0), int(b.get("j") or 0)
        factor = HEAT_FACTORS.get(str(b.get("kind") or ""), DEFAULT_HEAT_FACTOR)
        add_interval(col_term, i, i + rw - 1, factor)
        add_interval(row_term, j, j + rh - 1, factor)
    for k, t in enumerate(tiles):
        if t == ROAD:
            a, b_ = k % SIZE, k // SIZE
            add_interval(col_term, a, a, HEAT_FACTORS["road"])
            add_interval(row_term, b_, b_, HEAT_FACTORS["road"])
    if not any_feature:
        centre = (SIZE - 1) / 2.0
        return [abs(k % SIZE - centre) + abs(k // SIZE - centre) for k in range(SIZE * SIZE)]
    return [col_term[k % SIZE] + row_term[k // SIZE] for k in range(SIZE * SIZE)]


def _pick_seed(maps: dict[str, Any], state: dict[str, Any], kind: str, attempt: int) -> int:
    """Deterministic RNG seed from observable state: the same maps, day,
    kind and attempt always produce the same pick, while consecutive
    attempts (and later days/builds) walk different spots."""
    payload = f"{maps.get('seed')}|{maps.get('day', state.get('day'))}|{kind}|{attempt}"
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest()[:8], "big")


# The response curve's reference (NO_AUTOPLACE v1.3): a FRACTION of the
# plot's mean accumulated heat. After mean-normalisation the field's
# average is exactly 1.0, so MIN_HEAT = 0.1 peaks the draw at squares
# whose accumulated score is 10% of the plot's average.
MIN_HEAT = 0.14


# The response curves' constants (NO_AUTOPLACE v1.4/v1.6):
# - MIN_HEAT is a FRACTION of the plot's mean accumulated heat: after
#   mean-normalisation the field's average is exactly 1.0, so MIN_HEAT =
#   0.2 peaks the heat response where the score is 20% of the average.
# - HEAT_WIDTH / COLD_WIDTH are the Lorentzian widths. COLD_WIDTH sets how
#   far the forbidden-area repulsion reaches: 1 decays fast (tight halo),
#   4 spreads buildings apart (the user's "everything is too close").
MIN_HEAT = 0.2
HEAT_WIDTH = 1.0
COLD_WIDTH = 4.0

# The roll (NO_AUTOPLACE v1.5): the weightmap, inverted upside down, is a
# terrain — high weight is low ground. ROLL_BALLS balls drop on uniformly
# random squares and roll downhill (greedy steepest ascent on weight, the
# discrete gradient) until each rests in a local maximum; the pick is one
# of the ROLL_K_BEST best resting spots. Forbidden tiles and already-
# refused spots are craters the balls roll away from.
ROLL_BALLS = 10
ROLL_K_BEST = 3
# The wilderness slope under the balls: -(distance to the nearest
# drawable tile) plus this jitter (in [0, SLOPE_JITTER)). Legal weights
# never dip below -1, so a slope at distance >= 1 always sits below every
# drawable tile and balls roll into the legal region.
_SLOPE_JITTER = 0.05

# The roll's neighbour order (8-connected); ties keep the first best.
_ROLL_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def heat_response(h: float) -> float:
    """Step 5: invert the normalised heat map —
    HEAT_WIDTH / ((h - MIN_HEAT)² + HEAT_WIDTH)."""
    return HEAT_WIDTH / ((h - MIN_HEAT) ** 2 + HEAT_WIDTH)


def cold_response(c: float) -> float:
    """Step 6: invert the normalised cold map —
    COLD_WIDTH / (c² + COLD_WIDTH); the penalty peaks ON the forbidden
    tiles (c = 0) and decays outward."""
    return COLD_WIDTH / (c * c + COLD_WIDTH)


def mean_normalise(raw: list[float]) -> tuple[list[float], float]:
    """Divide a field by its mean (total / SIZE²); zeros when empty."""
    total = sum(raw)
    mean = total / (SIZE * SIZE)
    if mean <= 0:
        return [0.0] * len(raw), 0.0
    return [h / mean for h in raw], mean


def normalise_heat(raw: list[float]) -> tuple[list[float], float]:
    """Step 3 for the heat field (kept as the tested public name)."""
    return mean_normalise(raw)


def cold_field(forbidden: set[tuple[int, int]]) -> tuple[list[float], float]:
    """Step 2: the cold map — accumulated distance (factor 1) from every
    forbidden tile, with the field's total tracked for normalisation."""
    col = [0.0] * SIZE
    row = [0.0] * SIZE
    for i, j in forbidden:
        for x in range(SIZE):
            col[x] += abs(x - i)
            row[x] += abs(x - j)
    field = [col[k % SIZE] + row[k // SIZE] for k in range(SIZE * SIZE)]
    return field, sum(field)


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


def quantise_to_uint8(values: list[float]) -> bytes:
    """Min-max scale a float field into 0..255 bytes (for visual logs)."""
    if not values:
        return b""
    lo, hi = min(values), max(values)
    if hi <= lo:
        return bytes(len(values))
    span = hi - lo
    return bytes(round(255 * (v - lo) / span) for v in values)


def maps_hex(picker: "HeatPicker") -> str:
    """The picker's three maps as `name=0x…` uint8 hex tokens, for visual
    debugging (see tools/maptopng.py): the heat response, the cold
    response and the combined weight map — each min-max scaled to 0..255
    (bright = high)."""
    parts = [
        "heat=0x" + quantise_to_uint8(picker.heat).hex(),
        "cold=0x" + quantise_to_uint8(picker.cold).hex(),
        "weight=0x" + quantise_to_uint8(picker.weights).hex(),
    ]
    return " ".join(parts)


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


_MAPS_SEQ = [1]


class HeatPicker:
    """Spot picker over the God-mirrored validity rules.

    The placement pipeline (NO_AUTOPLACE v1.5):
      1. accumulate each feature's distance × factor into the heat map
         (house 1, town hall 2, market 1.5, roads 0.5, others 0.5); an
         empty plot fills with the distance from the plot's centre;
      2. accumulate the cold map: distance (factor 1) from every FORBIDDEN
         tile (a tile no facing of this kind may occupy);
      3. normalise the heat map by the plot's mean heat (total/2304);
      4. normalise the cold map by its own mean;
      5. invert the heat map: HEAT_WIDTH / ((h - MIN_HEAT)² + HEAT_WIDTH);
      6. invert the cold map: COLD_WIDTH / (c² + COLD_WIDTH);
      7. weightmap = heat - cold, clamped at 0, forbidden tiles zeroed;
      8. THE 50-50 MIX (v1.6): even attempts roll the terrain (v1.5),
         odd attempts draw one square from the weightmap as a weighted
         distribution (v1.4); whichever comes up empty, the other covers.
         Excluded spots are filtered/cratered in both. Randomness is
         seeded from observable state (town seed, day, kind, attempt) —
         random-feeling but reproducible.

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
        # steps 1 + 3: accumulated heat, mean-normalised
        self.raw = heat_field(maps, state)
        normalised, self.mean_heat = mean_normalise(self.raw)
        # steps 2 + 4: the cold field, mean-normalised (none when the plot
        # has no forbidden tiles at all)
        cold_raw, self.total_cold = cold_field(self.forbidden)
        if self.total_cold > 0:
            cold_norm, _mean_cold = mean_normalise(cold_raw)
        else:
            cold_norm = [0.0] * (SIZE * SIZE)
        # steps 5 + 6: the response curves
        self.heat = [heat_response(h) for h in normalised]
        self.cold = [cold_response(c) for c in cold_norm] if self.total_cold > 0 \
            else [0.0] * (SIZE * SIZE)
        # step 7: weightmap = heat - cold (the terrain; may dip below zero —
        # the roll treats those as slopes, not flats). Forbidden tiles are
        # zeroed in the observable map and become craters in the roll.
        self.weights = [self.heat[k] - self.cold[k] for k in range(SIZE * SIZE)]
        for i, j in self.forbidden:
            self.weights[j * SIZE + i] = 0.0
        # step 8's roll domain: every tile with a valid facing
        self.by_tile: dict[tuple[int, int], tuple[int, ...]] = {
            tile: rots for tile, rots in self.fit.items() if rots
        }

    def pick(
        self,
        exclude: Iterable[tuple[int, int, int]] = (),
        attempt: int = 0,
        rng: Any | None = None,
    ) -> dict[str, Any] | None:
        """One spot via the 50-50 mix (v1.6): even attempts roll (v1.5),
        odd attempts draw from the weightmap (v1.4). Whichever technique
        comes up empty, the other covers; None means nothing drawable
        remains at all."""
        if rng is None:
            rng = random.Random(_pick_seed(self.maps, self.state, self.kind, attempt))
        tried = frozenset((int(i), int(j), int(r)) for i, j, r in exclude)
        primary, secondary = (self.roll_spots, self.draw_spots) if attempt % 2 == 0 \
            else (self.draw_spots, self.roll_spots)
        for technique in (primary, secondary):
            spots = technique(rng, tried=tried)
            if spots:
                return spots[rng.randrange(len(spots))]
        return None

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
