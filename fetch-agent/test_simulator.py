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
        buildings = [hall(), {"kind": "dock", "complete": True},
                     {"kind": "yard", "complete": True}, {"kind": "market", "complete": True},
                     {"kind": "fishboat", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        before = sim.credits
        sim.advance_day()
        # population 4+2+2+12+4=24; supply min(24, 44)=24 fish -> 96cr
        # upkeep of all complete: hall 5 + dock 4 + yard 3 + market 5 + fishboat 5 = 22
        self.assertGreater(sim.credits, before)
        self.assertEqual(sim.credits - before, 96 - 22)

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
                     "requires": ["town_hall"], "people": 4},
            "factory": {"cost": 2_500, "build_days": 8, "upkeep": 8,
                        "requires": ["farm"], "people": 10},
            "shopping_mall": {"cost": 3_000, "build_days": 10, "upkeep": 10,
                              "requires": ["town_hall"], "people": 16},
        }
        for kind, values in expected.items():
            asset = simulator.ASSETS[kind]
            for field, value in values.items():
                self.assertEqual(asset[field], value, f"{kind}.{field}")
        self.assertEqual(simulator.COMMAND_LABELS["farm"], "farm")
        self.assertEqual(simulator.COMMAND_LABELS["factory"], "factory")
        self.assertEqual(simulator.COMMAND_LABELS["shopping_mall"], "shopping mall")

    def test_grain_goods_chain_income(self) -> None:
        # hall + farm + factory + mall complete: grain 20 -> goods 20 ->
        # sold min(population 34, mall 60, goods 20)=20 -> 120cr;
        # upkeep 5+4+8+10=27 -> net 93
        buildings = [hall(), {"kind": "farm", "complete": True},
                     {"kind": "factory", "complete": True},
                     {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 + 93)

    def test_mall_sells_nothing_without_factory(self) -> None:
        # farm + mall but no factory: grain rots, no goods -> no sales;
        # upkeep 5+4+10=19
        buildings = [hall(), {"kind": "farm", "complete": True},
                     {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 - 19)

    def test_factory_conversion_caps_at_20_per_factory(self) -> None:
        # 2 farms (40 grain) but 1 factory converts only 20 -> 20 goods
        # sold (population 38, mall 60) -> 120cr; upkeep 5+8+8+10=31
        buildings = [hall(), {"kind": "farm", "complete": True},
                     {"kind": "farm", "complete": True},
                     {"kind": "factory", "complete": True},
                     {"kind": "shopping_mall", "complete": True}]
        sim = simulator.Simulation(state(credits=100, buildings=buildings), "0xtest", [])
        sim.advance_day()
        self.assertEqual(sim.credits, 100 + 120 - 31)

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
