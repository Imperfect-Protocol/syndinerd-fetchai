"""Spot picker over the God-mirrored validity rules."""

import random
from typing import Any, Iterable

from placement.candidates import scan_tiles
from placement.constants import FACING, ON_WATER, SIZE
from placement.dock_sampler import DockSampler
from placement.draw_sampler import DrawSampler
from placement.geometry import god_coords
from placement.heat_math import generate_maps, normalise_minmax
from placement.map_math import _values
from placement.pick_seed import _pick_seed
from placement.roll_sampler import RollSampler
from placement.water_sampler import WaterSampler


class HeatPicker:
    """Spot picker over the God-mirrored validity rules.

    Builds the specified invalid/heat/cold/weight maps and draws from the
    weightmap: even attempts roll the terrain (balls seeking local maxima),
    odd attempts draw from the weightmap as a weighted distribution;
    whichever comes up empty, the other covers. Docks and boats use cheaper
    special-case sampling.
    """

    def __init__(self, kind: str, maps: dict[str, Any], state: dict[str, Any]):
        self.kind = kind
        self.maps = maps
        self.state = state
        self.fit = scan_tiles(kind, maps, state)
        self.forbidden = frozenset(t for t, rots in self.fit.items() if not rots)
        self.invalidmap = [
            1 if (i, j) in self.forbidden else 0
            for j in range(SIZE) for i in range(SIZE)
        ]
        self.by_tile: dict[tuple[int, int], tuple[int, ...]] = {
            tile: rots for tile, rots in self.fit.items() if rots
        }
        if kind == "dock" or kind in ON_WATER:
            self.heat = [0.0] * (SIZE * SIZE)
            self.cold = [float(v) for v in self.invalidmap]
            self.weights = [0.0] * (SIZE * SIZE)
        else:
            self.heat, self.cold, self.weights = generate_maps(
                self.invalidmap, _values(maps.get("indexmap")))
        height_values = [float(v) for v in _values(maps.get("serverheightmap"))]
        self.height = normalise_minmax(height_values)
        self._roller = RollSampler(self)
        self._drawer = DrawSampler(self)
        self._dock_sampler = DockSampler(self)
        self._water_sampler = WaterSampler(self)

    def pick(
        self,
        exclude: Iterable[tuple[int, int, int]] = (),
        attempt: int = 0,
        rng: Any | None = None,
    ) -> dict[str, Any] | None:
        """One spot; None means nothing drawable remains at all."""
        if rng is None:
            rng = random.Random(_pick_seed(self.maps, self.state, self.kind, attempt))
        tried = frozenset((int(i), int(j), int(r)) for i, j, r in exclude)
        if self.kind == "dock":
            return self._pick_dock(rng, tried=tried)
        if self.kind in ON_WATER:
            return self._pick_boat(rng, tried=tried)
        primary, secondary = (
            (self.roll_spots, self.draw_spots) if attempt % 2 == 0
            else (self.draw_spots, self.roll_spots)
        )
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
        return self._dock_sampler.pick(rng, tried=tried)

    def _pick_boat(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> dict[str, Any] | None:
        return self._water_sampler.pick(rng, tried=tried)

    def roll_spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        return self._roller.spots(rng, tried=tried)

    def draw_spots(
        self,
        rng: Any,
        tried: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> list[dict[str, Any]]:
        return self._drawer.spots(rng, tried=tried)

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
    """One weighted-random spot for `kind` (convenience wrapper)."""
    return HeatPicker(kind, maps, state).pick(exclude, attempt)
