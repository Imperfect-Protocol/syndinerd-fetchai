"""Unit tests for the deterministic placement picker (AGENT-2).

Fixtures are small server-map payloads: all-land, a coast with a sea on
the east edge, roads, plazas and stamped buildings. The picker must
mirror the God's rules (god.ts) and be fully deterministic.
"""

import unittest

import placement


def _map(values: list[int]) -> dict:
    return {"width": placement.SIZE, "height": placement.SIZE,
            "format": "u8-row-major", "values": values}


def _maps(tiles: list[int], buildings: list[int] | None = None) -> dict:
    return {
        "ok": True,
        "roadsmap": _map(tiles),
        "buildingsmap": _map(buildings if buildings is not None else [0] * (placement.SIZE * placement.SIZE)),
        "indexmap": _map([0] * (placement.SIZE * placement.SIZE)),
        "serverheightmap": {"width": 49, "height": 49, "format": "float32-row-major",
                            "values": [0.5] * (49 * 49)},
        "buildingsById": {},
        "labels": {},
    }


def all_grass() -> list[int]:
    return [placement.GRASS] * (placement.SIZE * placement.SIZE)


def coast_land() -> list[int]:
    """Land with a sea on the east edge: water for i >= 44."""
    tiles = [placement.GRASS] * (placement.SIZE * placement.SIZE)
    for j in range(placement.SIZE):
        for i in range(44, placement.SIZE):
            tiles[j * placement.SIZE + i] = placement.WATER
    return tiles


def island_sea() -> list[int]:
    """One dry tile in a sea: water everywhere except (i=20, j=20)."""
    tiles = [placement.WATER] * (placement.SIZE * placement.SIZE)
    tiles[20 * placement.SIZE + 20] = placement.GRASS
    return tiles


def founded_state(buildings: list[dict] | None = None) -> dict:
    return {"founded": True, "buildings": buildings or []}


class CoordConversionTests(unittest.TestCase):
    def test_god_coords_matches_live_verified_placement(self) -> None:
        # Live check (2026-12-17): `build car park at 5 6` placed a
        # car_park (2x2, rot 0) at local (42, 5).
        self.assertEqual(placement.god_coords(42, 5, "car_park", 0), (5, 6))

    def test_god_coords_round_trip(self) -> None:
        for kind, (w, _d) in placement.FOOTPRINTS.items():
            for rot in (0, 1, 2, 3):
                rw, _ = placement.rotated_footprint(kind, rot)
                for i, j in ((0, 0), (10, 7), (placement.SIZE - rw, placement.SIZE - 1)):
                    x, y = placement.god_coords(i, j, kind, rot)
                    self.assertEqual(placement.SIZE - x - rw + 1, i)
                    self.assertEqual(y, j + 1)
                    self.assertTrue(1 <= x <= placement.SIZE and 1 <= y <= placement.SIZE)

    def test_rotated_footprint_and_plaza_shape(self) -> None:
        self.assertEqual(placement.rotated_footprint("house", 0), (3, 2))
        self.assertEqual(placement.rotated_footprint("house", 1), (2, 3))
        # rot 0 front is south: plaza strip runs along i under j + rh
        plaza = placement.front_plaza_tiles(5, 5, "house", 0)
        self.assertEqual(plaza, [(5, 7), (6, 7), (7, 7)])
        # rot 1 front is west: plaza strip at i - 1, across the depth
        plaza_west = placement.front_plaza_tiles(5, 5, "house", 1)
        self.assertEqual(plaza_west, [(4, 5), (4, 6), (4, 7)])
        # road strip is one beyond the plaza
        strip = placement.road_strip_tiles(5, 5, "house", 0)
        self.assertEqual(strip, [(5, 8), (6, 8), (7, 8)])


class HousePlacementTests(unittest.TestCase):
    def test_house_lands_on_free_ground(self) -> None:
        maps = _maps(all_grass())
        spot = placement.find_spot("house", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # first valid candidate in row-major order with no roads/water:
        # (i=0, j=0, rot=0) — footprint 3x2 + plaza south all on grass
        self.assertEqual((spot["i"], spot["j"], spot["rot"]), (0, 0, 0))
        self.assertEqual(placement.god_coords(spot["i"], spot["j"], "house", 0), (spot["x"], spot["y"]))

    def test_house_avoids_occupied_and_plaza_tiles(self) -> None:
        tiles = all_grass()
        buildings = [0] * (placement.SIZE * placement.SIZE)
        # an occupied footprint + a plaza tile right where candidate #1 sits
        for (x, y) in [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1), (0, 2), (1, 2), (2, 2)]:
            k = y * placement.SIZE + x
            buildings[k] = 1
            tiles[k] = placement.CONCRETE
        maps = _maps(tiles, buildings)
        spot = placement.find_spot("house", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # the chosen footprint + plaza must touch none of the taken tiles
        rw, rh = placement.rotated_footprint("house", spot["rot"])
        claimed = [(x, y) for y in range(spot["j"], spot["j"] + rh)
                   for x in range(spot["i"], spot["i"] + rw)]
        claimed += placement.front_plaza_tiles(spot["i"], spot["j"], "house", spot["rot"])
        for (x, y) in claimed:
            k = y * placement.SIZE + x
            self.assertEqual(buildings[k], 0)
            self.assertNotIn(tiles[k], (placement.WATER, placement.CONCRETE, placement.ROAD))

    def test_house_prefers_road_proximity(self) -> None:
        tiles = all_grass()
        # a road running along j = 24
        for i in range(placement.SIZE):
            tiles[24 * placement.SIZE + i] = placement.ROAD
        maps = _maps(tiles)
        cands = placement.candidates("house", maps, founded_state())
        self.assertTrue(cands)
        best = cands[0]
        # the best spot's plaza must touch the road row (prox 1) or be on it
        rw, rh = placement.rotated_footprint("house", best["rot"])
        plaza = placement.front_plaza_tiles(best["i"], best["j"], "house", best["rot"])
        self.assertTrue(any(py in (23, 24, 25) for _px, py in plaza))

    def test_deterministic_same_input_same_candidates(self) -> None:
        maps = _maps(coast_land())
        first = placement.candidates("house", maps, founded_state())
        second = placement.candidates("house", maps, founded_state())
        self.assertEqual(first, second)


class DockPlacementTests(unittest.TestCase):
    def test_dock_needs_water_and_dry_road_side(self) -> None:
        maps = _maps(coast_land())
        spot = placement.find_spot("dock", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # footprint on dry land with a water neighbour
        self.assertNotEqual(tiles_at(coast_land(), spot["i"], spot["j"]), placement.WATER)
        self.assertTrue(placement._water_near(spot["i"], spot["j"], "dock", spot["rot"], coast_land()))
        # road strip fully on dry land
        for (x, y) in placement.road_strip_tiles(spot["i"], spot["j"], "dock", spot["rot"]):
            self.assertNotEqual(coast_land()[y * placement.SIZE + x], placement.WATER)

    def test_dock_refuses_when_every_road_side_is_water(self) -> None:
        # the original auto-place failure shape: a 2-tile peninsula — the
        # dock's footprint AND front plaza fit, but the road strip (one
        # beyond the plaza) is water, so the dock is impossible
        tiles = [placement.WATER] * (placement.SIZE * placement.SIZE)
        tiles[10 * placement.SIZE + 30] = placement.GRASS
        tiles[11 * placement.SIZE + 30] = placement.GRASS
        maps = _maps(tiles)
        spot = placement.find_spot("dock", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertIn("reason", spot)
        self.assertIn("road side", spot["reason"])


def tiles_at(tiles: list[int], i: int, j: int) -> int:
    return tiles[j * placement.SIZE + i]


class BoatPlacementTests(unittest.TestCase):
    def _town_with_dock(self) -> tuple[dict, dict, int]:
        tiles = coast_land()
        # a dock on the shore at local (43, 10), rot 3 (front east — its
        # road strip would be water, but boats do not check the strip)
        dock = {"id": 1, "kind": "dock", "i": 43, "j": 10, "rot": 3}
        maps = _maps(tiles)
        state = founded_state([dock])
        return tiles, maps, state

    def test_boat_floats_near_serving_dock(self) -> None:
        _tiles, maps, state = self._town_with_dock()
        spot = placement.find_spot("fishboat", maps, state)
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # on water, within reach of the dock, same water body
        k = spot["j"] * placement.SIZE + spot["i"]
        self.assertEqual(coast_land()[k], placement.WATER)
        served = placement._serving_dock(spot["i"], spot["j"], coast_land(),
                                         state["buildings"], {})
        self.assertIsNotNone(served)
        self.assertLessEqual(served[1], placement.BOAT_REACH)

    def test_boat_refused_far_from_dock_or_other_water_body(self) -> None:
        tiles = coast_land()
        # a disconnected pond on the west side: land wall at i == 4
        for j in range(placement.SIZE):
            tiles[j * placement.SIZE + 4] = placement.GRASS
            for i in range(0, 4):
                tiles[j * placement.SIZE + i] = placement.WATER
        maps = _maps(tiles)
        state = founded_state([{"id": 1, "kind": "dock", "i": 43, "j": 10, "rot": 3}])
        cands = placement.candidates("fishboat", maps, state)
        for cand in cands:
            self.assertGreaterEqual(cand["i"], 44)  # east sea only, never the pond

    def test_boat_refused_when_berths_full(self) -> None:
        _tiles, maps, state = self._town_with_dock()
        for n in range(placement.BOATS_PER_DOCK):
            state["buildings"].append({"id": 10 + n, "kind": "fishboat",
                                       "i": 45, "j": 10 + n, "rot": 0, "dockId": 1})
        spot = placement.find_spot("fishboat", maps, state)
        self.assertIsNotNone(spot)
        self.assertIn("reason", spot)
        self.assertIn("no dock serves", spot["reason"])


class FoundingPlacementTests(unittest.TestCase):
    def test_founding_prefers_dry_ground(self) -> None:
        maps = _maps(coast_land())
        state = {"founded": False, "buildings": []}
        spot = placement.find_spot("town_hall", maps, state)
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        rw, rh = placement.rotated_footprint("town_hall", spot["rot"])
        for y in range(spot["j"], spot["j"] + rh):
            for x in range(spot["i"], spot["i"] + rw):
                self.assertNotEqual(coast_land()[y * placement.SIZE + x], placement.WATER)

    def test_founding_rejects_water_footprint_when_no_dry_ground(self) -> None:
        maps = _maps([placement.WATER] * (placement.SIZE * placement.SIZE))
        state = {"founded": False, "buildings": []}
        spot = placement.find_spot("town_hall", maps, state)
        self.assertIsNotNone(spot)
        self.assertIn("reason", spot)
        self.assertIn("water", spot["reason"])

    def test_unsupported_kind_is_rejected(self) -> None:
        maps = _maps(all_grass())
        with self.assertRaises(KeyError):
            placement.candidates("dragon", maps, founded_state())


if __name__ == "__main__":
    unittest.main()
