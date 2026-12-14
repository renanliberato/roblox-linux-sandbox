"""Parser tests: XML, binary chunks, LZ4, zstd, and studio-content skips."""

from __future__ import annotations

import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lib.place_scan import (  # noqa: E402
    PlaceScanError,
    chunk_bodies,
    extension_for,
    extract_ids,
    ids_in_bytes,
    lz4_block_decompress,
)


def _header(classes: int = 0, instances: int = 0) -> bytes:
    magic = b"<roblox!\x89\xff\r\n\x1a\n"
    return magic + struct.pack("<HII", 0, classes, instances) + b"\x00" * 8


def _chunk(kind: bytes, payload: bytes, compressed: int = 0) -> bytes:
    stored = compressed if compressed else 0
    expanded = len(payload) if not compressed else 0
    # When compressed != 0 the caller passes the compressed bytes as payload
    # and the uncompressed size separately via `compressed` being the on-disk
    # size. Use chunk_compressed for that case.
    return kind + struct.pack("<III", stored, len(payload) if stored == 0 else expanded, 0) + payload


def _uncompressed_chunk(kind: bytes, payload: bytes) -> bytes:
    return kind + struct.pack("<III", 0, len(payload), 0) + payload


def _compressed_chunk(kind: bytes, compressed: bytes, uncompressed_size: int) -> bytes:
    return kind + struct.pack("<III", len(compressed), uncompressed_size, 0) + compressed


def _lz4_literals(text: bytes) -> bytes:
    """LZ4 block that is a single literal run."""
    lit = len(text)
    if lit < 15:
        return bytes([(lit << 4)]) + text
    extra = lit - 15
    body = bytearray([0xF0])
    while extra >= 255:
        body.append(255)
        extra -= 255
    body.append(extra)
    body.extend(text)
    return bytes(body)


class PlaceScanTests(unittest.TestCase):
    def test_query_skip_and_rbxassetid(self) -> None:
        blob = (
            b"rbxassetid://6768917255 http://www.roblox.com/asset/?id=9125402735 "
            b"rbxasset://textures/face.png?id=1"
        )
        self.assertEqual(ids_in_bytes(blob), {"6768917255", "9125402735"})

    def test_extension_magic(self) -> None:
        self.assertEqual(extension_for(b"\x89PNG\r\n\x1a\nrest"), ".png")
        self.assertEqual(extension_for(b"version 4.00\n"), ".mesh")
        self.assertEqual(extension_for(b"<roblox!binary"), ".rbxm")
        self.assertEqual(extension_for(b"<roblox xml"), ".rbxmx")
        self.assertEqual(extension_for(b"not-a-known-type"), "")

    def test_lz4_literals_and_overlap(self) -> None:
        text = b"rbxassetid://12345"
        self.assertEqual(lz4_block_decompress(_lz4_literals(text), len(text)), text)
        # token lit=1 match=4, offset 1 -> "a" + four copies of the previous byte.
        compressed = bytes([0x10, ord("a"), 0x01, 0x00])
        self.assertEqual(lz4_block_decompress(compressed, 5), b"aaaaa")

    def test_binary_id_hidden_inside_lz4(self) -> None:
        text = b"before rbxassetid://24680 after"
        compressed = _lz4_literals(text)
        data = (
            _header()
            + _compressed_chunk(b"PROP", compressed, len(text))
            + _uncompressed_chunk(b"END\0", b"</roblox>")
        )
        # Literals are stored raw inside the chunk, but the container is binary.
        # An XML parser stops on the header; the scanner inflates the chunk.
        import xml.etree.ElementTree as ET

        self.assertTrue(data.startswith(b"<roblox!"))
        with self.assertRaises(ET.ParseError):
            ET.fromstring(data)
        self.assertEqual(chunk_bodies(data)[0], text)
        place = Path(self.id() + ".rbxl")
        try:
            place.write_bytes(data)
            self.assertEqual(extract_ids(place), ["24680"])
        finally:
            place.unlink(missing_ok=True)

    def test_xml_is_not_treated_as_binary(self) -> None:
        xml = b"<roblox version=\"4\">rbxassetid://55</roblox>"
        self.assertEqual(chunk_bodies(xml), [xml])
        self.assertFalse(xml.startswith(b"<roblox!"))

    def test_truncated_chunk_errors(self) -> None:
        data = _header() + b"PROP" + b"\x00" * 4
        with self.assertRaises(PlaceScanError):
            chunk_bodies(data)

    def test_zstd_chunk(self) -> None:
        text = b"sound rbxassetid://42 "
        try:
            compressed = subprocess.check_output(["zstd", "-c", "--quiet"], input=text)
        except (FileNotFoundError, subprocess.CalledProcessError):
            self.skipTest("zstd CLI is not available")
        data = _header() + _compressed_chunk(b"PROP", compressed, len(text))
        self.assertEqual(chunk_bodies(data), [text])

    def test_courtyard_ids(self) -> None:
        namespace: dict = {
            "__name__": "generate_place",
            "__file__": str(ROOT / "scripts" / "generate-place"),
        }
        exec((ROOT / "scripts" / "generate-place").read_text(encoding="utf-8"), namespace)
        place = Path(self.id() + ".rbxl")
        try:
            place.write_text(namespace["courtyard_xml"](), encoding="utf-8")
            self.assertEqual(
                extract_ids(place),
                ["6768917255", "7229442422", "9125402735"],
            )
        finally:
            place.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
