"""Tests for the live build loop (town_loop) with a fake God."""

import os
import re
import time
import unittest
from pathlib import Path

import placement
from simulator import ASSETS, COMMAND_LABELS
from town_loop import run_plan


LABEL_TO_KIND = {f"build {label}": kind for kind, label in COMMAND_LABELS.items()}
BUILD_COORDS_RE = re.compile(r"^build (.+) at (\d+)[ ,](\d+) facing (\w+)$")


class FakeGod:
    """Toy God: builds complete instantly; next day pays a flat daily income.

    maps() reflects placed buildings: the loop's coords picks see the
    occupancy the way the real God's maps would.
    """

    configured = True

    def __init__(self, state: dict):
        self.state_value = state
        self.commands: list[str] = []
        self.reject: str | None = None      # command text to reject (error reply)
        self.fail_builds: int = 0           # first N build commands: God-style refusal
        self.error_reply: str | None = None # build commands answer with this error instead
        self.refusal_reply: str | None = None  # the reply text a refusal carries (None = default wording)
        self.maps_broken: bool = False      # maps endpoint returns junk
        self.frozen: bool = False            # accept commands, change nothing
        self.state_broken: bool = False      # state endpoint returns junk
        self.state_failures: int = 0         # fail the next N state fetches
        self.state_calls: int = 0
        self.income: int = 74                # credits per "next day"
        self._buildings_map: list[int] = [0] * (48 * 48)

    def state(self, code: str) -> dict:
        self.state_calls += 1
        if self.state_failures > 0:
            self.state_failures -= 1
            return {}
        if self.state_broken:
            return {}
        return {"ok": True, "city": {"state": self.state_value}}

    def maps(self, code: str) -> dict:
        if self.maps_broken:
            return {"error": "http_500"}
        size = 48
        tiles = [3] * (size * size)
        for j in range(size):
            for i in range(44, size):
                tiles[j * size + i] = 0  # water: the east edge is sea
        return {
            "ok": True,
            "roadsmap": {"width": size, "height": size, "format": "u8-row-major",
                         "values": tiles},
            "buildingsmap": {"width": size, "height": size, "format": "u8-row-major",
                             "values": list(self._buildings_map)},
            "indexmap": {"width": size, "height": size, "format": "i16-row-major",
                         "values": [0] * (size * size)},
            "serverheightmap": {"width": 49, "height": 49, "format": "float32-row-major",
                                "values": [0.5] * (49 * 49)},
            "buildingsById": {},
            "labels": {},
        }

    def _stamp(self, kind: str, text: str) -> None:
        """Occupy the footprint the command named (like the God would)."""
        match = BUILD_COORDS_RE.match(text)
        if not match:
            return
        rot = {"south": 0, "west": 1, "north": 2, "east": 3}.get(match.group(4), 0)
        x, y = int(match.group(2)), int(match.group(3))
        rw, rh = placement.rotated_footprint(kind, rot)
        i, j = 48 - x - rw + 1, y - 1
        for dy in range(rh):
            for dx in range(rw):
                k = (j + dy) * 48 + (i + dx)
                if 0 <= k < 48 * 48:
                    self._buildings_map[k] = 1

    def command(self, code: str, text: str) -> dict:
        self.commands.append(text)
        if text == self.reject:
            return {"error": "cannot do that"}
        if self.error_reply is not None:
            return {"error": self.error_reply}
        if self.frozen:
            return {"reply": "ok"}
        if text == "next day":
            self.state_value["day"] = int(self.state_value.get("day") or 0) + 1
            self.state_value["credits"] = int(self.state_value.get("credits") or 0) + self.income
            return {"reply": "a new day dawns"}
        kind = LABEL_TO_KIND.get(text)
        if kind is None:
            match = BUILD_COORDS_RE.match(text)
            if match:
                kind = LABEL_TO_KIND.get(f"build {match.group(1)}")
        if kind is not None:
            if self.fail_builds > 0:
                self.fail_builds -= 1
                reply = "That ground is taken — a building, a plaza or a road stands there, or it is water." \
                    if self.refusal_reply is None else self.refusal_reply
                return {"ok": True, "reply": reply, "effects": {}}
            self.state_value["credits"] = int(self.state_value.get("credits") or 0) - ASSETS[kind]["cost"]
            self.state_value["buildings"].append({"kind": kind, "complete": True})
            self._stamp(kind, text)
            return {"ok": True, "reply": "done",
                    "effects": {"placed": {"kind": kind}, "tilesChanged": True, "creditsChanged": True}}
        return {"reply": "done"}

    @staticmethod
    def town(credits: int = 10_000, buildings: list[dict] | None = None,
             founded: bool = True) -> dict:
        return {
            "day": 0,
            "credits": credits,
            "founded": founded,
            "buildings": buildings if buildings is not None else (
                [{"kind": "town_hall", "complete": True, "id": 1, "i": 20, "j": 20, "rot": 0}]
                if founded else []),
        }


# hall + 4 houses + dock + yard + market + fishboat, all complete:
# 36 housed, 20 employed, 16 free — a physically possible staffed town
EARNING_TOWN = [
    {"kind": "town_hall", "complete": True, "id": 1, "i": 20, "j": 20, "rot": 0},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "house", "complete": True},
    {"kind": "dock", "complete": True, "id": 2, "i": 43, "j": 10, "rot": 3},
    {"kind": "yard", "complete": True},
    {"kind": "market", "complete": True},
    {"kind": "fishboat", "complete": True, "id": 3, "i": 45, "j": 10, "rot": 0, "dockId": 2},
]


class TownLoopTests(unittest.TestCase):
    def test_loop_builds_until_done(self) -> None:
        god = FakeGod(FakeGod.town())
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(len(result.executed), 2)
        self.assertTrue(all(cmd.startswith("build house at ") for cmd in result.executed))
        self.assertEqual([cmd for cmd in god.commands if cmd.startswith("build house")],
                         result.executed)

    def test_loop_waits_with_next_day_until_affordable(self) -> None:
        # boat 1200cr, town has 100cr and earns 74/day: 15 days of waiting
        god = FakeGod(FakeGod.town(credits=100, buildings=[dict(b) for b in EARNING_TOWN]))
        result = run_plan(god, "0xtest", {"t": "build", "kind": "fishboat", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(result.executed.count("next day"), 15)
        self.assertTrue(result.executed[-1].startswith("build boat at "))

    def test_loop_done_when_town_already_satisfies_wish(self) -> None:
        god = FakeGod(FakeGod.town(buildings=[
            {"kind": "town_hall", "complete": True},
            {"kind": "house", "complete": True}, {"kind": "house", "complete": True}]))
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(result.executed, [])
        self.assertEqual(god.commands, [])

    def test_fatal_god_error_exits_after_one_attempt(self) -> None:
        god = FakeGod(FakeGod.town())
        god.error_reply = "unauthorized"
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("unauthorized", result.message)
        self.assertEqual(len(god.commands), 1)  # exactly one attempt, no retries

    def test_coords_refusal_retries_next_candidate(self) -> None:
        god = FakeGod(FakeGod.town())
        # the first build command (whatever spot it names) is refused
        # God-style; the loop must move to the NEXT deterministic spot
        god.fail_builds = 1
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "done")
        self.assertEqual(len(result.executed), 2)
        self.assertNotEqual(result.executed[0], result.executed[1])  # different spots

    def test_coords_refusals_exhaust_bounded_tries(self) -> None:
        god = FakeGod(FakeGod.town())
        god.fail_builds = 999  # every spot refused
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("refused all 20 map-chosen spots", result.message)
        self.assertEqual(len(god.commands), 20)  # bounded, no blind loop

    def test_maps_failure_is_fatal_for_the_step(self) -> None:
        god = FakeGod(FakeGod.town())
        god.maps_broken = True
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 1})
        self.assertEqual(result.status, "error")
        self.assertIn("could not read the town maps", result.message)
        self.assertEqual(god.commands, [])  # nothing sent without maps

    def test_loop_accepts_but_nothing_changes_is_refusal_ladder(self) -> None:
        god = FakeGod(FakeGod.town())
        god.frozen = True  # "ok" replies, no placed effect, no state change
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("refused all 20 map-chosen spots", result.message)
        self.assertEqual(len(god.commands), 20)

    def test_refusal_without_reply_says_so(self) -> None:
        god = FakeGod(FakeGod.town())
        god.fail_builds = 999
        god.refusal_reply = ""  # the God refused without any explanation
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2})
        self.assertEqual(result.status, "error")
        self.assertIn("the God gave no refusal detail", result.message)
        self.assertEqual(len(god.commands), 20)

    def test_loop_founds_a_new_town_by_coords(self) -> None:
        god = FakeGod(FakeGod.town(founded=False))
        result = run_plan(god, "0xtest", {"t": "build", "kind": "town_hall", "count": 1})
        self.assertEqual(result.status, "done")
        self.assertEqual(len(result.executed), 1)
        self.assertTrue(result.executed[0].startswith("build town hall at "))
        self.assertEqual(god.state_value["buildings"][0]["kind"], "town_hall")

    def test_loop_budget_is_absolute_time_and_resumable(self) -> None:
        god = FakeGod(FakeGod.town())
        # a deadline already in the past: the loop returns the budget
        # result immediately, without sending anything
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2},
                          deadline=time.monotonic() - 1.0)
        self.assertEqual(result.status, "budget")
        self.assertEqual(result.executed, [])
        self.assertEqual(god.commands, [])
        # resume with a live deadline: the same tree finishes
        resumed = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2},
                           deadline=time.monotonic() + 30.0)
        self.assertEqual(resumed.status, "done")
        self.assertEqual(len(resumed.executed), 2)

    def test_loop_runs_until_the_deadline_or_done(self) -> None:
        god = FakeGod(FakeGod.town())
        # a generous deadline: the whole wish finishes before it expires
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 2},
                          deadline=time.monotonic() + 30.0)
        self.assertEqual(result.status, "done")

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

    def _patch(self, god: FakeGod, tree: dict, meta: dict | None = None):
        import agent
        originals = (agent.GOD, agent.normalise_letter)
        agent.GOD = god
        agent.normalise_letter = lambda text, **kwargs: {
            "op": "plan_town", "plan": "", "tree": tree, "meta": meta or {}}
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
        self.assertIn("- build house at ", result["text"])
        houses = [cmd for cmd in god.commands if cmd.startswith("build house")]
        self.assertEqual(len(houses), 2)
        self.assertNotEqual(houses[0], houses[1])
        for cmd in houses:
            match = BUILD_COORDS_RE.match(cmd)
            self.assertIsNotNone(match)
            x, y = int(match.group(2)), int(match.group(3))
            self.assertTrue(1 <= x <= 48 and 1 <= y <= 48)
            self.assertIn(match.group(4), ("south", "west", "north", "east"))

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
        houses = [cmd for cmd in god.commands if cmd.startswith("build house")]
        self.assertEqual(len(houses), 2)
        self.assertNotEqual(houses[0], houses[1])
        self.assertTrue(all(BUILD_COORDS_RE.match(cmd) for cmd in houses))
        self.assertNotIn("user-resume", agent._pending_plans)

    def test_continue_survives_hosted_global_reset(self) -> None:
        # the hosted runner resets globals between invocations: a budget
        # truncation must persist its plan so the NEXT invocation's
        # `continue` can resume it
        import agent

        class FakeStorage:
            def __init__(self) -> None:
                self.kv: dict[str, dict] = {}

            def get(self, key: str):
                return self.kv.get(key)

            def set(self, key: str, value: dict) -> None:
                self.kv[key] = value

            def remove(self, key: str) -> None:
                self.kv.pop(key, None)

        class BudgetLoop:
            """A run_plan stand-in: the first call truncates, the rest finish."""

            def __init__(self) -> None:
                self.calls = 0

            def __call__(self, god, code, tree, **kwargs):
                from town_loop import LoopResult as LR
                self.calls += 1
                if self.calls == 1:
                    return LR("budget", [], [], "reply budget reached part-way; say continue")
                return LR("done", ["build house at 5 1 facing south"], [], "the wish is satisfied",
                          day=1, credits=9000)

        god = FakeGod(FakeGod.town())
        tree = {"t": "build", "kind": "house", "count": 2}
        stub_loop = BudgetLoop()
        originals = (agent.GOD, agent.normalise_letter, agent.run_plan)
        agent.GOD = god
        agent.normalise_letter = lambda text, **kwargs: {
            "op": "plan_town", "plan": "", "tree": tree, "meta": {"intent": "add"}}
        agent.run_plan = stub_loop
        storage = FakeStorage()
        self._bind("user-persisted-continue")
        try:
            # invocation 1: the letter truncates on budget
            first = agent.run_god_task("build 2 houses", sender="user-persisted-continue")
            self.assertIn("say `continue`", first["text"])
            agent.persist_pairing(storage, "user-persisted-continue")
            agent.persist_pending_plan(storage, "user-persisted-continue")
            agent.PAIRINGS.reset()
            agent._pending_plans.clear()  # the hosted runner drops globals

            # invocation 2: `continue` rehydrates the pairing and the plan
            agent.load_persisted_pairing(storage, "user-persisted-continue")
            agent.load_persisted_plan(storage, "user-persisted-continue")
            second = agent.run_god_task("continue", sender="user-persisted-continue")
            self.assertEqual(second["status"], "completed")
            self.assertIn("Done", second["text"])
            agent.persist_pending_plan(storage, "user-persisted-continue")
            # the finished plan is gone from storage
            self.assertNotIn(agent._plan_key("user-persisted-continue"), storage.kv)
        finally:
            agent.GOD, agent.normalise_letter, agent.run_plan = originals
            agent.PAIRINGS.unbind("user-persisted-continue")
            agent._pending_plans.clear()

    def test_other_message_cancels_the_pending_plan(self) -> None:
        # any non-resume message cancels a pending plan: memory AND the
        # storage copy (persisted at the end of the invocation)
        import agent

        class FakeStorage:
            def __init__(self) -> None:
                self.kv: dict[str, dict] = {}

            def get(self, key: str):
                return self.kv.get(key)

            def set(self, key: str, value: dict) -> None:
                self.kv[key] = value

            def remove(self, key: str) -> None:
                self.kv.pop(key, None)

        god = FakeGod(FakeGod.town())
        tree = {"t": "build", "kind": "house", "count": 2}
        originals = (agent.GOD, agent.normalise_letter)
        agent.GOD = god
        agent.normalise_letter = lambda text, **kwargs: {"op": "chat"}
        storage = FakeStorage()
        self._bind("user-cancel")
        try:
            agent._remember_pending_plan("user-cancel", tree, "some plan")
            agent.persist_pending_plan(storage, "user-cancel")
            self.assertIn(agent._plan_key("user-cancel"), storage.kv)
            # a non-resume message: the plan is cancelled, the chat answers
            result = agent.run_god_task("status", sender="user-cancel")
            self.assertEqual(result["status"], "completed")
            self.assertNotIn("user-cancel", agent._pending_plans)
            agent.persist_pending_plan(storage, "user-cancel")
            self.assertNotIn(agent._plan_key("user-cancel"), storage.kv)
            # and a later `continue` has nothing to resume: it is plain chat
            chat = agent.run_god_task("continue", sender="user-cancel")
            self.assertNotIn("Done", chat.get("text", ""))
        finally:
            agent.GOD, agent.normalise_letter = originals
            agent.PAIRINGS.unbind("user-cancel")
            agent._pending_plans.clear()

    def test_resume_words_tolerate_punctuation(self) -> None:
        # "continue." / " Continue " / "go on!" all match the resume words
        for message in ("continue.", " Continue ", "go on!", "keep going,", "resume"):
            import agent
            self.assertTrue(agent._resume_word(message), message)
        self.assertFalse(agent._resume_word("continue the story"))

    def test_additive_wish_builds_more_instead_of_rejecting(self) -> None:
        # "build additional 3 houses" on a town that already has 3 houses:
        # the player wants 3 MORE — the wish must not be rejected
        import agent
        god = FakeGod(FakeGod.town(buildings=[
            {"kind": "town_hall", "complete": True, "id": 1, "i": 20, "j": 20, "rot": 0},
            {"kind": "house", "complete": True}, {"kind": "house", "complete": True},
            {"kind": "house", "complete": True},
        ]))
        tree = {"t": "build", "kind": "house", "count": 3}
        originals = self._patch(god, tree, meta={"intent": "add"})
        self._bind("user-additive")
        try:
            result = agent.run_god_task("build additional 3 houses", sender="user-additive")
        finally:
            agent.GOD, agent.normalise_letter = originals
            agent.PAIRINGS.unbind("user-additive")
        self.assertEqual(result["status"], "completed")
        self.assertIn("Done - I ran 3 command(s)", result["text"])
        houses = [cmd for cmd in god.commands if cmd.startswith("build house")]
        self.assertEqual(len(houses), 3)
        placed = sum(1 for b in god.state_value["buildings"] if b.get("kind") == "house")
        self.assertEqual(placed, 6)  # 3 existing + 3 new

    def test_total_wish_still_rejects_when_already_satisfied(self) -> None:
        # a town SPEC (totals semantics, e.g. "my town should have 3
        # houses") is satisfied by the existing 3 houses — the "already
        # satisfies" reply stays correct for explicit totals intents
        import agent
        god = FakeGod(FakeGod.town(buildings=[
            {"kind": "town_hall", "complete": True, "id": 1, "i": 20, "j": 20, "rot": 0},
            {"kind": "house", "complete": True}, {"kind": "house", "complete": True},
            {"kind": "house", "complete": True},
        ]))
        tree = {"t": "build", "kind": "house", "count": 3}
        originals = self._patch(god, tree, meta={"intent": "total"})
        self._bind("user-total")
        try:
            result = agent.run_god_task("my town should have 3 houses", sender="user-total")
        finally:
            agent.GOD, agent.normalise_letter = originals
            agent.PAIRINGS.unbind("user-total")
        self.assertEqual(result["status"], "completed")
        self.assertIn("already satisfies that wish", result["text"])
        self.assertEqual(god.commands, [])

    def test_maps_written_to_files(self) -> None:
        # maps go to files (AGENT_LOG_MAPS_DIR), never to the log; the
        # bundle carries the three maps plus the picked-tile marker, and
        # ctx.logger only gets a short pointer line
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            class FakeLog:
                def __init__(self) -> None:
                    self.lines: list[str] = []

                def info(self, message: str) -> None:
                    self.lines.append(message)

            god = FakeGod(FakeGod.town())
            log = FakeLog()
            os.environ["AGENT_LOG_MAPS_DIR"] = tmp
            try:
                result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 1}, log=log)
            finally:
                os.environ.pop("AGENT_LOG_MAPS_DIR", None)
            self.assertEqual(result.status, "done")
            files = sorted(Path(tmp).glob("house-*.txt"))
            self.assertEqual(len(files), 1)
            text = files[0].read_text()
            for name in ("heat=0x", "cold=0x", "weight=0x", "invalid=0x", "height=0x", "local="):
                self.assertIn(name, text)
            written = [line for line in log.lines if line.startswith("placement maps written: ")]
            self.assertEqual(len(written), 1)

    def test_run_plan_uses_caller_provided_state(self) -> None:
        god = FakeGod(FakeGod.town())
        result = run_plan(god, "0xtest", {"t": "build", "kind": "house", "count": 1},
                          state=god.state_value)
        self.assertEqual(result.status, "done")
        self.assertEqual(len(result.executed), 1)
        self.assertEqual(god.state_calls, 1)  # initial fetch skipped: refresh only
        # control: without the snapshot the loop fetches state first (2 calls),
        # and a failing first fetch aborts with the usual message
        god2 = FakeGod(FakeGod.town())
        result2 = run_plan(god2, "0xtest", {"t": "build", "kind": "house", "count": 1})
        self.assertEqual(result2.status, "done")
        self.assertEqual(god2.state_calls, 2)
        god3 = FakeGod(FakeGod.town())
        god3.state_failures = 1
        result3 = run_plan(god3, "0xtest", {"t": "build", "kind": "house", "count": 1})
        self.assertEqual(result3.status, "error")
        self.assertIn("could not read the town state", result3.message)


if __name__ == "__main__":
    unittest.main()
