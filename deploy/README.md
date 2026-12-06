# Deployment

## Local

```bash
docker-compose -f deploy/compose.local.yml up -d --build   # db on 127.0.0.1:55433, API on :8000
cd backend && poetry run pytest -q                           # uses the assistant_test database
```

The local probe credential defaults to `local-probe-token`. The debug Android build targets `http://10.0.2.2:8000/` (the emulator's host address).

## VPS preflight (MIV-01, read-only)

| Check | Finding | Decision |
| --- | --- | --- |
| Shared PostgreSQL | `web-folders-recipes-db-1` runs stock `postgis/postgis:16-3.4`; no pgvector image exists on the host. | Enabling `vector` would require rebuilding and restarting the shared server, so Assistant uses its own `pgvector/pgvector:pg16` instance (`assistant-db`), following the `reminders2-db` precedent. |
| Capacity | About 3.2 GiB of available memory, no swap, 14 GiB free disk. | `assistant-db` is capped at 384 MiB and `assistant-api` at 256 MiB. |
| Routing | `web-folders` renders `nginx/templates/<id>-*.conf.template` for each `sites.yaml` entry. | Additive `assistant` site; no changes to other sites. |
| Hostname | `assistant.miveralta.ru` resolves to the VPS. | Release APK default base URL. |
| Compose version, backup health | Not reachable via the read-only tooling. | Verify before the first deploy. |

Rollback: remove the `assistant` entries and run `docker compose rm -sf assistant-api assistant-migrate assistant-db`. The `assistant-db-data` volume is kept until it is explicitly deleted.

## Web-folders integration (requires approval; not yet applied)

Files in `deploy/web-folders/` are drop-ins for `../web-projects/web-folders`:

1. Copy `nginx/templates/assistant-*.conf.template` into `web-folders/nginx/templates/`.
2. Append `sites.snippet.yaml` to `sites.yaml` and `compose.snippet.yaml` to `docker-compose.yaml` (plus the `assistant-db-data` volume and the nginx environment variables).
3. Set `ASSISTANT_PRIMARY_DOMAIN=assistant.miveralta.ru`, `ASSISTANT_SERVER_NAMES=assistant.miveralta.ru`, `ASSISTANT_POSTGRES_PASSWORD`, `ASSISTANT_IMAGE=ghcr.io/...@sha256:...` and, for staging only, `ASSISTANT_PROBE_TOKEN` in the VPS `.env`.
4. Issue the certificate, then `docker compose up -d --no-deps assistant-db assistant-migrate assistant-api` and reload nginx.

`MIVERALTA_PROBE_TOKEN` must be unset (or blank) in production; the API refuses to start in production when it is set.
