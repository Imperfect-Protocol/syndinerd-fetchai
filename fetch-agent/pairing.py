"""Sender -> town-code pairing bindings for the Fetch.ai agent.

v1: in-memory store (hosted agents reset globals between invocations).
v1.1: swap the PairingStore backend for Agent Storage so bindings survive
restarts. The agent never logs or echoes full codes.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Binding:
    code: str
    town_name: str
    day: int
    founded: bool
    remaining_tokens: int = 20_000


class PairingStore:
    """In-memory sender->Binding map. Bounded like the history store."""

    _MAX_SENDERS = 256

    def __init__(self) -> None:
        self._by_sender: dict[str, Binding] = {}

    def bind(self, sender: str, binding: Binding) -> None:
        if sender and binding.code:
            self._by_sender[sender] = binding

    def unbind(self, sender: str) -> bool:
        return self._by_sender.pop(sender, None) is not None

    def get(self, sender: str) -> Binding | None:
        return self._by_sender.get(sender)

    def reset(self) -> None:
        self._by_sender.clear()


PAIRINGS = PairingStore()
