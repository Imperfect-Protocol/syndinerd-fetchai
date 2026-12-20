"""Command vocabulary and state-progress verification."""

from typing import Any

from live_loop.town_state import building_count
from town.assets import COMMAND_LABELS

COMMAND_TO_KIND = {f"build {label}": kind for kind, label in COMMAND_LABELS.items()}

# Map-chosen spots tried per build step before the loop gives up. The God
# re-validates every spot; a refusal means "try the next deterministic
# candidate", not a plan failure — until the candidates run out.
MAX_COORD_TRIES = 20

# Errors that mean the agent itself cannot proceed (auth/unknown town):
# exit immediately, never retry.
FATAL_GOD_ERRORS = {"unauthorized", "unknown code"}


def progressed(before: dict[str, Any], after: dict[str, Any], command: str) -> bool:
    """Did the God actually apply the command? Guards against silent no-ops."""
    if command == "next day":
        return int(after.get("day") or 0) > int(before.get("day") or 0)
    kind = command_kind(command)
    if kind is None:
        return True  # command text outside the build vocabulary: trust the reply
    return building_count(after, kind) > building_count(before, kind)


def command_kind(command: str) -> str | None:
    kind = COMMAND_TO_KIND.get(command)
    if kind is not None:
        return kind
    # coords form: "build <label> at X Y facing F"
    return COMMAND_TO_KIND.get(command.split(" at ")[0].strip())
