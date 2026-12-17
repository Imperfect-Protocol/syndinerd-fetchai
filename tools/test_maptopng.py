"""Tests for tools/maptopng.py (hex maps -> PNG)."""

from __future__ import annotations

import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import maptopng  # noqa: E402


class ParsePairTests(unittest.TestCase):
    def test_args_and_line(self) -> None:
        pairs = maptopng.parse_pairs(["heat=0x00ff"], None)
        self.assertEqual(pairs, [("heat", b"\x00\xff")])
        line = 'placement maps kind=house heat=0x0102 cold=0xff00 weights=0x00aa'
        pairs = maptopng.parse_pairs([], line)
        self.assertEqual([name for name, _ in pairs], ["heat", "cold", "weights"])
        self.assertEqual(pairs[0][1], b"\x01\x02")

    def test_rejects_non_hex(self) -> None:
        with self.assertRaises(ValueError):
            maptopng.parse_pairs(["heat=zz"], None)
        with self.assertRaises(ValueError):
            maptopng.parse_pairs([], None)


class RenderTests(unittest.TestCase):
    def test_square_grid_and_marker(self) -> None:
        grid = maptopng.render(bytes(range(4)) * 1, None)  # 4 values -> 2x2
        self.assertEqual(len(grid), 2)
        self.assertEqual(grid[0][0], (0, 0, 0))
        self.assertEqual(grid[0][1], (1, 1, 1))
        self.assertEqual(grid[1][1], (3, 3, 3))
        # marker at local (1, 0)
        grid = maptopng.render(bytes(range(4)), (1, 0))
        self.assertEqual(grid[0][1], maptopng.MARKER)

    def test_rejects_non_square(self) -> None:
        with self.assertRaises(ValueError):
            maptopng.render(b"\x00\x00\x00", None)


class PngWriterTests(unittest.TestCase):
    def test_png_round_trip(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.png"
            grid = [[(1, 2, 3), (4, 5, 6)], [(7, 8, 9), (10, 11, 12)]]
            maptopng.write_png(path, grid)
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            # IHDR: width 2, height 2, 8-bit, truecolour
            ihdr = raw[16:16 + 13]
            width, height = struct.unpack(">II", ihdr[:8])
            self.assertEqual((width, height), (2, 2))
            # the IDAT decompresses to filter 0 + RGB rows
            idat = raw[raw.index(b"IDAT") + 4:raw.index(b"IEND") - 4]
            expected = bytes([0, 1, 2, 3, 4, 5, 6, 0, 7, 8, 9, 10, 11, 12])
            self.assertEqual(zlib.decompress(idat), expected)

    def test_upscale(self) -> None:
        grid = [[(1, 2, 3)]]
        grown = maptopng.upscale(grid, 3)
        self.assertEqual(len(grown), 3)
        self.assertEqual(grown[0], [(1, 2, 3)] * 3)


if __name__ == "__main__":
    unittest.main()
