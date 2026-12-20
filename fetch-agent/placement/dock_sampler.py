"""Dock spot sampling: valid point closest to sampled buildings."""

from typing import Any

from placement.constants import DOCK_SAMPLE_BUILDINGS, DOCK_SAMPLE_POINTS


class DockSampler:
    def __init__(self, picker: Any) -> None:
        self._picker = picker

    def pick(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> dict[str, Any] | None:
        valid_tiles = self._valid_tiles(tried)
        if not valid_tiles:
            return None
        points = [valid_tiles[rng.randrange(len(valid_tiles))]
                  for _ in range(DOCK_SAMPLE_POINTS)]
        buildings = self._buildings()
        if not buildings:
            return self._first_usable(points[0], tried)
        refs = [buildings[rng.randrange(len(buildings))]
                for _ in range(DOCK_SAMPLE_BUILDINGS)]
        best_tile = self._closest_tile(points, refs, rng)
        return self._first_usable(best_tile, tried)

    def _valid_tiles(
        self,
        tried: frozenset[tuple[int, int, int]],
    ) -> list[tuple[int, int, tuple[int, ...]]]:
        return [
            (i, j, rots)
            for (i, j), rots in self._picker.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        ]

    def _buildings(self) -> list[dict[str, Any]]:
        return [
            building for building in (self._picker.state.get("buildings") or [])
            if isinstance(building, dict) and "i" in building and "j" in building
        ]

    def _closest_tile(
        self,
        points: list[tuple[int, int, tuple[int, ...]]],
        refs: list[dict[str, Any]],
        rng: Any,
    ) -> tuple[int, int, tuple[int, ...]]:
        def best_dist(tile: tuple[int, int, tuple[int, ...]]) -> int:
            i, j, _rots = tile
            return min(
                max(abs(i - int(building["i"])), abs(j - int(building["j"])))
                for building in refs
            )

        best = min(best_dist(tile) for tile in points)
        choices = [tile for tile in points if best_dist(tile) == best]
        return choices[rng.randrange(len(choices))]

    def _first_usable(
        self,
        tile: tuple[int, int, tuple[int, ...]],
        tried: frozenset[tuple[int, int, int]],
    ) -> dict[str, Any]:
        i, j, rots = tile
        usable = [rot for rot in rots if (i, j, rot) not in tried]
        return self._picker._spot(i, j, usable[0])
