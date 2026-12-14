# Using this kit from another repository

Pin a tag. `v0.1.0` is the first one. Do not track `main`.

## Recommended: clone the tag

Agents and CI get a directory of scripts in one command, the tag is visible in the command, and there is no submodule to forget to update.

```bash
git clone --depth 1 --branch v0.1.0 \
  https://github.com/renanliberato/roblox-linux-sandbox.git
cd roblox-linux-sandbox
bash scripts/bootstrap
```

Run the scripts from that checkout. They write `build/` in the **current working directory**, so invoke them from the game repo and pass the place path, or `cd` into the game repo and call the kit by absolute path:

```bash
KIT=$HOME/src/roblox-linux-sandbox   # the v0.1.0 checkout
cd "$GAME_REPO"
bash "$KIT/scripts/bootstrap"        # once per VM
python3 "$KIT/scripts/fetch-assets" build/place.rbxl --cache build/local-assets
bash "$KIT/scripts/preview" build/place.rbxl \
  --eye 22,14,22 --look 0,4,0 --fov 55 \
  --camera-at 2 --shots 4,8 \
  --screenshot build/preview/shot.png \
  --log build/preview/play.log \
  --assets build/local-assets
```

Bump the pin by checking out a newer tag. The old checkout does not move on its own.

A release tarball is the same pin when git is unavailable:

```bash
curl -fsSL -o /tmp/roblox-linux-sandbox-v0.1.0.tar.gz \
  https://github.com/renanliberato/roblox-linux-sandbox/archive/refs/tags/v0.1.0.tar.gz
tar -xzf /tmp/roblox-linux-sandbox-v0.1.0.tar.gz -C /tmp
# GitHub names the folder roblox-linux-sandbox-0.1.0 or roblox-linux-sandbox-v0.1.0.
# Use the directory tar created.
```

The clone is the better default because the directory name does not depend on how GitHub strips a `v` prefix.

## When to use a submodule instead

Use a submodule when the game repo must record the kit commit in its own history, so a later `git checkout` of the game restores the same kit.

```bash
git submodule add https://github.com/renanliberato/roblox-linux-sandbox.git tools/roblox-linux-sandbox
git -C tools/roblox-linux-sandbox checkout v0.1.0
git add tools/roblox-linux-sandbox .gitmodules
```

Do not pass `-b v0.1.0` to `git submodule add`. That flag tracks a branch, and the tag is not a branch. After `checkout v0.1.0`, commit the gitlink. Agents have to run `git submodule update --init` or the directory is empty, which is why this is the second choice.

## Image and cloud environment

`Dockerfile` installs the apt packages, the pinned rustudio, and Studio content under `/opt/rustudio`. It does not contain an API key. `environment.json` is the Grok Build split: `baseInstall` is the apt packages, `install` reruns `scripts/bootstrap --skip-apt` so a later tag change refreshes the binary. Both are idempotent.

## Version pin inside the kit

`scripts/pins.env` pins rustudio `0.11.2` and the tarball SHA-256. Bootstrap refuses a tarball that does not match.
