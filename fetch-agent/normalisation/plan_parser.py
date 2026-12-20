"""Recursive-descent parser for the plan-expression grammar."""

import re
from typing import Any

from normalisation.prompts import KINDS

_TOKEN_RE = re.compile(r'\(|\)|"[^"]*"|[A-Za-z_][A-Za-z0-9_]*|\d+')


def _norm_space(value: str) -> str:
    return " ".join((value or "").strip().split())


class PlanExpressionParser:
    """Parse plan expression text into the dict AST."""

    def __init__(self) -> None:
        self._tokens: list[str] = []
        self._pos = 0

    def parse(self, text: str) -> dict[str, Any]:
        """Parse a plan expression string into an AST."""
        self._tokens = _TOKEN_RE.findall(text or "")
        if not self._tokens:
            raise ValueError("empty plan expression")
        self._pos = 0
        tree = self._parse_conj()  # "and" binds loosest, "or" tighter, "then" tightest
        if self._peek() is not None:
            raise ValueError(f"trailing tokens after expression: {self._peek()!r}")
        return tree

    def _peek(self) -> str | None:
        return self._tokens[self._pos] if self._pos < len(self._tokens) else None

    def _take(self) -> str:
        token = self._peek()
        if token is None:
            raise ValueError("unexpected end of expression")
        self._pos += 1
        return token

    def _parse_number(self) -> int:
        token = self._take()
        if not token.isdigit():
            raise ValueError(f"expected a number, got {token!r}")
        return int(token)

    def _parse_count_or_range(self) -> dict[str, int]:
        if self._peek() == "(":
            self._take()
            low = self._parse_number()
            if self._take() != "to":
                raise ValueError("range must be '(MIN to MAX)'")
            high = self._parse_number()
            if self._take() != ")":
                raise ValueError("range must be '(MIN to MAX)'")
            if low < 1 or high < low:
                raise ValueError(f"bad range {low} to {high}")
            return {"min": low, "max": high}
        return {"count": self._parse_number()}

    def _parse_action(self) -> dict[str, Any]:
        word = self._take()
        if word == "next_day":
            return self._parse_next_day()
        if word == "unknown":
            return self._parse_unknown()
        if word.startswith("build_"):
            return self._parse_build(word)
        raise ValueError(f"unexpected token {word!r}")

    def _parse_next_day(self) -> dict[str, Any]:
        node: dict[str, Any] = {"t": "next_day", "count": 1}
        if self._peek() == "times":
            self._take()
            node.update(self._parse_count_or_range())
        return node

    def _parse_unknown(self) -> dict[str, Any]:
        quoted = self._take()
        if not (quoted.startswith('"') and quoted.endswith('"') and len(quoted) >= 3):
            raise ValueError("unknown action needs quoted text")
        return {"t": "unknown", "text": _norm_space(quoted[1:-1])[:120]}

    def _parse_build(self, word: str) -> dict[str, Any]:
        kind = word[len("build_"):]
        kind = {"boat": "fishboat"}.get(kind, kind)  # friendly alias
        if kind not in KINDS:
            raise ValueError(
                f"unknown building kind {kind!r} (allowed: {', '.join(KINDS)})")
        node: dict[str, Any] = {"t": "build", "kind": kind, "count": 1}
        if self._peek() == "times":
            self._take()
            node.update(self._parse_count_or_range())
        return node

    def _parse_element(self) -> dict[str, Any]:
        """One operand: either a parenthesised sub-expression or an action."""
        if self._peek() == "(":
            self._take()
            node = self._parse_conj()  # parens reset to the loosest level
            if self._take() != ")":
                raise ValueError("expected ')'")
            return node
        return self._parse_action()

    def _combine(self, kind: str, kids: list[dict[str, Any]]) -> dict[str, Any]:
        if len(kids) == 1:
            return kids[0]
        return {"t": kind, "kids": kids}

    def _parse_seq(self) -> dict[str, Any]:
        """Tightest level: phases in time order ("then")."""
        kids = [self._parse_element()]
        while self._peek() == "then":
            self._take()
            kids.append(self._parse_unit())
        return self._combine("seq", kids)

    def _parse_unit(self) -> dict[str, Any]:
        """Mid level: alternatives ("or"), tighter than "and"."""
        kids = [self._parse_seq()]
        while self._peek() == "or":
            self._take()
            kids.append(self._parse_seq())
        return self._combine("alt", kids)

    def _parse_conj(self) -> dict[str, Any]:
        """Loosest level: co-existing wishes ("and") — top of the grammar."""
        kids = [self._parse_unit()]
        while self._peek() == "and":
            self._take()
            kids.append(self._parse_unit())
        return self._combine("par", kids)
