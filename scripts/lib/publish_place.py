"""Publish a binary place with Open Cloud. Human approval is a flag, not a default.

The API key is read from OPEN_CLOUD_API_KEY, written to a 0600 file, and deleted
before this process returns. A Roblox cookie is never read or sent.

An allowlist file supplied by the consumer is required. The universe/place pair
must appear in it. Only GET requests retry. A PATCH is attempted at most once;
if its outcome is unknown, the receipt says so and a later run must not upload
again until a person inspects that receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.request

from lib.redact import cookie_env_set

ORIGIN = "https://apis.roblox.com"
MAGIC = b"<roblox!\x89\xff\r\n\x1a\n"
MAX_ARTIFACT = 100 * 1024 * 1024
MAX_RESPONSE = 1024 * 1024


class PublishError(Exception):
    """Only fixed, non-sensitive messages may be emitted."""


class TransportError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Transport:
    def __init__(self, key: str) -> None:
        self.key = key
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, method, path, body=None, content_type=None, timeout=15):
        headers = {"x-api-key": self.key, "Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            ORIGIN + path, data=body, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
                status_code = response.status
        except urllib.error.HTTPError as error:
            status_code = error.code
            raw = b""  # Do not retain or expose error bodies.
            error.close()
        except Exception:
            raise TransportError("network request failed") from None
        if len(raw) > MAX_RESPONSE:
            raise TransportError("response exceeded limit")
        try:
            data = json.loads(raw) if raw else {}
        except (ValueError, UnicodeError):
            raise TransportError("response was not JSON") from None
        if not isinstance(data, dict):
            raise TransportError("response was not an object")
        return status_code, data


def load_allowlist(path: Path) -> set[tuple[int, int]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PublishError("allowlist could not be read") from exc
    places = data.get("places") if isinstance(data, dict) else None
    if not isinstance(places, list) or not places:
        raise PublishError("allowlist has no places")
    allowed: set[tuple[int, int]] = set()
    for item in places:
        if not isinstance(item, dict):
            raise PublishError("allowlist entry is not an object")
        universe = item.get("universe")
        place = item.get("place")
        if isinstance(universe, bool) or isinstance(place, bool):
            raise PublishError("allowlist ids must be integers")
        if not isinstance(universe, int) or not isinstance(place, int):
            raise PublishError("allowlist ids must be integers")
        if universe <= 0 or place <= 0:
            raise PublishError("allowlist ids must be positive")
        allowed.add((universe, place))
    return allowed


def validate_target(universe: int, place: int, allowed: set[tuple[int, int]]) -> None:
    if isinstance(universe, bool) or isinstance(place, bool):
        raise PublishError("universe and place must be integers")
    if universe <= 0 or place <= 0:
        raise PublishError("universe and place must be positive")
    if (universe, place) not in allowed:
        raise PublishError("target is not in the consumer allowlist")


def validate_rbxl(data: bytes) -> None:
    if not 32 <= len(data) <= MAX_ARTIFACT or data[:14] != MAGIC:
        raise PublishError(
            "artifact is not a binary RBXL container. "
            "Open Cloud publish rejects XML; build a binary .rbxl first."
        )
    version, classes, instances = struct.unpack_from("<HII", data, 14)
    if version != 0 or data[24:32] != b"\0" * 8:
        raise PublishError("unsupported RBXL header")
    offset = 32
    seen_instances = False
    while offset < len(data):
        if offset + 16 > len(data):
            raise PublishError("truncated RBXL chunk header")
        kind, compressed, expanded, reserved = struct.unpack_from("<4sIII", data, offset)
        offset += 16
        size = compressed or expanded
        if reserved or size > MAX_ARTIFACT or expanded > MAX_ARTIFACT or offset + size > len(data):
            raise PublishError("invalid RBXL chunk framing")
        payload = data[offset : offset + size]
        offset += size
        if kind == b"INST":
            seen_instances = True
        if kind == b"END\0":
            if compressed or payload != b"</roblox>" or offset != len(data):
                raise PublishError("invalid RBXL terminator")
            if (classes or instances) and not seen_instances:
                raise PublishError("RBXL instance chunks missing")
            return
    raise PublishError("RBXL terminator missing")


def artifact_bytes(path: Path, expected_sha: str | None) -> tuple[bytes, str]:
    if path.suffix.lower() != ".rbxl" or not path.is_file():
        raise PublishError("artifact must be an existing .rbxl file")
    if path.stat().st_size > MAX_ARTIFACT:
        raise PublishError("artifact exceeds size limit")
    with path.open("rb") as stream:
        data = stream.read(MAX_ARTIFACT + 1)
    validate_rbxl(data)
    digest = hashlib.sha256(data).hexdigest()
    if expected_sha is not None:
        if not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha) or digest != expected_sha.lower():
            raise PublishError("artifact SHA-256 mismatch")
    return data, digest


def multipart(data: bytes, place: int) -> tuple[bytes, str]:
    boundary = "sandbox-" + secrets.token_hex(24)
    while boundary.encode() in data:
        boundary = "sandbox-" + secrets.token_hex(24)
    metadata = json.dumps(
        {"assetId": place, "assetType": "Place", "published": True},
        separators=(",", ":"),
    ).encode()
    body = (
        ("--" + boundary + '\r\nContent-Disposition: form-data; name="request"'
         "\r\nContent-Type: application/json\r\n\r\n").encode()
        + metadata
        + ("\r\n--" + boundary + '\r\nContent-Disposition: form-data; name="fileContent"; filename="place.rbxl"'
           "\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        + data
        + ("\r\n--" + boundary + "--\r\n").encode()
    )
    return body, "multipart/form-data; boundary=" + boundary


def operation_path(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:assets/v1/)?operations/[A-Za-z0-9_-]{1,200}", value
    ):
        raise PublishError("upload returned an invalid operation path; do not repeat upload")
    return "/assets/v1/" + value.removeprefix("assets/v1/")


def write_receipt(path: Path, receipt: dict, exclusive: bool = False) -> None:
    raw = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
    if exclusive:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise PublishError("receipt already exists; inspect it before any new upload") from None
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        return
    temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def get_json(transport, path, deadline, clock, sleep, retries=2):
    for attempt in range(retries + 1):
        remaining = deadline - clock()
        if remaining <= 0:
            raise PublishError("GET/poll deadline exceeded; inspect receipt before any new upload")
        try:
            status_code, data = transport.request("GET", path, timeout=min(15, remaining))
        except TransportError:
            status_code, data = 0, {}
        if 200 <= status_code < 300:
            return data
        if status_code not in (0, 429, 500, 502, 503, 504) or attempt == retries:
            raise PublishError("GET failed with HTTP status " + str(status_code))
        sleep(min(2**attempt, max(0, deadline - clock())))
    raise PublishError("GET failed")


def write_key_file(key: str) -> str:
    """Create a 0600 key file. Caller must delete it with delete_key_file."""
    if not key or "\n" in key or "\r" in key or "\x00" in key:
        raise PublishError("credential format invalid")
    directory = tempfile.mkdtemp(prefix="roblox-linux-sandbox-key-")
    os.chmod(directory, 0o700)
    path = os.path.join(directory, "open-cloud.key")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    if stat.S_IMODE(os.stat(path).st_mode) != 0o600:
        delete_key_file(path)
        raise PublishError("credential file mode was not 0600")
    return path


def delete_key_file(path: str | None) -> None:
    if not path:
        return
    directory = os.path.dirname(path)
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    try:
        os.rmdir(directory)
    except OSError:
        pass


def _api_key() -> str:
    key = (os.environ.get("OPEN_CLOUD_API_KEY") or "").strip()
    if not key:
        raise PublishError("OPEN_CLOUD_API_KEY is missing")
    return key


def publish(args, transport=None, clock=time.monotonic, sleep=time.sleep):
    cookie = cookie_env_set()
    if cookie:
        raise PublishError(
            f"refusing to run: {cookie} is set. This kit never uses a Roblox cookie."
        )
    allowed = load_allowlist(Path(args.allowlist))
    validate_target(args.universe, args.place, allowed)
    if not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", args.commit):
        raise PublishError("commit must be a full hexadecimal commit ID")
    if not 1 <= args.poll_timeout <= 600 or not 1 <= args.poll_interval <= 30:
        raise PublishError("poll settings outside bounded limits")
    if not args.dry_run and not args.approve:
        raise PublishError(
            "refusing to publish without --approve. Show the preview to a person first."
        )
    artifact = Path(args.artifact).resolve()
    receipt_path = Path(args.receipt_out).absolute()
    if receipt_path.resolve() == artifact:
        raise PublishError("receipt must not overwrite the artifact")
    data, digest = artifact_bytes(artifact, args.expected_sha)
    receipt = {
        "commit": args.commit.lower(),
        "artifact": str(artifact),
        "artifactSHA": digest,
        "artifactBytes": len(data),
        "universe": args.universe,
        "place": args.place,
        "version": None,
        "status": "dry_run" if args.dry_run else "preflight",
    }
    write_receipt(receipt_path, receipt, exclusive=True)
    if args.dry_run:
        return receipt

    key_path = None
    try:
        if transport is None:
            key_path = write_key_file(_api_key())
            key = Path(key_path).read_text(encoding="utf-8")
            transport = Transport(key)
            del key
        deadline = clock() + args.poll_timeout
        place = get_json(
            transport,
            f"/cloud/v2/universes/{args.universe}/places/{args.place}",
            deadline,
            clock,
            sleep,
        )
        if place.get("path") != f"universes/{args.universe}/places/{args.place}":
            raise PublishError("preflight place identity does not match target")
        body, content_type = multipart(data, args.place)
        receipt["status"] = "upload_pending"
        write_receipt(receipt_path, receipt)
        # Exactly one PATCH. Timeout, 429, 5xx, malformed replies: never retry.
        try:
            status_code, result = transport.request(
                "PATCH",
                f"/assets/v1/assets/{args.place}",
                body,
                content_type,
                timeout=45,
            )
        except TransportError:
            raise PublishError("upload outcome unknown; do not repeat upload") from None
        if not 200 <= status_code < 300:
            raise PublishError(
                "upload returned HTTP status " + str(status_code) + "; do not repeat upload"
            )
        path = operation_path(result.get("path"))
        receipt.update(status="operation_pending", operation=path)
        write_receipt(receipt_path, receipt)
        deadline = clock() + args.poll_timeout
        while True:
            result = get_json(transport, path, deadline, clock, sleep)
            if result.get("error") is not None:
                receipt["status"] = "operation_failed"
                raise PublishError(
                    "publish operation failed; inspect operation before any new upload"
                )
            if result.get("done") is True:
                response = result.get("response")
                if not isinstance(response, dict):
                    raise PublishError("completed operation missing response")
                revision = response.get("revisionId")
                if (
                    response.get("path") != f"assets/{args.place}"
                    or response.get("isPublished") is not True
                    or isinstance(revision, bool)
                    or not re.fullmatch(r"[1-9][0-9]{0,19}", str(revision))
                ):
                    raise PublishError(
                        "completed operation did not verify target/published version"
                    )
                receipt.update(status="published", version=int(revision))
                write_receipt(receipt_path, receipt)
                return receipt
            sleep(min(args.poll_interval, max(0, deadline - clock())))
    except (PublishError, OSError, UnicodeError):
        if receipt["status"] == "preflight":
            receipt["status"] = "preflight_failed"
        elif receipt["status"] == "upload_pending":
            receipt["status"] = "upload_unknown"
        write_receipt(receipt_path, receipt)
        raise
    finally:
        delete_key_file(key_path)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--artifact", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--universe", type=int, required=True)
    p.add_argument("--place", type=int, required=True)
    p.add_argument("--allowlist", required=True, help="Consumer JSON file of allowed universe/place pairs")
    p.add_argument("--receipt-out", required=True)
    p.add_argument("--expected-sha", "--expectedSHA", dest="expected_sha")
    p.add_argument("--dry-run", action="store_true", help="Validate and write a receipt; do not upload")
    p.add_argument("--approve", action="store_true", help="Required for a real upload, after a person agrees")
    p.add_argument("--poll-timeout", type=float, default=180)
    p.add_argument("--poll-interval", type=float, default=2)
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        receipt = publish(parser().parse_args(argv))
        print(json.dumps(receipt, sort_keys=True))
        return 0
    except PublishError as error:
        print("publish: " + str(error), file=sys.stderr)
    except Exception:
        print("publish: local/transport failure; inspect receipt before retrying", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
