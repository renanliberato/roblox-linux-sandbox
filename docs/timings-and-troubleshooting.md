# Timings, limits, and troubleshooting

Numbers from a different project are labeled. Numbers from this repository were measured on the clean VM used to land `v0.1.0` (4 vCPU, no GPU, lavapipe).

## Prior measurement (roblox-tennis)

On `renanliberato/roblox-tennis` commit `60d3ac1`, branch `hide/main`, with rustudio 0.11.2:

| Step | Result |
| --- | --- |
| Fetch | 1536 of 1538 assets in 364s. The other 2 answered HTTP 200 with no `location`. |
| Preview | `LOOK.luau` at 30s, shots at 18, 40, and 65, window 1280x720. 71s. That run used the gamescope screenshot path (`--play`, no `--headless`). |
| A validation suite | about 100s on 4 vCPU, about 70s on 8 vCPU. |

Open Cloud asset delivery is limited to 1000 requests per minute. This kit stays at 720/min (`--rate`, maximum 1000) and downloads CDN bytes with 8 workers. API calls are serial so the workers cannot multiply the rate.

## This kit's example place

`examples/courtyard.rbxl` is a few colored parts plus three asset ids copied from Roblox's public docs (`7229442422`, `6768917255`, `9125402735`). It is not a full game.

Measured on this repository's clean VM (4 vCPU, no GPU, lavapipe, Ubuntu 24.04):

| Step | Result |
| --- | --- |
| Bootstrap, first install | Finished: 49.4 MB tarball matched `scripts/pins.env`, Studio content installed under `~/.local/share/rustudio/studio`. Wall clock was not captured with `time`. |
| Bootstrap, second run | 0.222 s. Apt packages, the binary, and Studio content were already present (`studio content: already installed`). |
| Fetch | 3 of 3 doc ids in 1.362 s (`7229442422.png`, `6768917255.mesh`, `9125402735.ogg`). A second run was 0.060 s, all cache hits. |
| Preview | 12.6 s. `--headless --play-only`, window 1280x720, camera script at 2 s, shots at 4 s and 8 s. Output: `docs/images/courtyard-preview.png` (the 8 s frame). |

The preview log also warned about 27 `rbxassetid://` animation failures and one missing texture (`11445807951`). Those ids are not in the place file. They come from the default character scripts at runtime, so `fetch-assets` does not see them. That matches the tennis gap (humanoid description, some sounds and textures, 27 animations). The colored parts, sky, and spawn still rendered. The white sign part is in frame; its SurfaceGui label did not show up in this rustudio build.

## Known engine gaps

These are rustudio gaps, not fetch bugs. On the tennis place, humanoid `ApplyDescription`, some sounds and textures, and 27 animations still failed at runtime after a successful fetch. The courtyard preview logged the same count: 27 default animation ids, plus texture `11445807951`, none of which appear in `examples/courtyard.rbxl`. A 200 from asset delivery does not mean the engine can decode or play the file. Preview the picture; do not treat a green fetch manifest as gameplay parity.

Runtime ids are a scanner limit. `fetch-assets` reads the place bytes only. Scripts that call `InsertService` or the default Animate script add ids after Play starts. Pass those ids in a sidecar place, or accept the offline warnings.

## HTTP 401 Invalid API Key

The body looks like `{"errors":[{"code":0,"message":"Invalid API Key"}]}`. Fetch stops on the first 401 instead of walking the rest of the place. Check:

- `OPEN_CLOUD_API_KEY` is set in this VM. Grok Build only injects a secret into VMs created after it was saved.
- The key is the raw secret, not a cookie and not a JSON blob wrapped around it.
- The key includes Legacy Assets `legacy-asset:manage` for fetch.
- The variable has no extra quotes. The script strips whitespace and rejects newlines.

The process never prints the key. A redacted 401 line is the signal.

## HTTP 200 without a location

Asset Delivery returned JSON and no `location` (and no `locations[0].location`). The id is counted in `manifest.json` under `failed_by_status` / `reasons` as `200 without a location`. Sibling ids still download. The tennis run had 2 of these out of 1538. `--strict` turns any failure into exit code 1. The default exit code is 0 so a couple of missing ids do not block a preview.

403 and 404 on one id are recorded the same way and are not fatal.

## Binary `.rbxl` in an XML parser

Binary places start with `<roblox!` and then bytes that are not XML. `xml.etree` and friends raise a parse error, often before any `rbxassetid://` that lives inside an LZ4 or zstd chunk. Use `scripts/fetch-assets --scan-only PLACE` or `scripts/lib/place_scan.py`. Do not strip the file to the first `<`.

Publish rejects XML on purpose. Open Cloud place upload in this kit checks the binary container. Build with Rojo (binary output) or another binary writer before `--approve`.

## Timeout on 4 vCPU

Preview's default `--timeout` is 300 seconds. A heavy place that finished in about 70s on 8 vCPU can need longer on 4. The tennis validation suite was the concrete case (about 100s vs about 70s). On timeout the wrapper exits 124 and points at `--timeout`. Raise it; do not switch the renderer to the network to "go faster".

## Missing libraries

| Symptom | Fix |
| --- | --- |
| rustudio immediately exits, dynamic linker names `libxkbcommon-x11` | `sudo apt-get install libxkbcommon-x11-0` (bootstrap does this) |
| Vulkan device creation fails, or the ICD list is empty | `mesa-vulkan-drivers`, and leave preview's lavapipe default (`VK_DRIVER_FILES` → `lvp_icd.json`) unless you have a real GPU |
| Black window or GL fallback | `libgl1-mesa-dri` and `LIBGL_ALWAYS_SOFTWARE=1` (preview sets this) |
| `zstd` missing while scanning a binary place | `sudo apt-get install zstd`. LZ4 chunks do not need it. XML places do not need it. |
| Compile error: clang cannot find `<algorithm>` | Install `g++-13` and export `CXX=g++-13`. The pinned rustudio binary is not compiled on install; this shows up if something else builds C++ on the VM. |
| `--editor` says gamescope is missing | Ubuntu 24.04 apt does not ship `gamescope`. Use the default `--headless` preview. `--editor` is the gamescope path measured at 71s on tennis, for distros that have the binary. |

## Preview outputs

`--screenshot build/preview/shot.png --shots 4,8` writes `shot-4s.png` and `shot-8s.png` beside that path (rustudio's naming). The log is `--log`. The generated camera script is `camera.luau` in the same directory, so you can see the eye, focus, and field of view that were applied.

## Publish receipt

A dry run writes a receipt with `"status": "dry_run"` and does not contact Roblox. A real upload requires `--approve` and the allowlist. If the receipt says `upload_unknown` or `operation_pending`, do not start another upload until a person has read it.
