"""Weighted draw: one spot sampled from the weightmap distribution."""

from typing import Any

from placement.constants import SIZE


class DrawSampler:
    def __init__(self, picker: Any) -> None:
        self._picker = picker

    def spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        items = self._items(tried)
        if not items:
            return []
        items.sort(key=lambda item: (item[0][1], item[0][0]))  # row-major
        target = rng.random() * sum(weight for _tile, weight, _rot in items)
        return self._select(items, target)

    def _items(
        self,
        tried: frozenset[tuple[int, int, int]],
    ) -> list[tuple[tuple[int, int], float, int]]:
        items: list[tuple[tuple[int, int], float, int]] = []
        for (i, j), rots in self._picker.by_tile.items():
            usable = [rot for rot in rots if (i, j, rot) not in tried]
            if not usable:
                continue
            weight = self._picker.weights[j * SIZE + i]
            if weight <= 0:
                continue
            items.append(((i, j), weight, usable[0]))
        return items

    def _select(
        self,
        items: list[tuple[tuple[int, int], float, int]],
        target: float,
    ) -> list[dict[str, Any]]:
        accumulated = 0.0
        for (i, j), weight, rot in items:
            accumulated += weight
            if target < accumulated:
                return [self._picker._spot(i, j, rot)]
        (i, j), _weight, rot = items[-1]
        return [self._picker._spot(i, j, rot)]
