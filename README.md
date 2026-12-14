# roblox-linux-sandbox

A small, tag-pinned kit for AI agents that work on Roblox places on a Linux VM. No GPU, no Roblox Studio, and no `.ROBLOSECURITY` cookie. The owner of this repository decided the cookie is out of scope; the scripts refuse to run if a cookie variable is set.

rustudio [0.11.2](https://github.com/rustudio-org/rustudio/releases/tag/v0.11.2) plays the place on the CPU through Mesa lavapipe. Private assets are downloaded ahead of time with a user-owned Open Cloud key (`legacy-asset:manage`) and served from disk with `RUSTUDIO_OFFLINE=1`.

## Agent loop

Change the game, build a `.rbxl`, fetch assets, preview, show the screenshot to a person, and publish only after they approve.

```bash
git clone --depth 1 --branch v0.1.0 \
  https://github.com/renanliberato/roblox-linux-sandbox.git
cd roblox-linux-sandbox
bash scripts/bootstrap
python3 scripts/fetch-assets examples/courtyard.rbxl --cache build/local-assets
bash scripts/preview examples/courtyard.rbxl \
  --eye 22,14,22 --look 0,4,0 --fov 55 \
  --camera-at 2 --shots 4,8 \
  --window 1280x720 \
  --screenshot build/preview/shot.png \
  --log build/preview/play.log \
  --assets build/local-assets
```

`examples/courtyard.rbxl` is a public place this repo generates (`scripts/generate-place`). It does not need a key to preview. Fetch uses `OPEN_CLOUD_API_KEY` when you want the three sample asset ids.

On a 4 vCPU lavapipe VM the sample fetch took 1.4 s and the headless preview took 12.6 s. The 8 second frame:

![Courtyard preview at 8 seconds](docs/images/courtyard-preview.png)

Publish is a separate step and does not run in the commands above:

```bash
python3 scripts/publish \
  --artifact build/place.rbxl \
  --commit "$(git rev-parse HEAD)" \
  --universe YOUR_UNIVERSE \
  --place YOUR_PLACE \
  --allowlist /path/to/allowlist.json \
  --receipt-out build/publish-receipt.json \
  --dry-run
# add --approve only after a person has looked at the preview
```

## Layout

| Path | Role |
| --- | --- |
| `scripts/bootstrap` | Idempotent VM setup: apt packages, pinned rustudio, Studio content |
| `scripts/fetch-assets` | Scan a place, rate-limit Open Cloud, fill `<id>[.ext]` cache |
| `scripts/preview` | Headless play, parametrized camera, shots, log |
| `scripts/publish` | Allowlisted place upload; 0600 key file created and deleted |
| `scripts/generate-place` | Rewrite `examples/courtyard.rbxl` |
| `docs/` | Architecture, secrets, consuming from another repo, timings |
| `skills/roblox-linux-sandbox/SKILL.md` | Steps an agent follows on a game task |
| `Dockerfile` | Same install, under `/opt/rustudio`, no key baked in |
| `environment.json` | Grok Build `baseInstall` (apt) and `install` (bootstrap) |

## Docs

- [Architecture and the agent loop](docs/architecture.md)
- [Secrets and scopes](docs/secrets.md)
- [Pinning the kit from another repo](docs/consuming.md)
- [Timings and troubleshooting](docs/timings-and-troubleshooting.md)

## Pin

Consumers should clone tag `v0.1.0` (the command above). A submodule is the alternative when the game repo must record the gitlink. Details and the reason are in [docs/consuming.md](docs/consuming.md).

rustudio itself stays at the URL and SHA-256 in `scripts/pins.env`.

## License

MIT. See [LICENSE](LICENSE). rustudio is GPL-3.0 and is downloaded, not vendored.
