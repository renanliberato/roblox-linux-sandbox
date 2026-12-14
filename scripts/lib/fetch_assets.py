"""Download place assets into a folder rustudio can serve offline.

Requires OPEN_CLOUD_API_KEY (user-owned, scope legacy-asset:manage).
Never sends a .ROBLOSECURITY cookie. Never prints the key or CDN URLs.

Rustudio reads the folder only when both of these are set:

  RUSTUDIO_OFFLINE=1
  RUSTUDIO_LOCAL_ASSETS=<cache>

Files are named ``<id>`` or ``<id>.<ext>`` from magic bytes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from lib.place_scan import PlaceScanError, extension_for, extract_ids
from lib.redact import cookie_env_set, redact

API = "https://apis.roblox.com/asset-delivery-api/v1/assetId/{}"
DEFAULT_RATE = 720  # requests/minute, under the 1000/minute Open Cloud limit
DEFAULT_WORKERS = 8
RETRIES = 5
USER_AGENT = "roblox-linux-sandbox/0.1.0"

Opener = Callable[[urllib.request.Request, float], tuple[int, bytes, object]]


class FetchError(Exception):
    """A run-level failure. The message is safe to print."""


def interpret_delivery(status: int, body: bytes, key: str) -> tuple[str | None, str]:
    """Return ``(https location or None, reason)`` for one Asset Delivery body."""
    text = body.decode("utf-8", "replace")
    if status != 200:
        return None, _error_reason(status, text, key)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, "200 body was not JSON"
    loc = data.get("location") if isinstance(data, dict) else None
    if not loc and isinstance(data, dict):
        locs = data.get("locations") or []
        if locs and isinstance(locs[0], dict):
            loc = locs[0].get("location")
    if not isinstance(loc, str) or not loc.startswith("https://"):
        return None, "200 without a location"
    return loc, ""


def _error_reason(status: int, text: str, key: str) -> str:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return redact(str(status), key)
    errors = data.get("errors") if isinstance(data, dict) else None
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        err = errors[0]
        code = err.get("code", "")
        message = err.get("message", "")
        if not isinstance(message, str):
            message = ""
        return redact(f"{status} {code} {message}".strip(), key)
    return str(status)


def _retry_after(headers: object, attempt: int) -> float:
    if headers is not None:
        raw = getattr(headers, "get", lambda _name: None)("Retry-After")
        if raw:
            try:
                return min(30.0, float(raw))
            except (TypeError, ValueError):
                pass
    return float(2**attempt)


class _Gate:
    def __init__(self, per_minute: int) -> None:
        if per_minute < 1 or per_minute > 1000:
            raise FetchError("--rate must be between 1 and 1000 per minute")
        self._interval = 60.0 / per_minute
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next:
                time.sleep(self._next - now)
            self._next = time.monotonic() + self._interval


def _default_opener(request: urllib.request.Request, timeout: float) -> tuple[int, bytes, object]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        body = exc.read()
        headers = exc.headers
        exc.close()
        return exc.code, body, headers


def api_location(
    asset_id: str,
    key: str,
    gate: _Gate,
    opener: Opener = _default_opener,
) -> tuple[int, str | None, str]:
    url = API.format(asset_id)
    last = "no response"
    for attempt in range(RETRIES):
        gate.wait()
        req = urllib.request.Request(
            url,
            headers={
                "x-api-key": key,
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            status, body, headers = opener(req, 60)
        except Exception as exc:
            last = type(exc).__name__
            if attempt + 1 < RETRIES:
                time.sleep(2**attempt)
                continue
            return 0, None, last
        if status in (429, 503) and attempt + 1 < RETRIES:
            time.sleep(_retry_after(headers, attempt))
            continue
        loc, reason = interpret_delivery(status, body, key)
        if status == 401:
            return status, None, reason or "401"
        return status, loc, reason
    return 0, None, last


def _cached(folder: Path) -> set[str]:
    found: set[str] = set()
    if not folder.is_dir():
        return found
    for path in folder.iterdir():
        if (
            not path.is_file()
            or path.name.startswith(".")
            or path.name == "manifest.json"
            or path.stat().st_size <= 0
        ):
            continue
        match = re.match(r"^(\d+)", path.name)
        if match:
            found.add(match.group(1))
    return found


def _cdn(asset_id: str, location: str, folder: Path) -> tuple[str, str]:
    """Download one CDN url with curl --compressed. The API key is not sent."""
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "body"
        header = Path(tmp) / "headers"
        result = subprocess.run(
            [
                "curl",
                "--compressed",
                "--silent",
                "--show-error",
                "--output",
                str(dest),
                "--dump-header",
                str(header),
                "--max-time",
                "90",
                "--url",
                location,
            ],
            check=False,
            capture_output=True,
        )
        status = 0
        if header.is_file():
            first = header.read_text(errors="replace").splitlines()
            if first:
                parts = first[0].split()
                if len(parts) >= 2 and parts[1].isdigit():
                    status = int(parts[1])
        if result.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            err = redact(result.stderr.decode("utf-8", "replace")[:180])
            return (str(status or "curl"), err or "empty body")
        if status in (429, 503):
            return (str(status), "cdn busy")
        data = dest.read_bytes()
        if data[:1] == b"{" and b'"errors"' in data[:400]:
            return (str(status or 200), "cdn returned an error document")
        final = folder / f"{asset_id}{extension_for(data)}"
        partial = folder / f".{asset_id}.partial"
        partial.write_bytes(data)
        os.replace(partial, final)
        return ("200", "")


def _cdn_retry(asset_id: str, location: str, folder: Path) -> tuple[str, str]:
    status, reason = "0", "no attempt"
    for attempt in range(RETRIES):
        status, reason = _cdn(asset_id, location, folder)
        if status == "200":
            return status, reason
        if status not in ("429", "503"):
            return status, reason
        time.sleep(min(30, 2**attempt))
    return status, reason


def _require_key() -> str:
    cookie = cookie_env_set()
    if cookie:
        raise FetchError(
            f"refusing to run: {cookie} is set. This kit never uses a Roblox cookie. "
            "Unset it and use OPEN_CLOUD_API_KEY."
        )
    key = (os.environ.get("OPEN_CLOUD_API_KEY") or "").strip()
    if not key:
        raise FetchError("OPEN_CLOUD_API_KEY is missing")
    if "\n" in key or "\r" in key or "\x00" in key:
        raise FetchError("OPEN_CLOUD_API_KEY format is invalid")
    return key


def run_fetch(
    place: Path,
    cache: Path,
    *,
    rate: int = DEFAULT_RATE,
    workers: int = DEFAULT_WORKERS,
    strict: bool = False,
    scan_only: bool = False,
    opener: Opener | None = None,
) -> dict[str, object]:
    if not place.is_file():
        raise FetchError(f"place not found: {place}")
    try:
        ids = extract_ids(place)
    except PlaceScanError as exc:
        raise FetchError(str(exc)) from exc
    if scan_only:
        return {"requested": len(ids), "ids": ids, "scan_only": True}

    key = _require_key()
    cache.mkdir(parents=True, exist_ok=True)
    lock_path = cache / ".fetch.lock"
    lock_file = lock_path.open("a", encoding="utf-8")
    try:
        import fcntl

        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        return _fetch_locked(
            ids, cache, key, rate=rate, workers=workers, strict=strict, opener=opener or _default_opener
        )
    finally:
        lock_file.close()


def _fetch_locked(
    ids: list[str],
    cache: Path,
    key: str,
    *,
    rate: int,
    workers: int,
    strict: bool,
    opener: Opener,
) -> dict[str, object]:
    if workers < 1 or workers > 32:
        raise FetchError("--workers must be between 1 and 32")
    cached = _cached(cache)
    hits = [asset_id for asset_id in ids if asset_id in cached]
    todo = [asset_id for asset_id in ids if asset_id not in cached]
    failed: Counter[str] = Counter()
    reasons: list[str] = []
    downloaded = 0
    gate = _Gate(rate)
    lock = threading.Lock()

    def note(status: str, reason: str) -> None:
        safe = redact(reason, key)[:180]
        with lock:
            failed[status] += 1
            if safe and len(reasons) < 24 and safe not in reasons:
                reasons.append(safe)

    print(f"fetch-assets: {len(ids)} ids, {len(hits)} cache hits, {len(todo)} to fetch", flush=True)
    locations: list[tuple[str, str]] = []
    for index, asset_id in enumerate(todo, start=1):
        status, loc, reason = api_location(asset_id, key, gate, opener)
        if status == 401:
            raise FetchError(
                "Open Cloud rejected the API key (HTTP 401"
                + (f": {redact(reason, key)}" if reason else "")
                + "). Check OPEN_CLOUD_API_KEY and the legacy-asset:manage scope. "
                "Grok Build secrets are injected only into VMs created after the secret was saved."
            )
        if loc:
            locations.append((asset_id, loc))
        else:
            note(str(status), reason)
        if index % 200 == 0:
            print(f"fetch-assets: api {index}/{len(todo)}", flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_cdn_retry, asset_id, loc, cache): asset_id for asset_id, loc in locations}
        done = 0
        for future in as_completed(futures):
            done += 1
            try:
                status, reason = future.result()
            except Exception as exc:
                status, reason = "error", type(exc).__name__
            if status == "200":
                downloaded += 1
            else:
                note(status, reason)
            if done % 200 == 0:
                print(f"fetch-assets: cdn {done}/{len(futures)}", flush=True)

    manifest = {
        "requested": len(ids),
        "downloaded": downloaded,
        "cache_hits": len(hits),
        "failed_by_status": dict(sorted(failed.items())),
        "reasons": reasons,
    }
    (cache / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"fetch-assets: downloaded {downloaded}, cache {len(hits)}, failed {sum(failed.values())}",
        flush=True,
    )
    manifest["strict_failed"] = bool(strict and failed)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download a place's cloud assets for rustudio's offline store."
    )
    parser.add_argument("place", help="Path to a .rbxl or .rbxlx place")
    parser.add_argument(
        "--cache",
        default="build/local-assets",
        help="Directory of <id>[.ext] files (default: ./build/local-assets)",
    )
    parser.add_argument("--rate", type=int, default=DEFAULT_RATE, help="Open Cloud calls per minute (max 1000)")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Parallel CDN downloads")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when any id fails")
    parser.add_argument("--scan-only", action="store_true", help="Print asset ids and do not download")
    args = parser.parse_args(argv)
    try:
        result = run_fetch(
            Path(args.place),
            Path(args.cache),
            rate=args.rate,
            workers=args.workers,
            strict=args.strict,
            scan_only=args.scan_only,
        )
    except FetchError as exc:
        print(f"fetch-assets: {exc}", file=sys.stderr)
        return 2
    if result.get("scan_only"):
        for asset_id in result["ids"]:  # type: ignore[union-attr]
            print(asset_id)
        print(f"fetch-assets: {result['requested']} ids", file=sys.stderr)
        return 0
    if result.get("strict_failed"):
        return 1
    return 0
