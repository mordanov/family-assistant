import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/build-deploy.yml"
STAGING_SPEC = importlib.util.spec_from_file_location(
    "staging", ROOT / "deploy/scripts/staging.py"
)
assert STAGING_SPEC is not None and STAGING_SPEC.loader is not None
staging = importlib.util.module_from_spec(STAGING_SPEC)
STAGING_SPEC.loader.exec_module(staging)
IMAGE_REFERENCE = (
    "ghcr.io/acme/miveralta-assistant-backend@sha256:"
    + "a" * 64
)


class DeploymentContractTests(unittest.TestCase):
    def read_contract_file(self, relative_path: str) -> str:
        path = ROOT / relative_path
        self.assertTrue(path.is_file(), f"Required deployment file is missing: {relative_path}")
        return path.read_text()

    def test_publication_is_main_only_and_waits_for_checks(self) -> None:
        workflow = WORKFLOW.read_text()
        self.assertRegex(workflow, r"push:\s*\n\s+branches:\s*\[main\]")
        self.assertIn("pull_request:", workflow)
        self.assertRegex(
            workflow,
            r"publish-backend:[\s\S]*?needs:\s*\[tests, android-release\]",
        )
        self.assertRegex(workflow, r"github\.ref == 'refs/heads/main'")

    def test_backend_ci_checks_migration_parity(self) -> None:
        workflow = self.read_contract_file(".github/workflows/tests.yml")
        self.assertIn("poetry run alembic check", workflow)

    def test_main_builds_signed_android_artifact_before_bundling_it(self) -> None:
        workflow = WORKFLOW.read_text()
        self.assertRegex(
            workflow,
            r"android-release:[\s\S]*?if: github\.event_name == 'push' "
            r"&& github\.ref == 'refs/heads/main'",
        )
        self.assertIn("needs: [tests, android-release]", workflow)
        self.assertIn("ANDROID_KEYSTORE_B64", workflow)
        self.assertNotIn("github.run_number + 100", workflow)
        self.assertIn("version_code=$((GITHUB_RUN_NUMBER + 100))", workflow)
        self.assertIn('export VERSION_CODE="$version_code"', workflow)
        self.assertIn('export VERSION_NAME="0.1.$version_code"', workflow)
        self.assertIn("name: miveralta-release-apk-${{ github.run_id }}", workflow)
        self.assertIn("admin-web/public/miveralta-assistant.apk", workflow)
        self.assertIn("VITE_ANDROID_APP_DOWNLOAD_PATH=/admin/miveralta-assistant.apk", workflow)

        dockerfile = self.read_contract_file("backend/Dockerfile")
        self.assertIn("ARG VITE_ANDROID_APP_DOWNLOAD_PATH", dockerfile)

    def test_staging_uses_the_published_digest_and_cleans_only_its_project(self) -> None:
        staging = self.read_contract_file("deploy/scripts/staging.py")
        for required in (
            "image = sys.argv[1]",
            "miv-stage-",
            "--project-name",
            '"--no-deps", "migrate"',
            'wait_for_compose_health(compose, env, "db")',
            "/health/ready",
            "/admin/",
            '"worker", "scheduler"',
            "--volumes",
            "--env-file",
            "/dev/null",
            'MIVERALTA_OPENAI_API_KEY": ""',
        ):
            with self.subTest(required=required):
                self.assertIn(required, staging)
        self.assertEqual(staging.count('compose("run", "--rm", "--no-deps", "migrate")'), 1)
        self.assertRegex(staging, r"finally:[\s\S]*?down[\s\S]*?--volumes")

    def test_staging_rejects_a_mutable_tag_before_starting_compose(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "deploy/scripts/staging.py"),
                "ghcr.io/acme/miveralta-assistant-backend:latest",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("immutable Assistant image digest", result.stderr)

    def test_staging_supports_standalone_compose_v2_when_plugin_is_unavailable(self) -> None:
        self.assertTrue(hasattr(staging, "find_compose_command"))

        def which(command: str) -> str | None:
            return {
                "docker": "/usr/local/bin/docker",
                "docker-compose": "/usr/local/bin/docker-compose",
            }.get(command)

        with (
            patch.object(staging.shutil, "which", side_effect=which),
            patch.object(
                staging.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["docker", "compose", "version"], 1
                ),
            ),
        ):
            self.assertEqual(staging.find_compose_command(), ["docker-compose"])

    def test_local_staging_runs_without_github_run_ids_and_cleans_its_project(self) -> None:
        commands: list[list[str]] = []
        compose_environments: list[dict[str, str]] = []

        def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            if command == ["docker", "compose", "version"]:
                return subprocess.CompletedProcess(
                    command, 1, stdout="", stderr="plugin unavailable"
                )
            if command[:3] == ["docker", "context", "inspect"]:
                return subprocess.CompletedProcess(
                    command, 0, stdout="unix:///tmp/local-docker.sock\n", stderr=""
                )
            commands.append(command)
            environment = kwargs.get("env")
            assert isinstance(environment, dict)
            compose_environments.append(environment)
            stdout = "127.0.0.1:49152\n" if command[-3] == "port" else ""
            return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

        def which(command: str) -> str | None:
            return {
                "docker": "/usr/local/bin/docker",
                "docker-compose": "/usr/local/bin/docker-compose",
            }.get(command)

        with (
            patch.object(staging.shutil, "which", side_effect=which),
            patch.object(staging.subprocess, "run", side_effect=run),
            patch.object(staging, "wait_for_compose_health", return_value=True),
            patch.object(staging, "wait_for_http", return_value=True),
            patch.object(
                staging.urllib.request,
                "urlopen",
                side_effect=[
                    io.BytesIO(self._make_apk_archive()),
                    io.BytesIO(b'{"version_code": 124, "version_name": "0.1.124"}'),
                ],
            ) as download_apk,
            patch.object(staging.sys, "argv", ["staging.py", IMAGE_REFERENCE]),
            patch.dict(
                staging.os.environ,
                {
                    "GITHUB_RUN_ID": "",
                    "GITHUB_RUN_ATTEMPT": "",
                    "DOCKER_HOST": "tcp://remote.example:2376",
                    "DOCKER_CONTEXT": "remote",
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(staging.main(), 0)

        self.assertEqual(
            download_apk.call_args_list,
            [
                call("http://127.0.0.1:49152/admin/miveralta-assistant.apk", timeout=10),
                call("http://127.0.0.1:49152/admin/android-release.json", timeout=10),
            ],
        )
        project_names = [
            command[command.index("--project-name") + 1]
            for command in commands
        ]
        self.assertTrue(all(command[0] == "docker-compose" for command in commands))
        self.assertTrue(project_names)
        self.assertTrue(all(name.startswith("miv-stage-local-") for name in project_names))
        self.assertEqual(len(set(project_names)), 1)
        self.assertEqual(commands[-1][-3:], ["down", "--volumes", "--remove-orphans"])
        self.assertTrue(compose_environments)
        self.assertTrue(
            all(
                environment.get("DOCKER_HOST") == "unix:///tmp/local-docker.sock"
                and "DOCKER_CONTEXT" not in environment
                for environment in compose_environments
            )
        )

    @staticmethod
    def _make_apk_archive(include_manifest: bool = True) -> bytes:
        apk = io.BytesIO()
        with zipfile.ZipFile(apk, "w") as archive:
            if include_manifest:
                archive.writestr("AndroidManifest.xml", b"manifest")
            else:
                archive.writestr("classes.dex", b"dex")
        return apk.getvalue()

    def test_local_staging_rejects_invalid_android_downloads(self) -> None:
        def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            if command == ["docker", "compose", "version"]:
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="")
            if command[:3] == ["docker", "context", "inspect"]:
                return subprocess.CompletedProcess(
                    command, 0, stdout="unix:///tmp/local-docker.sock\n", stderr=""
                )
            stdout = "127.0.0.1:49152\n" if command[-3] == "port" else ""
            return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

        def which(command: str) -> str | None:
            return {
                "docker": "/usr/local/bin/docker",
                "docker-compose": "/usr/local/bin/docker-compose",
            }.get(command)

        with (
            patch.object(staging.shutil, "which", side_effect=which),
            patch.object(staging.subprocess, "run", side_effect=run),
            patch.object(staging, "wait_for_compose_health", return_value=True),
            patch.object(staging, "wait_for_http", return_value=True),
            patch.object(
                staging.urllib.request,
                "urlopen",
                side_effect=[
                    io.BytesIO(b"not an APK"),
                    io.BytesIO(self._make_apk_archive(include_manifest=False)),
                ],
            ),
            patch.object(staging.sys, "argv", ["staging.py", IMAGE_REFERENCE]),
            patch.dict(staging.os.environ, {"DOCKER_HOST": "", "DOCKER_CONTEXT": ""}),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(staging.main(), 1)
            self.assertEqual(staging.main(), 1)

    def test_staging_rejects_apk_without_valid_version_metadata(self) -> None:
        for metadata in (b"<html>Admin login</html>", b'{"version_code": true,"version_name":"1"}'):
            with (
                self.subTest(metadata=metadata),
                patch.object(
                    staging.urllib.request,
                    "urlopen",
                    side_effect=[io.BytesIO(self._make_apk_archive()), io.BytesIO(metadata)],
                ),
                self.assertRaisesRegex(RuntimeError, "Android release metadata"),
            ):
                staging.verify_android_download("http://127.0.0.1:49152")

    def test_local_staging_rejects_a_remote_docker_endpoint_before_compose(self) -> None:
        commands: list[list[str]] = []
        stderr = io.StringIO()

        def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            commands.append(command)
            if command == ["docker", "compose", "version"]:
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="unavailable")
            if command[:3] == ["docker", "context", "inspect"]:
                return subprocess.CompletedProcess(
                    command, 0, stdout="ssh://user@remote.example\n", stderr=""
                )
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        def which(command: str) -> str | None:
            return {
                "docker": "/usr/local/bin/docker",
                "docker-compose": "/usr/local/bin/docker-compose",
            }.get(command)

        with (
            patch.object(staging.shutil, "which", side_effect=which),
            patch.object(staging.subprocess, "run", side_effect=run),
            patch.object(staging.sys, "argv", ["staging.py", IMAGE_REFERENCE]),
            patch.dict(staging.os.environ, {"DOCKER_HOST": "", "DOCKER_CONTEXT": ""}),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            self.assertEqual(staging.main(), 1)

        self.assertIn("local Docker daemon", stderr.getvalue())
        self.assertFalse(any(command[0] == "docker-compose" for command in commands))

    def test_production_uses_pinned_ssh_and_remote_service_allowlist(self) -> None:
        promote = self.read_contract_file("deploy/scripts/promote.sh")
        remote = self.read_contract_file("deploy/scripts/production-remote.sh")
        self.assertIn("StrictHostKeyChecking=yes", promote)
        self.assertIn("UserKnownHostsFile=", promote)
        self.assertIn("ssh-keygen -F", promote)
        self.assertNotIn("ssh-keyscan", promote)
        for service in (
            "assistant-api",
            "assistant-worker",
            "assistant-scheduler",
            "assistant-migrate",
        ):
            with self.subTest(service=service):
                self.assertIn(service, remote)
        self.assertEqual(remote.count("run --rm --no-deps assistant-migrate"), 1)
        self.assertIn("https://assistant.miveralta.ru/health/ready", remote)
        self.assertIn("https://assistant.miveralta.ru/admin/", remote)
        self.assertIn('ASSISTANT_ENVIRONMENT=production', remote)
        self.assertIn('ASSISTANT_PROBE_TOKEN=', remote)
        self.assertIn('restore_previous_image "migration failure"', remote)
        self.assertNotIn('"down"', remote)
        self.assertIn("ROLLBACK_SCHEMA_COMPATIBLE", remote)

    def test_production_promoter_rejects_a_mutable_tag_before_ssh(self) -> None:
        result = subprocess.run(
            [
                "bash",
                str(ROOT / "deploy/scripts/promote.sh"),
                "ghcr.io/acme/miveralta-assistant-backend:latest",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("immutable Assistant image digest", result.stderr)

    def test_main_push_promotes_only_the_digest_that_passed_staging(self) -> None:
        workflow = WORKFLOW.read_text()
        promotion = workflow.split("  promote-production:", 1)[1]
        self.assertIn("needs: [publish-backend, staging]", promotion)
        self.assertIn("github.ref == 'refs/heads/main'", promotion)
        self.assertIn("!cancelled()", promotion)
        self.assertIn(
            "(github.event_name == 'push' && needs.staging.result == 'success')",
            promotion,
        )
        self.assertIn(
            "PUBLISHED_IMAGE_REFERENCE: ${{ needs.publish-backend.outputs.image_reference }}",
            promotion,
        )
        self.assertIn('image_reference="$PUBLISHED_IMAGE_REFERENCE"', promotion)
        self.assertIn(
            "github.event_name == 'workflow_dispatch' && inputs.rollback_schema_compatible",
            promotion,
        )

    def test_manual_promotion_uses_a_successful_main_run_artifact(self) -> None:
        workflow = WORKFLOW.read_text()
        self.assertRegex(workflow, r"workflow_dispatch:")
        self.assertIn("staging_run_id", workflow)
        self.assertIn("needs.publish-backend.outputs.image_reference", workflow)
        self.assertIn("rollback_schema_compatible", workflow)
        self.assertIn("default: false", workflow)
        self.assertIn("environment:\n      name: production", workflow)
        self.assertIn("head_branch", workflow)
        self.assertIn("conclusion", workflow)
        self.assertIn("actions/download-artifact", workflow)
        self.assertIn("overwrite: true", workflow)
        self.assertIn("run-id:", workflow)
        self.assertRegex(workflow, r"ghcr\.io/[^ ]+@sha256:")
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        promotion = workflow.split("  promote-production:", 1)[1]
        self.assertEqual(promotion.count("if: github.event_name == 'workflow_dispatch'"), 2)
        self.assertNotIn("docker/build-push-action", promotion)

    def test_deployment_setup_documents_external_protection_requirements(self) -> None:
        readme = (ROOT / "deploy/README.md").read_text()
        for required in (
            "production",
            "required reviewers",
            "PRODUCTION_WEB_FOLDERS_DIR",
            "PRODUCTION_SSH_KNOWN_HOSTS",
            "staging_run_id",
            "digest",
        ):
            with self.subTest(required=required):
                self.assertIn(required.lower(), readme.lower())

    def test_google_oauth_credentials_are_scoped_to_the_api_service(self) -> None:
        compose = self.read_contract_file("deploy/web-folders/compose.snippet.yaml")
        api_env = compose.split("  assistant-api:", 1)[1].split("  assistant-worker:", 1)[0]
        worker_env = compose.split("  assistant-worker:", 1)[1].split("  assistant-scheduler:", 1)[0]
        for setting in (
            "MIVERALTA_GOOGLE_OAUTH_CLIENT_ID: ${ASSISTANT_GOOGLE_OAUTH_CLIENT_ID:-}",
            "MIVERALTA_GOOGLE_OAUTH_CLIENT_SECRET: ${ASSISTANT_GOOGLE_OAUTH_CLIENT_SECRET:-}",
            "MIVERALTA_GOOGLE_OAUTH_REDIRECT_URI: ${ASSISTANT_GOOGLE_OAUTH_REDIRECT_URI:-}",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, api_env)
                self.assertNotIn(setting.split(":", 1)[0], worker_env)

    def test_movie_partner_credentials_are_scoped_to_the_api_service(self) -> None:
        compose = self.read_contract_file("deploy/web-folders/compose.snippet.yaml")
        api_env = compose.split("  assistant-api:", 1)[1].split("  assistant-worker:", 1)[0]
        worker_env = compose.split("  assistant-worker:", 1)[1].split("  assistant-scheduler:", 1)[0]
        for setting in (
            "MIVERALTA_TMDB_API_KEY: ${ASSISTANT_TMDB_API_KEY:-}",
            "MIVERALTA_MOVIES_BASE_URL: ${ASSISTANT_MOVIES_BASE_URL:-}",
            "MIVERALTA_MOVIES_TOKEN: ${ASSISTANT_MOVIES_TOKEN:-}",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, api_env)
                self.assertNotIn(setting.split(":", 1)[0], worker_env)

    def test_kitchen_credentials_are_scoped_to_the_api_service(self) -> None:
        compose = self.read_contract_file("deploy/web-folders/compose.snippet.yaml")
        api_env = compose.split("  assistant-api:", 1)[1].split("  assistant-worker:", 1)[0]
        worker_env = compose.split("  assistant-worker:", 1)[1].split("  assistant-scheduler:", 1)[0]
        for setting in (
            "MIVERALTA_FAMILY_KITCHEN_BASE_URL: ${ASSISTANT_FAMILY_KITCHEN_BASE_URL:-}",
            "MIVERALTA_FAMILY_KITCHEN_TOKEN: ${ASSISTANT_FAMILY_KITCHEN_TOKEN:-}",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, api_env)
                self.assertNotIn(setting.split(":", 1)[0], worker_env)

    def test_worker_and_scheduler_have_memory_headroom(self) -> None:
        compose = self.read_contract_file("deploy/web-folders/compose.snippet.yaml")
        worker = compose.split("  assistant-worker:", 1)[1].split("  assistant-scheduler:", 1)[0]
        scheduler = compose.split("  assistant-scheduler:", 1)[1]
        self.assertIn("mem_limit: 256m", worker)
        self.assertIn("mem_limit: 256m", scheduler)


class ProductionRollbackRehearsalTests(unittest.TestCase):
    previous_image = "ghcr.io/acme/miveralta-assistant-backend@sha256:" + "a" * 64
    candidate_image = "ghcr.io/acme/miveralta-assistant-backend@sha256:" + "b" * 64

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="miv25-rollback-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.web_folders = self.root / "web-folders"
        self.web_folders.mkdir()
        (self.web_folders / "docker-compose.yaml").write_text("services: {}\n")
        (self.web_folders / ".env").write_text(
            f"ASSISTANT_IMAGE={self.previous_image}\nASSISTANT_SECRET_KEY=preserve-me\n"
        )
        self.log_file = self.root / "commands.log"
        self._write_executable(
            "docker",
            f"""#!/usr/bin/env bash
set -eu
if [[ "$1" == "compose" &&
      "${{MIV25_REQUIRE_MEMORY_OVERRIDE:-0}}" == "1" &&
      "$*" == *" config --format json"* ]]; then
  args=("$@")
  compose_files=()
  for ((index = 0; index < ${{#args[@]}} - 1; index++)); do
    if [[ "${{args[$index]}}" == "-f" ]]; then
      compose_files+=("${{args[$((index + 1))]}}")
    fi
  done
  if [[ "${{#compose_files[@]}}" -ne 2 ]]; then
    printf 'MISSING_RESOURCE_OVERRIDE\\n' >> "$MIV25_LOG"
    exit 29
  fi
  if [[ "$(grep -c '^    mem_limit: 256m$' "${{compose_files[1]}}")" -ne 2 ]]; then
    printf 'INVALID_RESOURCE_OVERRIDE\\n' >> "$MIV25_LOG"
    exit 29
  fi
  cat "${{compose_files[1]}}" >> "$MIV25_LOG"
fi
if [[ "$1" == "compose" && "$*" == *" config --format json"* ]]; then
  cat <<'JSON'
{{"services":{{
  "assistant-api":{{"image":"{self.previous_image}"}},
  "assistant-worker":{{"image":"{self.previous_image}"}},
  "assistant-scheduler":{{"image":"{self.previous_image}"}},
  "assistant-migrate":{{"image":"{self.previous_image}"}}
}}}}
JSON
  exit 0
fi
if [[ "$1" == "compose" ]]; then
  printf 'ARGS=%s IMAGE=%s\\n' "$*" "${{ASSISTANT_IMAGE:-unset}}" >> "$MIV25_LOG"
  if [[ "$*" == *" run --rm --no-deps assistant-migrate"* ]]; then
    if [[ "${{MIV25_CONSUME_MIGRATION_STDIN:-0}}" == "1" ]]; then
      cat >/dev/null
    fi
    if [[ "${{MIV25_FAIL_MIGRATION:-0}}" == "1" ]]; then
      exit 23
    fi
  fi
  if [[ "$*" == *" ps -q "* ]]; then
    printf '%s\\n' "stub-container"
  fi
  exit 0
fi
if [[ "$1" == "inspect" ]]; then
  printf '%s\\n' "healthy"
fi
""",
        )
        self._write_executable(
            "curl",
            """#!/usr/bin/env bash
if [[ "${MIV25_FAIL_HTTP:-0}" == "1" ]]; then
  exit 1
fi
exit 0
""",
        )
        self._write_executable("sleep", "#!/usr/bin/env bash\nexit 0\n")

    def _write_executable(self, name: str, content: str) -> None:
        path = self.bin_dir / name
        path.write_text(content)
        path.chmod(0o755)

    def _run(
        self,
        *,
        fail_migration: bool,
        fail_http: bool,
        rollback_compatible: bool,
        stream_script: bool = False,
        consume_migration_stdin: bool = False,
        require_memory_override: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], str]:
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.bin_dir}:{env['PATH']}",
                "MIV25_LOG": str(self.log_file),
                "MIV25_FAIL_MIGRATION": "1" if fail_migration else "0",
                "MIV25_FAIL_HTTP": "1" if fail_http else "0",
                "MIV25_CONSUME_MIGRATION_STDIN": (
                    "1" if consume_migration_stdin else "0"
                ),
                "MIV25_REQUIRE_MEMORY_OVERRIDE": (
                    "1" if require_memory_override else "0"
                ),
            }
        )
        script = ROOT / "deploy/scripts/production-remote.sh"
        command = (
            ["bash", "-s", "--"]
            if stream_script
            else ["bash", str(script)]
        )
        result = subprocess.run(
            command
            + [
                str(self.web_folders),
                self.candidate_image,
                "true" if rollback_compatible else "false",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            input=script.read_text() if stream_script else None,
        )
        return result, self.log_file.read_text()

    def test_migration_failure_restores_previous_image_when_compatible(self) -> None:
        result, log = self._run(
            fail_migration=True,
            fail_http=False,
            rollback_compatible=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Previous Assistant image restored and verified.", result.stderr)
        self.assertTrue(
            any(
                " up -d --no-deps --force-recreate " in line
                and f"IMAGE={self.previous_image}" in line
                for line in log.splitlines()
            ),
            log,
        )
        self.assertIn(
            f"ASSISTANT_IMAGE={self.previous_image}\n",
            (self.web_folders / ".env").read_text(),
        )

    def test_post_migration_health_failure_halts_without_compatible_rollback(self) -> None:
        result, log = self._run(
            fail_migration=False,
            fail_http=True,
            rollback_compatible=False,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("operator recovery is required", result.stderr)
        self.assertIn("stop assistant-api assistant-worker assistant-scheduler", log)
        self.assertNotIn(self.previous_image, log)
        self.assertIn(
            f"ASSISTANT_IMAGE={self.previous_image}\n",
            (self.web_folders / ".env").read_text(),
        )

    def test_migration_cannot_consume_the_remote_script_stdin(self) -> None:
        result, log = self._run(
            fail_migration=False,
            fail_http=False,
            rollback_compatible=True,
            stream_script=True,
            consume_migration_stdin=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Production deployment verified", result.stdout)
        self.assertIn(" up -d --no-deps --force-recreate assistant-api", log)

    def test_successful_promotion_persists_candidate_image_without_changing_other_env(self) -> None:
        result, _ = self._run(
            fail_migration=False,
            fail_http=False,
            rollback_compatible=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        env_content = (self.web_folders / ".env").read_text()
        self.assertIn(f"ASSISTANT_IMAGE={self.candidate_image}\n", env_content)
        self.assertIn("ASSISTANT_SECRET_KEY=preserve-me\n", env_content)
        self.assertNotIn(self.previous_image, env_content)

    def test_promotion_applies_256m_to_worker_and_scheduler(self) -> None:
        result, log = self._run(
            fail_migration=False,
            fail_http=False,
            rollback_compatible=True,
            require_memory_override=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.count("mem_limit: 256m"), 2, log)
        compose_calls = [line for line in log.splitlines() if line.startswith("ARGS=")]
        self.assertTrue(compose_calls)
        self.assertTrue(
            all("-f docker-compose.yaml -f " in line for line in compose_calls),
            compose_calls,
        )
        self.assertFalse(list(self.web_folders.glob(".assistant-resource-override.*")))


if __name__ == "__main__":
    unittest.main()
