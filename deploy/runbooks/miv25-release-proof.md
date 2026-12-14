# MIV-25 Release and Recovery Runbook

## Safety boundary

The rehearsals in this runbook used disposable local resources and synthetic data.
They did not access or modify production data, configuration, or services. The
production backup procedure below is operational guidance, not a verified
production backup. Run it only in an approved maintenance window and store all
archives outside the repository in an approved encrypted location.

## Signed Android APK

Build with Gradle 8.4 and JDK 17. This repository does not include a Gradle
wrapper. Use the owner-held PKCS12 keystore outside the checkout; never enable
shell tracing while supplying the password.

```bash
export JAVA_HOME=/path/to/jdk-17
export ANDROID_HOME=/path/to/android-sdk
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export ANDROID_KEYSTORE_FILE="$HOME/.config/miveralta-assistant/release.p12"
export ANDROID_KEYSTORE_PASSWORD="$(cat "$HOME/.config/miveralta-assistant/release.password")"
export VERSION_CODE=21 VERSION_NAME=0.1.21
gradle -p android :app:assembleRelease
```

Verify package `ru.miveralta.assistant`, version code/name, and the published
certificate fingerprint before transfer:

```bash
"$ANDROID_HOME/build-tools/34.0.0/aapt" dump badging \
  android/app/build/outputs/apk/release/app-release.apk
"$ANDROID_HOME/build-tools/34.0.0/apksigner" verify --print-certs \
  android/app/build/outputs/apk/release/app-release.apk
```

For install/upgrade testing, use a dedicated test emulator or device with no
family account enrolled: install a previously released signed APK, then run
`adb install -r` with the newly signed APK and verify the installed version.
Do not enroll against production for this test. The MIV-25 install/upgrade
check used the existing Android TV AVD because the host lacked disk space for
a phone AVD; this does not verify phone-layout journeys.

A push to `main` builds a signed APK after CI succeeds. Its Bash build step adds
100 to `GITHUB_RUN_NUMBER` for both `VERSION_CODE` and the final component of
`VERSION_NAME`, keeping it above the previously tested version code 21. It
verifies the APK signature and retains the APK as a GitHub Actions artifact for
90 days. The backend image build downloads that artifact and bundles it at
`/admin/miveralta-assistant.apk`; the Admin Web login page shows a download link
and QR code for that same-origin URL. Anyone who can reach the login page can
download the APK without signing in. This is direct APK distribution, not a
Google Play release.

## Synthetic backup/restore rehearsal

From the repository root, run:

```bash
python3 deploy/scripts/backup_restore_rehearsal.py
```

The script refuses Docker target overrides and non-local daemon endpoints. It
creates a unique local PostgreSQL container, named volumes, a synthetic row and
attachment, and a dummy config file. It backs up and restores those fixtures,
checks the database value, attachment SHA-256, and config bytes/mode, then
removes only resources created under that rehearsal identifier. It never reads
application configuration or production data. Successful output contains:
`LOCAL_DOCKER_ONLY=PASS`, `DATABASE_RESTORE=PASS`,
`ATTACHMENT_RESTORE=PASS`, and `CONFIG_RESTORE=PASS`.

## Production backup guidance (not exercised)

Before any real backup, confirm the maintenance window, immutable application
image, Compose project name, exact Docker volume names, and approved off-host
encrypted destination. Stop only the Assistant writers while taking the
cross-store snapshot; do not remove or recreate the database or attachment
volumes.

With `BACKUP_DIR` set to the approved protected destination and from the
`web-folders` Compose directory:

```bash
umask 077
mkdir -p "$BACKUP_DIR"
docker compose exec -T assistant-db \
  pg_dump -U assistant -d assistant -Fc > "$BACKUP_DIR/assistant.dump"
docker run --rm \
  --mount type=volume,source=web-folders_assistant-attachments,target=/data,readonly \
  pgvector/pgvector:pg16 tar -czf - -C /data . \
  > "$BACKUP_DIR/assistant-attachments.tar.gz"
gpg --symmetric --cipher-algo AES256 \
  --output "$BACKUP_DIR/web-folders.env.gpg" .env
sha256sum "$BACKUP_DIR/assistant.dump" \
  "$BACKUP_DIR/assistant-attachments.tar.gz" "$BACKUP_DIR/web-folders.env.gpg"
```

The Compose volume name above assumes project name `web-folders`; verify it
against `docker volume ls` rather than guessing. The encrypted `.env` can
contain secrets for unrelated shared services; protect it accordingly and
never copy it into Git. Prefer an approved versioned secrets manager where one
is available.

## Isolated restore guidance (not exercised against production backups)

Restore only into a new isolated Compose project with new database and
attachment volumes. Keep the API, worker, scheduler, and external provider
credentials disabled until the restored data and configuration have been
reviewed. Restore the database archive into an empty database, restore the
attachment archive into the new attachment volume, and restore configuration
through the approved secret-management process. Verify representative database
rows and attachment hashes before starting the API. Keep worker and scheduler
stopped until live notification delivery and partner calls are explicitly
disabled; never send restored pending jobs or notifications to real users.

Accept the restore only when database and attachment samples match, the API
readiness route succeeds, configuration can be supplied from the protected
store, and no external side effect was emitted. Record the source digest,
backup hashes, migration state, and restore result in a protected incident
record, not in application logs.

## Staging, integrations, and rollback

- The main workflow `48049577364` passed disposable staging for the exact
  published image digest. Staging checks database migration, API readiness,
  `/admin/`, and worker/scheduler health.
- The local MIV-25 source-image smoke also checked `/health/ready` and
  `/admin/`, measured response latency, and sampled container resources. These
  local measurements are not production capacity guarantees.
- Staging leaves optional providers unconfigured. Movie Catalog requires its
  TMDB key, service URL, and service token; Google Calendar requires OAuth
  client ID/secret/redirect URI; AI processing and embeddings require their
  provider settings; push delivery requires Firebase configuration. The MIV-25
  rehearsals made no live provider calls. Distinguish fixture-backed tests
  from live integration checks in release evidence.
- Production promotion now follows successful staging on pushes to `main`;
  a separate manual workflow dispatch remains available for recovery.
  Keep `rollback_schema_compatible` false unless
  the release migration has been reviewed and backward compatibility is
  explicitly confirmed. When compatibility is false, a post-migration failure
  intentionally halts for operator recovery instead of restoring an
  incompatible image.
- Local MIV-25 rehearsal tests stub Docker, curl, and sleep. They verify the
  compatible rollback and incompatible-migration halt without contacting the
  VPS or public routes. Sibling production routes were not probed.

For evidence and known limitations, see
[`../../docs/superpowers/reports/2026-12-08-miv25-release-evidence.md`](../../docs/superpowers/reports/2026-12-08-miv25-release-evidence.md).
