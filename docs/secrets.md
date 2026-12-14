# Secrets and scopes

This kit uses one secret: `OPEN_CLOUD_API_KEY`. It never reads `.ROBLOSECURITY`, `ROBLOSECURITY`, `ROBLOX_SECURITY`, or `ROBLOX_COOKIE`. If one of those variables is set, fetch and publish stop.

## Key

Create a user-owned Open Cloud API key in the Creator Dashboard. Do not put a group key or a cookie in its place.

| Use | Scope |
| --- | --- |
| `scripts/fetch-assets` | Legacy Assets `legacy-asset:manage` |
| `scripts/publish` | The same key must also be allowed to update the place. The call is `PATCH /assets/v1/assets/{placeId}` after a preflight `GET /cloud/v2/universes/{universeId}/places/{placeId}`. Grant the asset write scope the key's dashboard shows for place updates, on that universe only. |

Store the key as a Grok Build (Cursor) secret named `OPEN_CLOUD_API_KEY`. Secrets are injected into VMs created **after** the secret is saved. A VM that is already running does not see a secret you add later. Save the secret, then start a new agent.

The value stays in the environment. Scripts strip surrounding whitespace, reject embedded newlines, and redact the key and any `https://` URL before printing. Publish writes it to a temporary mode `0600` file and deletes that file when the process ends, including on failure.

Do not commit the key, a receipt that you have pasted the key into, or `build/local-assets` if those bytes are private game content. `build/` is gitignored.

## Allowlist

Publish will not accept a universe and place until the consumer lists them:

```json
{
  "places": [
    {"universe": 123456789, "place": 987654321, "name": "staging"}
  ]
}
```

Copy `examples/publish-allowlist.example.json` into the consumer repo (not this kit) and replace the ids. `--universe` and `--place` must match one entry exactly.

## What is not a secret

rustudio 0.11.2 is a public release tarball. Studio content is downloaded from Roblox's CDN by `rustudio --install-studio-content` into `~/.local/share/rustudio/studio`. Neither step uses the API key.
