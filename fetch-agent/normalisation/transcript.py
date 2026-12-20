"""Extract the latest player message from collaboration transcripts."""

import re

# Multi-agent collaboration wrappers (e.g. Kitana) send the whole transcript
# each turn: a header block, "Conversation so far:" with every turn, then a
# trailing "You are SyndiNERD..." instruction. Only the latest turn is the
# player's message — counting the transcript makes the word total grow each
# turn until the guard rejects short messages.
_COLLAB_MARKER_RE = re.compile(r"(?im)^[ \t]*Conversation so far:[ \t]*$")
_COLLAB_TRAILER_RE = re.compile(r"(?im)^[ \t]*You are [^\n]*Please respond[^\n]*$")
_COLLAB_SPEAKER_RE = re.compile(
    r"^[ \t]*([A-Za-z][A-Za-z0-9'’._-]*(?: [A-Za-z0-9'’._-]+){0,4}):[ \t]*(.*)$"
)


class TranscriptExtractor:
    def latest_message_text(self, user_text: str) -> str:
        """Return only the latest message from a collaboration transcript.

        Plain messages (no "Conversation so far:" block) are returned
        unchanged. Inside a wrapper, speaker blocks are parsed
        conservatively: the first speaker name is learned, plus
        "SyndiNERD"/assistant/user labels; other colon-prefixed lines remain
        part of the current message body. Returns the last peer message (or
        the last block if only the agent spoke).
        """
        raw = (user_text or "").strip()
        markers = list(_COLLAB_MARKER_RE.finditer(raw))
        if not markers:
            return raw
        body = raw[markers[-1].end():]
        trailer = _COLLAB_TRAILER_RE.search(body)
        if trailer:
            body = body[:trailer.start()]
        blocks = self._parse_blocks(body)
        if blocks is None:
            return raw
        return self._select_latest(raw, blocks)

    def _parse_blocks(self, body: str) -> list[tuple[str, str]] | None:
        speakers: set[str] = set()
        blocks: list[tuple[str, str]] = []
        current_name: str | None = None
        current_lines: list[str] = []
        for line in body.splitlines():
            match = _COLLAB_SPEAKER_RE.match(line)
            if match:
                name = match.group(1).strip()
                key = name.lower()
                known = key in speakers or key in ("syndinerd", "assistant", "user")
                if not speakers or known:
                    if not speakers:
                        speakers.add(key)
                    if current_name is not None:
                        blocks.append((current_name, "\n".join(current_lines).strip()))
                    current_name = name
                    current_lines = [match.group(2)]
                    continue
            if current_name is None:
                if line.strip():
                    return None  # unexpected shape — keep the original
            else:
                current_lines.append(line)
        if current_name is not None:
            blocks.append((current_name, "\n".join(current_lines).strip()))
        return blocks

    def _select_latest(
        self,
        raw: str,
        blocks: list[tuple[str, str]],
    ) -> str:
        nonempty = [(name, text) for name, text in blocks if text]
        if not nonempty:
            return raw
        if nonempty[-1][0].lower() == "syndinerd":
            peers = [
                (name, text) for name, text in nonempty
                if name.lower() != "syndinerd"
            ]
            if peers:
                return peers[-1][1]
        return nonempty[-1][1]
