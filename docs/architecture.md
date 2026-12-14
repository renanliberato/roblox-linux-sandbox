# Architecture

This kit lets an agent change a Roblox place on a Linux VM that has no GPU, no Roblox Studio, and no `.ROBLOSECURITY` cookie. Rendering is rustudio 0.11.2 on the CPU (Mesa lavapipe, with llvmpipe as the OpenGL fallback). Private meshes, textures, and sounds are prefetched with a user-owned Open Cloud key and then served from disk.

rustudio is a separate project (GPL-3.0). This repository does not vendor it. `scripts/bootstrap` downloads the pinned release tarball and checks its SHA-256.

## Loop

```
change -> build -> fetch -> preview -> human -> publish
```

1. **Change.** Edit the game in the consumer repository (scripts, maps, Rojo/Argon project). This kit does not own that source.
2. **Build.** Produce one `.rbxl`. Rojo's `rojo build -o place.rbxl` writes a binary place. `scripts/generate-place` writes `examples/courtyard.rbxl`, a small XML place used as a public smoke test. XML is fine for preview. Open Cloud publish accepts binary only.
3. **Fetch.** `scripts/fetch-assets PLACE --cache build/local-assets` scans the place and downloads missing bytes. The cache is `<id>` or `<id>.<ext>`.
4. **Preview.** `scripts/preview PLACE` plays the place headless and writes PNGs plus a log. It sets `RUSTUDIO_OFFLINE=1` and `RUSTUDIO_LOCAL_ASSETS` so rustudio does not try the network first.
5. **Show a person.** The screenshot and the log are the review artifact. Do this before any upload.
6. **Publish.** Only after that person agrees. `scripts/publish` requires `--universe`, `--place`, a consumer allowlist, and `--approve`. Without `--approve` it exits and does not open a connection.

## Why offline assets

Signed-out rustudio does not download private meshes, textures, or sounds. `GET https://apis.roblox.com/asset-delivery-api/v1/assetId/{id}` with `x-api-key` returns a CDN `location`. The bytes are saved with `curl --compressed` (gzip). rustudio reads them only when both of these are set:

```
RUSTUDIO_OFFLINE=1
RUSTUDIO_LOCAL_ASSETS=<cache>
```

Without `RUSTUDIO_OFFLINE`, rustudio tries the network first and uses the folder only after a download error. Preview sets offline by default. `--online` turns that off.

## What the scanner reads

A binary place starts with `<roblox!` and a 32-byte header, then length-prefixed chunks. An XML parser cannot read that file. `scripts/lib/place_scan.py` inflates LZ4 blocks and zstd frames, then looks for `rbxassetid://` and `?id=` / `&id=`. An `rbxasset://` studio-content URI is not a cloud id.

## What publish will not do

- It will not send a cookie, even if `ROBLOSECURITY` is set. Fetch and publish exit instead.
- It will not upload to a universe/place pair missing from the allowlist.
- It will not retry a PATCH. If the upload's outcome is unknown, the receipt says so. Inspect it before any new upload.
- It writes the API key to a `0600` file for the duration of the upload and deletes that file before returning. The key is not a command-line argument and is not written into the receipt.

## CPU rendering

`scripts/preview` points `VK_DRIVER_FILES` at lavapipe (`lvp_icd.json`) when that file exists and the variable is unset. Ubuntu 24.04 apt has no `gamescope` package. rustudio's `--screenshot` path wraps itself in gamescope when you pass `--editor`. The default is `--headless --play-only`, which draws offscreen and does not need a display server. Frames still go through Vulkan.

A camera Luau script runs on the client at `--camera-at` and holds `CameraType.Scriptable` until the last shot. Shot times are seconds from the start of Play (`--from-play`).
