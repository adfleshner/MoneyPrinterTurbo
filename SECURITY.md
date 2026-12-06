# Security guide (fork)

This fork hardens upstream MoneyPrinterTurbo for one deployment: **Docker on a
home server, reachable from the LAN**. It records the threat model, what the
fork changes, how to deploy it, and what is still not covered.

## Threat model

| What we protect | From whom | How |
| --- | --- | --- |
| Paid provider API keys and OAuth tokens | Anyone on the LAN, including a compromised IoT device | Auth proxy in front of everything; keys never sent to browsers; keys can live in env/Docker secrets |
| Provider credits (LLM, TTS, video generation) | Unauthenticated API callers | API refuses to start exposed without `app.api_key`; proxy basic auth |
| The server itself | WebUI visitors choosing what the server executes | Executable paths are config-file only |
| The API from your own browser | Malicious websites (DNS rebinding) | Host allow-list in the API; Caddy serves only `MPT_PUBLIC_HOST` |
| The container's code and host | A compromised app process | Non-root user, read-only code and root FS, `cap_drop: ALL`, `no-new-privileges`, resource limits |

Content returned by LLMs and stock-footage APIs is treated as untrusted. Upstream
already validates paths, uploads and FFmpeg inputs well; see the audit report
linked from the PR that introduced this file.

## What the fork changes

| Area | Upstream | Fork |
| --- | --- | --- |
| WebUI password fields | Real key prefilled into the browser | Shown empty with "Saved (hidden)"; a "Clear saved key" button erases it ([ADR 0001](docs/adr/0001-webui-secret-masking.md)) |
| WebUI key export/import | One-click JSON of every key | Removed |
| Claude Code CLI path | Editable in the WebUI | `config.toml` / env only |
| API without `api_key` on `0.0.0.0` | Warning in the log | Refuses to start (override: `MPT_ALLOW_UNAUTHENTICATED_BIND=1`) |
| Host header | Any | `app.allowed_hosts` (default `localhost,127.0.0.1`) |
| `/docs`, `/openapi.json` | Public | Off unless `app.enable_api_docs = true` |
| Secrets | `config.toml` only | Any key via `MPT__SECTION__KEY` or `MPT__SECTION__KEY_FILE`; never written back to disk |
| Log level | `DEBUG` (logs full scripts) | `INFO` |
| GitHub update check | Always on | `app.check_for_updates` |
| Docker | root, `chmod 777`, whole repo mounted RW, China mirrors by default | uid 10001, state in `/data`, read-only root FS, official indexes by default |

## Deploying on a home server

Prerequisites: Docker with Compose v2.24 or newer (for `!reset`), and the local
LLM reachable from the containers.

```bash
# 1. State and secrets directories, owned by you.
mkdir -p data secrets
openssl rand -hex 32 > secrets/mpt_api_key && chmod 600 secrets/mpt_api_key

# 2. Proxy settings.
cp deploy/homeserver.env.example .env
docker run --rm caddy:2-alpine caddy hash-password --plaintext 'a-long-password'
#    Put the user, the hash (escape each $ as $$) and your server's LAN name/IP in .env.

# 3. Build and start.
docker compose -f docker-compose.yml -f docker-compose.homeserver.yml up -d --build
```

Then open `https://<MPT_PUBLIC_HOST>:8501`. The proxy uses Caddy's internal CA,
so browsers warn until you trust it. To trust it, copy the root certificate out
and install it on your devices:

```bash
docker compose -f docker-compose.yml -f docker-compose.homeserver.yml \
  cp proxy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
```

API clients must send both basic auth and the API key:

```bash
curl -u user:password -H "x-api-key: $(cat secrets/mpt_api_key)" \
  --cacert caddy-root.crt https://homeserver.lan:8080/api/v1/tasks
```

### Local LLM

Set these in `data/config.toml` (or as `MPT__APP__...` env vars):

```toml
[app]
llm_provider = "ollama"
ollama_base_url = "http://<server-lan-ip>:11434/v1"
ollama_model_name = "<model from `ollama list`>"
```

Any OpenAI-compatible server (llama.cpp, vLLM, LM Studio) works with
`llm_provider = "openai"` plus `openai_base_url`, `openai_model_name` and any
non-empty `openai_api_key`. Only the selected provider is ever called.

### Environment overrides

| Variable | Effect |
| --- | --- |
| `MPT__<KEY>` | Top-level key, e.g. `MPT__LOG_LEVEL=INFO` |
| `MPT__<SECTION>__<KEY>` | Section key, e.g. `MPT__APP__PEXELS_API_KEYS` |
| `MPT__<SECTION>__<KEY>_FILE` | Same, read from a file (Docker secrets) |
| `MPT_ALLOW_UNAUTHENTICATED_BIND=1` | Let the API listen beyond loopback without a key |

Values are strings. Unknown sections or unreadable files stop startup with an
error that names the variable but never prints the value. A key you type in the
WebUI is saved to `config.toml`, but the env value wins on the next start.

## Residual risks (read these)

- **Anyone who gets past the proxy controls the app.** Masking keys stops them
  being read, but a WebUI user can still change an LLM base URL to their own
  server, and the next call sends your key there. The proxy is mandatory, not
  optional.
- Basic auth has no lockout or 2FA. Use a long password, or put the server
  behind Tailscale/WireGuard instead of exposing it on the LAN.
- Optional OAuth logins (Codex, Kimi Code) borrow other apps' client IDs and
  may break those providers' terms. Don't use them. Their tokens are plain
  files under `data/storage/auth` (Linux has no OS keychain in Docker).
- The server fetches download URLs returned by footage/video providers without
  a private-IP check (blind SSRF if a provider is compromised). Restricting the
  containers' egress to the hosts you use closes this.
- The Docker image build was checked for syntax but not built end to end in CI
  for this change; build it once on the server and watch the first start.
- `docker-compose.gpu.yml`, `docker-compose.claude.yml` and
  `docker-compose.release.yml` are upstream files and are not hardened.

## Reporting

This is a personal fork. Report upstream issues to
https://github.com/harry0703/MoneyPrinterTurbo.
