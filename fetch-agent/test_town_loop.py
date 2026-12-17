"""Tests for the live build loop (town_loop) with a fake God."""

import unittest

from simulator import ASSETS, COMMAND_LABELS
from town_loop import run_plan


LABEL_TO_KIND = {f"build {label}": kind for kind, label in COMMAND_LABELS.items()}


class FakeGod:
    """Toy God: builds complete instantly; next day pays a flat daily income."""

    configured = True

    def __init__(self, state: dict):
        self.state_value = state
        self.commands: list[str] = []
        self.reject: str | None = None      # command text to reject
        self.frozen: bool = False            # accept commands, change nothing
        self.state_broken: bool = False      # state endpoint returns junk
        self.income: int = 74                # credits per "next day"

    def state(self, code: str) -> dict:
        if self.state_broken:
            return {}
        return {"ok": True, "city": {"state": self.state_value}}

    def command(self, code: str, text: str) -> dict:
        self.commands.append(text)
        if text == self.reject:
            return {"error": "cannot do that"}
        if self.frozen:
            return {"reply": "ok"}
        if text == "next day":
            self.state_value["day"] = int(self.state_value.get("day") or 0) + 1
            self.state_value["credits"] = int(self.state_value.get("credits") or 0) + self.income
            return {"reply": "a new day dawns"}
        kind = LABEL_TO_KIND.get(text)
        if kind is not None:
            self.state_value["credits"] = int(self.state_value.get("credits") or 0) - ASSETS[kind]["cost"]
            self.state_value["buildings"].append({"kind": kind, "complete": True})
        return {"reply": "done"}

    @staticmethod
    def town(credits: int = 10_000, buildings: list[dict] | None = None) -> dict:
        return {
            "day": 0,
            "credits": credits,
            "founded": True,
            "buildings": buildings if buildings is not None else [
                {"kind": "town_hall", "complete": True}],
        }


# hall + 4 houses + dock + yard + market + fishboat, all complete:
# 36 housed, 20 employed, 16 free — a physically possible staffed town
EARNING_TOWN = [
    {"kind": "town_hall", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "dock", "complete": True},
    {"kind": "yard", "complete": True},
    {"kind": "market", "complete": True},
    {"kind": "fishboat", "complete": True},
]


class TownLoopTests(unittest.TestCase):
    def test_loop_builds_until_done(self) -> None:
        god = FakeGod(FakeGod.town())
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(result.executed, ["build house", "build house"])
        self.assertEqual(god.commands, ["build house", "build house"])

    def test_loop_waits_with_next_day_until_affordable(self) -> None:
        # boat 1200cr, town has 100cr and earns 74/day: 15 days of waiting
        god = FakeGod(FakeGod.town(credits=100, buildings=[dict(b) for b in EARNING_TOWN]))
        result = run_plan(god, "0xtest", {"t": "build", "kind": "fishboat", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(result.executed.count("next day"), 15)
        self.assertEqual(result.executed[-1], "build boat")

    def test_loop_done_when_town_already_satisfies_wish(self) -> None:
        god = FakeGod(FakeGod.town(buildings=[
            {"kind": "town_hall", "complete": True},
            {"kind": "house", "complete": True}, {"kind": "house", "complete": True}]))
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(result.executed, [])
        self.assertEqual(god.commands, [])

    def test_loop_stops_on_god_rejection_without_retry(self) -> None:
        god = FakeGod(FakeGod.town())
        god.reject = "build house"
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("rejected 'build house'", result.message)
        self.assertEqual(god.commands, ["build house"])  # exactly one attempt

    def test_loop_stops_when_god_accepts_but_nothing_changes(self) -> None:
        god = FakeGod(FakeGod.town())
        god.frozen = True
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("did not change", result.message)
        self.assertEqual(god.commands, ["build house"])  # no spin

    def test_loop_budget_by_step_count_is_resumable(self) -> None:
        god = FakeGod(FakeGod.town())
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 3},
                          max_steps=2)
        self.assertEqual(result.status, "budget")
        self.assertEqual(result.executed, ["build house", "build house"])
        # resume with the same tree: the state carries the progress
        resumed = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 3})
        self.assertEqual(resumed.status, "done")
        self.assertEqual(resumed.executed, ["build house"])

    def test_loop_reports_stall_when_credits_stay_flat(self) -> None:
        god = FakeGod(FakeGod.town(credits=0, buildings=[
            {"kind": "town_hall", "complete": True},
            {"kind": "house", "complete": True},  # 12 housed: church is staffable
        ]))
        god.income = 0  # the real economy pays nothing
        result = run_plan(god, "0xtest", {"t": "build", "kind": "church", "count": 1})
        self.assertEqual(result.status, "stalled")
        self.assertIn("income cannot fund", result.message)

    def test_loop_error_when_state_unreadable(self) -> None:
        god = FakeGod(FakeGod.town())
        god.state_broken = True
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 1})
        self.assertEqual(result.status, "error")
        self.assertIn("could not read", result.message)

    def test_loop_dedupes_warnings_across_steps(self) -> None:
        tree = {"t": "alt", "kids": [
            {"t": "build", "kind": "market", "count": 1},
            {"t": "build", "kind": "yard", "count": 1},
        ]}
        god = FakeGod(FakeGod.town())
        result = run_plan(god, "0xtest", tree)
        self.assertEqual(result.status, "done")
        dropped = [w for w in result.warnings if "or-group resolved" in w]
        self.assertEqual(len(dropped), 1)


class AgentPlanFlowTests(unittest.TestCase):
    """run_god_task wiring: letter -> normalise -> live loop, and resume."""

    def _bind(self, sender: str) -> None:
        import agent
        from pairing import Binding
        agent.PAIRINGS.bind(sender, Binding(code="0xabc123def4567890",
                                            town_name="Test Town", day=0, founded=True))

    def _patch(self, god: FakeGod, tree: dict):
        import agent
        originals = (agent.GOD, agent.normalise_letter)
        agent.GOD = god
        agent.normalise_letter = lambda text, **kwargs: {
            "op": "plan_town", "plan": "", "tree": tree, "meta": {}}
        return originals

    def test_letter_runs_live_loop_and_replies_done(self) -> None:
        import agent
        god = FakeGod(FakeGod.town())
        tree = {"t": "build", "kind": "house", "count": 2}
        originals = self._patch(god, tree)
        self._bind("user-plan")
        try:
            result = agent.run_god_task("build 2 houses", sender="user-plan")
        finally:
            agent.GOD, agent.normalise_letter = originals
            agent.PAIRINGS.unbind("user-plan")
        self.assertEqual(result["status"], "completed")
        self.assertIn("Done", result["text"])
        self.assertIn("- build house", result["text"])
        self.assertEqual(god.commands, ["build house", "build house"])

    def test_continue_resumes_truncated_plan(self) -> None:
        import agent
        god = FakeGod(FakeGod.town())
        tree = {"t": "build", "kind": "house", "count": 2}
        originals = self._patch(god, tree)
        self._bind("user-resume")
        agent._remember_pending_plan("user-resume", tree)
        try:
            result = agent.run_god_task("continue", sender="user-resume")
        finally:
            agent.GOD, agent.normalise_letter = originals
            agent.PAIRINGS.unbind("user-resume")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(god.commands, ["build house", "build house"])
        self.assertNotIn("user-resume", agent._pending_plans)


if __name__ == "__main__":
    unittest.main()
