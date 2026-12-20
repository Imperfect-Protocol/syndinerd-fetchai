"""Placement constants mirrored from the God's world and templates."""

from town.assets import BOATS_PER_DOCK, TOURIST_SHIPS_PER_DOCK

SIZE = 48

# Tile ids painted into roadsmap (TILE in src/lib/world/terrain.ts).
WATER = 0
SAND = 1
COAST = 2
GRASS = 3
GRAVEL = 4
CONCRETE = 5
ROAD = 6

# Footprint [width, depth] per kind (TEMPLATES in src/render/templates.ts).
FOOTPRINTS: dict[str, tuple[int, int]] = {
    "town_hall": (7, 3),
    "house": (3, 2),
    "church": (5, 5),
    "market": (9, 9),
    "yard": (2, 2),
    "car_park": (2, 2),
    "dock": (1, 1),
    "fishboat": (1, 1),
    # nexus-phase-1-industry
    "farm": (9, 9),
    "factory": (5, 5),
    "shopping_mall": (7, 3),
    # nexus-phase-2-services
    "dentist": (2, 2),
    "hospital": (7, 3),
    "fire_services": (4, 2),
    "police": (2, 2),
    # nexus-phase-3-leisure
    "park": (3, 3),
    "cinema": (3, 2),
    "stadium": (7, 7),
    # nexus-phase-4-waterfront
    "tourist_ship": (1, 2),
    "car_mechanic": (2, 2),
}

# Assets that demand water within reach (ASSETS[kind].needsWater).
NEEDS_WATER = {"dock", "fishboat", "tourist_ship"}

# Vessels that float ON water (footprint only, no plaza, dock-served).
ON_WATER = {"fishboat", "tourist_ship"}

# Facing names, rot -> the side the building's front faces (facingName).
FACING = {0: "south", 1: "west", 2: "north", 3: "east"}

# Boat mooring reach: Chebyshev distance from the dock footprint.
BOAT_REACH = 5

# The spatial heat/cold map constants (the specified pipeline).
MAP_SIZE = 48
MAX_RADIUS = 12
NO_FEATURE_DISTANCE = 49
HEAT_K = 6.0
HEAT_WIDTH = 4.0
MERGE_SENSITIVITY = 8.0

_INF = 10**6

# The roll: the weightmap, inverted upside down, is a terrain — high
# weight is low ground. ROLL_BALLS balls drop on uniformly random squares
# and roll downhill (greedy steepest ascent on weight, the discrete
# gradient) until each rests in a local maximum; the pick is one of the
# ROLL_K_BEST best resting spots.
ROLL_BALLS = 10
ROLL_K_BEST = 3
_SLOPE_JITTER = 0.05

# The roll's neighbour order (8-connected); ties keep the first best.
_ROLL_NEIGHBOURS = (
    (-1, -1), (-1, 0), (-1, 1), (0, -1),
    (0, 1), (1, -1), (1, 0), (1, 1),
)

DOCK_SAMPLE_POINTS = 3
DOCK_SAMPLE_BUILDINGS = 3
