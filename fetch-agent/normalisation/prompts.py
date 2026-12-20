"""Closed vocabulary and LLM prompts for the town plan normaliser."""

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

# Prompt-length guard: the normaliser LLM reads the WHOLE player message,
# so runaway essays cost tokens and threaten the reply SLA.
MAX_PROMPT_WORDS = 200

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
