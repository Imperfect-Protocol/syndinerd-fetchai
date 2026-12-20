"""Boat/tourist-ship spot sampling: random valid served water tile."""

from typing import Any


class WaterSampler:
    def __init__(self, picker: Any) -> None:
        self._picker = picker

    def pick(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> dict[str, Any] | None:
        valid_tiles = [
            (i, j) for (i, j), rots in self._picker.by_tile.items()
            if any((i, j, rot) not in tried for rot in rots)
        ]
        if not valid_tiles:
            return None
        i, j = valid_tiles[rng.randrange(len(valid_tiles))]
        usable = [rot for rot in self._picker.by_tile[(i, j)] if (i, j, rot) not in tried]
        return self._picker._spot(i, j, usable[0])
