"""Tests for the resumable planner (Planner.next(state))."""

import unittest

import simulator
from planner import Planner, RULES_GRAPH
from simulator import COMMAND_LABELS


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


# hall + 4 houses + dock + yard + market + fishboat, all complete:
# 36 housed, 20 employed, 16 free — a physically possible staffed town
EARNING_TOWN = [
    hall(),
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "dock", "complete": True},
    {"kind": "yard", "complete": True},
    {"kind": "market", "complete": True},
    {"kind": "fishboat", "complete": True},
]


class PlannerNextTests(unittest.TestCase):
    def test_next_returns_build_commands_until_done(self) -> None:
        planner = Planner({"t": "build", "kind": "house", "count": 2}, "0xtest")
        step = planner.next(state())
        self.assertEqual(step.command, "build house")
        self.assertFalse(step.done)
        # the God placed one house (still building): totals count placed ones
        step = planner.next(state(buildings=[hall(), {"kind": "house", "complete": False}]))
        self.assertEqual(step.command, "build house")
        step = planner.next(state(buildings=[hall(), {"kind": "house", "complete": True},
                                             {"kind": "house", "complete": False}]))
        self.assertTrue(step.done)
        self.assertIsNone(step.command)

    def test_next_waits_with_next_day_until_affordable(self) -> None:
        # second boat: 1200cr, town earns 74/day, starts with 100cr
        planner = Planner({"t": "build", "kind": "fishboat", "count": 2}, "0xtest")
        step = planner.next(state(credits=100, buildings=EARNING_TOWN))
        self.assertEqual(step.command, "next day")
        step = planner.next(state(credits=174, day=1, buildings=EARNING_TOWN))
        self.assertEqual(step.command, "next day")
        step = planner.next(state(credits=1_500, day=19, buildings=EARNING_TOWN))
        self.assertEqual(step.command, "build boat")

    def test_people_gate_reacts_until_houses_complete(self) -> None:
        """Live-observed rule: a build needs free settlers; population comes
        only from COMPLETED hall/houses. The planner reacts: build houses,
        wait for them to complete, then the dock unlocks."""
        planner = Planner(
            {"t": "par", "kids": [
                {"t": "build", "kind": "dock", "count": 1},
                {"t": "build", "kind": "house", "count": 2},
            ]}, "0xtest")
        day, credits = 1, 12_000
        buildings = [{"kind": "town_hall", "complete": False, "progress": 0.0}]
        # dock is staff-blocked; the house is ready -> build it
        step = planner.next(state(credits=credits, day=day, buildings=buildings))
        self.assertEqual(step.command, "build house")
        buildings.append({"kind": "house", "complete": False, "progress": 0.0})
        step = planner.next(state(credits=credits - 500, day=day, buildings=buildings))
        self.assertEqual(step.command, "build house")
        buildings.append({"kind": "house", "complete": False, "progress": 0.0})
        # nothing ready, but houses are under construction -> react with next day
        step = planner.next(state(credits=credits - 1_000, day=day, buildings=buildings))
        self.assertEqual(step.command, "next day")
        # houses complete -> population 16 -> the dock unlocks
        buildings = [{"kind": "town_hall", "complete": False, "progress": 0.0},
                     {"kind": "house", "complete": True}, {"kind": "house", "complete": True}]
        step = planner.next(state(credits=credits - 1_000, day=day + 2, buildings=buildings))
        self.assertEqual(step.command, "build dock")

    def test_rules_graph_edges(self) -> None:
        """The graph is state patterns -> command. The forbidden edge must not
        exist; the founding and housing edges must."""
        # [] -> build town hall
        self.assertEqual(RULES_GRAPH["build town hall"]["requires"], [])
        self.assertEqual(RULES_GRAPH["build town hall"]["staff"], 0)
        # ["town hall", *] -> build house
        self.assertEqual(RULES_GRAPH["build house"]["requires"], ["town_hall"])
        self.assertEqual(RULES_GRAPH["build house"]["staff"], 0)
        # ["town hall"] -> build dock MUST NOT EXIST: the dock edge also
        # demands staff, and no edge leads to a dock from an empty town
        self.assertEqual(RULES_GRAPH["build dock"]["requires"], ["town_hall"])
        self.assertEqual(RULES_GRAPH["build dock"]["staff"], 2)
        # capacity rule lives on the boat edge, not on the dock edge
        self.assertEqual(RULES_GRAPH["build boat"]["requires"], ["dock"])
        self.assertEqual(RULES_GRAPH["build boat"]["max_per"], {"dock": 4})
        # every build kind in the rules data has exactly one edge
        for kind in simulator.ASSETS:
            self.assertIn(f"build {COMMAND_LABELS[kind]}", RULES_GRAPH)
        self.assertEqual(len(RULES_GRAPH), len(simulator.ASSETS))

    def test_phase1_rules_graph_edges(self) -> None:
        # nexus-phase-1-industry: farm/factory/mall with staff gating
        self.assertEqual(RULES_GRAPH["build farm"]["requires"], ["town_hall"])
        self.assertEqual(RULES_GRAPH["build farm"]["staff"], 4)
        self.assertEqual(RULES_GRAPH["build factory"]["requires"], ["farm"])
        self.assertEqual(RULES_GRAPH["build factory"]["staff"], 10)
        self.assertEqual(RULES_GRAPH["build shopping mall"]["requires"], ["town_hall"])
        self.assertEqual(RULES_GRAPH["build shopping mall"]["staff"], 16)

    def test_phase2_rules_graph_edges(self) -> None:
        # nexus-phase-2-services: civic services, staff-gated
        expected = {
            "build dentist": 2,
            "build hospital": 8,
            "build fire services": 3,
            "build police": 3,
        }
        for edge, staff in expected.items():
            self.assertEqual(RULES_GRAPH[edge]["requires"], ["town_hall"], edge)
            self.assertEqual(RULES_GRAPH[edge]["staff"], staff, edge)

    def test_phase2_civic_builds_are_staff_gated(self) -> None:
        # hall only (pop 4): hospital needs 8 free settlers -> blocked
        planner = Planner({"t": "build", "kind": "hospital", "count": 1}, "0xtest")
        step = planner.next(state(buildings=[hall()]))
        self.assertIsNone(step.command)
        self.assertIn("needs 8 free settlers", step.message)
        # hall + 1 house (pop 12): hospital builds
        buildings = [hall(), {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build hospital")

    def test_phase2_welfare_scales_population_and_unlocks_second_market(self) -> None:
        # 4 houses base pop 36; the four services add welfare 5 ->
        # multiplier 1.25 -> pop 45, so a 2nd market fits (peoplePer 30)
        houses = [{"kind": "house", "complete": True} for _ in range(4)]
        services = [{"kind": "dentist", "complete": True},
                    {"kind": "fire_services", "complete": True},
                    {"kind": "police", "complete": True},
                    {"kind": "hospital", "complete": True}]
        planner = Planner({"t": "build", "kind": "market", "count": 2}, "0xtest")
        step = planner.next(state(credits=10_000, buildings=[
            hall(), *houses, *services, {"kind": "market", "complete": True}]))
        self.assertEqual(planner.welfare, 5)
        self.assertEqual(planner.population, 45)
        self.assertEqual(step.command, "build market")
        # without the services (pop 36) the cap allows only 1 market
        planner2 = Planner({"t": "build", "kind": "market", "count": 2}, "0xtest")
        step2 = planner2.next(state(credits=10_000, buildings=[
            hall(), *houses, {"kind": "market", "complete": True}]))
        self.assertEqual(planner2.population, 36)
        self.assertIsNone(step2.command)
        self.assertIn("can support 1 market", step2.message)

    def test_phase3_rules_graph_edges(self) -> None:
        # nexus-phase-3-leisure: park (no staff), cinema, stadium
        expected = {"build park": 0, "build cinema": 5, "build stadium": 12}
        for edge, staff in expected.items():
            self.assertEqual(RULES_GRAPH[edge]["requires"], ["town_hall"], edge)
            self.assertEqual(RULES_GRAPH[edge]["staff"], staff, edge)

    def test_phase3_stadium_is_staff_gated(self) -> None:
        planner = Planner({"t": "build", "kind": "stadium", "count": 1}, "0xtest")
        # hall only (pop 4): stadium needs 12 free settlers -> blocked
        step = planner.next(state(buildings=[hall()]))
        self.assertIsNone(step.command)
        self.assertIn("needs 12 free settlers", step.message)
        # hall + 1 house (pop 12): exactly 12 free -> builds
        buildings = [hall(), {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build stadium")

    def test_phase3_park_welfare_scales_population(self) -> None:
        # hall + 5 houses = base 44; park welfare 1 -> floor(44*1.05)=46
        houses = [{"kind": "house", "complete": True} for _ in range(5)]
        planner = Planner({"t": "build", "kind": "cinema", "count": 1}, "0xtest")
        step = planner.next(state(credits=10_000, buildings=[
            hall(), *houses, {"kind": "park", "complete": True}]))
        self.assertEqual(planner.welfare, 1)
        self.assertEqual(planner.population, 46)
        self.assertEqual(step.command, "build cinema")

    def test_phase3_park_people_per_cap(self) -> None:
        # park: peoplePer 24, need 0 -> allowed = 1 + floor(pop/24)
        planner = Planner({"t": "build", "kind": "park", "count": 2}, "0xtest")
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "house", "complete": True},
                     {"kind": "park", "complete": True}]
        step = planner.next(state(buildings=buildings))  # pop 20 -> allowed 1
        self.assertIsNone(step.command)
        self.assertIn("can support 1 park", step.message)
        # pop 44 (hall + 5 houses): allowed = 1 + 44//24 = 2
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(5)] + [
            {"kind": "park", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build park")

    def test_phase4_rules_graph_edges(self) -> None:
        # nexus-phase-4-waterfront
        self.assertEqual(RULES_GRAPH["build tourist ship"]["requires"], ["dock"])
        self.assertEqual(RULES_GRAPH["build tourist ship"]["staff"], 2)
        self.assertEqual(RULES_GRAPH["build tourist ship"]["max_per"], {"dock": 2})
        self.assertEqual(RULES_GRAPH["build car mechanic"]["requires"], ["car_park"])
        self.assertEqual(RULES_GRAPH["build car mechanic"]["staff"], 2)
        self.assertEqual(RULES_GRAPH["build car mechanic"]["max_per"], {})

    def test_phase4_tourist_ship_requires_dock_and_berths(self) -> None:
        planner = Planner({"t": "build", "kind": "tourist_ship", "count": 1}, "0xtest")
        # no dock: blocked
        step = planner.next(state(buildings=[hall(), {"kind": "house", "complete": True}]))
        self.assertIsNone(step.command)
        self.assertIn("requires a started dock", step.message)
        # dock + house + 2 ships already placed: third blocked by 2-per-dock cap
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "dock", "complete": True},
                     {"kind": "tourist_ship", "complete": True},
                     {"kind": "tourist_ship", "complete": True}]
        planner = Planner({"t": "build", "kind": "tourist_ship", "count": 3}, "0xtest")
        step = planner.next(state(credits=10_000, buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("at most 2 tourist ship per dock", step.message)

    def test_phase4_car_mechanic_requires_car_park(self) -> None:
        planner = Planner({"t": "build", "kind": "car_mechanic", "count": 1}, "0xtest")
        buildings = [hall(), {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("requires a started car park", step.message)
        buildings.append({"kind": "car_park", "complete": True})
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build car mechanic")

    def test_people_per_cap_gates_extra_farm(self) -> None:
        # hall + 1 house (pop 12): 1 farm allowed, second blocked by peoplePer 24
        planner = Planner({"t": "build", "kind": "farm", "count": 2}, "0xtest")
        buildings = [hall(), {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build farm")
        buildings.append({"kind": "farm", "complete": True})
        step = planner.next(state(buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("can support 1 farm", step.message)
        # pop 28 (hall + 3 houses): allowed = 1 + (28-4)//24 = 2
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(3)] + [
            {"kind": "farm", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build farm")

    def test_people_per_cap_gates_extra_mall(self) -> None:
        # hall + 8 houses (pop 68): allowed = 1 + (68-16)//48 = 2 malls
        planner = Planner({"t": "build", "kind": "shopping_mall", "count": 3}, "0xtest")
        buildings = [hall()] + [{"kind": "house", "complete": True} for _ in range(8)]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build shopping mall")
        buildings += [{"kind": "shopping_mall", "complete": True},
                      {"kind": "shopping_mall", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("can support 2 shopping mall", step.message)

    def test_phase1_factory_waits_for_farm_and_staff(self) -> None:
        planner = Planner({"t": "build", "kind": "factory", "count": 1}, "0xtest")
        # hall only: factory needs a started farm (and 10 free staff)
        step = planner.next(state(buildings=[hall()]))
        self.assertIsNone(step.command)
        self.assertIn("requires a started farm", step.message)
        # farm started, hall + 2 houses complete = population 20; farm staff 4
        # -> 16 free -> factory staff 10 fits
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "house", "complete": True},
                     {"kind": "farm", "complete": False}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build factory")
        # not enough free staff: hall+1 house = 12 pop, farm staff 4 -> 8 free < 10
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "farm", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("needs 10 free settlers", step.message)

    def test_phase1_farm_and_mall_staff_gating(self) -> None:
        # farm: 4 free staff; hall+1 house = 12 pop -> build farm
        planner = Planner({"t": "build", "kind": "farm", "count": 1}, "0xtest")
        buildings = [hall(), {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build farm")
        # mall needs 16 free: hall+1 house = 12 -> blocked
        planner = Planner({"t": "build", "kind": "shopping_mall", "count": 1}, "0xtest")
        step = planner.next(state(buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("needs 16 free settlers", step.message)
        # hall + 2 houses = 20 free -> mall builds
        buildings = [hall(), {"kind": "house", "complete": True},
                     {"kind": "house", "complete": True}]
        step = planner.next(state(buildings=buildings))
        self.assertEqual(step.command, "build shopping mall")

    def test_every_command_matches_the_rules_graph(self) -> None:
        """INVARIANT: any command next(state) emits is legal per ASSETS at
        that exact state — checked here by an INDEPENDENT re-implementation
        of the rules, not the planner's own code."""
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "town_hall", "count": 1},
            {"t": "build", "kind": "house", "count": 4},
            {"t": "build", "kind": "dock", "count": 1},
            {"t": "build", "kind": "fishboat", "count": 2},
        ]}

        def is_legal(command: str, snap: dict) -> bool:
            if command == "next day":
                return True
            label = command.removeprefix("build ")
            kind = {v: k for k, v in COMMAND_LABELS.items()}[label]
            asset = simulator.ASSETS[kind]
            placed: dict[str, int] = {}
            complete: dict[str, int] = {}
            for building in snap["buildings"]:
                k = building["kind"]
                placed[k] = placed.get(k, 0) + 1
                if building.get("complete"):
                    complete[k] = complete.get(k, 0) + 1
            for requirement in asset["requires"]:
                if placed.get(requirement, 0) < 1:
                    return False  # constraint: a started one must exist
            if kind == "fishboat" and placed.get("fishboat", 0) >= 4 * max(1, placed.get("dock", 0)):
                return False  # boat cap
            if kind not in ("town_hall", "house"):
                population = (4 * complete.get("town_hall", 0) + 8 * complete.get("house", 0))
                employed = sum(4 * placed.get(k, 0) if k == "fishboat" else asset_people[k] * placed.get(k, 0)
                               for k in ("dock", "yard", "market", "church", "car_park", "fishboat"))
                if asset["people"] > population - employed:
                    return False  # staff constraint
            return snap["credits"] >= asset["cost"]

        def apply(snap: dict, command: str) -> dict:
            import copy as _copy
            snap = _copy.deepcopy(snap)
            if command == "next day":
                snap["day"] += 1
                return snap
            label = command.removeprefix("build ")
            kind = {v: k for k, v in COMMAND_LABELS.items()}[label]
            snap["credits"] -= simulator.ASSETS[kind]["cost"]
            snap["buildings"].append({"kind": kind, "complete": True})
            return snap

        asset_people = {k: v["people"] for k, v in simulator.ASSETS.items()}
        snap = {"day": 1, "credits": 12_000, "founded": False, "buildings": []}
        planner = Planner(tree, "0xtest")
        emitted = []
        for _ in range(60):
            step = planner.next(snap)
            if step.done:
                break
            self.assertTrue(is_legal(step.command, snap),
                            f"'{step.command}' is illegal at day {snap['day']}")
            emitted.append(step.command)
            snap = apply(snap, step.command)
        self.assertTrue(step.done)
        self.assertIn("build dock", emitted)
        # the dock may only appear after the hall exists (its constraint)
        self.assertLess(emitted.index("build town hall"), emitted.index("build dock"))

    def test_next_stalls_when_credits_stay_flat(self) -> None:
        # church 1000cr, town has 0cr, hall + 1 house (12 free: staffable),
        # and the real economy pays nothing. The planner REACTS: next day each
        # time, stalling only when the OBSERVED credits stay flat across
        # FLAT_DAY_LIMIT real day advances.
        planner = Planner({"t": "build", "kind": "church", "count": 1}, "0xtest")
        buildings = [hall(), {"kind": "house", "complete": True}]
        for day in range(planner.FLAT_DAY_LIMIT):
            step = planner.next(state(credits=0, day=day, buildings=buildings))
            self.assertEqual(step.command, "next day")
        step = planner.next(state(credits=0, day=planner.FLAT_DAY_LIMIT, buildings=buildings))
        self.assertIsNone(step.command)
        self.assertIn("income cannot fund", step.message)

    def test_next_alt_choice_is_stable_across_calls(self) -> None:
        tree = {"t": "alt", "kids": [
            {"t": "build", "kind": "market", "count": 1},
            {"t": "build", "kind": "yard", "count": 1},
        ]}
        planner = Planner(tree, "0xtest")
        first = planner.next(state())
        again = planner.next(state())
        self.assertEqual(first.command, again.command)
        self.assertTrue(any("or-group resolved" in w for w in first.warnings))

    def test_next_reports_unknown_wish_in_warnings(self) -> None:
        tree = {"t": "par", "kids": [
            {"t": "build", "kind": "house", "count": 1},
            {"t": "unknown", "text": "a dragon"},
        ]}
        planner = Planner(tree, "0xtest")
        step = planner.next(state())
        self.assertEqual(step.command, "build house")
        self.assertTrue(any("dragon" in w for w in step.warnings))

    def test_next_drives_whole_plan_with_a_toy_god(self) -> None:
        """Feed next() through a toy God: builds complete instantly, next day
        pays the simulated +74/day. The loop must finish the wish."""
        planner = Planner({"t": "build", "kind": "church", "count": 1}, "0xtest")
        day = 0
        credits = 100
        buildings = list(EARNING_TOWN)
        sent = []
        for _ in range(40):
            step = planner.next(state(credits=credits, day=day, buildings=buildings))
            if step.done:
                break
            command = step.command
            sent.append(command)
            if command == "next day":
                day += 1
                credits += 74
            else:
                kind = {"build church": "church"}[command]
                credits -= 1_000
                buildings.append({"kind": kind, "complete": True})
        else:
            self.fail("toy God loop did not finish the wish")
        self.assertTrue(step.done)
        self.assertEqual(sent.count("next day"), 13)  # 100 + 13*74 = 1062 >= 1000
        self.assertIn("build church", sent)


if __name__ == "__main__":
    unittest.main()
