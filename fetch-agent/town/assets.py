"""Rules table mirrored from the SyndiNERD God (god.ts ASSETS).

Pure data: costs, build days, upkeep, prerequisites, staffing, and
per-building economic rates. The God remains the authority; this table is
only used for planning and simulation previews.
"""

from typing import Any

ASSETS: dict[str, dict[str, Any]] = {
    "town_hall": {"cost": 1_000, "build_days": 7, "upkeep": 5, "requires": [], "people": 4, "enables_after": 0},
    "house": {"cost": 500, "build_days": 2, "upkeep": 2, "requires": ["town_hall"], "people": 8, "enables_after": 0},
    "dock": {"cost": 800, "build_days": 1, "upkeep": 4, "requires": ["town_hall"], "people": 2, "people_per": 12, "enables_after": 0},
    "fishboat": {"cost": 1_200, "build_days": 3, "upkeep": 5, "requires": ["dock"], "people": 4, "enables_after": 0},
    "yard": {"cost": 600, "build_days": 5, "upkeep": 3, "requires": ["town_hall"], "people": 2, "people_per": 12, "enables_after": 0},
    "market": {"cost": 1_500, "build_days": 5, "upkeep": 5, "requires": ["town_hall"], "people": 12, "people_per": 30, "enables_after": 0},
    "church": {"cost": 1_000, "build_days": 12, "upkeep": 3, "requires": ["town_hall"], "people": 8, "people_per": 36, "enables_after": 0},
    "car_park": {"cost": 300, "build_days": 2, "upkeep": 1, "requires": ["town_hall"], "people": 1, "people_per": 12, "enables_after": 0},
    # nexus-phase-1-industry: the grain -> goods -> shopping mall chain
    "farm": {"cost": 1_800, "build_days": 6, "upkeep": 4, "requires": ["town_hall"], "people": 4, "people_per": 24, "enables_after": 0},
    "factory": {"cost": 2_500, "build_days": 8, "upkeep": 8, "requires": ["farm"], "people": 10, "people_per": 20, "enables_after": 0},
    "shopping_mall": {"cost": 3_000, "build_days": 10, "upkeep": 10, "requires": ["town_hall"], "people": 16, "people_per": 48, "enables_after": 0},
    # nexus-phase-2-services: civic services — welfare grows the population cap
    "dentist": {"cost": 400, "build_days": 2, "upkeep": 2, "requires": ["town_hall"], "people": 2, "people_per": 12, "welfare": 1, "enables_after": 0},
    "hospital": {"cost": 2_000, "build_days": 8, "upkeep": 8, "requires": ["town_hall"], "people": 8, "people_per": 20, "welfare": 2, "enables_after": 0},
    "fire_services": {"cost": 600, "build_days": 3, "upkeep": 3, "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1, "enables_after": 0},
    "police": {"cost": 500, "build_days": 3, "upkeep": 3, "requires": ["town_hall"], "people": 3, "people_per": 15, "welfare": 1, "enables_after": 0},
    # nexus-phase-3-leisure: park (welfare), cinema/stadium (leisure revenue)
    "park": {"cost": 300, "build_days": 2, "upkeep": 1, "requires": ["town_hall"], "people": 0, "people_per": 24, "welfare": 1, "enables_after": 0},
    "cinema": {"cost": 900, "build_days": 4, "upkeep": 4, "requires": ["town_hall"], "people": 5, "people_per": 20, "leisure": 3, "leisure_cap": 30, "enables_after": 0},
    "stadium": {"cost": 5_000, "build_days": 14, "upkeep": 12, "requires": ["town_hall"], "people": 12, "people_per": 60, "leisure": 1, "enables_after": 0},
    # nexus-phase-4-waterfront: tourist ship (tourism) and car mechanic (repairs)
    "tourist_ship": {"cost": 1_800, "build_days": 4, "upkeep": 6, "requires": ["dock"], "people": 2, "tourism": 20, "enables_after": 0},
    "car_mechanic": {"cost": 700, "build_days": 3, "upkeep": 3, "requires": ["car_park"], "people": 2, "people_per": 12, "repairs": 15, "enables_after": 0},
}

CATCH_PER_BOAT = 24
MARKET_SELLS = 40
MARKET_REVENUE_PER_FISH = 4
YARD_REVENUE_BONUS = 0.10
BOATS_PER_DOCK = 4
TOURIST_SHIPS_PER_DOCK = 2
# nexus-phase-1-industry: farm produces grain, factory converts it to
# goods, mall sells goods at 6 credits (up to 60/day).
GRAIN_PER_FARM = 20
FACTORY_CONVERTS = 20
MALL_SELLS = 60
GOODS_PRICE = 6
MAX_PLAN_DAYS = 400

# Rules-graph priority: income-unlocking first, pure appeal last.
PRIORITY = [
    "dock", "yard", "fishboat", "tourist_ship", "market", "farm", "factory",
    "shopping_mall", "house", "dentist", "hospital", "fire_services", "police",
    "park", "cinema", "stadium", "car_park", "car_mechanic", "church", "town_hall",
]

COMMAND_LABELS = {
    "town_hall": "town hall",
    "house": "house",
    "dock": "dock",
    "fishboat": "boat",
    "market": "market",
    "church": "church",
    "yard": "yard",
    "car_park": "car park",
    "farm": "farm",
    "factory": "factory",
    "shopping_mall": "shopping mall",
    "dentist": "dentist",
    "hospital": "hospital",
    "fire_services": "fire services",
    "police": "police",
    "park": "park",
    "cinema": "cinema",
    "stadium": "stadium",
    "tourist_ship": "tourist ship",
    "car_mechanic": "car mechanic",
}
