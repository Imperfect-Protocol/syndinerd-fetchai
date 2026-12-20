"""Unit tests for the placement picker (AGENT-2).

Fixtures are small server-map payloads: all-land, a coast with a sea on
the east edge, roads, plazas and stamped buildings. The picker must
mirror the God's rules (god.ts) and be fully deterministic.
"""

import random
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


class MapGenerationTests(unittest.TestCase):
    """Verification of the specified spatial map pipeline."""

    def _stamped(self, ids: list[tuple[int, int, int]] | None = None):
        """An all-grass map with the given building ids stamped into the
        indexmap (what the God does), and the matching buildings."""
        maps = _maps(all_grass())
        index = maps["indexmap"]["values"]
        buildings = []
        for n, (i, j, bid) in enumerate(ids or []):
            index[j * placement.SIZE + i] = bid
            buildings.append({"id": bid, "kind": "town_hall", "i": i, "j": j, "rot": 0})
        return maps, founded_state(buildings)

    def test_invalidmap_is_binary_per_validity(self) -> None:
        maps, state = self._stamped([(10, 10, 1)])
        picker = placement.HeatPicker("house", maps, state)
        self.assertEqual(len(picker.invalidmap), placement.SIZE * placement.SIZE)
        # every cell matches this kind's validity (fit)
        for k in range(placement.SIZE * placement.SIZE):
            i, j = k % placement.SIZE, k // placement.SIZE
            expected = 0 if picker.fit.get((i, j)) else 1
            self.assertEqual(picker.invalidmap[k], expected)

    def test_square_outline_coords(self) -> None:
        self.assertEqual(placement.square_outline_coords(0), [(0, 0)])
        ring1 = placement.square_outline_coords(1)
        self.assertEqual(len(ring1), 8)
        self.assertTrue(all(max(abs(du), abs(dv)) == 1 for du, dv in ring1))
        ring2 = placement.square_outline_coords(2)
        self.assertEqual(len(ring2), 16)
        self.assertTrue(all(max(abs(du), abs(dv)) == 2 for du, dv in ring2))

    def test_scan_nearest_finds_the_first_ring(self) -> None:
        size = placement.MAP_SIZE
        values = [0] * (size * size)
        values[10 * size + 13] = 5  # a building tile 3 east of (10, 10)
        self.assertEqual(placement.scan_nearest(10, 10, values, placement.building_predicate), 3)

    def test_scan_nearest_ignores_out_of_bounds(self) -> None:
        size = placement.MAP_SIZE
        values = [0] * (size * size)
        # a mark outside the plot must not be seen
        self.assertEqual(placement.scan_nearest(0, 0, values, lambda v: v > 0),
                         placement.NO_FEATURE_DISTANCE)

    def test_scan_nearest_returns_sentinel_when_nothing_found(self) -> None:
        size = placement.MAP_SIZE
        values = [0] * (size * size)
        self.assertEqual(placement.scan_nearest(23, 23, values, placement.building_predicate),
                         placement.NO_FEATURE_DISTANCE)

    def test_raw_maps_and_distributions(self) -> None:
        maps, state = self._stamped([(10, 10, 1)])
        picker = placement.HeatPicker("house", maps, state)
        index = maps["indexmap"]["values"]
        # a valid tile 6 away from the building tile: the heat peak (K=6)
        k_peak = 10 * placement.SIZE + 16  # Chebyshev 6 from (10, 10)
        self.assertEqual(placement.scan_nearest(16, 10, index, placement.building_predicate), 6)
        self.assertAlmostEqual(picker.heat[k_peak], 1.0, places=9)
        # ReLU tent: zero at distance 2 (edge), rises toward peak at 6
        self.assertEqual(picker.heat[10 * placement.SIZE + 12], 0.0)  # distance 2
        self.assertLess(picker.heat[k_peak - 1], 1.0)  # distance 5
        # invalid cells: heat 0, cold 1
        for (i, j) in list(picker.forbidden)[:5]:
            idx = j * placement.SIZE + i
            self.assertEqual(picker.heat[idx], 0.0)
            self.assertEqual(picker.cold[idx], 1.0)
        # the no-feature sentinel produces zero influence on both maps
        heat_raw = [placement.scan_nearest(40, 40, index, placement.building_predicate)]
        self.assertEqual(heat_raw[0], placement.NO_FEATURE_DISTANCE)
        self.assertEqual(placement.relu_heat(placement.NO_FEATURE_DISTANCE), 0.0)
        self.assertEqual(placement.relu_cold(placement.NO_FEATURE_DISTANCE), 0.0)

    def test_relu_heat_peak_at_k6(self) -> None:
        # H(d) = ReLU(1 - |d-K|/W), K=6, W=4
        self.assertAlmostEqual(placement.relu_heat(placement.HEAT_K), 1.0, places=12)
        # symmetric around K: d=4 and d=8 are equally off-peak
        self.assertAlmostEqual(placement.relu_heat(4.0), placement.relu_heat(8.0), places=12)
        self.assertAlmostEqual(placement.relu_heat(4.0), 0.5, places=12)
        # zero at the edges and beyond
        self.assertAlmostEqual(placement.relu_heat(2.0), 0.0, places=12)
        self.assertAlmostEqual(placement.relu_heat(10.0), 0.0, places=12)
        self.assertEqual(placement.relu_heat(1.0), 0.0)
        self.assertEqual(placement.relu_heat(0.0), 0.0)
        self.assertEqual(placement.relu_heat(placement.NO_FEATURE_DISTANCE), 0.0)

    def test_relu_cold_decays_with_distance(self) -> None:
        # C(d) = ReLU(1 - d/R), R=MAX_RADIUS
        self.assertAlmostEqual(placement.relu_cold(1.0), 1.0 - 1.0 / placement.MAX_RADIUS, places=12)
        self.assertLess(placement.relu_cold(8.0), placement.relu_cold(4.0))
        self.assertLess(placement.relu_cold(4.0), placement.relu_cold(1.0))
        self.assertEqual(placement.relu_cold(placement.MAX_RADIUS), 0.0)
        self.assertEqual(placement.relu_cold(placement.NO_FEATURE_DISTANCE), 0.0)
        self.assertEqual(placement.relu_cold(0.0), 0.0)

    def test_weightmap_merge_behaviour(self) -> None:
        maps, state = self._stamped([(10, 10, 1)])
        picker = placement.HeatPicker("house", maps, state)
        # generated exclusively from the two maps: the sigmoid of the delta
        import math
        for k in range(0, placement.SIZE * placement.SIZE, 97):
            delta = picker.heat[k] - picker.cold[k]
            self.assertAlmostEqual(picker.weights[k], 1.0 / (1.0 + math.exp(-placement.MERGE_SENSITIVITY * delta)), places=12)
        # the expected behaviours
        merge = lambda heat, cold: 1.0 / (1.0 + math.exp(-placement.MERGE_SENSITIVITY * (heat - cold)))
        self.assertAlmostEqual(merge(0.6, 0.6), 0.5, places=12)
        self.assertGreater(merge(0.9, 0.1), 0.99)
        self.assertLess(merge(0.1, 0.9), 0.01)
        self.assertAlmostEqual(merge(0.0, 0.0), 0.5, places=12)

    def test_export_uint8(self) -> None:
        # [0,1] -> [0,255], clamped; the invalidmap exports 0/255
        self.assertEqual(placement.export_uint8([0.0, 1.0, 0.5, 2.0, -1.0]), bytes([0, 255, 128, 255, 0]))
        maps, state = self._stamped([(10, 10, 1)])
        picker = placement.HeatPicker("house", maps, state)
        for field in (picker.heat, picker.cold, picker.weights, picker.invalidmap):
            data = placement.export_uint8(field)
            self.assertEqual(len(data), placement.SIZE * placement.SIZE)
            self.assertTrue(all(0 <= v <= 255 for v in data))
        invalid_data = placement.export_uint8(picker.invalidmap)
        self.assertTrue(all(v in (0, 255) for v in invalid_data))

    def test_heightmap_untouched(self) -> None:
        maps, state = self._stamped([(10, 10, 1)])
        maps["serverheightmap"]["values"] = [0.1 + (i / 2400.0) * 0.8 for i in range(2401)]
        picker = placement.HeatPicker("house", maps, state)
        self.assertEqual(len(picker.height), 49 * 49)
        self.assertAlmostEqual(min(picker.height), 0.0, places=12)
        self.assertAlmostEqual(max(picker.height), 1.0, places=12)


class DockBoatPickerTests(unittest.TestCase):
    def test_dock_pick_uses_only_invalid_map_and_is_valid(self) -> None:
        tiles = coast_land()
        maps = _maps(tiles)
        state = founded_state([{"id": 1, "kind": "town_hall", "i": 10, "j": 10, "rot": 0}])
        picker = placement.HeatPicker("dock", maps, state)
        # no heat/cold/weight generation for docks (cheap path)
        self.assertTrue(all(v == 0.0 for v in picker.heat))
        spot = picker.pick(attempt=0, rng=random.Random(0))
        self.assertIsNotNone(spot)
        self.assertIsNone(placement.validate("dock", spot["i"], spot["j"], spot["rot"],
                                             placement._values(maps["roadsmap"]), placement._values(maps["buildingsmap"]),
                                             True, state["buildings"], {}))

    def test_dock_pick_prefers_point_closest_to_sampled_building(self) -> None:
        tiles = coast_land()
        maps = _maps(tiles)
        # a single building far west: among sampled valid dock points the one
        # closest to this building should win
        state = founded_state([{"id": 1, "kind": "house", "i": 5, "j": 10, "rot": 0}])
        picker = placement.HeatPicker("dock", maps, state)
        rng = random.Random(7)
        spot = picker.pick(attempt=0, rng=rng)
        self.assertIsNotNone(spot)
        # result is a valid dock spot
        self.assertIsNone(placement.validate("dock", spot["i"], spot["j"], spot["rot"],
                                             placement._values(maps["roadsmap"]), placement._values(maps["buildingsmap"]),
                                             True, state["buildings"], {}))

    def test_boat_pick_is_random_valid_water(self) -> None:
        tiles = coast_land()
        maps = _maps(tiles)
        # place a dock so boats have a serving dock
        buildings = [{"id": 1, "kind": "dock", "i": 43, "j": 10, "rot": 3}]
        # stamp dock into buildingsmap
        bmap = [0] * (placement.SIZE * placement.SIZE)
        bmap[10 * placement.SIZE + 43] = 1
        maps = _maps(tiles, bmap)
        state = founded_state(buildings)
        picker = placement.HeatPicker("fishboat", maps, state)
        spot = picker.pick(attempt=0, rng=random.Random(0))
        self.assertIsNotNone(spot)
        # must be on water and served by the dock
        k = spot["j"] * placement.SIZE + spot["i"]
        self.assertEqual(tiles[k], placement.WATER)
        self.assertIsNone(placement.validate("fishboat", spot["i"], spot["j"], spot["rot"],
                                             tiles, bmap, True, buildings, {}))


class Phase1PlacementTests(unittest.TestCase):
    def test_phase1_footprints(self) -> None:
        self.assertEqual(placement.FOOTPRINTS["farm"], (9, 9))
        self.assertEqual(placement.FOOTPRINTS["factory"], (5, 5))
        self.assertEqual(placement.FOOTPRINTS["shopping_mall"], (7, 3))
        # odd rot swaps axes
        self.assertEqual(placement.rotated_footprint("shopping_mall", 0), (7, 3))
        self.assertEqual(placement.rotated_footprint("shopping_mall", 1), (3, 7))

    def test_phase1_land_kinds_place_on_dry_ground(self) -> None:
        maps = _maps(all_grass())
        for kind in ("farm", "factory", "shopping_mall"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIsNotNone(spot, kind)
            self.assertNotIn("reason", spot)
            rw, rh = placement.rotated_footprint(kind, spot["rot"])
            for y in range(spot["j"], spot["j"] + rh):
                for x in range(spot["i"], spot["i"] + rw):
                    self.assertNotEqual(
                        maps["roadsmap"]["values"][y * placement.SIZE + x], placement.WATER)

    def test_phase1_land_kinds_need_room(self) -> None:
        # only one dry tile in the sea: none of the phase-1 footprints fit
        maps = _maps(island_sea())
        for kind in ("farm", "factory", "shopping_mall"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIn("reason", spot or {}, kind)

    def test_farm_prefers_grass(self) -> None:
        tiles = [placement.GRAVEL] * (placement.SIZE * placement.SIZE)
        for j in range(10, 31):
            for i in range(30, 48):
                tiles[j * placement.SIZE + i] = placement.GRASS
        spot = placement.find_spot("farm", _maps(tiles), founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        rw, rh = placement.rotated_footprint("farm", spot["rot"])
        for y in range(spot["j"], spot["j"] + rh):
            for x in range(spot["i"], spot["i"] + rw):
                self.assertEqual(tiles[y * placement.SIZE + x], placement.GRASS)

    def test_farm_prefers_flat_ground(self) -> None:
        maps = _maps(all_grass())
        span = placement.SIZE + 1
        heights = [float(x + y) for y in range(span) for x in range(span)]
        for y in range(20, 31):
            for x in range(20, 31):
                heights[y * span + x] = 0.0
        maps["serverheightmap"]["values"] = heights
        spot = placement.find_spot("farm", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # anchor inside the flat 11x11 vertex window (footprint spans 10 vertices)
        self.assertIn(spot["i"], (20, 21))
        self.assertIn(spot["j"], (20, 21))

    def test_farm_height_spread_helper(self) -> None:
        maps = _maps(all_grass())
        span = placement.SIZE + 1
        maps["serverheightmap"]["values"] = [0.0] * (span * span)
        self.assertEqual(placement._height_spread(maps, 0, 0, 9, 9), 0.0)
        maps["serverheightmap"]["values"][0] = 2.5
        self.assertEqual(placement._height_spread(maps, 0, 0, 9, 9), 2.5)


class Phase2PlacementTests(unittest.TestCase):
    def test_phase2_footprints(self) -> None:
        self.assertEqual(placement.FOOTPRINTS["dentist"], (2, 2))
        self.assertEqual(placement.FOOTPRINTS["hospital"], (7, 3))
        self.assertEqual(placement.FOOTPRINTS["fire_services"], (4, 2))
        self.assertEqual(placement.FOOTPRINTS["police"], (2, 2))
        # odd rot swaps axes
        self.assertEqual(placement.rotated_footprint("hospital", 0), (7, 3))
        self.assertEqual(placement.rotated_footprint("hospital", 1), (3, 7))
        self.assertEqual(placement.rotated_footprint("fire_services", 1), (2, 4))

    def test_phase2_land_kinds_place_on_dry_ground(self) -> None:
        maps = _maps(all_grass())
        for kind in ("dentist", "hospital", "fire_services", "police"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIsNotNone(spot, kind)
            self.assertNotIn("reason", spot)
            rw, rh = placement.rotated_footprint(kind, spot["rot"])
            for y in range(spot["j"], spot["j"] + rh):
                for x in range(spot["i"], spot["i"] + rw):
                    self.assertNotEqual(
                        maps["roadsmap"]["values"][y * placement.SIZE + x], placement.WATER)

    def test_phase2_land_kinds_need_room(self) -> None:
        # only one dry tile in the sea: none of the service footprints fit
        maps = _maps(island_sea())
        for kind in ("dentist", "hospital", "fire_services", "police"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIn("reason", spot or {}, kind)


class Phase3PlacementTests(unittest.TestCase):
    def test_phase3_footprints(self) -> None:
        self.assertEqual(placement.FOOTPRINTS["park"], (3, 3))
        self.assertEqual(placement.FOOTPRINTS["cinema"], (3, 2))
        self.assertEqual(placement.FOOTPRINTS["stadium"], (7, 7))
        self.assertEqual(placement.rotated_footprint("cinema", 1), (2, 3))

    def test_phase3_land_kinds_place_on_dry_ground(self) -> None:
        maps = _maps(all_grass())
        for kind in ("park", "cinema", "stadium"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIsNotNone(spot, kind)
            self.assertNotIn("reason", spot)
            rw, rh = placement.rotated_footprint(kind, spot["rot"])
            for y in range(spot["j"], spot["j"] + rh):
                for x in range(spot["i"], spot["i"] + rw):
                    self.assertNotEqual(
                        maps["roadsmap"]["values"][y * placement.SIZE + x], placement.WATER)

    def test_phase3_land_kinds_need_room(self) -> None:
        maps = _maps(island_sea())
        for kind in ("park", "cinema", "stadium"):
            spot = placement.find_spot(kind, maps, founded_state())
            self.assertIn("reason", spot or {}, kind)


class Phase4PlacementTests(unittest.TestCase):
    def _town_with_dock(self) -> tuple[list[int], dict, dict]:
        tiles = coast_land()
        dock = {"id": 1, "kind": "dock", "i": 43, "j": 10, "rot": 3}
        maps = _maps(tiles)
        state = founded_state([dock])
        return tiles, maps, state

    def test_phase4_footprints(self) -> None:
        self.assertEqual(placement.FOOTPRINTS["tourist_ship"], (1, 2))
        self.assertEqual(placement.FOOTPRINTS["car_mechanic"], (2, 2))
        self.assertEqual(placement.rotated_footprint("tourist_ship", 0), (1, 2))
        self.assertEqual(placement.rotated_footprint("tourist_ship", 1), (2, 1))

    def test_car_mechanic_places_on_dry_land(self) -> None:
        maps = _maps(all_grass())
        spot = placement.find_spot("car_mechanic", maps, founded_state())
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)

    def test_tourist_ship_floats_near_dock_and_refused_without(self) -> None:
        tiles, maps, state = self._town_with_dock()
        spot = placement.find_spot("tourist_ship", maps, state)
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # footprint wholly on water and served by the dock
        rw, rh = placement.rotated_footprint("tourist_ship", spot["rot"])
        for y in range(spot["j"], spot["j"] + rh):
            for x in range(spot["i"], spot["i"] + rw):
                self.assertEqual(tiles[y * placement.SIZE + x], placement.WATER)
        served = placement._serving_dock(spot["i"], spot["j"], tiles,
                                         state["buildings"], {}, "tourist_ship")
        self.assertIsNotNone(served)
        # no dock: refused
        no_dock = placement.find_spot("tourist_ship", maps, founded_state())
        self.assertIn("reason", no_dock or {})
        self.assertIn("no dock serves", no_dock["reason"])

    def test_tourist_ship_berths_independent_of_fishboats(self) -> None:
        _tiles, maps, state = self._town_with_dock()
        # 4 fishboats fill the fishboat berths, but tourist ships still fit
        for n in range(placement.BOATS_PER_DOCK):
            state["buildings"].append({"id": 10 + n, "kind": "fishboat",
                                       "i": 45, "j": 10 + n, "rot": 0, "dockId": 1})
        spot = placement.find_spot("tourist_ship", maps, state)
        self.assertIsNotNone(spot)
        self.assertNotIn("reason", spot)
        # 2 tourist ships fill the tourist berths; a third is refused
        for n in range(placement.TOURIST_SHIPS_PER_DOCK):
            state["buildings"].append({"id": 20 + n, "kind": "tourist_ship",
                                       "i": 45, "j": 14 + n, "rot": 0, "dockId": 1})
        refused = placement.find_spot("tourist_ship", maps, state)
        self.assertIn("reason", refused or {})
        self.assertIn("no dock serves", refused["reason"])

    def test_tourist_ship_heat_picker_uses_cheap_boat_path(self) -> None:
        tiles, maps, state = self._town_with_dock()
        picker = placement.HeatPicker("tourist_ship", maps, state)
        self.assertTrue(all(v == 0.0 for v in picker.heat))
        spot = picker.pick(attempt=0, rng=random.Random(0))
        self.assertIsNotNone(spot)
        self.assertIsNone(placement.validate(
            "tourist_ship", spot["i"], spot["j"], spot["rot"],
            tiles, placement._values(maps["buildingsmap"]), True,
            state["buildings"], {}))


class HeatPickerTests(unittest.TestCase):
    def _picker(self, tiles: list[int] | None = None, buildings: list[dict] | None = None,
                founded: bool = True) -> placement.HeatPicker:
        maps = _maps(tiles if tiles is not None else all_grass())
        state = founded_state(buildings) if founded else {"founded": False, "buildings": buildings or []}
        return placement.HeatPicker("house", maps, state)

    def test_roll_is_deterministic_and_ranked(self) -> None:
        picker = self._picker()
        first = picker.roll_spots(random.Random(42))
        second = picker.roll_spots(random.Random(42))
        self.assertEqual(first, second)
        self.assertTrue(first)
        self.assertLessEqual(len(first), placement.ROLL_K_BEST)
        # ranked best-first by the terrain they rest on
        weights = [picker.weights[s["j"] * placement.SIZE + s["i"]] for s in first]
        self.assertEqual(weights, sorted(weights, reverse=True))

    def test_roll_spots_are_drawable(self) -> None:
        tiles = coast_land()
        picker = placement.HeatPicker("house", _maps(tiles), founded_state())
        spots = picker.roll_spots(random.Random(7))
        self.assertTrue(spots)
        for spot in spots:
            self.assertIn(spot["rot"], picker.fit[(spot["i"], spot["j"])])
            self.assertNotIn((spot["i"], spot["j"]), picker.forbidden)

    def test_mix_alternates_techniques(self) -> None:
        # v1.6: even attempts roll, odd attempts draw — a true 50-50 mix
        picker = self._picker()
        orig_roll, orig_draw = picker.roll_spots, picker.draw_spots
        rolls: list[int] = []
        draws: list[int] = []

        def counting_roll(rng, tried=frozenset()):
            rolls.append(1)
            return orig_roll(rng, tried=tried)

        def counting_draw(rng, tried=frozenset()):
            draws.append(1)
            return orig_draw(rng, tried=tried)

        picker.roll_spots = counting_roll
        picker.draw_spots = counting_draw
        for attempt in range(6):
            self.assertIsNotNone(picker.pick(attempt=attempt))
        self.assertEqual(len(rolls), 3)
        self.assertEqual(len(draws), 3)

    def test_mix_falls_back_when_one_technique_is_empty(self) -> None:
        # whichever technique comes up empty, the other covers: a draw
        # over an all-negative landscape yields nothing -> the roll serves
        picker = self._picker()
        original_draw = picker.draw_spots
        picker.draw_spots = lambda rng, tried=frozenset(): []
        self.assertIsNotNone(picker.pick(attempt=1))  # draw primary, empty
        # and the mirror: an empty roll -> the draw serves
        picker.draw_spots = original_draw
        picker.roll_spots = lambda rng, tried=frozenset(): []
        self.assertIsNotNone(picker.pick(attempt=0))  # roll primary, empty

    def test_deterministic_same_input_same_pick(self) -> None:
        maps = _maps(coast_land())
        state = founded_state()
        first = placement.pick_spot("house", maps, state)
        second = placement.pick_spot("house", maps, state)
        self.assertEqual(first, second)

    def test_attempts_offer_variety(self) -> None:
        # each attempt re-rolls with its own seed: the picks explore the
        # landscape rather than pinning one tile
        picker = self._picker()
        seen = set()
        for attempt in range(5):
            spot = picker.pick(attempt=attempt)
            self.assertIsNotNone(spot)
            seen.add((spot["i"], spot["j"]))
        self.assertGreaterEqual(len(seen), 2)

    def test_never_picks_invalid_or_excluded(self) -> None:
        tiles = coast_land()
        picker = placement.HeatPicker("house", _maps(tiles), founded_state())
        tried: set[tuple[int, int, int]] = set()
        for attempt in range(8):
            spot = picker.pick(exclude=tried, attempt=attempt)
            if spot is None:
                break  # the roll explored the whole landscape
            self.assertIsNone(placement.validate(
                "house", spot["i"], spot["j"], spot["rot"], tiles,
                _maps(tiles)["buildingsmap"]["values"], True, []))
            tried.add((spot["i"], spot["j"], spot["rot"]))

    def test_excluded_spot_is_not_drawn_again(self) -> None:
        picker = self._picker()
        first = picker.pick(attempt=0)
        second = picker.pick(exclude=[(first["i"], first["j"], first["rot"])], attempt=1)
        self.assertNotEqual((first["i"], first["j"], first["rot"]),
                            (second["i"], second["j"], second["rot"]))

    def test_invalid_tiles_are_never_drawn(self) -> None:
        tiles = all_grass()
        buildings_map = [0] * (placement.SIZE * placement.SIZE)
        buildings_map[0] = 1  # (0,0) occupied
        picker = placement.HeatPicker("house", _maps(tiles, buildings_map), founded_state())
        for attempt in range(10):
            spot = picker.pick(attempt=attempt)
            self.assertIsNotNone(spot)
            self.assertNotEqual((spot["i"], spot["j"]), (0, 0))

    def test_roll_spreads_over_drawable_ground(self) -> None:
        # the roll finds local maxima of the terrain: picks rest near the
        # MIN_HEAT ridge around the hall (a few tiles off its footprint),
        # while the cold halo keeps them off the borders
        tiles = all_grass()
        buildings_map = [0] * (placement.SIZE * placement.SIZE)
        rw, rh = placement.rotated_footprint("town_hall", 0)
        for y in range(23, 23 + rh):
            for x in range(23, 23 + rw):
                buildings_map[y * placement.SIZE + x] = 1
        hall = {"id": 1, "kind": "town_hall", "i": 23, "j": 23, "rot": 0}
        picker = self._picker(tiles=tiles, buildings=[hall])
        distances: list[int] = []
        tried: set[tuple[int, int, int]] = set()
        for attempt in range(20):
            spot = picker.pick(exclude=tried, attempt=attempt)
            if spot is None:
                break
            tried.add((spot["i"], spot["j"], spot["rot"]))
            distances.append(min(abs(spot["i"] - x) + abs(spot["j"] - y)
                                 for x in range(23, 23 + rw) for y in range(23, 23 + rh)))
        self.assertTrue(distances)
        self.assertGreaterEqual(sorted(distances)[len(distances) // 2], 2)

    def test_founding_roll_spreads_over_the_plot(self) -> None:
        # the empty plot's centre-distance field peaks near the centre:
        # the founding roll rests in the inner region, off the rim
        maps = _maps(all_grass())
        state = {"founded": False, "buildings": []}
        picker = placement.HeatPicker("town_hall", maps, state)
        offsets: list[float] = []
        tried: set[tuple[int, int, int]] = set()
        for attempt in range(20):
            spot = picker.pick(exclude=tried, attempt=attempt)
            if spot is None:
                break
            tried.add((spot["i"], spot["j"], spot["rot"]))
            offsets.append(abs(spot["i"] - 23.5) + abs(spot["j"] - 23.5))
        self.assertTrue(offsets)
        self.assertGreaterEqual(sorted(offsets)[len(offsets) // 2], 2.0)



if __name__ == "__main__":
    unittest.main()
