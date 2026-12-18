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
    def test_text_tokens(self) -> None:
        pairs, local = maptopng.parse_pairs("heat=0x00ff")
        self.assertEqual(pairs, [("heat", b"\x00\xff")])
        self.assertIsNone(local)
        pairs, local = maptopng.parse_pairs("kind=house heat=0x0102 cold=0xff00 weight=0x00aa")
        self.assertEqual([name for name, _ in pairs], ["heat", "cold", "weight"])
        self.assertEqual(pairs[0][1], b"\x01\x02")
        self.assertIsNone(local)

    def test_file_bundle_with_local_marker(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "house-0001.txt"
            path.write_text("# SyndiNERD placement maps kind=house\n"
                            "heat=0x0102 cold=0xff00 weight=0x00aa\n"
                            "local=17,23\n")
            sources = maptopng.collect_sources([str(path)], None)
            self.assertEqual(len(sources), 1)
            stem, pairs, local, default_dir = sources[0]
            self.assertEqual(stem, "house-0001")
            self.assertEqual([name for name, _ in pairs], ["heat", "cold", "weight"])
            self.assertEqual(local, (17, 23))
            self.assertEqual(default_dir, Path(tmp))

    def test_directory_walk_skips_non_bundles(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "house-0001.txt").write_text("heat=0x0102 cold=0x0304 weight=0x0506\nlocal=1,2\n")
            (Path(tmp) / "notes.txt").write_text("no maps here")
            (Path(tmp) / "nested").mkdir()
            sources = maptopng.collect_sources([tmp], None)
            self.assertEqual(len(sources), 1)
            stem, pairs, local, default_dir = sources[0]
            self.assertEqual(stem, "house-0001")
            self.assertEqual(local, (1, 2))

    def test_missing_file_raises(self) -> None:
        with self.assertRaises(ValueError):
            maptopng.collect_sources(["/tmp/definitely-not-a-map-file.txt"], None)

    def test_rejects_non_hex(self) -> None:
        # "heat=zz" is neither a valid token nor an existing file: the CLI
        # surfaces it as an error
        with self.assertRaises(ValueError):
            maptopng.collect_sources(["heat=zz"], None)
        with self.assertRaises(ValueError):
            maptopng.collect_sources([], None)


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
