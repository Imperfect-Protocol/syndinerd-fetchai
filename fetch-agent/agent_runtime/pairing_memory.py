"""Pairing lookup, LLM token-budget ledger and Agent Storage mirror."""

from dataclasses import replace
from typing import Any

from env_config import int_env
from pairing import Binding, PairingStore


def pairing_key(sender: str) -> str:
    return f"syndinerd/pairing/{sender}"


class PairingMemory:
    def __init__(self, store: PairingStore) -> None:
        self.store = store

    def resolve_code(self, sender: str, user_text: str = "") -> str | None:
        """Only a paired sender has a code. Unpaired senders are asked to pair."""
        binding = self.store.get(sender)
        return binding.code if binding else None

    def budget_ledger(self, sender: str) -> dict[str, int] | None:
        """Mutable ledger view over the sender's pairing budget."""
        binding = self.store.get(sender)
        if binding is None:
            return None
        return {"remaining": binding.remaining_tokens}

    def save_budget(self, sender: str, ledger: dict[str, int]) -> None:
        binding = self.store.get(sender)
        if binding is None:
            return
        remaining = max(0, ledger.get("remaining", 0))
        self.store.bind(sender, replace(binding, remaining_tokens=remaining))

    def budget_exhausted(self, sender: str) -> bool:
        binding = self.store.get(sender)
        return binding is not None and binding.remaining_tokens <= 0

    def load(self, storage: Any, sender: str, log: Any | None = None) -> None:
        """Rehydrate the sender's binding from Agent Storage."""
        try:
            data = storage.get(pairing_key(sender))
        except Exception as exc:
            if log is not None:
                log.info(f"warning: pairing load failed: {type(exc).__name__}")
            return
        if isinstance(data, dict) and data.get("code"):
            self.store.bind(sender, self._binding_from(data))

    def _binding_from(self, data: dict[str, Any]) -> Binding:
        return Binding(
            code=str(data["code"]),
            town_name=str(data.get("town_name") or "your town"),
            day=int(data.get("day") or 0),
            founded=bool(data.get("founded")),
            remaining_tokens=int(
                data.get("remaining_tokens")
                or int_env("PAIRING_TOKEN_BUDGET", 20_000)
            ),
        )

    def persist(self, storage: Any, sender: str, log: Any | None = None) -> None:
        """Save (or clear) the sender's binding in Agent Storage."""
        key = pairing_key(sender)
        binding = self.store.get(sender)
        try:
            if binding:
                storage.set(key, self._serialize(binding))
            else:
                storage.remove(key)
        except Exception as exc:
            if log is not None:
                log.info(f"warning: pairing persist failed: {type(exc).__name__}")

    def _serialize(self, binding: Binding) -> dict[str, Any]:
        return {
            "code": binding.code,
            "town_name": binding.town_name,
            "day": binding.day,
            "founded": binding.founded,
            "remaining_tokens": binding.remaining_tokens,
        }
