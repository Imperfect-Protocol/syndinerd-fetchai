"""Tests for the resumable planner (Planner.next(state))."""

import unittest

from planner import Planner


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


# hall + dock + yard + market + fishboat, all complete: net +74/day
EARNING_TOWN = [
    hall(),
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

    def test_next_stalls_when_income_cannot_fund(self) -> None:
        # church 1000cr, town has 0cr and only a hall (upkeep bleeds credits)
        planner = Planner({"t": "build", "kind": "church", "count": 1}, "0xtest")
        step = planner.next(state(credits=0, buildings=[hall()]))
        self.assertIsNone(step.command)
        self.assertFalse(step.done)
        self.assertTrue(step.message)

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
