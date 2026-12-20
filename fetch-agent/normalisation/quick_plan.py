"""Deterministic quick plan parser for common simple wishes.

Simple phrases parse to plan expressions without any language model.
Anything uncertain returns None and falls through to the LLM normaliser,
so it must be conservative by design.
"""

import re

_QUICK_SYNONYMS = {
    # multi-word first: longest match wins
    "town hall": "town_hall", "car park": "car_park", "market place": "market",
    "shopping mall": "shopping_mall", "shopping centre": "shopping_mall",
    "shopping center": "shopping_mall", "fire station": "fire_services",
    "fire brigade": "fire_services", "police station": "police",
    "movie theatre": "cinema", "movie theater": "cinema",
    "tourist ship": "tourist_ship", "pleasure boat": "tourist_ship",
    "car mechanic": "car_mechanic", "grain farm": "farm",
    "fishing boat": "fishboat", "fishing boats": "fishboat",
    # single word
    "house": "house", "houses": "house", "home": "house", "homes": "house",
    "dock": "dock", "harbour": "dock", "harbor": "dock", "port": "dock",
    "boat": "fishboat", "boats": "fishboat", "ship": "tourist_ship",
    "market": "market", "church": "church", "chapel": "church",
    "churches": "church", "factories": "factory", "docks": "dock",
    "yards": "yard", "parks": "park", "malls": "shopping_mall",
    "clinics": "hospital", "hospitals": "hospital", "harbours": "dock",
    "harbors": "dock", "theatres": "cinema", "theaters": "cinema",
    "arenas": "stadium", "garages": "car_mechanic", "plants": "factory",
    "yard": "yard", "farm": "farm", "factory": "factory", "plant": "factory",
    "works": "factory", "mall": "shopping_mall", "dentist": "dentist",
    "dental": "dentist", "clinic": "hospital", "hospital": "hospital",
    "police": "police", "park": "park", "cinema": "cinema",
    "theatre": "cinema", "theater": "cinema", "arena": "stadium",
    "stadium": "stadium", "garage": "car_mechanic",
}

_QUICK_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "couple": 2, "both": 2,
}

_QUICK_POLITE = [
    "please", "can you", "could you", "would you", "i would like", "i'd like",
    "i want", "i need", "we need", "we would like", "let's", "lets",
    "build me", "give me", "make me", "create", "construct", "add",
    "build", "some", "more", "another", "extra", "additional", "new",
]

_QUICK_TOTAL_MARKERS = ("in total", "should have", "exactly", "at least",
                        "consist of", "the town is to have")

_QUICK_DAY_VERBS = ("advance", "next", "move", "skip", "progress", "wait", "go")
_QUICK_DAY_FILLERS = ("forward", "ahead", "the")
_QUICK_DAY_COUNT_WORDS = tuple(sorted(_QUICK_NUMBERS, key=len, reverse=True))
_QUICK_DAY_RE = re.compile(
    rf"^(?:{'|'.join(_QUICK_DAY_VERBS)})\s+"
    rf"(?:(?:{'|'.join(_QUICK_DAY_FILLERS)})\s+)*"
    rf"(?:(?P<count>\d+|{'|'.join(_QUICK_DAY_COUNT_WORDS)})\s+)?"
    rf"(?:(?:{'|'.join(_QUICK_DAY_FILLERS)})\s+)*"
    rf"days?"
    rf"(?:\s+(?:{'|'.join(_QUICK_DAY_FILLERS)}))*$"
)

_SORTED_POLITE = sorted(_QUICK_POLITE, key=len, reverse=True)


class QuickPlanParser:
    def fragment(self, fragment: str) -> str | None:
        """One wish fragment -> 'build_kind [times N]' | 'next_day [times N]'."""
        words = [
            word for word in fragment.replace(",", " ").split()
            if word not in ("and", "then", "also", "plus")
        ]
        if not words:
            return None
        day_match = _QUICK_DAY_RE.match(" ".join(words))
        if day_match:
            return self._day_fragment(day_match)
        count, words = self._leading_count(words)
        words = [word for word in words if word != "of"]
        if not words:
            return None
        kind = self._kind_for(words)
        if kind is None:
            return None
        return self._build_fragment(kind, count)

    def parse(self, user_text: str) -> tuple[str, str] | None:
        """Quick-parse a simple wish into (expression, intent), or None."""
        raw = self._clean_text(user_text)
        if not raw:
            return None
        raw = raw.replace(",", " and ")  # commas are list separators
        if " or " in raw:  # alternatives need the LLM's judgement
            return None
        raw, intent = self._extract_intent(raw)
        raw = self._strip_polite(raw)
        if not raw:
            return None
        return self._parse_phases(raw, intent)

    def _clean_text(self, user_text: str) -> str:
        return " ".join(
            (user_text or "").lower().replace(";", ",").replace(":", ",").split()
        )

    def _extract_intent(self, raw: str) -> tuple[str, str]:
        intent = "add"
        for marker in _QUICK_TOTAL_MARKERS:
            if marker in raw:
                intent = "total"
                raw = raw.replace(marker, " ")
        return raw, intent

    def _strip_polite(self, raw: str) -> str:
        for phrase in _SORTED_POLITE:
            raw = re.sub(rf"\b{re.escape(phrase)}\b", " ", raw)
        return " ".join(raw.split())

    def _parse_phases(self, raw: str, intent: str) -> tuple[str, str] | None:
        expression_parts = []
        saw_day = False
        saw_other = False
        for phase in raw.split(" then "):
            fragment_parts = []
            for fragment in phase.split(" and "):
                frag = fragment.strip(" .,!?'\"")
                built = self.fragment(frag)
                if built is None:
                    if not frag:  # doubled separator — harmless, skip
                        continue
                    return None
                if built.startswith("next_day"):
                    saw_day = True
                else:
                    saw_other = True
                fragment_parts.append(built)
            if fragment_parts:
                expression_parts.append("(" + " and ".join(fragment_parts) + ")")
        if not expression_parts:
            return None
        if saw_day and saw_other:  # mixed day/build wishes stay with the LLM
            return None
        return " then ".join(expression_parts), intent

    def _day_fragment(self, match: re.Match) -> str | None:
        raw_count = match.group("count")
        if raw_count is None:
            count = 1
        elif raw_count.isdigit():
            count = int(raw_count)
        else:
            count = _QUICK_NUMBERS.get(raw_count, 0)
        if count < 1:
            return None
        return "next_day" if count == 1 else f"next_day times {count}"

    def _leading_count(self, words: list[str]) -> tuple[int, list[str]]:
        if words[0].isdigit():
            return int(words[0]), words[1:]
        if words[0] in _QUICK_NUMBERS:
            return _QUICK_NUMBERS[words[0]], words[1:]
        return 1, words

    def _kind_for(self, words: list[str]) -> str | None:
        phrase = " ".join(words)
        if phrase in _QUICK_SYNONYMS:
            return _QUICK_SYNONYMS[phrase]
        if len(words) == 1 and words[0] in _QUICK_SYNONYMS:
            return _QUICK_SYNONYMS[words[0]]
        return None

    def _build_fragment(self, kind: str, count: int) -> str:
        if count == 1:
            return f"build_{kind}"
        return f"build_{kind} times {count}"
