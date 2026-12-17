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


class _FixedRng:
    """A stand-in rng whose .random() always returns the given value."""

    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value


class HeatPickerTests(unittest.TestCase):
    def _picker(self, tiles: list[int] | None = None, buildings: list[dict] | None = None,
                founded: bool = True) -> placement.HeatPicker:
        maps = _maps(tiles if tiles is not None else all_grass())
        state = founded_state(buildings) if founded else {"founded": False, "buildings": buildings or []}
        return placement.HeatPicker("house", maps, state)

    def test_heat_weight_curve(self) -> None:
        # y = 1/((x - MIN_HEAT)² + 1): weight 1 at the reference
        self.assertEqual(placement.heat_weight(3.0, 3.0), 1.0)
        self.assertEqual(placement.heat_weight(4.0, 3.0), 0.5)
        self.assertEqual(placement.heat_weight(2.0, 3.0), 0.5)
        self.assertEqual(placement.heat_weight(5.0, 3.0), 0.2)
        self.assertEqual(placement.heat_weight(3.5, 3.0), 0.8)
        self.assertEqual(placement.heat_weight(13.0, 3.0), 1.0 / 101.0)

    def test_normalise_heat_mean_is_one(self) -> None:
        maps = _maps(all_grass())
        state = founded_state([{"id": 1, "kind": "town_hall", "i": 5, "j": 5, "rot": 0}])
        raw = placement.heat_field(maps, state)
        normalised, mean_heat = placement.normalise_heat(raw)
        self.assertGreater(mean_heat, 0)
        self.assertAlmostEqual(mean_heat, sum(raw) / (placement.SIZE * placement.SIZE), places=9)
        # dividing by the MEAN heat: the field's average is exactly 1.0
        self.assertAlmostEqual(sum(normalised) / (placement.SIZE * placement.SIZE), 1.0, places=9)
        self.assertEqual(normalised[0], raw[0] / mean_heat)

    def test_heat_pipeline_applied_in_place(self) -> None:
        maps = _maps(all_grass())
        state = founded_state([{"id": 1, "kind": "town_hall", "i": 5, "j": 5, "rot": 0}])
        picker = placement.HeatPicker("house", maps, state)
        normalised, _mean = placement.normalise_heat(placement.heat_field(maps, state))
        for k in range(placement.SIZE * placement.SIZE):
            self.assertAlmostEqual(picker.heat[k], placement.heat_weight(normalised[k], placement.MIN_HEAT))

    def test_normalised_curve_shapes_the_draw(self) -> None:
        # with mean-normalisation the values span O(1) around 1.0, so the
        # MIN_HEAT=0.2 curve bites: near-feature squares (score ~0) weigh
        # ~24x more than the farthest corners
        maps = _maps(all_grass())
        state = founded_state([{"id": 1, "kind": "town_hall", "i": 5, "j": 5, "rot": 0}])
        raw = placement.heat_field(maps, state)
        normalised, _mean = placement.normalise_heat(raw)
        picker = placement.HeatPicker("house", maps, state)
        weights = [picker.heat[c["j"] * placement.SIZE + c["i"]] for c in picker.cands]
        self.assertGreater(max(weights) / min(weights), 5.0)
        # the draw's peak sits at the square closest to MIN_HEAT (20% of
        # the mean score), not at the extremes
        best = max(picker.cands, key=lambda c: picker.heat[c["j"] * placement.SIZE + c["i"]])
        self.assertLess(normalised[best["j"] * placement.SIZE + best["i"]], 0.5)

    def test_deterministic_same_input_same_pick(self) -> None:
        maps = _maps(coast_land())
        state = founded_state()
        first = placement.pick_spot("house", maps, state)
        second = placement.pick_spot("house", maps, state)
        self.assertEqual(first, second)

    def test_attempts_walk_different_spots(self) -> None:
        picker = self._picker()
        seen = set()
        for attempt in range(5):
            spot = picker.pick(attempt=attempt)
            self.assertIsNotNone(spot)
            self.assertNotIn((spot["i"], spot["j"], spot["rot"]), seen)
            seen.add((spot["i"], spot["j"], spot["rot"]))

    def test_never_picks_invalid_or_excluded(self) -> None:
        tiles = coast_land()
        picker = placement.HeatPicker("house", _maps(tiles), founded_state())
        tried: set[tuple[int, int, int]] = set()
        for attempt in range(30):
            spot = picker.pick(exclude=tried, attempt=attempt)
            self.assertIsNotNone(spot)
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

    def test_weighted_draw_spreads_across_the_plot(self) -> None:
        # after Σ-normalisation the curve is a gentle bias: draws spread
        # over the whole valid plot rather than clustering at one feature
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
        for attempt in range(60):
            spot = picker.pick(exclude=tried, attempt=attempt)
            self.assertIsNotNone(spot)
            tried.add((spot["i"], spot["j"], spot["rot"]))
            distances.append(min(abs(spot["i"] - x) + abs(spot["j"] - y)
                                 for x in range(23, 23 + rw) for y in range(23, 23 + rh)))
        self.assertGreaterEqual(sorted(distances)[len(distances) // 2], 8)

    def test_founding_draw_spreads_from_the_centre(self) -> None:
        # the empty plot's centre-distance fill is normalised too: the
        # founding draw spreads across the plot instead of pinning one ring
        maps = _maps(all_grass())
        state = {"founded": False, "buildings": []}
        picker = placement.HeatPicker("town_hall", maps, state)
        offsets: list[float] = []
        tried: set[tuple[int, int, int]] = set()
        for attempt in range(20):
            spot = picker.pick(exclude=tried, attempt=attempt)
            self.assertIsNotNone(spot)
            tried.add((spot["i"], spot["j"], spot["rot"]))
            offsets.append(abs(spot["i"] - 23.5) + abs(spot["j"] - 23.5))
        self.assertGreaterEqual(sorted(offsets)[len(offsets) // 2], 8.0)

    def test_fixed_rng_drives_the_cumulative_choice(self) -> None:
        picker = self._picker()
        # rng=0.0 -> the first tile in enumeration order that carries weight
        first = picker.pick(attempt=0, rng=_FixedRng(0.0))
        # rng just under 1.0 -> the last tile
        last = picker.pick(attempt=0, rng=_FixedRng(0.999999))
        self.assertNotEqual((first["i"], first["j"]), (last["i"], last["j"]))
        # and both are valid spots
        for spot in (first, last):
            self.assertIn((spot["i"], spot["j"], spot["rot"]),
                          {(c["i"], c["j"], c["rot"]) for c in picker.cands})

    def test_all_excluded_returns_none(self) -> None:
        picker = self._picker()
        everything = [(c["i"], c["j"], c["rot"]) for c in picker.cands]
        self.assertIsNone(picker.pick(exclude=everything, attempt=0))


if __name__ == "__main__":
    unittest.main()
