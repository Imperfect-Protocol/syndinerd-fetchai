"""Route normaliser special forms (join/status/rules/...) to routing ops."""

import re
from typing import Any

# Local / info commands the LLM may emit instead of a plan expression.
_LOCAL_FORM_RES = {
    "self_check": re.compile(r"^\s*self[_\s-]*check\s*$", re.IGNORECASE),
    "whoami": re.compile(r"^\s*who\s*ami\s*$", re.IGNORECASE),
    "leave": re.compile(r"^\s*leave\s*$", re.IGNORECASE),
    "status": re.compile(r"^\s*status\s*$", re.IGNORECASE),
    "rules": re.compile(r"^\s*rules\s*$", re.IGNORECASE),
    "help": re.compile(r"^\s*help\s*[.!]?\s*$", re.IGNORECASE),
}
_JOIN_FORM_RE = re.compile(r"^\s*\(?\s*join\s+(0[xX][0-9a-fA-F]{8,64})\s*\)?\s*[.!]?\s*$")

# Explicit additive markers in the player's own words: these force the
# "add" intent even if the LLM emitted a plain expression.
_ADD_MARK_RE = re.compile(r"\b(more|additional|another|extra)\b", re.IGNORECASE)


def special_form(expression: str) -> dict[str, Any] | None:
    """Map a normaliser special form onto a routing op, or None."""
    clean = (expression or "").strip()
    join_match = _JOIN_FORM_RE.match(clean)
    if join_match:
        return {"op": "local", "kind": "join", "arg": join_match.group(1).lower()}
    for kind, pattern in _LOCAL_FORM_RES.items():
        if pattern.match(clean):
            return _local_route(kind)
    return None


def _local_route(kind: str) -> dict[str, Any]:
    if kind == "status":
        return {"op": "god_command", "command": "status"}
    if kind == "rules":
        return {"op": "rules"}
    return {"op": "local", "kind": kind, "arg": None}
