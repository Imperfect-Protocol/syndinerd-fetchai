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


class HeatFieldTests(unittest.TestCase):
    def test_heat_accumulates_building_distances_by_factor(self) -> None:
        maps = _maps(all_grass())  # no roads
        state = founded_state([
            {"id": 1, "kind": "town_hall", "i": 5, "j": 5, "rot": 0},
            {"id": 2, "kind": "house", "i": 10, "j": 10, "rot": 0},
        ])
        heat = placement.heat_field(maps, state)
        # the hall is 7×3 (columns 5..11, rows 5..7), the house 3×2
        # (columns 10..12, rows 10..11); distance to the footprint
        self.assertEqual(heat[0], 2 * (5 + 5) + 1 * (10 + 10))     # (0,0)
        self.assertEqual(heat[5 * placement.SIZE + 5], 1 * (5 + 5))    # inside the hall: house only
        self.assertEqual(heat[10 * placement.SIZE + 10], 2 * 3)        # inside the house: hall rows only
        self.assertEqual(heat[7 * placement.SIZE + 0], 2 * 5 + 1 * (10 + 3))  # hall column, no rows

    def test_heat_accumulates_road_tiles_with_half_factor(self) -> None:
        tiles = all_grass()
        tiles[0] = placement.ROAD  # one road tile at local (0, 0), factor 0.5
        maps = _maps(tiles)
        state = founded_state([])  # no buildings (founded but empty town)
        heat = placement.heat_field(maps, state)
        self.assertEqual(heat[23 * placement.SIZE + 23], 0.5 * (23 + 23))  # (23,23)

    def test_heat_empty_plot_is_distance_from_centre(self) -> None:
        maps = _maps(all_grass())
        heat = placement.heat_field(maps, {"founded": False, "buildings": []})
        self.assertEqual(heat[0], 23.5 + 23.5)          # corner (0,0): farthest
        self.assertEqual(heat[23 * placement.SIZE + 23], 1.0)  # near-centre: closest
        self.assertEqual(heat[24 * placement.SIZE + 24], 1.0)


class ColdFieldTests(unittest.TestCase):
    def test_cold_field_is_distance_from_forbidden_tiles(self) -> None:
        field, total = placement.cold_field({(2, 3)})
        self.assertEqual(field[0], abs(0 - 2) + abs(0 - 3))          # (0,0) -> (2,3)
        self.assertEqual(field[3 * placement.SIZE + 2], 0.0)         # on the forbidden tile
        self.assertAlmostEqual(total, sum(field))

    def test_cold_field_accumulates_all_forbidden_tiles(self) -> None:
        field, _total = placement.cold_field({(0, 0), (4, 4)})
        self.assertEqual(field[0], 0 + abs(0 - 4) + abs(0 - 4))      # own 0 + other 8
        self.assertEqual(field[2 * placement.SIZE + 2], 4 + 4)       # midpoint

    def test_cold_normalised_by_mean(self) -> None:
        field, total = placement.cold_field({(2, 3)})
        self.assertGreater(total, 0)
        normalised, mean = placement.mean_normalise(field)
        self.assertAlmostEqual(mean, total / (placement.SIZE * placement.SIZE), places=9)
        self.assertAlmostEqual(sum(normalised) / (placement.SIZE * placement.SIZE), 1.0, places=9)

    def test_no_forbidden_tiles_means_no_cold(self) -> None:
        field, total = placement.cold_field(set())
        self.assertEqual(total, 0)
        self.assertTrue(all(v == 0 for v in field))


class HeatPickerTests(unittest.TestCase):
    def _picker(self, tiles: list[int] | None = None, buildings: list[dict] | None = None,
                founded: bool = True) -> placement.HeatPicker:
        maps = _maps(tiles if tiles is not None else all_grass())
        state = founded_state(buildings) if founded else {"founded": False, "buildings": buildings or []}
        return placement.HeatPicker("house", maps, state)

    def test_heat_response_curve(self) -> None:
        # y = HEAT_WIDTH/((h - MIN_HEAT)² + HEAT_WIDTH): weight 1 at the reference
        self.assertEqual(placement.heat_response(placement.MIN_HEAT), 1.0)
        self.assertEqual(placement.heat_response(placement.MIN_HEAT + 1.0), 0.5)
        self.assertEqual(placement.heat_response(placement.MIN_HEAT - 1.0), 0.5)
        self.assertEqual(placement.heat_response(placement.MIN_HEAT + 10.0), 1.0 / 101.0)

    def test_cold_response_curve(self) -> None:
        # y = COLD_WIDTH/(c² + COLD_WIDTH): penalty 1 ON the forbidden tile,
        # decaying with the (now wide) halo — W=4: half penalty at 2x the
        # mean distance, ~4% at 10x
        self.assertEqual(placement.cold_response(0.0), 1.0)
        self.assertEqual(placement.cold_response(1.0), 0.8)
        self.assertEqual(placement.cold_response(2.0), 0.5)
        self.assertEqual(placement.cold_response(10.0), 4.0 / 104.0)

    def test_pipeline_applied_in_place(self) -> None:
        maps = _maps(all_grass())
        state = founded_state([{"id": 1, "kind": "town_hall", "i": 5, "j": 5, "rot": 0}])
        picker = placement.HeatPicker("house", maps, state)
        normalised, _mean = placement.mean_normalise(placement.heat_field(maps, state))
        cold_raw, _total = placement.cold_field(picker.forbidden)
        cold_norm, _mean_cold = placement.mean_normalise(cold_raw)
        has_cold = picker.total_cold > 0
        for k in range(placement.SIZE * placement.SIZE):
            self.assertAlmostEqual(picker.heat[k], placement.heat_response(normalised[k]))
            self.assertAlmostEqual(picker.cold[k],
                                   placement.cold_response(cold_norm[k]) if has_cold else 0.0)
            weight = picker.heat[k] - picker.cold[k]
            if (k % placement.SIZE, k // placement.SIZE) in picker.forbidden:
                weight = 0.0
            self.assertAlmostEqual(picker.weights[k], weight)

    def test_cold_penalises_near_forbidden_tiles(self) -> None:
        # one occupied tile at the plot corner: houses are forbidden there
        # (and there only for this 3×2 footprint's anchor set) — the cold
        # halo lowers the weights around it but never below zero on legal
        # ground, and the forbidden tiles themselves carry zero weight.
        tiles = all_grass()
        buildings_map = [0] * (placement.SIZE * placement.SIZE)
        buildings_map[0] = 1  # (0,0) occupied
        picker = placement.HeatPicker("house", _maps(tiles, buildings_map), founded_state())
        self.assertGreater(picker.total_cold, 0)
        self.assertEqual(picker.weights[0], 0.0)  # forbidden: hard zero
        for attempt in range(10):
            spot = picker.pick(attempt=attempt)
            self.assertIsNotNone(spot)
            self.assertNotEqual((spot["i"], spot["j"]), (0, 0))

    def test_draw_never_picks_forbidden_tiles(self) -> None:
        tiles = coast_land()  # water on the east edge: forbidden for houses
        picker = placement.HeatPicker("house", _maps(tiles), founded_state())
        self.assertGreater(len(picker.forbidden), 0)
        for attempt in range(8):
            spot = picker.pick(attempt=attempt)
            self.assertIsNotNone(spot)
            self.assertNotIn((spot["i"], spot["j"]), picker.forbidden)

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

    def test_roll_clusters_at_the_weight_ridge(self) -> None:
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
        self.assertLessEqual(sorted(distances)[len(distances) // 2], 8)
        self.assertGreaterEqual(sorted(distances)[len(distances) // 2], 2)

    def test_founding_roll_finds_the_inner_region(self) -> None:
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
        self.assertLessEqual(sorted(offsets)[len(offsets) // 2], 8.0)



if __name__ == "__main__":
    unittest.main()
