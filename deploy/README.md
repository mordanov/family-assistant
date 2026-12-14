# Deployment

## Local

```bash
docker-compose -f deploy/compose.local.yml up -d --build   # db on 127.0.0.1:55433, API on :8000
cd backend && poetry run pytest -q                           # uses the assistant_test database
```

The local probe credential defaults to `local-probe-token`. The admin Web UI is at http://127.0.0.1:8000/admin/ (user `admin`, password `local-admin-password`). For UI work, run `npm run dev` in `admin-web/`; it proxies `/api` to the local API.

Both Android builds target `https://assistant.miveralta.ru/`; set `MIVERALTA_API_BASE_URL` at build time to point a build elsewhere (debug builds allow cleartext to `10.0.2.2` and `localhost`).

## MIV-24 GitHub Actions deployment

Pull requests to `main` run the test workflow; require its checks in `main` branch
protection so unverified changes cannot merge. A push to `main` publishes
one backend image tagged with the commit SHA, records its immutable GHCR digest,
then tests that exact digest in a disposable local Compose project. Staging uses
an isolated database and attachment volume, has no provider credentials, runs
Alembic once, and checks API readiness, `/admin/`, and worker/scheduler health.
The staging project is removed after the checks, including on failure.

To smoke-test a published image locally, set `IMAGE_REFERENCE` to its exact
`ghcr.io/.../miveralta-assistant-backend@sha256:...` value and run
`python3 deploy/scripts/staging.py "$IMAGE_REFERENCE"` from the repository root.
The script uses `docker compose` when available and falls back to the standalone
`docker-compose` v2 command. It creates and removes a unique staging project
without requiring GitHub Actions run IDs; authenticate to GHCR first if the
package is private. This does not touch the normal `miveralta-local` project.

Each push to `main` runs **Build and deploy** and automatically promotes that
run's immutable image to production after its disposable staging job passes.
PRs do not deploy. GitHub concurrency does not interrupt an active rollout,
but a newer push can replace a pending run.

For manual recovery, dispatch **Build and deploy** on `main` and provide the
`staging_run_id` of a completed `main` push whose staging job succeeded. The
workflow verifies the source run and reuses its digest artifact without
rebuilding, even if the original production job failed. Restrict deployment
branches for the GitHub `production` Environment to `main`. Enable required reviewers
only if you want production jobs to wait for approval. Configure these Environment secrets:

| Secret | Purpose |
| --- | --- |
| `PRODUCTION_SSH_HOST` | Production VPS DNS name or IPv4 address (SSH port 22). |
| `PRODUCTION_SSH_USER` | Dedicated deployment account. |
| `PRODUCTION_SSH_PRIVATE_KEY` | Dedicated SSH private key authorized for that account. |
| `PRODUCTION_SSH_KNOWN_HOSTS` | Pinned OpenSSH known-hosts line for the exact host; do not generate it during deployment with `ssh-keyscan`. |

Set the Environment variable `PRODUCTION_WEB_FOLDERS_DIR` to the absolute path
of the existing `web-folders` checkout. It must contain `docker-compose.yaml`,
the Assistant services, and the configured immutable `ASSISTANT_IMAGE`. The
VPS must already be able to pull the GHCR package. Promotion serializes deployments,
stops only Assistant API/worker/scheduler services, invokes
`assistant-migrate` once, and verifies public HTTPS readiness/admin routes and
container health. On a failed migration or health check it attempts to restore
and verify the previous Assistant image only when the manual dispatch explicitly
confirms migration backward-compatibility. The `rollback_schema_compatible`
input defaults to false; set it to true only after verifying that release's
migrations are backward-compatible. Otherwise it halts and reports operator
recovery. It does not restart
shared services, rewrite `.env`, or remove volumes.

Staging uses no live provider credentials. This workflow does not deploy during
pull-request checks and does not rebuild or distribute Android APKs.

MIV-25 release, synthetic backup/restore, and rollback evidence is recorded in
the [release-proof runbook](runbooks/miv25-release-proof.md). Production backup
health and online private APK distribution are not claimed verified by the
local-only rehearsals.

## VPS preflight (MIV-01, read-only)

| Check | Finding | Decision |
| --- | --- | --- |
| Shared PostgreSQL | `web-folders-recipes-db-1` runs stock `postgis/postgis:16-3.4`; no pgvector image exists on the host. | Enabling `vector` would require rebuilding and restarting the shared server, so Assistant uses its own `pgvector/pgvector:pg16` instance (`assistant-db`), following the `reminders2-db` precedent. |
| Capacity | About 3.2 GiB of available memory, no swap, 14 GiB free disk. | `assistant-db` is capped at 384 MiB and `assistant-api` at 256 MiB. |
| Routing | `web-folders` renders `nginx/templates/<id>-*.conf.template` for each `sites.yaml` entry. | Additive `assistant` site; no changes to other sites. |
| Hostname | `assistant.miveralta.ru` resolves to the VPS. | Release APK default base URL. |
| Compose version | Docker Compose v5.1.3 on the VPS. | Supported. |
| Backup health | Not verified. | Verify before storing family data (MIV-25). |

Rollback: remove the `assistant` entries and run `docker compose rm -sf assistant-api assistant-migrate assistant-db`. The `assistant-db-data` volume is kept until it is explicitly deleted.

## Web-folders integration (applied 2026-12-06, mordanov/web-folders#5)

Files in `deploy/web-folders/` are drop-ins for `../web-projects/web-folders`:

1. Copy `nginx/templates/assistant-*.conf.template` into `web-folders/nginx/templates/`.
2. Append `sites.snippet.yaml` to `sites.yaml` and `compose.snippet.yaml` to `docker-compose.yaml` (plus the `assistant-db-data` volume and the nginx environment variables).
3. Set `ASSISTANT_PRIMARY_DOMAIN=assistant.miveralta.ru`, `ASSISTANT_SERVER_NAMES=assistant.miveralta.ru`, `ASSISTANT_POSTGRES_PASSWORD`, `ASSISTANT_IMAGE=ghcr.io/...@sha256:...` and, for staging only, `ASSISTANT_PROBE_TOKEN` in the VPS `.env`.
4. Merging to web-folders `main` runs its deploy workflow, which starts the three services and checks `/health/ready`.
5. Issue the certificate for this domain only (the VPS `.env` has no `LETSENCRYPT_EMAIL`, so `issue-certificates.sh` stops; the existing ACME account is reused):
   `docker compose run --rm --entrypoint certbot certbot certonly --webroot --webroot-path /var/www/certbot --agree-tos --non-interactive --keep-until-expiring -d assistant.miveralta.ru`
   Nginx switches to HTTPS on its next certificate poll (up to 5 minutes).

For MIV-06, apply the updated Assistant Compose definitions and nginx templates together.
Set `ASSISTANT_IMAGE` to the digest shown in the "Build and publish" run summary before
starting the new services. Keep migrations separate so a failed migration blocks the rollout:

```bash
docker compose run --rm --no-deps assistant-migrate
docker compose up -d --no-deps --wait assistant-api assistant-worker assistant-scheduler
```

Reload nginx through the shared stack's deployment procedure after updating the Assistant
templates. The API defaults to 25 MiB per attachment, plus bounded multipart overhead; the
Assistant virtual host allows 26 MiB. If raising the API limit, raise the proxy cap accordingly.
Back up the `assistant-attachments` volume together with PostgreSQL. Do not remove either
volume during rollback. MIV-24 automates rollout.

Privacy controls default to 1 GiB per User and 5 GiB per Family for attachment
storage, 30 days for successfully processed raw audio, 7 days for export
archives, and 365 days for audit events. Override with
`MIVERALTA_ATTACHMENT_USER_BUDGET_BYTES`,
`MIVERALTA_ATTACHMENT_FAMILY_BUDGET_BYTES`,
`MIVERALTA_RAW_AUDIO_RETENTION_DAYS`,
`MIVERALTA_PRIVACY_EXPORT_RETENTION_DAYS`, and
`MIVERALTA_AUDIT_RETENTION_DAYS`. Audio from failed processing remains until
the owner resolves or deletes it.

The worker claims `capture.process` jobs; the scheduler recovers expired leases and exhausted
jobs. The built-in processor records intake as `needs_review`; AI interpretation is added in
MIV-08. To inspect failed jobs (only IDs, types, safe codes, and timing) or queue a new version:

```bash
docker compose exec assistant-worker python -m scripts.capture_jobs dead --limit 25
docker compose exec assistant-worker python -m scripts.capture_jobs reprocess \
  --family-id FAMILY_UUID --member-id OWNER_UUID --capture-id CAPTURE_UUID \
  --idempotency-key REQUEST_UUID --version intake-v2
```

### Local command rules

Set `ASSISTANT_LOCAL_RULES_ENABLED=true` on the production worker (or
`MIVERALTA_LOCAL_RULES_ENABLED=true` for local Compose). Keep AI and embeddings
disabled: the worker rejects enabling either alongside local rules. No provider
credentials are required. Try `Создай задачу: Купить молоко` or
`Remind me tomorrow at 09:00: Buy milk`; confirm the proposed action in chat.
Links, audio, and unsupported commands are saved without being interpreted.
Clearing the flag restores save-only processing without invalidating existing
confirmations; keep the current image so it can still read private-task snapshots.

### Assistant AI worker

Stop the old API, worker, and scheduler before migration `0006`: an old API
can otherwise accept a capture after the one-time backfill and leave it
without a conversation message. Keep capture writers stopped until the
migration succeeds; then start the new API, worker, and scheduler. Mount the
existing attachment volume read-only in the worker. The OpenAI adapter is
off by default; intake continues to return `needs_review` with no provider
calls. To opt in, set `ASSISTANT_AI_ENABLED=true`, `ASSISTANT_OPENAI_API_KEY`,
`ASSISTANT_OPENAI_EXTRACTION_MODEL` (Responses API with Structured Outputs),
and `ASSISTANT_OPENAI_TRANSCRIPTION_MODEL` (audio transcriptions with JSON
output) in the shared stack's secret configuration. Local Compose uses the
same names with the `MIVERALTA_` prefix instead of `ASSISTANT_`. Inject the
OpenAI key only into the worker, never into the API, Android, or admin Web UI.

MIV-10 also requires migration `0007` before switching to the new image.
Older API images cannot display confirmation rows. For this upgrade, keep
the worker stopped until the new API has replaced all old instances and
passed readiness; only then start the new worker and scheduler.
Before a downgrade, stop
Assistant services and back up the database: reverting `0007` removes
confirmation history and does not undo completed shares.

MIV-11 adds migration `0008` on top of MIV-10's `0007`; it adds search
indexes and does not alter MIV-10 confirmation or action execution behavior.
Run the migration with the new image before starting the new API, worker, and
scheduler. Do not enable embeddings as part of the rollout. Lexical search
works without an external provider.

Semantic search is opt-in and off by default. To enable it in the shared
stack, set `ASSISTANT_EMBEDDINGS_ENABLED=true` and
`ASSISTANT_OPENAI_EMBEDDING_MODEL=text-embedding-3-small`. The worker also
needs `ASSISTANT_OPENAI_API_KEY` to index capture text; the API needs the
separately scoped `ASSISTANT_OPENAI_EMBEDDING_API_KEY` to embed search
queries. The API-scoped key is not passed to the worker or other services.
For local Compose use `MIVERALTA_EMBEDDINGS_ENABLED`,
`MIVERALTA_OPENAI_EMBEDDING_MODEL`, `MIVERALTA_OPENAI_API_KEY` for the
worker, and `MIVERALTA_OPENAI_EMBEDDING_API_KEY` for the API.

When enabled, the worker sends eligible capture text, transcript, and URL
content to OpenAI for indexing; the API sends search query text to OpenAI.
The embedding path does not send raw audio. Review OpenAI's privacy terms and
obtain authorization before enabling this for family data. The worker
automatically indexes eligible existing captures that lack a current vector
and re-indexes content changed since indexing. Visibility changes invalidate
the old vector; member-scoped filtering still applies to both indexing and
search. Disabling embeddings disables semantic retrieval but leaves vectors
stored in PostgreSQL.

Enabling the adapter allows private text, audio, and bounded earlier turns to
be sent to OpenAI. Enable only after reviewing provider privacy requirements
and obtaining authorization for the data being processed. Do not enable it on
existing private captures as part of a smoke test. New captures use the
configured worker; old `needs_review` captures are not reprocessed automatically.

The reprocessing command requires the current owner to be an active member. It does not
change the original capture or replace earlier interpretations.

`MIVERALTA_PROBE_TOKEN` must be unset (or blank) in production; the API refuses to start in production when it is set.

## Identity secrets (MIV-04)

Set these in the VPS `.env` **before** rolling out an image with MIV-04; otherwise the API refuses to start:

| Variable | Value |
| --- | --- |
| `ASSISTANT_SECRET_KEY` | `openssl rand -base64 48`. Keys every token and code hash and encrypts Google refresh tokens; changing it signs out every device and admin session and requires Google accounts to reconnect. |
| `ASSISTANT_ADMIN_USERNAME` | Administrator login (default `admin`). |
| `ASSISTANT_ADMIN_BOOTSTRAP_PASSWORD` | 12+ characters. Creates the administrator on first start only; it never overwrites an existing password, so it can be removed afterwards. |

The admin Web UI is served by the API at `https://assistant.miveralta.ru/admin/` (`/` redirects there).

**Forgotten admin password.** On the VPS, in `web-folders`, put the new password into `ASSISTANT_ADMIN_BOOTSTRAP_PASSWORD` in `.env`, then run:

```bash
docker compose run --rm --no-deps assistant-api python -m scripts.reset_admin_password
```

It sets that password, re-enables the administrator, signs out all admin sessions, and records an audit event.

## Google Calendar integration (MIV-21)

To enable Google connections, set all three variables in the VPS `.env` and
register the exact redirect URI in the Google OAuth client. The client secret
is passed only to `assistant-api`; refresh tokens are encrypted with
`ASSISTANT_SECRET_KEY`.

| Variable | Value |
| --- | --- |
| `ASSISTANT_GOOGLE_OAUTH_CLIENT_ID` | OAuth 2.0 Web application client ID. |
| `ASSISTANT_GOOGLE_OAUTH_CLIENT_SECRET` | OAuth 2.0 Web application client secret. |
| `ASSISTANT_GOOGLE_OAUTH_REDIRECT_URI` | `https://assistant.miveralta.ru/api/v1/integrations/google/callback` |

Leave all three unset to keep Google connections unavailable. The OAuth flow
uses the native app callback `miveralta://google-oauth` only for a short-lived,
single-use completion code; provider tokens remain server-side.

The Admin Web integration status changes to `disconnected` when OAuth is
configured but no family member has linked a Google account. It changes to
`connected` when a family connection is active.

## Movie Catalog integration (MIV-20)

The Movies workflow needs a TMDB API key and a service credential for the
Movie Catalog. Set these optional values in the VPS `.env`; they are passed
only to `assistant-api`. The Movie Catalog base URL is its HTTPS origin; the
Assistant appends `/api/integrations/miveralta/v1`.

| Variable | Value |
| --- | --- |
| `ASSISTANT_TMDB_API_KEY` | TMDB API key used for title search and details. |
| `ASSISTANT_MOVIES_BASE_URL` | HTTPS base URL for the Movie Catalog service. |
| `ASSISTANT_MOVIES_TOKEN` | Dedicated Movie Catalog service token. |

Leave them unset when the integrations are unavailable; the app reports the
workflow as unavailable rather than claiming that a movie was added.

## Family Kitchen integration

Set both optional values in the VPS `.env`; Compose passes them only to
`assistant-api`.

| Variable | Value |
| --- | --- |
| `ASSISTANT_FAMILY_KITCHEN_BASE_URL` | HTTPS base URL for the Family Kitchen service. |
| `ASSISTANT_FAMILY_KITCHEN_TOKEN` | Assistant service token issued by Family Kitchen. |

Movies and Kitchen show as `connected` in Admin Web when their full
configuration is present. This reports configuration, not a live health check
of the partner service. After changing `.env`, recreate the API so it reads the
new values:

```bash
docker compose up -d --no-deps --force-recreate assistant-api
```

## Android release signing

- Keystore: PKCS12, alias `miveralta-assistant`, RSA 4096, valid until 2054.
  Owner copy lives outside the repo in `~/.config/miveralta-assistant/` (`release.p12` + `release.password`).
  **Back both up offline** — losing them makes app updates impossible.
- Certificate SHA-256: `77:C2:01:2C:85:44:95:E4:87:A6:7B:B6:B4:6B:30:A9:D9:DC:52:64:7D:1E:2C:9B:CA:78:A8:6C:F9:9D:BF:26`
- GitHub secrets: `ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`.
- A successful `main` push builds a signed APK artifact, then bundles it into the
  backend image. The login page links to the unauthenticated download at
  `/admin/miveralta-assistant.apk` and displays a QR code for the same URL.
  The same image serves `/admin/android-release.json` with the signed APK's
  `version_code` and `version_name`. The Android release checks it at startup
  and offers a browser download for a newer version; installation is manual.
  Production promotion follows successful staging on `main`.
