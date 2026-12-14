---
name: roblox-linux-sandbox
description: Play and preview Roblox places on a Linux VM without a GPU, Roblox Studio, or a .ROBLOSECURITY cookie. Use when an agent must bootstrap rustudio, fetch Open Cloud assets, screenshot a place, or publish a place only after a person approves.
---

# Roblox Linux sandbox

Use this kit when the task is a Roblox place and the machine is a Linux VM. Do not install Roblox Studio. Do not read, copy, or send a `.ROBLOSECURITY` cookie. If `ROBLOSECURITY` is set, unset it before continuing. The scripts exit if a cookie variable is present.

The kit is https://github.com/renanliberato/roblox-linux-sandbox . Pin tag `v0.1.0`. Do not follow `main`.

## 1. Get the kit

```bash
git clone --depth 1 --branch v0.1.0 \
  https://github.com/renanliberato/roblox-linux-sandbox.git "$HOME/roblox-linux-sandbox"
```

If that directory already exists, `git -C "$HOME/roblox-linux-sandbox" checkout v0.1.0`.

## 2. Bootstrap once per VM

```bash
bash "$HOME/roblox-linux-sandbox/scripts/bootstrap"
```

This is safe to re-run. It installs pinned rustudio 0.11.2, Mesa lavapipe, `libxkbcommon-x11-0`, `g++-13`, `zstd`, and Studio content. Ubuntu 24.04 has no `gamescope` package; preview uses `rustudio --headless` instead.

## 3. Secret

`OPEN_CLOUD_API_KEY` must already be in the environment. Grok Build injects secrets only into VMs created after the secret was saved. Do not paste the key into the chat, a file you commit, or a command line. Fetch needs scope `legacy-asset:manage`. Publish needs place update on the allowlisted universe as well. See `docs/secrets.md`.

## 4. Build the place in the game repo

Produce a `.rbxl` with the game's own tool (Rojo, Argon, or the kit's `scripts/generate-place` for the sample courtyard). Binary output is required before publish. XML is enough for preview.

## 5. Fetch

From the game repo:

```bash
python3 "$HOME/roblox-linux-sandbox/scripts/fetch-assets" path/to/place.rbxl \
  --cache build/local-assets
```

`--scan-only` lists ids and does not need the key. A second fetch reuses non-empty cache files. HTTP 401 stops the run (invalid key). HTTP 200 with no `location`, and 403/404 on one id, are recorded in `build/local-assets/manifest.json` and do not fail the run unless you pass `--strict`.

## 6. Preview

```bash
bash "$HOME/roblox-linux-sandbox/scripts/preview" path/to/place.rbxl \
  --eye X,Y,Z --look X,Y,Z --fov 55 \
  --camera-at SECONDS --shots S1,S2 \
  --window 1280x720 \
  --screenshot build/preview/shot.png \
  --log build/preview/play.log \
  --assets build/local-assets \
  --timeout 300
```

Shot times are seconds from the start of Play and must be greater than or equal to `--camera-at`. rustudio writes `shot-<seconds>s.png`. Read the log. On a 4 vCPU VM, raise `--timeout` if a heavy place is killed; a tennis validation suite took about 100s on 4 vCPU and about 70s on 8.

Default environment for the run: `RUSTUDIO_NO_UPDATE_CHECK=1`, `RUSTUDIO_OFFLINE=1`, `RUSTUDIO_LOCAL_ASSETS`, lavapipe via `VK_DRIVER_FILES`. Do not drop offline mode to "fix" missing textures. Fetch them.

## 7. Show a person

Attach the PNG and the relevant log lines. Do not publish in the same step. Wait for an explicit yes.

## 8. Publish only with approval

```bash
python3 "$HOME/roblox-linux-sandbox/scripts/publish" \
  --artifact path/to/place.rbxl \
  --commit "$(git rev-parse HEAD)" \
  --universe UNIVERSE_ID \
  --place PLACE_ID \
  --allowlist path/to/allowlist.json \
  --receipt-out build/publish-receipt.json \
  --dry-run
```

The allowlist lives in the consumer repo and must contain that universe/place pair. After the person agrees, run the same command with `--approve` and without `--dry-run`. The script creates a mode `0600` key file and deletes it before it returns. It does not retry a PATCH. If the receipt status is `upload_unknown` or `operation_pending`, stop and let a person read it.

## Failure cheatsheet

| What you see | What to do |
| --- | --- |
| 401 Invalid API Key | New VM after the secret was saved; scope `legacy-asset:manage`; no cookie in the variable |
| 200 without a location | Listed in the manifest; other ids still download |
| XML parser error on a `.rbxl` | The file is binary (`<roblox!`). Use `fetch-assets --scan-only` |
| preview exit 124 | Increase `--timeout` (4 vCPU is slower) |
| missing `libxkbcommon-x11` or Vulkan | Re-run bootstrap |
| `--editor` / gamescope | Not on Ubuntu 24.04. Stay on the default headless preview |

More detail: `docs/architecture.md`, `docs/timings-and-troubleshooting.md`.
