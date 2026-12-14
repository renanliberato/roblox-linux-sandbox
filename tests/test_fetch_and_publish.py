"""Fetch response parsing, cookie refusal, and publish dry-run. No network."""

from __future__ import annotations

import json
import os
import shutil
import stat
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lib.fetch_assets import interpret_delivery, run_fetch  # noqa: E402
from lib.fetch_assets import FetchError  # noqa: E402
from lib.publish_place import (  # noqa: E402
    PublishError,
    delete_key_file,
    main as publish_main,
    write_key_file,
)
from lib.redact import redact  # noqa: E402


def _binary_rbxl(directory: Path) -> Path:
    magic = b"<roblox!\x89\xff\r\n\x1a\n"
    header = magic + struct.pack("<HII", 0, 1, 1) + b"\x00" * 8

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return kind + struct.pack("<III", 0, len(payload), 0) + payload

    data = header + chunk(b"INST", b"\x00" * 8) + chunk(b"END\0", b"</roblox>")
    path = directory / "place.rbxl"
    path.write_bytes(data)
    return path


def _fresh_dir(test: unittest.TestCase, suffix: str) -> Path:
    path = Path(test.id() + suffix)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir()
    test.addCleanup(lambda: shutil.rmtree(path, ignore_errors=True))
    return path


class FetchParseTests(unittest.TestCase):
    def test_location_and_missing_location(self) -> None:
        loc, reason = interpret_delivery(
            200, b'{"location":"https://cdn.example/asset"}', "secret-key"
        )
        self.assertEqual(loc, "https://cdn.example/asset")
        self.assertEqual(reason, "")
        loc, reason = interpret_delivery(
            200,
            b'{"locations":[{"location":"https://cdn.example/other"}]}',
            "",
        )
        self.assertEqual(loc, "https://cdn.example/other")
        loc, reason = interpret_delivery(200, b'{"errors":null}', "secret-key")
        self.assertIsNone(loc)
        self.assertEqual(reason, "200 without a location")

    def test_invalid_api_key_is_redacted(self) -> None:
        body = b'{"errors":[{"code":0,"message":"Invalid API Key secret-key"}]}'
        _loc, reason = interpret_delivery(401, body, "secret-key")
        self.assertIn("401", reason)
        self.assertIn("Invalid API Key", reason)
        self.assertNotIn("secret-key", reason)
        self.assertNotIn("https://", redact("see https://cdn.example/signed?sig=1 secret-key", "secret-key"))

    def test_cookie_is_refused_without_printing_it(self) -> None:
        place = Path(self.id() + ".rbxl")
        place.write_text("<roblox>rbxassetid://15</roblox>", encoding="utf-8")
        cache = _fresh_dir(self, "-cache")
        old_key = os.environ.get("OPEN_CLOUD_API_KEY")
        old_cookie = os.environ.get("ROBLOSECURITY")
        os.environ["OPEN_CLOUD_API_KEY"] = "unit-test-key-not-real"
        os.environ["ROBLOSECURITY"] = "unit-test-cookie-not-real"
        try:
            with self.assertRaises(FetchError) as raised:
                run_fetch(place, cache)
            self.assertIn("ROBLOSECURITY", str(raised.exception))
            self.assertNotIn("unit-test-cookie-not-real", str(raised.exception))
            self.assertNotIn("unit-test-key-not-real", str(raised.exception))
        finally:
            self._restore("OPEN_CLOUD_API_KEY", old_key)
            self._restore("ROBLOSECURITY", old_cookie)
            place.unlink(missing_ok=True)

    def test_401_aborts_without_printing_the_key(self) -> None:
        place = Path(self.id() + ".rbxl")
        place.write_text("<roblox>rbxassetid://15</roblox>", encoding="utf-8")
        cache = _fresh_dir(self, "-cache")
        old_key = os.environ.get("OPEN_CLOUD_API_KEY")
        old_cookie = os.environ.get("ROBLOSECURITY")
        os.environ["OPEN_CLOUD_API_KEY"] = "unit-test-key-not-real"
        os.environ.pop("ROBLOSECURITY", None)

        def opener(_request, _timeout):
            body = b'{"errors":[{"code":0,"message":"Invalid API Key"}]}'
            return 401, body, None

        try:
            with self.assertRaises(FetchError) as raised:
                run_fetch(place, cache, opener=opener)
            self.assertIn("401", str(raised.exception))
            self.assertIn("Invalid API Key", str(raised.exception))
            self.assertNotIn("unit-test-key-not-real", str(raised.exception))
        finally:
            self._restore("OPEN_CLOUD_API_KEY", old_key)
            self._restore("ROBLOSECURITY", old_cookie)
            place.unlink(missing_ok=True)

    def _restore(self, name: str, value: str | None) -> None:
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value

    def test_cache_hit_skips_network(self) -> None:
        place = Path(self.id() + ".rbxl")
        place.write_text("<roblox>rbxassetid://15</roblox>", encoding="utf-8")
        cache = _fresh_dir(self, "-cache")
        (cache / "15.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        old_key = os.environ.get("OPEN_CLOUD_API_KEY")
        os.environ["OPEN_CLOUD_API_KEY"] = "unit-test-key-not-real"
        os.environ.pop("ROBLOSECURITY", None)

        def opener(_request, _timeout):
            raise AssertionError("cache hit must not call Open Cloud")

        try:
            result = run_fetch(place, cache, opener=opener)
        finally:
            self._restore("OPEN_CLOUD_API_KEY", old_key)
            place.unlink(missing_ok=True)
        self.assertEqual(result["cache_hits"], 1)
        self.assertEqual(result["downloaded"], 0)
        manifest = json.loads((cache / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["requested"], 1)


class PublishTests(unittest.TestCase):
    def test_key_file_is_0600_and_removed(self) -> None:
        path = write_key_file("unit-test-key-not-real")
        try:
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(Path(path).read_text(encoding="utf-8"), "unit-test-key-not-real")
        finally:
            delete_key_file(path)
        self.assertFalse(Path(path).exists())
        self.assertFalse(Path(path).parent.exists())

    def test_dry_run_allowlist_and_xml_rejection(self) -> None:
        directory = _fresh_dir(self, "-pub")
        allow = directory / "allow.json"
        allow.write_text(
            json.dumps({"places": [{"universe": 42, "place": 99, "name": "lab"}]}),
            encoding="utf-8",
        )
        binary = _binary_rbxl(directory)
        receipt = directory / "receipt.json"
        code = publish_main(
            [
                "--artifact",
                str(binary),
                "--commit",
                "a" * 40,
                "--universe",
                "42",
                "--place",
                "99",
                "--allowlist",
                str(allow),
                "--receipt-out",
                str(receipt),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0)
        body = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertEqual(body["status"], "dry_run")
        self.assertEqual(body["universe"], 42)
        self.assertNotIn("key", body)

        denied = directory / "denied.json"
        code = publish_main(
            [
                "--artifact",
                str(binary),
                "--commit",
                "b" * 40,
                "--universe",
                "42",
                "--place",
                "100",
                "--allowlist",
                str(allow),
                "--receipt-out",
                str(denied),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse(denied.exists())

        xml = directory / "xml.rbxl"
        xml.write_text("<roblox version=\"4\"></roblox>", encoding="utf-8")
        xml_receipt = directory / "xml-receipt.json"
        code = publish_main(
            [
                "--artifact",
                str(xml),
                "--commit",
                "c" * 40,
                "--universe",
                "42",
                "--place",
                "99",
                "--allowlist",
                str(allow),
                "--receipt-out",
                str(xml_receipt),
                "--dry-run",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse(xml_receipt.exists())

    def test_real_upload_requires_approve(self) -> None:
        directory = _fresh_dir(self, "-approve")
        allow = directory / "allow.json"
        allow.write_text(json.dumps({"places": [{"universe": 42, "place": 99}]}), encoding="utf-8")
        code = publish_main(
            [
                "--artifact",
                "missing.rbxl",
                "--commit",
                "d" * 40,
                "--universe",
                "42",
                "--place",
                "99",
                "--allowlist",
                str(allow),
                "--receipt-out",
                str(directory / "receipt.json"),
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((directory / "receipt.json").exists())

    def test_cookie_blocks_publish(self) -> None:
        old = os.environ.get("ROBLOSECURITY")
        os.environ["ROBLOSECURITY"] = "unit-test-cookie-not-real"
        try:
            with self.assertRaises(PublishError) as raised:
                from lib.publish_place import publish, parser

                publish(
                    parser().parse_args(
                        [
                            "--artifact",
                            "x.rbxl",
                            "--commit",
                            "e" * 40,
                            "--universe",
                            "1",
                            "--place",
                            "1",
                            "--allowlist",
                            "missing.json",
                            "--receipt-out",
                            "out.json",
                            "--dry-run",
                        ]
                    )
                )
            self.assertNotIn("unit-test-cookie-not-real", str(raised.exception))
        finally:
            if old is None:
                os.environ.pop("ROBLOSECURITY", None)
            else:
                os.environ["ROBLOSECURITY"] = old


if __name__ == "__main__":
    unittest.main()
