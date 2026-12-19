"""Normalise free-form player letters into a plan expression via LLM.

The player's wish becomes a small s-expression graph over three combinators:

  (A then B)   time-dependent: B starts only after A completes
  (A and B)    state-dependent: all required now; which goes first is
               decided by the deterministic rules graph, not by the prompt
  (A or B)     alternatives: live state filters them; if several remain
               possible, toss a coin, pick one, drop the other

Actions: (build_<kind> times N), (build_<kind> times (MIN to MAX)),
next_day [times N], (unknown "text"). The deterministic planner
(TOWN_PLANNER.md) walks this expression against live state and the rules
graph, so the same set of buildings in different orders in the prompt
yields different build sequences.
"""


import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from llm_client import _float_env, resolve_llm_config, telemetry_from_response
from simulator import COMMAND_LABELS

KINDS = (
    "town_hall",
    "house",
    "dock",
    "fishboat",
    "market",
    "church",
    "yard",
    "car_park",
    "farm",
    "factory",
    "shopping_mall",
    "dentist",
    "hospital",
    "fire_services",
    "police",
    "park",
    "cinema",
    "stadium",
    "tourist_ship",
    "car_mechanic",
)

_COMBINATOR_NODES = {"then": "seq", "and": "par", "or": "alt"}


# ---------------------------------------------------------------------------
# Deterministic quick plan (frozen LLM answer for the COMMON wishes): simple
# phrases parse to plan expressions without any language model. Anything the
# quick parser cannot map with certainty returns None and falls through to
# the LLM normaliser, so it must be conservative by design.
# ---------------------------------------------------------------------------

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


def _quick_fragment(fragment: str) -> str | None:
    """One wish fragment -> 'build_kind [times N]' | 'next_day [times N]'."""
    words = [w for w in fragment.replace(",", " ").split()
             if w not in ("and", "then", "also", "plus")]
    if not words:
        return None
    # day/advance fragment? One anchored regex: verb + optional fillers
    # (forward/ahead/the) around an optional count (digits or number word).
    day_match = _QUICK_DAY_RE.match(" ".join(words))
    if day_match:
        raw_count = day_match.group("count")
        if raw_count is None:
            count = 1
        elif raw_count.isdigit():
            count = int(raw_count)
        else:
            count = _QUICK_NUMBERS.get(raw_count, 0)
        if count < 1:
            return None
        return "next_day" if count == 1 else f"next_day times {count}"
    # count word first (digits or number word)
    count = 1
    if words[0].isdigit():
        count = int(words[0])
        words = words[1:]
    elif words[0] in _QUICK_NUMBERS:
        count = _QUICK_NUMBERS[words[0]]
        words = words[1:]
    # drop a trailing/leading filler ("of")
    words = [w for w in words if w != "of"]
    if not words:
        return None
    phrase = " ".join(words)
    if phrase in _QUICK_SYNONYMS:
        kind = _QUICK_SYNONYMS[phrase]
    elif len(words) == 1 and words[0] in _QUICK_SYNONYMS:
        kind = _QUICK_SYNONYMS[words[0]]
    else:
        return None
    if count == 1:
        return f"build_{kind}"
    return f"build_{kind} times {count}"


def deterministic_expression(user_text: str) -> tuple[str, str] | None:
    """Quick-parse a simple wish into (expression, intent) with no LLM.
    Returns None when anything is uncertain — the LLM normaliser then
    takes over, exactly as before."""
    raw = " ".join((user_text or "").lower().replace(";", ",").replace(":", ",").split())
    if not raw:
        return None
    raw = raw.replace(",", " and ")  # commas are list separators
    if " or " in raw:  # alternatives need the LLM's judgement
        return None
    intent = "add"
    for marker in _QUICK_TOTAL_MARKERS:
        if marker in raw:
            intent = "total"
            raw = raw.replace(marker, " ")
    for phrase in sorted(_QUICK_POLITE, key=len, reverse=True):
        raw = re.sub(rf"\b{re.escape(phrase)}\b", " ", raw)
    raw = " ".join(raw.split())
    if not raw:
        return None
    expression_parts = []
    saw_day = False
    saw_other = False
    for phase in raw.split(" then "):
        fragment_parts = []
        for fragment in phase.split(" and "):
            frag = fragment.strip(" .,!?'\"")
            built = _quick_fragment(frag)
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
    joiner = " then "
    return joiner.join(expression_parts), intent

SYSTEM_PROMPT = """You are the planner-parser for SyndiNERD, a city-building game. Read the
player's message (a command, letter, essay or poem) and output ONE plan
expression in the exact grammar below. Output ONLY the expression — no
prose, no markdown fences, no thinking out loud.

Grammar (precedence, loosest -> tightest: "and", then "or", then "then";
parentheses group and override):
  expression := ["add" | "total"] conj
  conj  := unit ("and" unit)*
  unit  := seq ("or" seq)*
  seq   := elem ("then" elem)*
  elem  := action | "(" conj ")"
  action := "build_" KIND ["times" NUM]
          | "build_" KIND "times" "(" NUM "to" NUM ")"
          | "next_day" ["times" NUM]
          | "unknown" QUOTED_TEXT
  KIND   := town_hall | house | dock | fishboat | market | church | yard | car_park
          | farm | factory | shopping_mall
          | dentist | hospital | fire_services | police
          | park | cinema | stadium
          | tourist_ship | car_mechanic

Reading example: "build a house and then dock and also market or maybe 3
boats" -> ((build_house then build_dock) and (build_market or (build_fishboat times 3)))
— "and also" starts a new co-existing wish at the top level, "or" marks
alternatives inside a bundle, "then" chains phases inside a bundle. When the
player writes "and then", treat it as a time sequence: emit "then".

Semantics of the connectives:
  then = TIME-dependent order; the later part starts only after the earlier
         part is built. "a dock, then a market" -> ((build_dock) then build_market)
  and  = STATE-dependent; all of them are required, and which goes first is
         decided by game rules, not by the order in the message.
         "3 houses, a market and a dock" ->
           ((build_house times 3) and build_market and build_dock)
  or   = alternatives; only one of the options will be built.
  times N = how many; times (MIN to MAX) = a range the planner may fill.
  next_day times N = explicitly wait N days at that point in the plan.

ADDITIVE vs TOTALS (the "add"/"total" prefix):
  - DEFAULT is ADDITIVE: the player is ordering construction, so the
    counts mean HOW MANY MORE the God should raise. Prefix the expression
    with "add":  add (((build_house times 3) then build_dock) and build_market)
    This covers build commands ("build 3 houses"), extensions ("build
    additional 3 houses", "3 more houses", "another dock", "2 extra
    boats"), and "we also need …" wish lists.
  - Use the "total" prefix ONLY when the message explicitly describes the
    town's overall composition — "my town should have", "exactly", "at
    least", "in total", "the town is to consist of". Prefix the
    expression with "total":  total ((build_house times 10) and build_church)
    The counts then mean TOTALS (the planner checks what already stands).
  - A plain expression (no prefix) means ADDITIVE.

Extraction rules:
1. Scan the WHOLE message. Greetings ("Dear Artificial God"), sign-offs
   ("Cheers, Sonia"), feelings, weather and scenery are decoration: ignore
   them unless they state a building wish.
2. Counts may be digits or words ("ten houses" -> build_house times 10,
   "a church" -> build_church). "2 or 3 boats" -> (build_boat times (2 to 3)).
   IMPORTANT: "10 houses, 5 at the lake, 3 on the hill" is ONE wish of 10
   houses (5+3) whose placement areas are dropped -> (build_house times 10).
   NEVER split one wish into several items per area.
3. If the message contains NO building wish at all, output exactly:
   nothing
4. A wished non-building ("a dragon", "happiness") becomes
   (unknown "dragon") - never dropped silently.
5. KIND is closed. Synonyms (examples only): homes -> house, market place
   -> market, fishing boats -> fishboat, harbour -> dock, chapel -> church,
   grain farm -> farm, plant/works -> factory, mall/shopping centre ->
   shopping_mall, dental -> dentist, clinic -> hospital, fire station/fire
   brigade -> fire_services, police station -> police, movie theatre/movie
   theater -> cinema, arena -> stadium, tourist ship/small tourist
   ship/pleasure boat -> tourist_ship, car mechanic/garage/mechanic ->
   car_mechanic.
6. Placement areas ("5 at the lake") are NOT part of this format; extract
   counts only.
7. Do not invent buildings, counts or timing that the player did not state.
8. Day-advance phrasings: "advance 5 days", "next five days", "move three
   days forward", "progress 2 days" -> (next_day times N) using the existing
   next_day action; a single day ("next day", "skip a day", "advance day")
   -> bare next_day.

AGENT SKILLS (no buildings involved). If the message matches one, output
its FORM and nothing else. Skills override building extraction: a skill
message never becomes a plan.
  pair      when: the message wants to connect/register a town ("pair with
                me", "let's connect", "here is my code") and carries one
                0x-hex code
            form: (join 0xHEX)   <- code verbatim from the message
  health    when: asking whether the agent/town is alive or responsive
                ("are you there?", "self check")
            form: self_check
  identity  when: asking which town the sender is paired with
            form: whoami
  leave     when: asking to disconnect / unpair from the town
            form: leave
  state     when: asking about the town's day, credits or progress
                ("how is my town?", "how rich am I?")
            form: status
  manual    when: asking how the game works — rules, what a building
                needs, how people/profit/days work
            form: rules
  help      when: asking for help or saying they are stuck ("help",
                "I'm stuck", "what now?")
            form: help

Examples:

"I would like 10 houses, 1 market place, 2 yards, 3 boats, and a church."
total (((build_house times 10) and build_market and (build_yard times 2) and (build_boat times 3) and build_church))

"Please build me a town: first a dock, then 2 markets, then boats; and a church."
add (((build_dock) then (build_market times 2)) then (build_boat times 2) and build_church)

"3 houses, a market or a yard, whatever fits"
add ((build_house times 3) and (build_market or (build_yard times 1)))

"Please build a grain farm, a factory and a shopping mall."
add ((build_farm and build_factory) and build_shopping_mall)

"Hey, can you pair with me, I have this code 0x1234ab56 I would like to join that."
(join 0x1234ab56)

"So, how is my town doing these days?"
status

"Advance 5 days."
(next_day times 5)
"""

REPAIR_PROMPT = """Your previous output was not a valid plan expression.
Error: {error}
Return ONLY the corrected plan expression."""


# Prompt-length guard: the normaliser LLM reads the WHOLE player message,
# so runaway essays cost tokens and threaten the reply SLA.
MAX_PROMPT_WORDS = 200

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


def latest_message_text(user_text: str) -> str:
    """Return only the latest message from a collaboration transcript.

    Plain messages (no "Conversation so far:" block) are returned unchanged.
    Inside a wrapper, speaker blocks are parsed conservatively: the first
    speaker name is learned, plus "SyndiNERD"/assistant/user labels; other
    colon-prefixed lines remain part of the current message body. Returns the
    last peer message (or the last block if only the agent spoke)."""
    raw = (user_text or "").strip()
    markers = list(_COLLAB_MARKER_RE.finditer(raw))
    if not markers:
        return raw
    body = raw[markers[-1].end():]
    trailer = _COLLAB_TRAILER_RE.search(body)
    if trailer:
        body = body[:trailer.start()]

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
                return raw  # unexpected shape — keep the original
        else:
            current_lines.append(line)
    if current_name is not None:
        blocks.append((current_name, "\n".join(current_lines).strip()))
    nonempty = [(name, text) for name, text in blocks if text]
    if not nonempty:
        return raw
    if nonempty[-1][0].lower() == "syndinerd":
        peers = [(name, text) for name, text in nonempty if name.lower() != "syndinerd"]
        if peers:
            return peers[-1][1]
    return nonempty[-1][1]


# Local / info commands the LLM may emit instead of a plan expression
# (see SYSTEM_PROMPT). Free-form phrasings of pairing, health checks,
# identity, disconnects, town-state questions and rules questions map
# onto these fixed forms; Python decides what each one runs.
_LOCAL_FORM_RES = {
    "self_check": re.compile(r"^\s*self[_\s-]*check\s*$", re.IGNORECASE),
    "whoami": re.compile(r"^\s*who\s*ami\s*$", re.IGNORECASE),
    "leave": re.compile(r"^\s*leave\s*$", re.IGNORECASE),
    "status": re.compile(r"^\s*status\s*$", re.IGNORECASE),
    "rules": re.compile(r"^\s*rules\s*$", re.IGNORECASE),
    "help": re.compile(r"^\s*help\s*[.!]?\s*$", re.IGNORECASE),
}
_JOIN_FORM_RE = re.compile(r"^\s*\(?\s*join\s+(0[xX][0-9a-fA-F]{8,64})\s*\)?\s*[.!]?\s*$")


def _special_form(expression: str) -> dict[str, Any] | None:
    """Map a normaliser special form onto a routing op, or None."""
    clean = (expression or "").strip()
    join_match = _JOIN_FORM_RE.match(clean)
    if join_match:
        return {"op": "local", "kind": "join", "arg": join_match.group(1).lower()}
    for kind, pattern in _LOCAL_FORM_RES.items():
        if pattern.match(clean):
            if kind == "status":
                return {"op": "god_command", "command": "status"}
            if kind == "rules":
                return {"op": "rules"}
            return {"op": "local", "kind": kind, "arg": None}
    return None

# Explicit additive markers in the player's own words: these force the
# "add" intent even if the LLM emitted a plain expression.
_ADD_MARK_RE = re.compile(r"\b(more|additional|another|extra)\b", re.IGNORECASE)

_TOKEN_RE = re.compile(r'\(|\)|"[^"]*"|[A-Za-z_][A-Za-z0-9_]*|\d+')


def _norm_space(value: str) -> str:
    return " ".join((value or "").strip().split())


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text or "")


def parse_plan_expression(text: str) -> dict[str, Any]:
    """Parse a plan expression string into an AST.

    Nodes:
      {"t": "build", "kind": K, "count": N}            (count omitted -> 1)
      {"t": "build", "kind": K, "min": LO, "max": HI}  range
      {"t": "next_day", "count": N}
      {"t": "unknown", "text": "..."}
      {"t": "seq"|"par"|"alt", "kids": [nodes]}
    """
    tokens = _tokenize(text)
    if not tokens:
        raise ValueError("empty plan expression")
    pos = [0]

    def peek() -> str | None:
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def take() -> str:
        token = peek()
        if token is None:
            raise ValueError("unexpected end of expression")
        pos[0] += 1
        return token

    def parse_number() -> int:
        token = take()
        if not token.isdigit():
            raise ValueError(f"expected a number, got {token!r}")
        return int(token)
    def parse_count_or_range() -> dict[str, int]:
        if peek() == "(":
            take()
            low = parse_number()
            if take() != "to":
                raise ValueError("range must be '(MIN to MAX)'")
            high = parse_number()
            if take() != ")":
                raise ValueError("range must be '(MIN to MAX)'")
            if low < 1 or high < low:
                raise ValueError(f"bad range {low} to {high}")
            return {"min": low, "max": high}
        return {"count": parse_number()}

    def parse_action() -> dict[str, Any]:
        word = take()
        if word == "next_day":
            node: dict[str, Any] = {"t": "next_day", "count": 1}
            if peek() == "times":
                take()
                node.update(parse_count_or_range())
            return node
        if word == "unknown":
            quoted = take()
            if not (quoted.startswith('"') and quoted.endswith('"') and len(quoted) >= 3):
                raise ValueError("unknown action needs quoted text")
            return {"t": "unknown", "text": _norm_space(quoted[1:-1])[:120]}
        if word.startswith("build_"):
            kind = word[len("build_"):]
            kind = {"boat": "fishboat"}.get(kind, kind)  # friendly alias
            if kind not in KINDS:
                raise ValueError(f"unknown building kind {kind!r} (allowed: {', '.join(KINDS)})")
            node = {"t": "build", "kind": kind, "count": 1}
            if peek() == "times":
                take()
                node.update(parse_count_or_range())
            return node
        raise ValueError(f"unexpected token {word!r}")

    def parse_element() -> dict[str, Any]:
        """One operand: either a parenthesised sub-expression or an action."""
        if peek() == "(":
            take()
            node = parse_conj()  # parens reset to the loosest level
            if take() != ")":
                raise ValueError("expected ')'")
            return node
        return parse_action()

    def _combine(kind: str, kids: list[dict[str, Any]]) -> dict[str, Any]:
        if len(kids) == 1:
            return kids[0]
        return {"t": kind, "kids": kids}

    def parse_seq() -> dict[str, Any]:
        """Tightest level: phases in time order ("then")."""
        kids = [parse_element()]
        while peek() == "then":
            take()
            kids.append(parse_unit())
        return _combine("seq", kids)

    def parse_unit() -> dict[str, Any]:
        """Mid level: alternatives ("or"), tighter than "and"."""
        kids = [parse_seq()]
        while peek() == "or":
            take()
            kids.append(parse_seq())
        return _combine("alt", kids)

    def parse_conj() -> dict[str, Any]:
        """Loosest level: co-existing wishes ("and") — top of the grammar."""
        kids = [parse_unit()]
        while peek() == "and":
            take()
            kids.append(parse_unit())
        return _combine("par", kids)

    tree = parse_conj()  # "and" binds loosest, "or" tighter, "then" tightest
    if peek() is not None:
        raise ValueError(f"trailing tokens after expression: {peek()!r}")
    return tree


def expr_to_string(tree: dict[str, Any]) -> str:
    """Canonical serialisation: deterministic, same tree -> same string."""
    kind = tree["t"]
    if kind == "build":
        base = f"build_{tree['kind']}"
        if "max" in tree:
            return f"({base} times ({tree['min']} to {tree['max']}))"
        if tree.get("count", 1) == 1:
            return base  # bare action: build_market, not (build_market)
        return f"({base} times {tree['count']})"
    if kind == "next_day":
        if tree.get("count", 1) == 1:
            return "next_day"
        return f"(next_day times {tree['count']})"
    if kind == "unknown":
        return f'(unknown "{tree["text"]}")'
    joiner = {"seq": " then ", "par": " and ", "alt": " or "}[kind]
    return "(" + joiner.join(expr_to_string(kid) for kid in tree["kids"]) + ")"


def render_plan(node: dict[str, Any]) -> str:
    """Human-readable plan: 'then'/'and' become lines in order, 'or' becomes
    braced alternatives with EVERY option shown, counts become repeated lines.

    Example: ((build_house then build_dock) and (build_market or (build_fishboat times 3)))
      build house
      build dock
      {
        build market
      } or {
        build boat
        build boat
        build boat
      }
    """
    lines: list[str] = []
    _render_node(node, lines)
    return "\n".join(lines)


def _render_node(node: dict[str, Any], lines: list[str]) -> None:
    kind = node["t"]
    if kind == "build":
        label = COMMAND_LABELS.get(node["kind"], node["kind"])
        if "max" in node:
            for _ in range(max(1, int(node["min"]))):
                lines.append(f"build {label}")
            lines.append(f"# maybe up to {int(node['max'])}")
            return
        for _ in range(max(1, int(node.get("count", 1)))):
            lines.append(f"build {label}")
    elif kind == "next_day":
        for _ in range(max(1, int(node.get("count", 1)))):
            lines.append("next day")
    elif kind == "unknown":
        lines.append(f'# ignored: {node.get("text", "")}')
    elif kind in ("seq", "par"):
        for kid in node.get("kids", []):
            _render_node(kid, lines)
    elif kind == "alt":
        options: list[list[str]] = []
        for kid in node.get("kids", []):
            option_lines: list[str] = []
            _render_node(kid, option_lines)
            options.append(option_lines)
        lines.append("{")
        for index, option in enumerate(options):
            lines.extend("  " + line for line in option)
            if index < len(options) - 1:
                lines.append("} or {")
        lines.append("}")
    else:
        raise ValueError(f"unknown plan node {kind!r}")


def _has_actions(tree: dict[str, Any]) -> bool:
    if tree["t"] in ("build", "next_day", "unknown"):
        return tree["t"] != "unknown"
    return any(_has_actions(kid) for kid in tree["kids"])


def shift_tree_for_additions(tree: dict[str, Any], placed: dict[str, int]) -> dict[str, Any]:
    """Bake an ADDITIVE wish into TOTAL targets: every build leaf's count
    (or min/max range) grows by what the town already has, so the
    memoryless planner — which compares counts against placed buildings —
    sees a plain totals wish. Returns a new tree; the original is kept
    for the canonical plan string."""
    kind = tree.get("t")
    if kind == "build":
        added = placed.get(tree.get("kind") or "", 0)
        node = dict(tree)
        if added:
            if "max" in node:
                node["min"] = node.get("min", 1) + added
                node["max"] = node.get("max", 1) + added
            else:
                node["count"] = node.get("count", 1) + added
        return node
    if kind in ("seq", "par", "alt"):
        return {**tree, "kids": [shift_tree_for_additions(kid, placed) for kid in tree.get("kids") or []]}
    return dict(tree)  # next_day / unknown: unchanged


def validate_plan_tree(tree: dict[str, Any]) -> dict[str, Any]:
    """Structural validation beyond the grammar: ranges sane, non-empty."""
    if tree["t"] in ("seq", "par", "alt") and not tree.get("kids"):
        raise ValueError("combinator with no children")
    for kid in tree.get("kids", []):
        validate_plan_tree(kid)
    return tree


def _llm_text_call(user_text: str, *, timeout_seconds: float,
                   repair_error: str | None = None) -> tuple[str, int, dict[str, Any]]:
    cfg = resolve_llm_config()
    if not cfg["api_key"] or not cfg["model_id"]:
        raise RuntimeError("llm_not_configured")

    system = SYSTEM_PROMPT
    if repair_error:
        system = SYSTEM_PROMPT + "\n\n" + REPAIR_PROMPT.format(error=repair_error[:300])

    body: dict[str, Any] = {
        "model": cfg["model_id"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0,
        "max_tokens": 5000,  # generous: reasoning models spend tokens before any content appears
    }

    req = urllib.request.Request(
        f'{cfg["base_url"]}/chat/completions',
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f'Bearer {cfg["api_key"]}',
        },
        method="POST",
    )
    api_started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body_text = ""
        try:
            body_text = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise RuntimeError(f"http_{exc.code}: {body_text[:200]}") from exc
    # latency around the actual API call only (not queue/parse overhead)
    latency_ms = max(1, int((time.perf_counter() - api_started) * 1000))
    data = json.loads(raw)
    choices = data.get("choices") or []
    content = ""
    if choices:
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
    usage = data.get("usage") or {}
    telemetry = telemetry_from_response(data, cfg["model_id"], latency_ms)
    return content, int(usage.get("total_tokens") or 0), telemetry


def _strip_fences(text: str) -> str:
    clean = (text or "").strip()
    # some models wrap the expression in code fences or reasoning blocks
    clean = re.sub(r"^```[a-z]*\s*|\s*```$", "", clean).strip()
    open_tag, close_tag = chr(60) + "think" + chr(62), chr(60) + "/think" + chr(62)
    clean = re.sub(open_tag + ".*?" + close_tag, "", clean, flags=re.DOTALL).strip()
    return clean


def normalise_letter(user_text: str, *, timeout_seconds: float | None = None,
                     token_budget: dict[str, int] | None = None,
                     log: Any | None = None) -> dict[str, Any]:
    """Return a plan dict ({op:plan_town, plan, tree, meta}) or
    ({op:chat}) or a structured error dict.

    The LLM emits the plan expression; Python parses and validates it.
    token_budget is an optional mutable ledger {"remaining": int}: every
    LLM call deducts its reported usage from it, and a pairing with an
    empty ledger gets an immediate error without any LLM call.
    """
    raw = latest_message_text((user_text or "").strip())
    if not raw:
        return {"op": "chat"}

    # Deterministic quick plan first: simple wishes parse with zero LLM
    # tokens (and run even for pairings whose token budget is spent).
    # Anything uncertain returns None and falls through to the LLM.
    quick = deterministic_expression(raw)
    if quick is not None:
        expression, quick_intent = quick
        try:
            tree = validate_plan_tree(parse_plan_expression(expression))
        except Exception:
            tree = None
        if tree is not None and _has_actions(tree):
            return {
                "op": "plan_town",
                "plan": expr_to_string(tree),
                "tree": tree,
                "meta": {"raw_length": len(raw), "intent": quick_intent,
                         "parser": "deterministic"},
                "telemetry": None,
            }

    word_count = len(raw.split())
    if word_count > MAX_PROMPT_WORDS:
        return {
            "op": "error",
            "error": "prompt_too_long",
            "message": (
                f"That message is {word_count} words — I read wishes up to "
                f"{MAX_PROMPT_WORDS} words. Split it and send the first part."
            ),
        }

    if token_budget is not None and token_budget.get("remaining", 0) <= 0:
        return {
            "op": "error",
            "error": "token_budget_exhausted",
            "message": "This pairing has spent its LLM token budget. Send `leave` and `join 0x…` again to start a fresh one.",
        }

    cfg = resolve_llm_config()
    if not (cfg["api_key"] and cfg["model_id"]):
        return {
            "op": "error",
            "error": "llm_not_configured",
            "message": "LLM normalisation is not configured. Set NEBIUS_API_KEY + NEBIUS_MODEL_ID (or OPENAI_API_KEY) so I can understand your letter.",
        }

    timeout = timeout_seconds if timeout_seconds is not None else min(_float_env("LLM_TIMEOUT_SECONDS", 12.0), 10.0)
    last_error = "unknown parse error"
    for attempt in range(2):  # initial + one repair retry
        try:
            repair_error = None if attempt == 0 else last_error
            if log is not None:
                log.debug(f"Town normalise LLM prompt (attempt {attempt + 1}): user={raw}")
            content, used_tokens, telemetry = _llm_text_call(
                raw, timeout_seconds=timeout, repair_error=repair_error)
            if log is not None:
                log.debug(f"Town normalise LLM output (attempt {attempt + 1}): {content}")
            if token_budget is not None:
                token_budget["remaining"] = token_budget.get("remaining", 0) - used_tokens
            expression = _strip_fences(content)
            if expression.lower() == "nothing":
                return {"op": "chat"}
            special = _special_form(expression)
            if special is not None:
                if telemetry:
                    special["telemetry"] = telemetry
                return special
            # intent: the LLM prefixes with "add" (the default) or "total"
            # for explicit town specs; additive markers in the player's
            # words force "add" even if the LLM emitted a plain expression.
            intent = "add"
            prefix = re.match(r"\s*(add|total)\b", expression, re.IGNORECASE)
            if prefix:
                intent = prefix.group(1).lower()
                expression = expression[prefix.end():].lstrip()
            elif _ADD_MARK_RE.search(raw):
                intent = "add"
            tree = validate_plan_tree(parse_plan_expression(expression))
            if not _has_actions(tree):
                return {"op": "chat"}
            return {
                "op": "plan_town",
                "plan": expr_to_string(tree),
                "tree": tree,
                "meta": {"raw_length": len(raw), "intent": intent},
                "telemetry": telemetry,
            }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if log is not None:
                log.debug(f"Town normalise attempt {attempt + 1} failed: {last_error}")

    return {
        "op": "error",
        "error": "normalise_failed",
        "message": "I couldn't understand that as a town plan. Please rephrase it as a simple list of buildings (for example: 10 houses, 1 market, 2 yards, 3 boats, 1 church).",
    }
