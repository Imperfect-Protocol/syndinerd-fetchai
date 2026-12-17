#!/usr/bin/env python3
"""Convert logged placement maps into PNG images.

The Fetch agent logs its placement pipeline's maps as `name=0x…` tokens
(uint8 values, see fetch-agent/placement.py `maps_hex`). This tool turns
each map into a 48×48 grid PNG, upscaled by --scale, with an optional
marker on the picked tile.

Usage:
  python3 tools/maptopng.py heat=0x… cold=0x… weights=0x… [--out DIR]
      [--i I --j J] [--scale 16]
  python3 tools/maptopng.py --line "<pasted log line>" [--out DIR]

Each map becomes <DIR>/<name>.png. Grayscale: bright = high value
(bright heat = attractive, bright cold = penalised, bright weights = the
roll's favourite ground). The --i/--j marker paints the picked local
tile magenta.
"""

from __future__ import annotations

import argparse
import math
import re
import struct
import sys
import zlib
from pathlib import Path

_PAIR_RE = re.compile(r"([A-Za-z_]+)\s*=\s*0x([0-9a-fA-F]+)")
MARKER = (255, 0, 255)


def parse_pairs(args: list[str], line: str | None) -> list[tuple[str, bytes]]:
    """`name=0x…` pairs from the command line and/or a pasted log line."""
    pairs: list[tuple[str, bytes]] = []
    for arg in args:
        match = _PAIR_RE.fullmatch(arg.strip())
        if not match:
            raise ValueError(f"expected name=0x…, got: {arg!r}")
        pairs.append((match.group(1), bytes.fromhex(match.group(2))))
    if line:
        for match in _PAIR_RE.finditer(line):
            pairs.append((match.group(1), bytes.fromhex(match.group(2))))
    if not pairs:
        raise ValueError("no maps given (use name=0x… or --line)")
    return pairs


def render(data: bytes, spot: tuple[int, int] | None) -> list[list[tuple[int, int, int]]]:
    """Decode one uint8 map into a square grid of grey pixels; the picked
    tile (if given) is painted magenta."""
    side = math.isqrt(len(data))
    if side * side != len(data):
        raise ValueError(f"map is not a square grid ({len(data)} values)")
    grid: list[list[tuple[int, int, int]]] = [
        [(0, 0, 0)] * side for _ in range(side)
    ]
    for k, value in enumerate(data):
        i, j = k % side, k // side
        grid[j][i] = (value, value, value)
    if spot is not None and 0 <= spot[0] < side and 0 <= spot[1] < side:
        grid[spot[1]][spot[0]] = MARKER
    return grid


def upscale(grid: list[list[tuple[int, int, int]]], scale: int) -> list[list[tuple[int, int, int]]]:
    grown = []
    for row in grid:
        wide = []
        for pixel in row:
            wide.extend([pixel] * scale)
        for _ in range(scale):
            grown_row = list(wide)
            grown.append(grown_row)
    return grown


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png(path: Path, grid: list[list[tuple[int, int, int]]]) -> None:
    """Minimal dependency-free PNG writer (8-bit truecolour, filter 0)."""
    height, width = len(grid), len(grid[0])
    raw = bytearray()
    for row in grid:
        raw.append(0)  # filter: none
        for r, g, b in row:
            raw += bytes((r, g, b))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    payload = (b"\x89PNG\r\n\x1a\n"
               + _chunk(b"IHDR", ihdr)
               + _chunk(b"IDAT", zlib.compress(bytes(raw)))
               + _chunk(b"IEND", b""))
    path.write_bytes(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pairs", nargs="*", help="name=0x… map values (uint8)")
    parser.add_argument("--line", default=None,
                        help="a pasted log line containing name=0x… pairs")
    parser.add_argument("--out", default=".", help="output directory")
    parser.add_argument("--scale", type=int, default=16, help="upscale factor")
    parser.add_argument("--i", type=int, default=None, help="picked local tile i (0-based)")
    parser.add_argument("--j", type=int, default=None, help="picked local tile j (0-based)")
    args = parser.parse_args(argv)

    spot = (args.i, args.j) if args.i is not None and args.j is not None else None
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in parse_pairs(args.pairs, args.line):
        grid = upscale(render(data, spot), args.scale)
        path = out / f"{name}.png"
        write_png(path, grid)
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
