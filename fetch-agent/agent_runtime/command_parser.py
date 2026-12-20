"""Agent-local command matching and small text helpers."""

import re
from typing import Sequence

_CODE_ONLY_RE = re.compile(r"^\s*(?:use\s+)?code\s*:?\s*(0x[0-9a-fA-F]{8,64})\s*$", re.IGNORECASE)
_HEX_ONLY_RE = re.compile(r"^\s*(0x[0-9a-fA-F]{8,64})\s*$")
_JOIN_CODE_SEARCH = re.compile(r"0[xX][0-9a-fA-F]{8,64}")
_HANDLE_PREFIX_RE = re.compile(r"^\s*@[a-z0-9_.-]+\s+", re.IGNORECASE)
_JOIN_RE = re.compile(r"^\s*(?:join|pair)\s+(0x[0-9a-fA-F]{8,64})\s*$", re.IGNORECASE)
_LEAVE_RE = re.compile(r"^\s*(?:leave|unpair|disconnect)\s*[.!]?\s*$", re.IGNORECASE)
_WHOAMI_RE = re.compile(r"^\s*whoami\s*$", re.IGNORECASE)
_HELP_RE = re.compile(r"^\s*(?:help|what\s+can\s+you\s+do|i'?m\s+stuck)\s*[.!]?\s*$", re.IGNORECASE)
_SELF_CHECK_RE = re.compile(
    r"^\s*self[\s_-]*check(?:\s+([A-Za-z][A-Za-z0-9_-]*))?\s*$", re.IGNORECASE)


class LocalCommandParser:
    def strip_handle_prefix(self, text: str) -> str:
        """Drop a leading '@handle ' so `@syndinerd join 0x…` reads as `join 0x…`."""
        return _HANDLE_PREFIX_RE.sub("", text, count=1)

    def abbreviate_code(self, code: str) -> str:
        """0x1234567890abcdef -> 0x1234...cdef — never echo the full code."""
        clean = (code or "").strip()
        if len(clean) > 12:
            return f"{clean[:6]}...{clean[-4:]}"
        return clean

    def extract_user_text(self, content_items: Sequence[object]) -> str:
        """Extract non-empty text parts while ignoring session control frames."""
        text_parts: list[str] = []
        for item in content_items:
            item_type = getattr(item, "type", "")
            text = getattr(item, "text", None)
            if item_type == "text" and isinstance(text, str) and text.strip():
                text_parts.append(text.strip())
        return "\n".join(text_parts).strip()

    def match_local_command(self, text: str) -> tuple[str, str | None] | None:
        """Agent-local commands, handled before God routing and never proxied."""
        self_match = _SELF_CHECK_RE.match(text)
        if self_match:
            service = self_match.group(1)
            return ("self_check", service.lower() if service else None)
        join_match = self._match_join(text)
        if join_match:
            return ("join", join_match.group(1))
        for pattern, kind in ((_WHOAMI_RE, "whoami"), (_HELP_RE, "help")):
            if pattern.match(text):
                return (kind, None)
        fallback = self._decorated_join(text)
        if fallback is not None:
            return fallback
        if _LEAVE_RE.match(text):
            return ("leave", None)
        return None

    def _match_join(self, text: str) -> re.Match | None:
        return (
            _JOIN_RE.match(text)
            or _CODE_ONLY_RE.match(text)
            or _HEX_ONLY_RE.match(text)
        )

    def _decorated_join(self, text: str) -> tuple[str, str | None] | None:
        # Tolerant fallback: peer agents often decorate the command (code
        # fences, backticks, quotes, trailing punctuation, or a sentence
        # around it). Accept the pairing intent when the text names join,
        # pair or code and carries exactly one code-shaped hex token.
        if not re.search(r"\b(?:join|pair|code)\b", text, re.IGNORECASE):
            return None
        codes = _JOIN_CODE_SEARCH.findall(text)
        if len(codes) != 1:
            return None
        return ("join", codes[0].lower())
