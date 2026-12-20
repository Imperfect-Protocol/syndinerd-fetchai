"""Place a building by choosing coordinates from the God's placement maps."""

import json
import os
import time
from typing import Any

import placement
from live_loop.loop_result import LoopResult
from live_loop.progress import FATAL_GOD_ERRORS, MAX_COORD_TRIES
from town.assets import COMMAND_LABELS


class CoordPlacer:
    """Pick a spot from the server maps and place the building by coords.

    Spots are drawn by weighted random from the maps' heat pipeline. The
    agent never assumes the server auto-places: a refused spot moves to the
    next weighted-random draw (bounded); a fatal God error exits immediately.
    """

    def __init__(
        self,
        god: Any,
        code: str,
        kind: str,
        state: dict[str, Any],
        executed: list[str],
        warnings: list[str],
        day: int | None,
        credits: int | None,
        deadline: float,
        emit: Any,
    ) -> None:
        self.god = god
        self.code = code
        self.kind = kind
        self.state = state
        self.executed = executed
        self.warnings = warnings
        self.day = day
        self.credits = credits
        self.deadline = deadline
        self.emit = emit
        self.label = COMMAND_LABELS.get(kind, kind)
        self.maps_path: Any = None
        self.picker: Any = None
        self.tried: set[tuple[int, int, int]] = set()
        self.last_reply = ""
        self.tries = 0

    def build(self) -> tuple[str, dict[str, Any]] | LoopResult:
        maps = self._fetch_maps()
        if isinstance(maps, LoopResult):
            return maps
        self.picker = placement.HeatPicker(self.kind, maps, self.state)
        self._write_maps_if_configured(maps)
        if not self.picker.by_tile:
            return self._no_valid_spot(maps)
        return self._attempt_loop()

    def _fetch_maps(self) -> dict[str, Any] | LoopResult:
        try:
            maps = self.god.maps(self.code)
        except Exception as exc:  # transport failure: fatal, no retries
            return self._error(
                f"building {self.label}: the God did not answer the maps request "
                f"({type(exc).__name__})"
            )
        if not isinstance(maps, dict) or maps.get("error") or "roadsmap" not in maps:
            err = str((maps or {}).get("error") or "unreadable maps")
            return self._error(
                f"building {self.label}: could not read the town maps ({err})")
        return maps

    def _write_maps_if_configured(self, maps: dict[str, Any]) -> None:
        # maps go to files (AGENT_LOG_MAPS_DIR), never to the log
        maps_dir = os.environ.get("AGENT_LOG_MAPS_DIR", "").strip()
        if not maps_dir:
            return
        self.maps_path = placement.write_maps_file(maps_dir, self.kind, self.picker)
        if self.maps_path is not None:
            self.emit(f"placement maps written: {self.maps_path}")

    def _no_valid_spot(self, maps: dict[str, Any]) -> LoopResult:
        diagnosis = placement.find_spot(self.kind, maps, self.state)
        reason = (diagnosis or {}).get("reason") or "every placement is invalid"
        return self._error(
            f"building {self.label}: no valid spot on the maps ({reason})")

    def _attempt_loop(self) -> tuple[str, dict[str, Any]] | LoopResult:
        for attempt in range(MAX_COORD_TRIES):
            if time.monotonic() >= self.deadline:
                return LoopResult(
                    "budget", self.executed, self.warnings,
                    "reply budget reached part-way; say continue",
                    day=self.day, credits=self.credits)
            spot = self.picker.pick(exclude=self.tried, attempt=attempt)
            if spot is None:
                break
            outcome = self._attempt_spot(attempt, spot)
            if isinstance(outcome, LoopResult):
                return outcome
            if outcome is not None:
                return outcome
        return self._all_refused()

    def _attempt_spot(
        self,
        attempt: int,
        spot: dict[str, Any],
    ) -> tuple[str, dict[str, Any]] | LoopResult | None:
        self.tries += 1
        self.tried.add((spot["i"], spot["j"], spot["rot"]))
        command = (
            f"build {self.label} at {spot['x']} {spot['y']} "
            f"facing {spot['facing']}"
        )
        self._emit_try(attempt, spot)
        try:
            res = self.god.command(self.code, command)
        except Exception as exc:  # transport failure: fatal, no retries
            return self._error(
                f"the God did not answer '{command}' ({type(exc).__name__})")
        if isinstance(res, dict) and res.get("error"):
            return self._handle_refusal(command, str(res.get("error")), res)
        effects = res.get("effects") or {} if isinstance(res, dict) else {}
        if effects.get("placed"):
            self._record_placed(spot)
            return command, res
        reply = str(res.get("reply") or "").strip() if isinstance(res, dict) else ""
        self.last_reply = reply  # refused / pending / unexpected: next candidate
        return None

    def _handle_refusal(
        self,
        command: str,
        err: str,
        res: dict[str, Any],
    ) -> tuple[str, dict[str, Any]] | LoopResult | None:
        if err in FATAL_GOD_ERRORS:
            return self._error(f"the God rejected '{command}': {err}")
        self.last_reply = err
        return None  # God-side refusal: try the next candidate

    def _emit_try(self, attempt: int, spot: dict[str, Any]) -> None:
        self.emit(json.dumps({
            "event": "plan_try",
            "attempt": attempt + 1,
            "spot": f"{spot['x']},{spot['y']}",
            "local": f"{spot['i']},{spot['j']}",
            "facing": spot["facing"],
        }, ensure_ascii=False))

    def _record_placed(self, spot: dict[str, Any]) -> None:
        if self.maps_path is None:
            return
        with open(self.maps_path, "a", encoding="utf-8") as fh:
            fh.write(f"local={spot['i']},{spot['j']}\n")

    def _all_refused(self) -> LoopResult:
        noun = "spot" if self.tries == 1 else "spots"
        detail = (
            f"Last refusal: {self.last_reply}" if self.last_reply
            else "the God gave no refusal detail"
        )
        return self._error(
            f"building {self.label}: the God refused all {self.tries} "
            f"map-chosen {noun}; {detail}")

    def _error(self, message: str) -> LoopResult:
        return LoopResult(
            "error", self.executed, self.warnings, message,
            day=self.day, credits=self.credits)
