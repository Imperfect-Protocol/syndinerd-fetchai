"""Coordinate and footprint geometry for local tiles and God coords.

Coordinate systems:
  - local tile (i, j): 0-based, (0,0) at the window's north-west corner,
    map index = j*SIZE + i.
  - God coords (x, y): 1-based, (1,1) at the plot's north-east corner;
    a footprint of local width rw anchored at (i, j) names its
    north-east corner: x = SIZE - i - rw + 1, y = j + 1.
"""

from placement.constants import FOOTPRINTS, SIZE


def rotated_footprint(kind: str, rot: int) -> tuple[int, int]:
    """[width, depth] after a 90° step swaps the axes (rotatedFootprint)."""
    width, depth = FOOTPRINTS[kind]
    return (width, depth) if rot % 2 == 0 else (depth, width)


def front_offset(rot: int) -> tuple[int, int]:
    """The front side as an (fx, fy) step: 0 south, 1 west, 2 north, 3 east."""
    return {0: (0, 1), 1: (-1, 0), 2: (0, -1), 3: (1, 0)}[rot % 4]


def front_plaza_tiles(i: int, j: int, kind: str, rot: int) -> list[tuple[int, int]]:
    """The 1-tile-deep front plaza strip (frontPlazaTiles)."""
    rw, rh = rotated_footprint(kind, rot)
    fx, fy = front_offset(rot)
    across = rh if fx != 0 else rw
    tiles: list[tuple[int, int]] = []
    for a in range(across):
        px = i + rw if fx > 0 else (i - 1 if fx < 0 else i + a)
        py = j + rh if fy > 0 else (j - 1 if fy < 0 else j + a)
        tiles.append((px, py))
    return tiles


def road_strip_tiles(i: int, j: int, kind: str, rot: int) -> list[tuple[int, int]]:
    """The road strip: ONE tile beyond the front plaza (roadStripTiles)."""
    rw, rh = rotated_footprint(kind, rot)
    fx, fy = front_offset(rot)
    across = rh if fx != 0 else rw
    strip: list[tuple[int, int]] = []
    for a in range(across):
        px = i + rw + 1 if fx > 0 else (i - 2 if fx < 0 else i + a)
        py = j + rh + 1 if fy > 0 else (j - 2 if fy < 0 else j + a)
        strip.append((px, py))
    return strip


def god_coords(i: int, j: int, kind: str, rot: int) -> tuple[int, int]:
    """Local anchor (i, j) -> God coords (x, y) for placeAtCoords."""
    rw, _rh = rotated_footprint(kind, rot)
    return (SIZE - i - rw + 1, j + 1)
