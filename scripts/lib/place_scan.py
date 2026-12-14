"""Read asset ids out of a Roblox place, XML or binary.

Binary places start with the 14-byte magic ``<roblox!`` plus a binary header.
An XML parser cannot read them. This module walks the chunk framing, inflates
LZ4 blocks and zstd frames, then scans the decompressed bytes.

Ids come from ``rbxassetid://`` and from ``?id=`` / ``&id=``. A ``?id=`` that
sits on an ``rbxasset://`` studio-content URI is skipped.
"""

from __future__ import annotations

import re
import struct
import subprocess
from pathlib import Path

MAGIC = b"<roblox!\x89\xff\r\n\x1a\n"
HEADER_LEN = 32
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
_ASSET_ID = re.compile(rb"rbxassetid://(\d+)")
_QUERY_ID = re.compile(rb"[?&]id=(\d+)")


class PlaceScanError(Exception):
    """The place bytes are not a place this scanner can read."""


def extension_for(data: bytes) -> str:
    """Suffix rustudio's local store expects. Empty string means a bare id."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return ".wav"
    if data.startswith(b"OggS"):
        return ".ogg"
    if data.startswith(b"DDS "):
        return ".dds"
    if data.startswith(b"ID3"):
        return ".mp3"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm"
    if data.startswith(b"Kaydara FBX"):
        return ".fbx"
    if data.startswith(b"<roblox!"):
        return ".rbxm"
    if data.startswith(b"<roblox"):
        return ".rbxmx"
    if data.startswith(b"version "):
        return ".mesh"
    return ""


def lz4_block_decompress(src: bytes, uncompressed_size: int) -> bytes:
    """LZ4 block (not frame) decompression, matching Roblox place chunks."""
    if uncompressed_size < 0 or uncompressed_size > 256 * 1024 * 1024:
        raise PlaceScanError("LZ4 uncompressed size is out of range")
    out = bytearray(uncompressed_size)
    o = 0
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                if i >= n:
                    raise PlaceScanError("truncated LZ4 literal length")
                extra = src[i]
                i += 1
                lit += extra
                if extra != 255:
                    break
        if lit:
            if i + lit > n or o + lit > uncompressed_size:
                raise PlaceScanError("LZ4 literal runs past the block")
            out[o : o + lit] = src[i : i + lit]
            o += lit
            i += lit
        if i >= n:
            break
        if i + 2 > n:
            raise PlaceScanError("truncated LZ4 offset")
        offset = src[i] + src[i + 1] * 256
        i += 2
        if offset == 0 or offset > o:
            raise PlaceScanError("LZ4 match offset is invalid")
        match = token & 15
        if match == 15:
            while True:
                if i >= n:
                    raise PlaceScanError("truncated LZ4 match length")
                extra = src[i]
                i += 1
                match += extra
                if extra != 255:
                    break
        match += 4
        if o + match > uncompressed_size:
            raise PlaceScanError("LZ4 match runs past the block")
        start = o - offset
        for _ in range(match):
            out[o] = out[start]
            o += 1
            start += 1
    if o != uncompressed_size:
        raise PlaceScanError(
            f"LZ4 block expanded to {o} bytes, expected {uncompressed_size}"
        )
    return bytes(out)


def zstd_decompress(src: bytes) -> bytes:
    """Inflate one zstd frame with the zstd CLI (installed by bootstrap)."""
    try:
        result = subprocess.run(
            ["zstd", "-d", "-c", "--quiet"],
            input=src,
            check=False,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise PlaceScanError(
            "zstd is required to read this binary place; bootstrap installs it"
        ) from exc
    if result.returncode != 0 or not result.stdout:
        raise PlaceScanError("zstd could not inflate a place chunk")
    return result.stdout


def chunk_bodies(data: bytes) -> list[bytes]:
    """Decompressed chunk payloads of a binary place. XML is returned as one blob."""
    if not data.startswith(b"<roblox!"):
        return [data]
    if len(data) < HEADER_LEN or data[:14] != MAGIC:
        raise PlaceScanError("binary place header is truncated or not an RBXL")
    bodies: list[bytes] = []
    offset = HEADER_LEN
    while offset < len(data):
        if offset + 16 > len(data):
            raise PlaceScanError("truncated RBXL chunk header")
        kind, compressed, expanded, _reserved = struct.unpack_from("<4sIII", data, offset)
        offset += 16
        size = compressed or expanded
        if size > 256 * 1024 * 1024 or offset + size > len(data):
            raise PlaceScanError("RBXL chunk framing is invalid")
        raw = data[offset : offset + size]
        offset += size
        if compressed:
            if raw.startswith(ZSTD_MAGIC):
                body = zstd_decompress(raw)
            else:
                body = lz4_block_decompress(raw, expanded)
        else:
            body = raw
        bodies.append(body)
        if kind == b"END\0":
            break
    if not bodies:
        raise PlaceScanError("binary place has no chunks")
    return bodies


def ids_in_bytes(blob: bytes) -> set[str]:
    """Asset ids referenced by one decompressed blob."""
    found: set[str] = set()
    for match in _ASSET_ID.finditer(blob):
        found.add(match.group(1).decode("ascii"))
    for match in _QUERY_ID.finditer(blob):
        window = blob[max(0, match.start() - 80) : match.start()]
        if b"rbxasset://" in window and b"rbxassetid://" not in window:
            continue
        found.add(match.group(1).decode("ascii"))
    return found


def extract_ids(place: Path) -> list[str]:
    """Sorted decimal asset ids referenced by a place file."""
    try:
        raw = place.read_bytes()
    except OSError as exc:
        raise PlaceScanError(f"could not read {place}") from exc
    if not raw:
        raise PlaceScanError(f"place is empty: {place}")
    ids: set[str] = set()
    for blob in chunk_bodies(raw):
        ids.update(ids_in_bytes(blob))
    return sorted(ids, key=int)
