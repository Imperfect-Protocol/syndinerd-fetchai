"""Truncated plans per sender, for `continue` resume and Agent Storage."""

from typing import Any

_MAX_PENDING_PLANS = 50
_RESUME_WORDS = ("continue", "go on", "keep going", "go ahead", "resume")


def plan_key(sender: str) -> str:
    return f"syndinerd/plan/{sender}"


def resume_word(command_text: str) -> bool:
    """Whether the message is a resume word (punctuation tolerated)."""
    cleaned = (command_text or "").lower().strip(" \t\n.,!?;:'\"")
    return cleaned in _RESUME_WORDS


class PendingPlans:
    def __init__(self, entries: dict[str, dict[str, Any]]) -> None:
        self.entries = entries

    def remember(
        self,
        sender: str,
        tree: dict[str, Any],
        canonical_plan: str = "",
    ) -> None:
        if len(self.entries) >= _MAX_PENDING_PLANS:
            self.entries.pop(next(iter(self.entries)))
        self.entries[sender] = {"tree": tree, "plan": canonical_plan}

    def get(self, sender: str) -> dict[str, Any] | None:
        return self.entries.get(sender)

    def pop(self, sender: str) -> None:
        self.entries.pop(sender, None)

    def load(self, storage: Any, sender: str, log: Any | None = None) -> None:
        """Rehydrate a truncated plan from Agent Storage after a global reset."""
        if storage is None:
            return
        try:
            data = storage.get(plan_key(sender))
        except Exception as exc:
            if log is not None:
                log.info(f"warning: plan load failed: {type(exc).__name__}")
            return
        if isinstance(data, dict) and data.get("tree") and sender not in self.entries:
            self.entries[sender] = {
                "tree": data["tree"],
                "plan": str(data.get("plan") or ""),
            }

    def persist(self, storage: Any, sender: str, log: Any | None = None) -> None:
        """Mirror the in-memory pending plan into Agent Storage."""
        if storage is None:
            return
        pending = self.entries.get(sender)
        try:
            if pending:
                storage.set(plan_key(sender), {
                    "tree": pending["tree"],
                    "plan": pending.get("plan") or "",
                })
            else:
                storage.remove(plan_key(sender))
        except Exception as exc:
            if log is not None:
                log.info(f"warning: plan persist failed: {type(exc).__name__}")
