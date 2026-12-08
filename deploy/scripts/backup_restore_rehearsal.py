#!/usr/bin/env python3
"""Verify database, attachment, and config backup/restore using local synthetic data."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

DOCKER_TARGET_OVERRIDES = (
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH",
)
DOCKER_CLIENT_ENV_KEYS = (
    "PATH",
    "HOME",
    "DOCKER_CONFIG",
    "XDG_CONFIG_HOME",
    "XDG_RUNTIME_DIR",
    "TMPDIR",
    "TMP",
    "TEMP",
    "LANG",
    "LC_ALL",
)
DATABASE_IMAGE = "pgvector/pgvector:pg16"
DATABASE_USER = "assistant"
DATABASE_NAME = "assistant"
DATABASE_PROBE = "synthetic-backup-restore-probe"
ATTACHMENT_PROBE = b"synthetic-attachment-backup-restore-probe"
CONFIG_PROBE = b"REHEARSAL_FIXTURE=synthetic-value\n"
ROOT = Path(__file__).resolve().parents[2]
CommandRunner = Callable[
    ..., subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]
]


def docker_executable(env: dict[str, str]) -> str:
    executable = shutil.which("docker", path=env.get("PATH"))
    if executable is None:
        raise RuntimeError("Backup rehearsal requires the Docker CLI.")
    return executable


def local_docker_environment() -> dict[str, str]:
    if any(os.environ.get(key) for key in DOCKER_TARGET_OVERRIDES):
        raise RuntimeError(
            "Backup rehearsal refuses a remote Docker target or override."
        )
    env = {key: os.environ[key] for key in DOCKER_CLIENT_ENV_KEYS if key in os.environ}

    try:
        context = subprocess.run(
            [
                docker_executable(env),
                "context",
                "inspect",
                "--format",
                "{{.Endpoints.docker.Host}}",
            ],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise RuntimeError(
            "Backup rehearsal cannot verify the local Docker daemon."
        ) from error
    if context.returncode != 0:
        raise RuntimeError("Backup rehearsal cannot verify the local Docker daemon.")
    endpoint = context.stdout.strip()
    if not endpoint.startswith(("unix://", "npipe://")):
        raise RuntimeError("Backup rehearsal requires a local Docker daemon endpoint.")
    env["DOCKER_HOST"] = endpoint
    return env


def verify_restored_content(*, expected: str, actual: str, label: str) -> None:
    if actual != expected:
        raise RuntimeError(f"{label} restore verification failed.")


def cleanup_resources(
    project: str,
    *,
    container_created: bool,
    created_volumes: Sequence[str],
    env: dict[str, str],
    runner: CommandRunner = subprocess.run,
) -> None:
    if not re.fullmatch(r"miv25-restore-\d+-[a-f0-9]{12}", project):
        raise RuntimeError(
            "Refusing to clean up resources without a valid rehearsal identifier."
        )
    if any(not volume.startswith(f"{project}-") for volume in created_volumes):
        raise RuntimeError(
            "Refusing to clean up a volume outside the rehearsal project."
        )

    commands: list[list[str]] = []
    docker = docker_executable(env)
    if container_created:
        commands.append([docker, "rm", "--force", f"{project}-db"])
    if created_volumes:
        commands.append([docker, "volume", "rm", *created_volumes])
    failures: list[str] = []
    for command in commands:
        result = runner(command, env=env, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            failures.append(" ".join(command[1:]))
    if failures:
        raise RuntimeError(
            f"Could not clean up rehearsal resources: {', '.join(failures)}"
        )


def _docker(
    env: dict[str, str],
    *args: str,
    input: bytes | None = None,
    text: bool = True,
    check: bool = True,
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            [docker_executable(env), *args],
            cwd=ROOT,
            env=env,
            input=input,
            text=text,
            capture_output=True,
            check=check,
        )
    except subprocess.CalledProcessError as error:
        details = error.stderr
        if isinstance(details, bytes):
            details = details.decode(errors="replace")
        diagnostic = details.strip() if details else "no diagnostic output"
        raise RuntimeError(f"Docker rehearsal command failed: {diagnostic}") from error


def _wait_for_database(env: dict[str, str], container: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        result = _docker(
            env,
            "exec",
            container,
            "pg_isready",
            "-U",
            DATABASE_USER,
            "-d",
            DATABASE_NAME,
            check=False,
        )
        if result.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError("Disposable rehearsal database did not become ready.")


def _verify_database_restore(
    env: dict[str, str], container: str, archive: Path
) -> None:
    _docker(
        env,
        "exec",
        container,
        "psql",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        DATABASE_USER,
        "-d",
        DATABASE_NAME,
        "-c",
        "CREATE TABLE miv25_probe (value text NOT NULL); "
        "INSERT INTO miv25_probe VALUES ('synthetic-backup-restore-probe');",
    )
    dump = _docker(
        env,
        "exec",
        container,
        "pg_dump",
        "-U",
        DATABASE_USER,
        "-d",
        DATABASE_NAME,
        "--format=custom",
        text=False,
    )
    if not isinstance(dump.stdout, bytes):
        raise TypeError("Database backup did not produce a binary archive.")
    archive.write_bytes(dump.stdout)
    _docker(
        env, "exec", container, "createdb", "-U", DATABASE_USER, "assistant_restore"
    )
    _docker(
        env,
        "exec",
        "-i",
        container,
        "pg_restore",
        "-U",
        DATABASE_USER,
        "-d",
        "assistant_restore",
        "--no-owner",
        input=archive.read_bytes(),
        text=False,
    )
    restored = _docker(
        env,
        "exec",
        container,
        "psql",
        "-At",
        "-U",
        DATABASE_USER,
        "-d",
        "assistant_restore",
        "-c",
        "SELECT value FROM miv25_probe",
    )
    verify_restored_content(
        expected=DATABASE_PROBE,
        actual=str(restored.stdout).strip(),
        label="database",
    )


def _docker_volume_file(
    env: dict[str, str], volume: str, operation: str, archive_dir: Path
) -> str:
    mount = f"type=volume,source={volume},target=/data"
    if operation == "seed":
        _docker(
            env,
            "run",
            "--rm",
            "--mount",
            mount,
            DATABASE_IMAGE,
            "sh",
            "-c",
            "printf '%s' 'synthetic-attachment-backup-restore-probe' > /data/probe.bin",
        )
        return ""
    if operation == "backup":
        result = _docker(
            env,
            "run",
            "--rm",
            "--mount",
            mount + ",readonly",
            DATABASE_IMAGE,
            "tar",
            "-cf",
            "-",
            "-C",
            "/data",
            ".",
            text=False,
        )
        if not isinstance(result.stdout, bytes):
            raise RuntimeError("Attachment backup did not produce a binary archive.")
        (archive_dir / "attachments.tar").write_bytes(result.stdout)
        return ""
    if operation == "restore":
        _docker(
            env,
            "run",
            "--rm",
            "-i",
            "--mount",
            mount,
            DATABASE_IMAGE,
            "tar",
            "-xf",
            "-",
            "-C",
            "/data",
            input=(archive_dir / "attachments.tar").read_bytes(),
            text=False,
        )
        return ""
    result = _docker(
        env,
        "run",
        "--rm",
        "--mount",
        mount + ",readonly",
        DATABASE_IMAGE,
        "sha256sum",
        "/data/probe.bin",
    )
    return str(result.stdout).split()[0]


def _verify_config_restore(directory: Path) -> None:
    source = directory / "source-config.env"
    backup = directory / "config.tar"
    restored = directory / "restored-config.env"
    source.write_bytes(CONFIG_PROBE)
    source.chmod(0o600)
    with tarfile.open(backup, "w") as archive:
        archive.add(source, arcname="config.env")
    with tarfile.open(backup, "r") as archive:
        member = archive.getmember("config.env")
        if not member.isfile():
            raise RuntimeError("Config backup entry is not a regular file.")
        file = archive.extractfile(member)
        if file is None:
            raise RuntimeError("Config backup entry could not be read.")
        restored.write_bytes(file.read())
        restored.chmod(member.mode & 0o777)
    if (
        restored.read_bytes() != CONFIG_PROBE
        or restored.stat().st_mode & 0o777 != 0o600
    ):
        raise RuntimeError("Config restore verification failed.")


def rehearse(env: dict[str, str]) -> list[str]:
    project = f"miv25-restore-{os.getpid()}-{secrets.token_hex(6)}"
    container = f"{project}-db"
    db_volume = f"{project}-db-data"
    attachments = f"{project}-attachments"
    attachments_restore = f"{project}-attachments-restore"
    database_password = secrets.token_urlsafe(32)
    created_volumes: list[str] = []
    container_created = False

    try:
        for volume in (db_volume, attachments, attachments_restore):
            _docker(env, "volume", "create", volume)
            created_volumes.append(volume)
        _docker(
            env,
            "run",
            "--detach",
            "--name",
            container,
            "--mount",
            f"type=volume,source={db_volume},target=/var/lib/postgresql/data",
            "--env",
            f"POSTGRES_USER={DATABASE_USER}",
            "--env",
            f"POSTGRES_PASSWORD={database_password}",
            "--env",
            f"POSTGRES_DB={DATABASE_NAME}",
            DATABASE_IMAGE,
        )
        container_created = True
        _wait_for_database(env, container)

        with tempfile.TemporaryDirectory(prefix=f"{project}-") as temporary:
            directory = Path(temporary)
            _verify_database_restore(env, container, directory / "database.dump")
            _docker_volume_file(env, attachments, "seed", directory)
            _docker_volume_file(env, attachments, "backup", directory)
            _docker_volume_file(env, attachments_restore, "restore", directory)
            expected_digest = hashlib.sha256(ATTACHMENT_PROBE).hexdigest()
            actual_digest = _docker_volume_file(
                env, attachments_restore, "verify", directory
            )
            verify_restored_content(
                expected=expected_digest,
                actual=actual_digest,
                label="attachment",
            )
            _verify_config_restore(directory)
    finally:
        cleanup_resources(
            project,
            container_created=container_created,
            created_volumes=created_volumes,
            env=env,
        )
    return [
        "LOCAL_DOCKER_ONLY=PASS",
        "DATABASE_RESTORE=PASS",
        "ATTACHMENT_RESTORE=PASS",
        "CONFIG_RESTORE=PASS",
    ]


def main() -> int:
    if len(sys.argv) != 1:
        print(
            "Usage: python3 deploy/scripts/backup_restore_rehearsal.py", file=sys.stderr
        )
        return 2
    try:
        results = rehearse(local_docker_environment())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Backup/restore rehearsal failed: {error}", file=sys.stderr)
        return 1
    print("\n".join(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
