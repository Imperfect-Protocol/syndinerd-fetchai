"""Rules graph: state patterns -> build command, derived from ASSETS.

One edge per build command. A pattern lists the buildings the state must
contain (a started one of each); any number of OTHER buildings is always
allowed:
  []                       -> no buildings required (the founding edge)
  ["town hall", *]         -> at least a town hall, 0+ other buildings
  ["town hall", {1+}]      -> at least a town hall, 1+ other buildings
  {1..3}                   -> 1 to 3 other buildings

Rest of the state (credits, free settlers, day) is separate from the
pattern and written on the edge as extra conditions:
  staff    : free settlers the command needs (residential edges: 0)
  max_per  : capacity rules (e.g. at most 4 boats per dock)
  people_per (from ASSETS): the town may hold 1 + floor(max(0,
    population - staff) / people_per) of the kind.

Deliberately ABSENT: ["town hall"] -> "build dock" (the dock edge also
demands staff) and [] -> anything-but-town-hall (the founding edge).
"""

from typing import Any

from town.assets import ASSETS, BOATS_PER_DOCK, COMMAND_LABELS, TOURIST_SHIPS_PER_DOCK

# Residential buildings PROVIDE people (when complete); every other building
# NEEDS its people count as free settlers before its constraints are
# satisfiable.
RESIDENTIAL = ("town_hall", "house")

RULES_GRAPH: dict[str, dict[str, Any]] = {
    f"build {COMMAND_LABELS[kind]}": {
        "requires": list(asset["requires"]),
        "staff": 0 if kind in RESIDENTIAL else int(asset["people"]),
        "max_per": (
            {"dock": BOATS_PER_DOCK} if kind == "fishboat"
            else {"dock": TOURIST_SHIPS_PER_DOCK} if kind == "tourist_ship"
            else {}
        ),
    }
    for kind, asset in ASSETS.items()
}
