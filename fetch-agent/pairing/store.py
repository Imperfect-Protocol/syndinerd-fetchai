"""In-memory sender -> Binding map (bounded like the history store)."""

from pairing.binding import Binding


class PairingStore:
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
