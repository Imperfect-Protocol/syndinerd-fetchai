"""Terrain roll: balls settle on weightmap local maxima."""

from typing import Any

from placement.constants import (
    ROLL_BALLS,
    ROLL_K_BEST,
    SIZE,
    _ROLL_NEIGHBOURS,
    _SLOPE_JITTER,
)
from placement.map_math import _distance_to, _jitter


class RollSampler:
    def __init__(self, picker: Any) -> None:
        self._picker = picker

    def spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        drawable = {
            (i, j) for (i, j), rots in self._picker.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        }
        if not drawable:
            return []
        terrain = self._terrain(drawable)
        resting = self._resting_spots(rng, terrain)
        ranked = sorted(resting.items(), key=lambda kv: (-kv[1], kv[0][1], kv[0][0]))
        return self._drawable_rests(ranked, drawable, tried)

    def _terrain(self, drawable: set[tuple[int, int]]) -> list[float]:
        dist = _distance_to(drawable)
        terrain = list(self._picker.weights)
        for k in range(SIZE * SIZE):
            i, j = k % SIZE, k // SIZE
            if (i, j) not in drawable:
                terrain[k] = -float(dist[k]) + _SLOPE_JITTER * _jitter(i, j)
        return terrain

    def _resting_spots(
        self,
        rng: Any,
        terrain: list[float],
    ) -> dict[tuple[int, int], float]:
        resting: dict[tuple[int, int], float] = {}
        for _ in range(ROLL_BALLS):
            k = rng.randrange(SIZE * SIZE)
            i, j = k % SIZE, k // SIZE
            i, j, w = self._roll(i, j, terrain)
            if w > resting.get((i, j), -1e18):
                resting[(i, j)] = w
        return resting

    def _roll(self, i: int, j: int, terrain: list[float]) -> tuple[int, int, float]:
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
                return i, j, w
            i, j, w = best_i, best_j, best_w

    def _drawable_rests(
        self,
        ranked: list[tuple[tuple[int, int], float]],
        drawable: set[tuple[int, int]],
        tried: frozenset[tuple[int, int, int]],
    ) -> list[dict[str, Any]]:
        spots: list[dict[str, Any]] = []
        for (i, j), _w in ranked:
            if (i, j) not in drawable:
                continue  # rested on a slope plateau (rare with the jitter)
            rots = [rot for rot in self._picker.by_tile[(i, j)] if (i, j, rot) not in tried]
            spots.append(self._picker._spot(i, j, rots[0]))
            if len(spots) >= ROLL_K_BEST:
                break
        return spots
