"""Map payload access and terrain-distance helpers."""

from collections import deque
from typing import Any

from placement.constants import ROAD, SIZE, WATER, _INF


def _values(map_obj: Any) -> list[int]:
    """roadsmap/buildingsmap come as {values: [...]} from /agent/maps."""
    if isinstance(map_obj, dict):
        return list(map_obj.get("values") or [])
    return list(map_obj or [])


def _chebyshev_dt(tiles: list[int]) -> list[int]:
    """Chebyshev distance transform to the nearest ROAD tile (two-pass chamfer)."""
    dist = [0 if tiles[k] == ROAD else _INF for k in range(SIZE * SIZE)]
    _forward_chamfer(dist)
    _backward_chamfer(dist)
    return dist


def _forward_chamfer(dist: list[int]) -> None:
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


def _backward_chamfer(dist: list[int]) -> None:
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


def _height_spread(maps: dict[str, Any], i: int, j: int, rw: int, rh: int) -> float:
    """Max-min terrain height across a footprint's (rw+1)×(rh+1) vertices."""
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
    from placement.geometry import front_plaza_tiles, rotated_footprint

    rw, rh = rotated_footprint(kind, rot)
    spots = [(x, y) for y in range(j, j + rh) for x in range(i, i + rw)]
    spots.extend(front_plaza_tiles(i, j, kind, rot))
    for x, y in spots:
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < SIZE and 0 <= ny < SIZE and tiles[ny * SIZE + nx] == WATER:
                return True
    return False


def _jitter(i: int, j: int) -> float:
    """Deterministic tie-break flavour in [0, 1)."""
    h = (i * 374761393 + j * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) / 4294967296.0


def _distance_to(sources: set[tuple[int, int]]) -> list[int]:
    """4-connected BFS distance field from the given tiles (SIZE² unreachable)."""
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
