"""Tests for the batch town simulator (pure simulation, no I/O)."""

import unittest
import unittest.mock

import simulator
from simulator import make_plan


def state(credits=10_000, day=0, founded=True, buildings=None):
    if buildings is None:
        # a founded town always has its town hall in the state
        buildings = [{"kind": "town_hall", "complete": True}] if founded else []
    return {
        "day": day,
        "credits": credits,
        "founded": founded,
        "buildings": buildings,
    }


def hall():
    return {"kind": "town_hall", "complete": True}


class SimulatorTests(unittest.TestCase):
    def test_single_build_on_founded_town(self) -> None:
        result = make_plan({"t": "build", "kind": "house", "count": 1}, state(), "0xtest")
        self.assertTrue(result["ok"])
        self.assertEqual([c["command"] for c in result["commands"]], ["build house"])
        self.assertEqual(result["commands"][0]["cost"], 500)
        self.assertEqual(result["estimated_spent"], 500)

    def test_unfounded_town_gets_founding_prepended(self) -> None:
        result = make_plan({"t": "build", "kind": "house", "count": 1},
                           state(founded=False, buildings=[]), "0xtest")
        commands = [c["command"] for c in result["commands"]]
        self.assertEqual(commands[0], "build town hall")
        self.assertIn("not founded", " ".join(result["warnings"]))

    def test_started_prereq_enables_dependents_immediately(self) -> None:
        # a STARTED (not completed) hall already allows the dock: same day
        result = make_plan(
            {"t": "seq", "kids": [
                {"t": "build", "kind": "town_hall", "count": 1},
                {"t": "build", "kind": "dock", "count": 1},
            ]},
            state(credits=10_000, founded=False, buildings=[]), "0xtest")
        commands = [c["command"] for c in result["commands"]]
        self.assertEqual(commands, ["build town hall", "build dock"])
        self.assertEqual(result["commands"][1]["day"], 0)

    def test_enables_after_delays_dependents(self) -> None:
        # optional delay: dependents unlock N days after the prereq STARTS
        hall_asset = dict(simulator.ASSETS["town_hall"])
        hall_asset["enables_after"] = 3
        with unittest.mock.patch.dict(simulator.ASSETS, {"town_hall": hall_asset}):
            result = make_plan(
                {"t": "seq", "kids": [
                    {"t": "build", "kind": "town_hall", "count": 1},
                    {"t": "build", "kind": "dock", "count": 1},
                ]},
                state(credits=10_000, founded=False, buildings=[]), "0xtest")
        commands = [c["command"] for c in result["commands"]]
        self.assertEqual(commands, ["build town hall", "next day", "next day", "next day", "build dock"])
        self.assertEqual(result["commands"][-1]["day"], 3)

    def test_in_progress_prereq_enables_dependents(self) -> None:
        # a dock still under construction in the real town already allows boats
        result = make_plan(
            {"t": "build", "kind": "fishboat", "count": 1},
            state(buildings=[hall(), {"kind": "dock", "complete": False, "progress": 0.0}]),
            "0xtest")
        self.assertEqual([c["command"] for c in result["commands"]], ["build boat"])
        self.assertEqual(result["commands"][0]["day"], 0)

    def test_and_uses_rules_priority_not_prompt_order(self) -> None:
        # prompt order: market before dock — rules priority builds dock first
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "market", "count": 1},
            {"t": "build", "kind": "dock", "count": 1},
        ]}
        result = make_plan(tree, state(), "0xtest")
        commands = [c["command"] for c in result["commands"]]
        self.assertLess(commands.index("build dock"), commands.index("build market"))

    def test_market_waits_for_dock_and_yard_completion(self) -> None:
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "dock", "count": 1},
            {"t": "build", "kind": "yard", "count": 1},
            {"t": "build", "kind": "market", "count": 1},
        ]}
        result = make_plan(tree, state(), "0xtest")
        commands = [c["command"] for c in result["commands"]]
        self.assertLess(commands.index("build dock"), commands.index("build market"))
        self.assertLess(commands.index("build yard"), commands.index("build market"))

    def test_existing_buildings_subtracted(self) -> None:
        result = make_plan(
            {"t": "build", "kind": "house", "count": 10},
            state(buildings=[hall()] + [{"kind": "house", "complete": True} for _ in range(13)]),
            "0xtest")
        self.assertEqual([c["command"] for c in result["commands"]], [])
        self.assertTrue(result["ok"])
        self.assertTrue(result["done"])
        self.assertTrue(any("already have 13" in w for w in result["warnings"]))

    def test_next_day_leaf_emits_n_commands(self) -> None:
        result = make_plan({"t": "next_day", "count": 10}, state(), "0xtest")
        self.assertEqual([c["command"] for c in result["commands"]], ["next day"] * 10)
        self.assertEqual(result["total_days"], 10)

    def test_range_builds_min_in_main_pass(self) -> None:
        result = make_plan(
            {"t": "build", "kind": "fishboat", "min": 2, "max": 3},
            state(credits=2_600, buildings=[hall(), {"kind": "dock", "complete": True}]), "0xtest")
        boats = [c for c in result["commands"] if c["command"] == "build boat"]
        self.assertEqual(len(boats), 2)

    def test_range_extends_toward_max_with_leftover_credits(self) -> None:
        result = make_plan(
            {"t": "build", "kind": "fishboat", "min": 2, "max": 3},
            state(credits=10_000, buildings=[hall(), {"kind": "dock", "complete": True}]), "0xtest")
        boats = [c for c in result["commands"] if c["command"] == "build boat"]
        self.assertEqual(len(boats), 3)

    def test_alt_resolves_deterministically(self) -> None:
        tree = {"t": "alt", "kids": [
            {"t": "build", "kind": "market", "count": 1},
            {"t": "build", "kind": "yard", "count": 1},
        ]}
        first = make_plan(tree, state(), "0xtest")
        second = make_plan(tree, state(), "0xtest")
        self.assertEqual([c["command"] for c in first["commands"]],
                         [c["command"] for c in second["commands"]])
        kinds = {c["command"] for c in first["commands"]}
        self.assertTrue(kinds == {"build market"} or kinds == {"build yard"})
        self.assertTrue(any("or-group resolved" in w for w in first["warnings"]))

    def test_income_accrues_on_day_advance(self) -> None:
        # a completed market with dock+yard earns; credits must grow on next day
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "house", "complete": True},
                     {"kind": "house", "complete": True},
                     {"kind": "dock", "complete": True},
                     {"kind": "yard", "complete": True}, {"kind": "market", "complete": True},
                     {"kind": "fishboat", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        before = sim.credits
        sim.advance_day()
        # housed population 4+3*8=28; 1 boat lands 24 fish, capacity 44,
        # demand 28 -> sold 24 -> 96cr; upkeep hall 5 + 3 houses 6 + dock 4
        # + yard 3 + market 5 + fishboat 5 = 28
        self.assertGreater(sim.credits, before)
        self.assertEqual(sim.credits - before, 96 - 28)

    def test_market_earns_nothing_without_dock_and_yard(self) -> None:
        buildings = [hall(), {"kind": "market", "complete": True}, {"kind": "fishboat", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        # no dock/yard -> no sales; upkeep of hall 5 + market 5 + fishboat 5 = 15
        self.assertEqual(sim.credits, 100 - 15)

    def test_unknown_wish_ignored_with_warning(self) -> None:
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "house", "count": 1},
            {"t": "unknown", "text": "a dragon"},
        ]}
        result = make_plan(tree, state(), "0xtest")
        self.assertTrue(result["ok"])
        self.assertTrue(any("dragon" in w for w in result["warnings"]))

    def test_phase1_assets_mirror(self) -> None:
        # nexus-phase-1-industry ASSETS mirror (re-diff against god.ts/buildings once the app lands)
        expected = {
            "farm": {"cost": 1_800, "build_days": 6, "upkeep": 4,
                     "requires": ["town_hall"], "people": 4, "people_per": 24},
            "factory": {"cost": 2_500, "build_days": 8, "upkeep": 8,
                        "requires": ["farm"], "people": 10, "people_per": 20},
            "shopping_mall": {"cost": 3_000, "build_days": 10, "upkeep": 10,
                              "requires": ["town_hall"], "people": 16, "people_per": 48},
        }
        # existing kinds' peoplePer caps mirror app blockedReason too
        for kind, per in (("dock", 12), ("yard", 12), ("car_park", 12),
                          ("market", 30), ("church", 36)):
            self.assertEqual(simulator.ASSETS[kind]["people_per"], per, kind)
        for kind, values in expected.items():
            asset = simulator.ASSETS[kind]
            for field, value in values.items():
                self.assertEqual(asset[field], value, f"{kind}.{field}")
        self.assertEqual(simulator.COMMAND_LABELS["farm"], "farm")
        self.assertEqual(simulator.COMMAND_LABELS["factory"], "factory")
        self.assertEqual(simulator.COMMAND_LABELS["shopping_mall"], "shopping mall")

    def test_grain_goods_chain_income(self) -> None:
        # hall + 4 houses (pop 36) + farm + factory + mall complete:
        # grain 20 -> goods 20 -> sold min(36, 60, 20)=20 -> 120cr;
        # upkeep 5+8+4+8+10=35 -> net 85
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(4)] + [
            {"kind": "farm", "complete": True},
            {"kind": "factory", "complete": True},
            {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 + 85)

    def test_mall_sells_nothing_without_factory(self) -> None:
        # farm + mall but no factory: grain rots, no goods -> no sales;
        # upkeep 5+4+10=19
        buildings = [hall(), {"kind": "farm", "complete": True},
                     {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 - 19)

    def test_factory_conversion_caps_at_20_per_factory(self) -> None:
        # hall + 2 houses (pop 20) + 2 farms (40 grain) but 1 factory
        # converts only 20 -> 20 goods sold (mall 60) -> 120cr;
        # upkeep 5+4+8+8+10=35
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)] + [
            {"kind": "farm", "complete": True},
            {"kind": "farm", "complete": True},
            {"kind": "factory", "complete": True},
            {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 + 120 - 35)

    def test_people_per_cap_blocks_extra_farm(self) -> None:
        # hall only (pop 4): one farm allowed; a second waits for more homes
        sim = simulator.Simulation(state(credits=10_000, buildings=[hall()]), "0xtest", [])
        self.assertTrue(sim.can_build("farm")[0])
        sim.place("farm")
        ok, reason = sim.can_build("farm")
        self.assertFalse(ok)
        self.assertIn("can support 1 farm", reason)
        # 3 houses complete: pop 28 -> allowed = 1 + (28-4)//24 = 2
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(3)]
        sim = simulator.Simulation(state(credits=10_000, buildings=buildings), "0xtest", [])
        sim.place("farm")
        self.assertTrue(sim.can_build("farm")[0])

    def test_mall_plan_builds_farm_then_factory_then_mall(self) -> None:
        # priority orders the chain farm -> factory -> shopping mall
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "shopping_mall", "count": 1},
            {"t": "build", "kind": "factory", "count": 1},
            {"t": "build", "kind": "farm", "count": 1},
        ]}
        result = make_plan(tree, state(credits=20_000), "0xtest")
        self.assertTrue(result["ok"], result)
        commands = [c["command"] for c in result["commands"]]
        self.assertEqual(commands[:3], ["build farm", "build factory", "build shopping mall"])

    def test_phase2_assets_mirror(self) -> None:
        # nexus-phase-2-services ASSETS mirror (diff against buildings/*.ts)
        expected = {
            "dentist": {"cost": 400, "build_days": 2, "upkeep": 2,
                        "requires": ["town_hall"], "people": 2, "people_per": 12, "welfare": 1},
            "hospital": {"cost": 2_000, "build_days": 8, "upkeep": 8,
                         "requires": ["town_hall"], "people": 8, "people_per": 20, "welfare": 2},
            "fire_services": {"cost": 600, "build_days": 3, "upkeep": 3,
                              "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1},
            "police": {"cost": 500, "build_days": 3, "upkeep": 3,
                       "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1},
        }
        for kind, values in expected.items():
            asset = simulator.ASSETS[kind]
            for field, value in values.items():
                self.assertEqual(asset[field], value, f"{kind}.{field}")
        self.assertEqual(simulator.COMMAND_LABELS["dentist"], "dentist")
        self.assertEqual(simulator.COMMAND_LABELS["hospital"], "hospital")
        self.assertEqual(simulator.COMMAND_LABELS["fire_services"], "fire services")
        self.assertEqual(simulator.COMMAND_LABELS["police"], "police")

    def test_welfare_scales_population_cap(self) -> None:
        # base pop 20 (hall + 2 houses); welfare 5 (dentist+fire+police+hospital)
        # -> multiplier 1.25 -> pop 25
        base = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)]
        services = [{"kind": "dentist", "complete": True},
                    {"kind": "fire_services", "complete": True},
                    {"kind": "police", "complete": True},
                    {"kind": "hospital", "complete": True}]
        sim = simulator.Simulation(state(buildings=base + services), "0xtest", [])
        self.assertEqual(sim.welfare(), 5)
        self.assertAlmostEqual(sim.capacity_multiplier(), 1.25)
        self.assertEqual(sim.housed_population(), 25)
        # without the services: 20
        sim0 = simulator.Simulation(state(buildings=base), "0xtest", [])
        self.assertEqual(sim0.housed_population(), 20)

    def test_welfare_only_from_complete_services(self) -> None:
        base = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)]
        buildings = base + [{"kind": "hospital", "complete": False}]
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.welfare(), 0)
        self.assertEqual(sim.housed_population(), 20)

    def test_welfare_multiplier_capped_at_double(self) -> None:
        # 10 hospitals = welfare 20 -> multiplier 2.0 -> pop 40 from base 20
        base = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)]
        hospitals = [{"kind": "hospital", "complete": True} for _ in range(10)]
        sim = simulator.Simulation(state(buildings=base + hospitals), "0xtest", [])
        self.assertEqual(sim.capacity_multiplier(), 2.0)
        self.assertEqual(sim.housed_population(), 40)

    def test_welfare_grows_demand_in_income(self) -> None:
        # market chain: pop 20 vs welfare-5 pop 25 -> sold 20 vs 25 fish
        base = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)] + [
            {"kind": "dock", "complete": True}, {"kind": "yard", "complete": True},
            {"kind": "market", "complete": True},
            {"kind": "fishboat", "complete": True},
            {"kind": "fishboat", "complete": True},
            {"kind": "fishboat", "complete": True}]
        services = [{"kind": "dentist", "complete": True},
                    {"kind": "fire_services", "complete": True},
                    {"kind": "police", "complete": True},
                    {"kind": "hospital", "complete": True}]
        sim0 = simulator.Simulation(state(buildings=base), "0xtest", [])
        sim1 = simulator.Simulation(state(buildings=base + services), "0xtest", [])
        # base: revenue 20*4=80, upkeep 5+4+4+3+5+15=36 -> 44
        self.assertEqual(sim0.estimated_net_income(), 44)
        # welfare 5: revenue 25*4=100, upkeep 36+16=52 -> 48
        self.assertEqual(sim1.estimated_net_income(), 48)

    def test_phase3_assets_mirror(self) -> None:
        # nexus-phase-3-leisure ASSETS mirror (diff against buildings/*.ts)
        expected = {
            "park": {"cost": 300, "build_days": 2, "upkeep": 1,
                     "requires": ["town_hall"], "people": 0, "people_per": 24, "welfare": 1},
            "cinema": {"cost": 900, "build_days": 4, "upkeep": 4,
                       "requires": ["town_hall"], "people": 5, "people_per": 20,
                       "leisure": 3, "leisure_cap": 30},
            "stadium": {"cost": 5_000, "build_days": 14, "upkeep": 12,
                        "requires": ["town_hall"], "people": 12, "people_per": 60,
                        "leisure": 1},
        }
        for kind, values in expected.items():
            asset = simulator.ASSETS[kind]
            for field, value in values.items():
                self.assertEqual(asset[field], value, f"{kind}.{field}")
        self.assertEqual(simulator.COMMAND_LABELS["park"], "park")
        self.assertEqual(simulator.COMMAND_LABELS["cinema"], "cinema")
        self.assertEqual(simulator.COMMAND_LABELS["stadium"], "stadium")

    def test_leisure_income_scales_with_population(self) -> None:
        # hall + 4 houses = 36 pop -> 9 leisure units; cinema 3*9=27cr,
        # stadium 1*9=9cr; upkeep hall 5 + houses 8 + cinema 4 (+ stadium 12)
        houses = [{"kind": "house", "complete": True} for _ in range(4)]
        cinema = [hall(), *houses, {"kind": "cinema", "complete": True}]
        sim = simulator.Simulation(state(buildings=cinema), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), 27 - 17)
        both = [hall(), *houses, {"kind": "cinema", "complete": True},
                {"kind": "stadium", "complete": True}]
        sim = simulator.Simulation(state(buildings=both), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), (27 + 9) - 29)

    def test_cinema_units_capped_at_30(self) -> None:
        # hall + 15 houses = 124 pop -> 31 units -> cinema capped at 30 -> 90cr
        # upkeep hall 5 + houses 30 + cinema 4 = 39 -> net 51
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(15)] + [
            {"kind": "cinema", "complete": True}]
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), 90 - 39)

    def test_park_adds_welfare(self) -> None:
        base = [hall()] + [{"kind": "house", "complete": True} for _ in range(2)]
        sim = simulator.Simulation(state(buildings=base), "0xtest", [])
        self.assertEqual(sim.housed_population(), 20)
        sim = simulator.Simulation(state(buildings=base + [{"kind": "park", "complete": True}]), "0xtest", [])
        self.assertEqual(sim.welfare(), 1)
        self.assertAlmostEqual(sim.capacity_multiplier(), 1.05)
        self.assertEqual(sim.housed_population(), 21)

    def test_phase4_assets_mirror(self) -> None:
        # nexus-phase-4-waterfront ASSETS mirror (diff against buildings/*.ts)
        expected = {
            "tourist_ship": {"cost": 1_800, "build_days": 4, "upkeep": 6,
                             "requires": ["dock"], "people": 2, "tourism": 20},
            "car_mechanic": {"cost": 700, "build_days": 3, "upkeep": 3,
                             "requires": ["car_park"], "people": 2,
                             "people_per": 12, "repairs": 15},
        }
        for kind, values in expected.items():
            asset = simulator.ASSETS[kind]
            for field, value in values.items():
                self.assertEqual(asset[field], value, f"{kind}.{field}")
        self.assertNotIn("people_per", simulator.ASSETS["tourist_ship"])
        self.assertEqual(simulator.COMMAND_LABELS["tourist_ship"], "tourist ship")
        self.assertEqual(simulator.COMMAND_LABELS["car_mechanic"], "car mechanic")

    def test_tourism_income(self) -> None:
        # hall + dock + tourist ship: tourism 20; upkeep 5+4+6=15 -> net 5
        buildings = [hall(), {"kind": "dock", "complete": True},
                     {"kind": "tourist_ship", "complete": True}]
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), 5)
        buildings.append({"kind": "tourist_ship", "complete": True})
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), 40 - (5 + 4 + 12))

    def test_mechanic_income_requires_complete_car_park(self) -> None:
        # hall + car park + car mechanic: repairs 15; upkeep 5+1+3=9 -> net 6
        buildings = [hall(), {"kind": "car_park", "complete": True},
                     {"kind": "car_mechanic", "complete": True}]
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), 6)
        # a car park under construction pays no repairs; upkeep hall 5 + mechanic 3
        buildings = [hall(), {"kind": "car_park", "complete": False},
                     {"kind": "car_mechanic", "complete": True}]
        sim = simulator.Simulation(state(buildings=buildings), "0xtest", [])
        self.assertEqual(sim.estimated_net_income(), -8)

    def test_tourist_ship_berth_cap_independent_of_fishboats(self) -> None:
        buildings = [hall(), {"kind": "dock", "complete": True}]
        sim = simulator.Simulation(state(credits=10_000, buildings=buildings), "0xtest", [])
        self.assertTrue(sim.can_build("tourist_ship")[0])
        sim.place("tourist_ship")
        sim.place("tourist_ship")
        ok, reason = sim.can_build("tourist_ship")
        self.assertFalse(ok)
        self.assertIn("at most 2 tourist ships per dock", reason)
        # fishboat berths are a separate counter: still free
        self.assertTrue(sim.can_build("fishboat")[0])

    def test_stall_reported_when_income_cannot_fund(self) -> None:
        # church costs 1000, town has 0 credits, no income sources -> stall
        result = make_plan(
            {"t": "seq", "kids": [
                {"t": "build", "kind": "town_hall", "count": 1},
                {"t": "build", "kind": "church", "count": 1},
            ]},
            state(credits=0, founded=False, buildings=[]), "0xtest")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "planning_stalled")
        self.assertTrue(result["commands"])  # partial plan still reported


if __name__ == "__main__":
    unittest.main()
