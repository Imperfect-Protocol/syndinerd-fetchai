"""Deterministic placement picker facade.

The picker proposes build coordinates from the server-produced maps
(GET /agent/maps) and the town state (GET /agent/state). It mirrors the
God's placement rules (god.ts spotInvalid, roadStripTiles, servingDock,
placeAtCoords) so the God validates what the picker already believes
valid. The God remains the only authority: a proposed spot can still be
refused, and the caller retries with the next deterministic candidate.

No vision, no LLM, no RNG at the protocol level (seeded draws only).
"""

from placement.constants import (
    BOATS_PER_DOCK,
    BOAT_REACH,
    COAST,
    CONCRETE,
    DOCK_SAMPLE_BUILDINGS,
    DOCK_SAMPLE_POINTS,
    FACING,
    FOOTPRINTS,
    GRASS,
    GRAVEL,
    HEAT_K,
    HEAT_WIDTH,
    MAP_SIZE,
    MAX_RADIUS,
    MERGE_SENSITIVITY,
    NEEDS_WATER,
    NO_FEATURE_DISTANCE,
    ON_WATER,
    ROAD,
    ROLL_BALLS,
    ROLL_K_BEST,
    SAND,
    SIZE,
    TOURIST_SHIPS_PER_DOCK,
    WATER,
    _INF,
    _ROLL_NEIGHBOURS,
    _SLOPE_JITTER,
)
from placement.candidates import candidates, find_spot, scan_tiles, _rots
from placement.dock_service import _dock_water_body, _serving_dock
from placement.geometry import (
    front_offset,
    front_plaza_tiles,
    god_coords,
    road_strip_tiles,
    rotated_footprint,
)
from placement.heat_math import (
    building_predicate,
    export_uint8,
    generate_maps,
    invalid_predicate,
    normalise_minmax,
    relu_cold,
    relu_heat,
    scan_nearest,
    square_outline_coords,
)
from placement.heat_picker import HeatPicker, pick_spot
from placement.map_bundle import _MAPS_SEQ, maps_hex, write_maps_file
from placement.map_math import (
    _chebyshev_dt,
    _distance_to,
    _height_spread,
    _jitter,
    _values,
    _water_near,
)
from placement.pick_seed import _pick_seed
from placement.validator import validate

__all__ = [
    "HeatPicker",
    "pick_spot",
    "candidates",
    "find_spot",
    "validate",
    "scan_tiles",
    "write_maps_file",
    "maps_hex",
    "generate_maps",
    "normalise_minmax",
    "export_uint8",
    "square_outline_coords",
    "scan_nearest",
    "building_predicate",
    "invalid_predicate",
    "relu_heat",
    "relu_cold",
    "rotated_footprint",
    "front_offset",
    "front_plaza_tiles",
    "road_strip_tiles",
    "god_coords",
]
