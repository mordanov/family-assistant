# MIV-25 Release Evidence

**Date:** 2026-12-08
**Base:** `main` / `19564244ba5622d705bc5e29fe69337340a62a56`

## Release and staging

- Main workflow [48049577364](https://github.com/mordanov/family-assistant/actions/runs/48049577364) completed successfully for the base commit and staged immutable image `ghcr.io/mordanov/miveralta-assistant-backend@sha256:f8523ed199faf2e6bb970f293ab1616cd7e54b0dfd89c12a95f37dacee0a2697`.
- A separate local source image was built as `miv25-local-backend:19564244` (`sha256:bdb3ef83f5d15bb58df9776605d45c4de34702bf3035b69cd852c7ed3afa16e5`). Disposable local Compose staging migrated its isolated database, returned HTTP 200 from `/health/ready` and `/admin/`, and reported healthy worker and scheduler.
- Thirty sequential local requests per route produced these results:

  | Route | Min | Median | p95 |
  | --- | ---: | ---: | ---: |
  | `/health/ready` | 2.04 ms | 2.42 ms | 3.05 ms |
  | `/admin/` | 1.55 ms | 1.69 ms | 2.03 ms |

- One `docker stats --no-stream` sample after those requests: database 36.37 MiB / 0.12% CPU; API 89.94 MiB / 17.27% CPU; worker 71.22 MiB / 0.31% CPU; scheduler 71.11 MiB / 0.00% CPU. These are local synthetic smoke measurements, not load-test or production-capacity results.
- Both disposable Compose projects and all rehearsal volumes were removed. The local exact-digest GHCR pull could not run because the available GitHub token lacks `read:packages`; no token scopes were changed. The successful main workflow is the exact-digest staging evidence.

## Backup, restore, and rollback

- `python3 deploy/scripts/backup_restore_rehearsal.py` reported `LOCAL_DOCKER_ONLY=PASS`, `DATABASE_RESTORE=PASS`, `ATTACHMENT_RESTORE=PASS`, and `CONFIG_RESTORE=PASS`. The restored database probe, attachment digest, and dummy config bytes/mode matched. Cleanup left no `miv25-restore-*` containers or volumes.
- Seven backup/restore tests passed, including remote-target rejection, exact resource cleanup, streamed attachment archives, restore mismatch errors, and explicit Docker diagnostics.
- Fifteen deployment-contract tests passed. Stubbed `production-remote.sh` restored the old digest after a compatible migration failure and stopped Assistant services for operator recovery after an incompatible post-migration health failure. The tests made no SSH, Docker daemon, VPS, or public-route calls.
- No production database, attachment, or configuration backup was taken or restored. Production backup health remains unverified.

## Android release

- Locally built `android/app/build/outputs/apk/release/app-release.apk` with `versionCode=21`, `versionName=0.1.21`, package `ru.miveralta.assistant`, and the documented release certificate. The signature matches the previous signed v20 APK.
- Installed the retained v20 APK and upgraded to v21 on the existing Android TV AVD without wiping its data; verified the installed version and removed the test package afterward. This verifies package install/upgrade, not phone-layout behavior.
- Android unit tests and debug build passed. The v21 APK remains in ignored local build output; it was not uploaded or publicly released.
- A new phone AVD could not start because its system image left insufficient host disk for the required data partition. The newly installed image and unusable AVD were removed to restore disk space. No existing AVD was wiped.
- Online private distribution is not established: this repository is public and Android Developer Console authentication was unavailable. The signed APK is local-only until an approved private distribution channel is available.
- No ADR was created because no durable distribution architecture was selected; the private channel decision remains unresolved rather than accepted.

## Provider and route coverage

- No live provider credentials were supplied to the local staging environment. AI/embeddings were disabled, and no OpenAI, TMDB/Movie Catalog, Google Calendar, or Firebase calls were made. Provider behavior is covered by fixture/mock tests, not live integration checks.
- API readiness and `/admin/` were checked locally. Sibling production routes were not probed, and production was not changed.

## Repository checks

- Backend: Ruff check/format, mypy (138 source files), all 376 pytest tests, and Alembic parity passed.
- Admin Web: typecheck, all 22 tests, and production build passed.
- Android: `testDebugUnitTest`, `assembleDebug`, and signed `assembleRelease` succeeded using Gradle 8.4/JDK 17.
- Deployment: all 15 deployment-contract tests and all 7 backup/restore tests passed.
