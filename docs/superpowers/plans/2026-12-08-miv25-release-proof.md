# MIV-25 Release and Restoration Proof Plan

> **For agentic workers:** Execute this plan task-by-task with `superpowers:executing-plans`. Keep the rehearsals isolated and never use production data or credentials.

**Goal:** Prove that the merged Family Assistant release can be signed, installed, recovered from backups, and safely rolled back without touching production.

**Architecture:** Reuse the current CI and deployment scripts, adding a disposable backup/restore rehearsal and failure-path tests around the deployment remote script. Build the owner-signed APK locally and keep it outside public GitHub distribution; publish only evidence and operational instructions.

**Tech Stack:** Python 3.13, Poetry, PostgreSQL/pgvector, Docker Compose v2, GitHub Actions, Gradle 8.4, JDK 17, Android SDK 34.

---

## Verified constraints and decisions

- Base is merged `main` commit `19564244` (PR #14).
- The MIV-25 ticket requires signed private APK distribution, integration status, rollout/rollback rehearsal, resource/latency checks, runbooks, database/files/config backup and restore, staging smoke, and backend/Android release validation.
- Main run `48049577364` passed disposable staging with image digest `sha256:f8523ed199faf2e6bb970f293ab1616cd7e54b0dfd89c12a95f37dacee0a2697`.
- The prior signed APK is `versionCode=20`, `versionName=0.1.20`; its certificate matches the documented SHA-256 fingerprint. The local keystore exists.
- `family-assistant` is public, GitHub Actions artifacts are not an acceptable private distribution channel, and Android Developer Console authentication is unavailable. Build the signed APK locally as `0.1.21`; do not upload it or its signing material.
- Local Docker cannot pull the private GHCR package because the available GitHub token lacks `read:packages`. Do not widen token scopes. Use the successful main staging run as image-staging evidence and use synthetic local resources for rehearsals.
- Do not deploy, migrate, back up, restore, inspect, or modify production data or configuration. Local disposable Compose projects use only synthetic data and are removed after verification.

## Files and responsibilities

- Create `deploy/scripts/backup_restore_rehearsal.py`: create isolated local PostgreSQL, attachment-volume, and dummy-config data; back up, restore, verify, and clean up its uniquely named resources.
- Create `deploy/tests/test_backup_restore_rehearsal.py`: verify local-Docker safety, backup commands, restore checks, and cleanup behavior without accessing a daemon.
- Extend `deploy/tests/test_deployment_contract.py`: exercise migration-failure rollback and non-compatible post-migration halt through stubbed `docker`, `curl`, and `sleep` commands.
- Create `deploy/runbooks/miv25-release-proof.md`: record repeatable private APK, backup/restore, rollback, staging, integration, and recovery procedures.
- Update `deploy/README.md`: link the release-proof runbook and state the actual backup/delivery boundaries.
- Create `docs/superpowers/reports/2026-12-08-miv25-release-evidence.md`: record commands, pass/fail evidence, resource/latency measurements, and which provider checks were fixtures versus live.
- Keep the generated signed APK under ignored Android build output; never commit the APK, signing key, password, or backup archives.

## Task 1: Define the rehearsal contract and tests

**Files:** `deploy/scripts/backup_restore_rehearsal.py`, `deploy/tests/test_backup_restore_rehearsal.py`

- [x] **Step 1:** Define a no-argument CLI that returns nonzero unless it verifies `DATABASE_RESTORE`, `ATTACHMENT_RESTORE`, `CONFIG_RESTORE`, and `LOCAL_DOCKER_ONLY`; successful stdout contains only those result labels and no fixture contents.
- [x] **Step 2:** Write unit tests that reject a remote Docker endpoint and assert restore mismatches fail; mock command execution and use synthetic fixture strings only.
- [x] **Step 3:** Run `python3 deploy/tests/test_backup_restore_rehearsal.py -v`; it failed because the rehearsal implementation was missing.

## Task 2: Implement isolated backup and restoration

**Files:** `deploy/scripts/backup_restore_rehearsal.py`, `deploy/tests/test_backup_restore_rehearsal.py`

- [x] **Step 1:** Implement the CLI using a unique project identifier, verified local Docker endpoint, and synthetic database row, attachment bytes, and dummy config value.
- [x] **Step 2:** Dump the test database to a temporary custom-format archive; restore it into a separate database and compare the probe row. Tar the isolated attachment volume and restore it into a new volume; compare a SHA-256 digest. Archive and restore the dummy config with mode `0600`; never read application or production secrets.
- [x] **Step 3:** Put cleanup in `finally`; remove only resources named by this run's unique identifier and return failure if cleanup fails.
- [x] **Step 4:** Run `python3 deploy/tests/test_backup_restore_rehearsal.py -v`; all seven tests passed.
- [x] **Step 5:** Run `python3 deploy/scripts/backup_restore_rehearsal.py`; all four result labels reported `PASS`, with no containers or volumes left behind.

## Task 3: Rehearse production-script failure paths without production

**Files:** `deploy/tests/test_deployment_contract.py`

- [x] **Step 1:** Add a test harness that runs `production-remote.sh` in a temporary directory with fake Compose, Docker, curl, and sleep executables; the fake Compose config returns an immutable previous image digest.
- [x] **Step 2:** Simulate migration failure with rollback compatibility enabled; assert the old digest is restored and verified.
- [x] **Step 3:** Simulate a post-migration health failure with compatibility disabled; assert the script stops Assistant services, reports operator recovery, and never starts the prior image.
- [x] **Step 4:** Run `python3 deploy/tests/test_deployment_contract.py -v`; all 15 tests passed without contacting Docker, SSH, or public endpoints.

## Task 4: Build and verify the private signed APK locally

**Files:** `android/app/build/outputs/apk/release/app-release.apk` (generated, not committed)

- [ ] **Step 1 [BLOCKED]:** A phone AVD needs at least 7.3 GiB free for its data partition; after installing the Android 34 image, only 3.7 GiB remained. The image and unusable AVD were removed to restore disk space. No existing AVD was wiped.
- [x] **Step 2:** Build version 21 with the local PKCS12 keystore and the documented production base URL. The password was supplied through the process environment only.
- [x] **Step 3:** `aapt dump badging` verified package `ru.miveralta.assistant`, version code `21`, version name `0.1.21`; `apksigner` confirmed the documented certificate fingerprint for v20 and v21.
- [x] **Step 4:** Installed the retained v20 APK and upgraded to v21 with `adb install -r` on the existing Android TV AVD; verified `versionCode=21`, then removed the test package. No production enrollment occurred. This is install/upgrade evidence, not phone-layout acceptance.
- [x] **Step 5:** Kept the signed APK local. No public release or artifact upload was created; Play distribution remains unavailable pending Developer Console authorization and an approved private channel.

## Task 5: Run release, staging, resource, and integration checks

**Files:** `docs/superpowers/reports/2026-12-08-miv25-release-evidence.md`

- [x] **Step 1:** Reconfirmed main workflow `48049577364` completed successfully for base commit `19564244`; recorded its immutable digest.
- [x] **Step 2:** Ran the backup/restore rehearsal and deployment failure-path tests from Tasks 2–3.
- [x] **Step 3:** Recorded backend and Android test results; provider calls remained disabled and are marked fixture-backed rather than live.
- [x] **Step 4:** Measured readiness/admin latency and API/worker/scheduler resource use in isolated local staging built from source. Local GHCR authentication remains unavailable, so exact-digest evidence comes from the successful main workflow.
- [x] **Step 5:** Recorded commands, results, and authentication/device limitations in the evidence report.

## Task 6: Publish operational instructions and final verification

**Files:** `deploy/runbooks/miv25-release-proof.md`, `deploy/README.md`, `docs/superpowers/reports/2026-12-08-miv25-release-evidence.md`

- [x] **Step 1:** Document local backup/restore commands, protected handling for real credentials, restore verification, rollback decision gates, private APK handling, and recovery escalation.
- [x] **Step 2:** Link the runbook from `deploy/README.md`; explicitly state that production backup health and online private APK distribution were not changed or claimed verified.
- [x] **Step 3:** Run backend lint/format/mypy/pytest/Alembic parity, admin Web typecheck/tests/build, Android tests/debug/release build, and both deployment test modules.
- [x] **Step 4:** Run `git diff --check`, inspect generated artifacts for accidental inclusion, and verify only this MIV-25 worktree is staged.
- [x] **Step 5:** Commit, push, and open one MIV-25 PR. Do not merge or deploy without the user's direction.

## Execution checkpoints

- **Task 1 — Done:** Defined the rehearsal CLI contract and wrote safety/restore tests. **Verified:** the initial run failed because the script was absent; the final rehearsal test module reports seven passing tests. **Remaining:** execute the implementation.
- **Task 2 — Done:** Added local endpoint pinning, synthetic DB/files/config backup and restore, and exact-resource cleanup. **Verified:** `python3 deploy/scripts/backup_restore_rehearsal.py` prints all four `PASS` labels; no rehearsal containers or volumes remain. **Remaining:** exercise deployment rollback.
- **Task 3 — Done:** Added stubbed migration-failure rollback and non-compatible post-migration halt tests. **Verified:** `python3 deploy/tests/test_deployment_contract.py -q` reports 15 passing tests. **Remaining:** build and verify the release APK.
- **Task 4 — Done with limits:** Built and certificate-checked signed v21, then installed v20 and upgraded to v21 on the existing TV AVD. **Verified:** `adb` reported `versionCode=21`; the test APK was removed. **Remaining:** phone AVD and phone-layout acceptance are blocked by host disk capacity; private online distribution is blocked by unavailable authorization.
- **Task 5 — Done with limits:** Recorded exact main-run staging, local source-image latency/resource measurements, and provider status. **Verified:** run `48049577364` succeeded; local `/health/ready` and `/admin/` returned 200 and worker/scheduler were healthy. **Remaining:** no exact-digest local pull or sibling production-route probe was available.
- **Task 6 — Done:** Added the runbook, evidence report, README link, and data-flow context update; full repository checks passed. **Verified:** backend 376 tests, admin Web 22 tests, Android debug/release builds, deployment/backup suites, final `git diff --check`, APK ignore status, zero remaining rehearsal Docker resources, and clean pushed branch. A direct safety review also verified cleanup keeps the pinned local Docker endpoint and Docker client processes receive only a minimal environment. PR [#15](https://github.com/mordanov/family-assistant/pull/15) is open; no production change was made.
