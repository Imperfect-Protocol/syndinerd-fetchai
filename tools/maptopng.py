#!/usr/bin/env python3
"""Convert logged placement maps into PNG images.

The Fetch agent writes its placement pipeline's maps as `name=0x…`
bundles (uint8 values, see fetch-agent/placement.py `write_maps_file`).
This tool converts them into 48×48 grid PNGs, upscaled by --scale
(default 8), marking the picked tile when the bundle carries a
`local=i,j` line.

Usage:
  python3 tools/maptopng.py /tmp/maps                     # every file in the directory (no recursion)
  python3 tools/maptopng.py /tmp/maps/house-0002.txt      # one file
  python3 tools/maptopng.py heat=0x… cold=0x… weight=0x…  # raw tokens
  python3 tools/maptopng.py /tmp/maps --out /tmp/pngs     # chosen directory

Each bundle file <stem>.txt produces <stem>_heat.png, <stem>_cold.png and
<stem>_weight.png — next to the file, or in --out when given. Non-bundle
files in a directory are skipped. Grayscale: bright = high value.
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
_LOCAL_RE = re.compile(r"^local=(\d+)\s*,\s*(\d+)\s*$", re.MULTILINE)
MARKER = (255, 0, 255)


def parse_pairs(text: str) -> tuple[list[tuple[str, bytes]], tuple[int, int] | None]:
    """`name=0x…` pairs in one text blob, plus its `local=i,j` marker."""
    pairs = [(m.group(1), bytes.fromhex(m.group(2))) for m in _PAIR_RE.finditer(text)]
    marker = _LOCAL_RE.search(text)
    local = (int(marker.group(1)), int(marker.group(2))) if marker else None
    return pairs, local


def _read_bundle(path: Path) -> tuple[str, list[tuple[str, bytes]], tuple[int, int] | None, Path] | None:
    """A bundle file's maps + marker, or None when it holds none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    pairs, local = parse_pairs(text)
    if not pairs:
        return None
    return path.stem, pairs, local, path.parent


def collect_sources(paths: list[str], line: str | None) -> list[tuple[str | None, list[tuple[str, bytes]], tuple[int, int] | None, Path]]:
    """Resolve the positional arguments into render sources.

    A source is (stem-or-None, map pairs, local marker, default output
    directory): file/directory arguments carry their stem and their own
    directory; bare `name=0x…` tokens and --line render as <name>.png in
    the current directory. Directory walking is one level deep, files
    only; non-bundle files are skipped with a note."""
    sources: list[tuple[str | None, list[tuple[str, bytes]], tuple[int, int] | None, Path]] = []
    bare: list[tuple[str, bytes]] = []
    for path_str in paths:
        pair_match = _PAIR_RE.fullmatch(path_str.strip())
        if pair_match:
            bare.append((pair_match.group(1), bytes.fromhex(pair_match.group(2))))
            continue
        p = Path(path_str)
        if p.is_dir():
            for entry in sorted(p.iterdir()):
                if not entry.is_file():
                    continue
                bundle = _read_bundle(entry)
                if bundle is None:
                    print(f"skipped {entry} (no maps)", file=sys.stderr)
                    continue
                sources.append(bundle)
            continue
        if p.is_file():
            bundle = _read_bundle(p)
            if bundle is None:
                raise ValueError(f"{p} contains no maps")
            sources.append(bundle)
            continue
        raise ValueError(f"expected name=0x…, a map file, or a directory, got: {path_str!r}")
    if line:
        pairs, local = parse_pairs(line)
        if pairs:
            sources.append((None, pairs, local, Path.cwd()))
    if bare:
        sources.append((None, bare, None, Path.cwd()))
    if not sources:
        raise ValueError("no maps given (use a file, a directory, name=0x…, or --line)")
    return sources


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
            grown.append(list(wide))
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
    parser.add_argument("paths", nargs="*",
                        help="bundle files, a directory to walk, or name=0x… tokens")
    parser.add_argument("--out", default=None,
                        help="output directory (default: next to each input file)")
    parser.add_argument("--scale", type=int, default=8, help="upscale factor")
    parser.add_argument("--i", type=int, default=None, help="picked local tile i (0-based)")
    parser.add_argument("--j", type=int, default=None, help="picked local tile j (0-based)")
    parser.add_argument("--line", default=None,
                        help="a pasted log line containing name=0x… pairs")
    args = parser.parse_args(argv)

    sources = collect_sources(args.paths, args.line)
    out = Path(args.out) if args.out else None
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
    for stem, pairs, local, default_dir in sources:
        spot = (args.i, args.j) if args.i is not None and args.j is not None else local
        for name, data in pairs:
            filename = f"{stem}_{name}.png" if stem else f"{name}.png"
            dest_dir = out if out is not None else default_dir
            path = dest_dir / filename
            write_png(path, upscale(render(data, spot), args.scale))
            print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
