#!/usr/bin/env python3
"""Run the published image in a disposable, isolated Compose project."""

from __future__ import annotations

import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER_TARGET_OVERRIDES = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH")
IMAGE_PATTERN = re.compile(
    r"^ghcr\.io/[a-z0-9][a-z0-9_.-]*/miveralta-assistant-backend@sha256:[a-f0-9]{64}$"
)
OVERRIDE_TEMPLATE = """services:
  db:
    ports: !reset []
  migrate:
    image: {image}
    pull_policy: always
    environment: &staging-env
      MIVERALTA_ENVIRONMENT: staging
      MIVERALTA_SECRET_KEY: {secret_key}
      MIVERALTA_PROBE_TOKEN: ""
      MIVERALTA_ADMIN_BOOTSTRAP_PASSWORD: local-admin-password
      MIVERALTA_AI_ENABLED: "false"
      MIVERALTA_EMBEDDINGS_ENABLED: "false"
      MIVERALTA_OPENAI_API_KEY: ""
      MIVERALTA_OPENAI_EMBEDDING_API_KEY: ""
      MIVERALTA_OPENAI_EXTRACTION_MODEL: ""
      MIVERALTA_OPENAI_TRANSCRIPTION_MODEL: ""
      MIVERALTA_OPENAI_EMBEDDING_MODEL: ""
  api:
    image: {image}
    pull_policy: always
    ports: !override
      - target: 8000
        host_ip: 127.0.0.1
    environment:
      <<: *staging-env
  worker:
    image: {image}
    pull_policy: always
    environment:
      <<: *staging-env
  scheduler:
    image: {image}
    pull_policy: always
    environment:
      <<: *staging-env
"""


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def staging_project_name(run_id: str, attempt: str) -> str:
    if not run_id and not attempt:
        return f"miv-stage-local-{os.getpid()}-{secrets.token_hex(6)}"
    if not run_id.isdigit() or not attempt.isdigit():
        raise ValueError("GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT must both be numeric when set.")
    return f"miv-stage-{run_id}-{attempt}"


def find_compose_command() -> list[str]:
    if shutil.which("docker"):
        try:
            plugin = subprocess.run(
                ["docker", "compose", "version"],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            plugin = None
        if plugin is not None and plugin.returncode == 0:
            return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    raise RuntimeError("Docker Compose v2 is required (docker compose or docker-compose).")


def local_docker_environment() -> dict[str, str]:
    env = os.environ.copy()
    for key in DOCKER_TARGET_OVERRIDES:
        env.pop(key, None)
    try:
        context = subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise RuntimeError("Staging cannot verify a local Docker daemon.") from error
    if context.returncode != 0:
        raise RuntimeError("Staging cannot verify a local Docker daemon.")
    endpoint = context.stdout.strip()
    if not endpoint.startswith(("unix://", "npipe://")):
        raise RuntimeError("Staging requires a local Docker daemon endpoint.")
    env["DOCKER_HOST"] = endpoint
    return env


def compose_command(project: str, compose_cli: list[str]) -> list[str]:
    return [
        *compose_cli,
        "--env-file",
        "/dev/null",
        "--project-name",
        project,
        "-f",
        str(ROOT / "deploy/compose.local.yml"),
        "-f",
        "-",
    ]


def wait_for_http(url: str, timeout: int = 240) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if 200 <= response.status < 400:
                    return True
        except (OSError, urllib.error.URLError):
            time.sleep(3)
    return False


def wait_for_compose_health(
    compose: Callable[..., subprocess.CompletedProcess[str]],
    env: dict[str, str],
    service: str,
    timeout: int = 240,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        container_id = compose("ps", "-q", service).stdout.strip()
        if container_id:
            health = subprocess.run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                    container_id,
                ],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            if health.returncode == 0 and health.stdout.strip() == "healthy":
                return True
        time.sleep(3)
    return False


def verify_android_download(base_url: str) -> None:
    url = f"{base_url}/admin/miveralta-assistant.apk"
    try:
        # Compose binds this staging API port to the local loopback interface.
        with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310
            apk = response.read()
    except (OSError, urllib.error.URLError) as error:
        raise RuntimeError(f"Staging Android APK download failed: {error}") from error

    try:
        with zipfile.ZipFile(io.BytesIO(apk)) as archive:
            if "AndroidManifest.xml" not in archive.namelist():
                raise RuntimeError("Staging Android APK is missing AndroidManifest.xml.")
            if not archive.read("AndroidManifest.xml"):
                raise RuntimeError("Staging Android APK has an empty AndroidManifest.xml.")
    except zipfile.BadZipFile as error:
        raise RuntimeError("Staging Android APK is not a valid ZIP archive.") from error

    metadata_url = f"{base_url}/admin/android-release.json"
    try:
        with urllib.request.urlopen(metadata_url, timeout=10) as response:  # noqa: S310
            release = json.load(response)
    except (OSError, ValueError) as error:
        raise RuntimeError("Staging Android release metadata is unavailable or invalid.") from error
    if (
        not isinstance(release, dict)
        or type(release.get("version_code")) is not int
        or not 0 < release["version_code"] <= 2_147_483_647
        or not isinstance(release.get("version_name"), str)
        or not release["version_name"].strip()
        or len(release["version_name"]) > 80
    ):
        raise RuntimeError("Staging Android release metadata is invalid.")


def main() -> int:
    if len(sys.argv) != 2:
        return fail("Usage: staging.py ghcr.io/<owner>/miveralta-assistant-backend@sha256:<digest>")

    image = sys.argv[1]
    if not IMAGE_PATTERN.fullmatch(image):
        return fail("Staging requires an immutable Assistant image digest.")

    try:
        project = staging_project_name(
            os.environ.get("GITHUB_RUN_ID", ""),
            os.environ.get("GITHUB_RUN_ATTEMPT", ""),
        )
        compose_cli = find_compose_command()
        docker_env = local_docker_environment()
    except (RuntimeError, ValueError) as error:
        return fail(str(error))
    secret_key = secrets.token_urlsafe(48)
    override = OVERRIDE_TEMPLATE.format(image=image, secret_key=secret_key)
    env = {key: value for key, value in docker_env.items() if not key.startswith("MIVERALTA_")}
    env.update(
        {
            "MIVERALTA_ENVIRONMENT": "staging",
            "MIVERALTA_SECRET_KEY": secret_key,
            "MIVERALTA_PROBE_TOKEN": "",
            "MIVERALTA_ADMIN_BOOTSTRAP_PASSWORD": "local-admin-password",
            "MIVERALTA_AI_ENABLED": "false",
            "MIVERALTA_EMBEDDINGS_ENABLED": "false",
            "MIVERALTA_OPENAI_API_KEY": "",
            "MIVERALTA_OPENAI_EMBEDDING_API_KEY": "",
            "MIVERALTA_OPENAI_EXTRACTION_MODEL": "",
            "MIVERALTA_OPENAI_TRANSCRIPTION_MODEL": "",
            "MIVERALTA_OPENAI_EMBEDDING_MODEL": "",
        }
    )

    def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*compose_command(project, compose_cli), *args],
            cwd=ROOT,
            env=env,
            input=override,
            text=True,
            capture_output=True,
            check=check,
        )

    successful = False
    try:
        compose("config", "--quiet")
        compose("pull", "migrate", "api", "worker", "scheduler")
        compose("up", "--detach", "db")
        if not wait_for_compose_health(compose, env, "db"):
            raise RuntimeError("Staging database health check failed.")
        compose("run", "--rm", "--no-deps", "migrate")
        compose("up", "--detach", "--no-deps", "api", "worker", "scheduler")

        published_port = compose("port", "api", "8000").stdout.strip().rsplit(":", 1)[-1]
        if not published_port.isdigit():
            raise RuntimeError("Could not determine the isolated staging API port.")
        base_url = f"http://127.0.0.1:{published_port}"
        if not wait_for_http(f"{base_url}/health/ready"):
            raise RuntimeError("Staging API readiness check failed.")
        if not wait_for_http(f"{base_url}/admin/"):
            raise RuntimeError("Staging admin page check failed.")
        verify_android_download(base_url)

        for service in ("worker", "scheduler"):
            if not wait_for_compose_health(compose, env, service):
                raise RuntimeError(f"Staging {service} health check failed.")

        print(f"Staging verified image {image}.")
        successful = True
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"Staging failed: {error}", file=sys.stderr)
    finally:
        cleanup = compose("down", "--volumes", "--remove-orphans", check=False)
        if cleanup.returncode != 0:
            print("Staging cleanup failed for its isolated Compose project.", file=sys.stderr)
            successful = False

    return 0 if successful else 1


if __name__ == "__main__":
    raise SystemExit(main())
