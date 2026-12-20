"""Bounded per-sender conversation history (short-term chat memory)."""

import time
from collections import OrderedDict


class ConversationHistory:
    _MAX_HISTORY_TURNS = 4
    _MAX_HISTORY_SENDERS = 256
    _HISTORY_TTL_SECONDS = 1800.0

    def __init__(self) -> None:
        self._entries: OrderedDict[str, tuple[float, list[dict[str, str]]]] = OrderedDict()

    def get(self, sender: str) -> list[dict[str, str]]:
        now = time.monotonic()
        entry = self._entries.get(sender)
        if not entry:
            return []
        timestamp, turns = entry
        if now - timestamp > self._HISTORY_TTL_SECONDS:
            self._entries.pop(sender, None)
            return []
        self._entries.move_to_end(sender)
        return list(turns)

    def append(self, sender: str, user_text: str, reply_text: str) -> None:
        if not sender:
            return
        now = time.monotonic()
        turns = self.get(sender)
        turns.append({"role": "user", "content": user_text[:600]})
        turns.append({"role": "assistant", "content": reply_text[:600]})
        turns = turns[-(2 * self._MAX_HISTORY_TURNS):]
        self._entries[sender] = (now, turns)
        self._entries.move_to_end(sender)
        while len(self._entries) > self._MAX_HISTORY_SENDERS:
            self._entries.popitem(last=False)

    def reset(self) -> None:
        self._entries.clear()
