import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup_restore_rehearsal.py"
SPEC = importlib.util.spec_from_file_location("backup_restore_rehearsal", SCRIPT)


class BackupRestoreRehearsalTests(unittest.TestCase):
    def setUp(self) -> None:
        if SPEC is None or SPEC.loader is None:
            self.fail(f"Could not load rehearsal script at {SCRIPT}")
        self.module = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.module)

    def test_remote_docker_target_is_rejected_before_connecting(self) -> None:
        with (
            patch.dict(
                "os.environ",
                {"DOCKER_HOST": "tcp://remote.example:2376"},
                clear=True,
            ),
            patch.object(self.module.subprocess, "run") as run,
            self.assertRaisesRegex(RuntimeError, "remote Docker target"),
        ):
            self.module.local_docker_environment()
        run.assert_not_called()

    def test_local_docker_socket_is_pinned_for_the_rehearsal(self) -> None:
        with (
            patch.dict(
                "os.environ",
                {
                    "PATH": os.environ["PATH"],
                    "HOME": os.environ["HOME"],
                    "MIVERALTA_SECRET_KEY": "synthetic-secret-not-to-propagate",
                },
                clear=True,
            ),
            patch.object(
                self.module.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["docker", "context", "inspect"],
                    0,
                    stdout="unix:///tmp/local-docker.sock\n",
                    stderr="",
                ),
            ) as run,
        ):
            environment = self.module.local_docker_environment()

        self.assertEqual(environment["DOCKER_HOST"], "unix:///tmp/local-docker.sock")
        self.assertNotIn("DOCKER_CONTEXT", environment)
        self.assertNotIn("MIVERALTA_SECRET_KEY", environment)
        run.assert_called_once()

    def test_restored_content_must_match_the_synthetic_source(self) -> None:
        with self.assertRaisesRegex(
            RuntimeError, "database restore verification failed"
        ):
            self.module.verify_restored_content(
                expected="synthetic-source",
                actual="different-value",
                label="database",
            )

    def test_attachment_archive_uses_streams_not_host_bind_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            commands: list[tuple[tuple[object, ...], dict[str, object]]] = []

            def docker(
                *args: object, **kwargs: object
            ) -> subprocess.CompletedProcess[bytes]:
                commands.append((args, kwargs))
                return subprocess.CompletedProcess(
                    ["docker"], 0, stdout=b"archive-bytes"
                )

            with patch.object(self.module, "_docker", side_effect=docker):
                self.module._docker_volume_file({}, "attachments", "backup", directory)
                archive = directory / "attachments.tar"
                self.assertEqual(archive.read_bytes(), b"archive-bytes")
                self.module._docker_volume_file(
                    {}, "attachments-restore", "restore", directory
                )

            self.assertTrue(all("type=bind" not in repr(args) for args, _ in commands))
            self.assertIn("-i", commands[1][0])
            self.assertEqual(commands[1][1]["input"], b"archive-bytes")

    def test_cleanup_targets_only_resources_with_the_rehearsal_prefix(self) -> None:
        calls: list[list[str]] = []
        endpoint_settings: list[tuple[str | None, bool]] = []

        def runner(command: list[str], **kwargs: object) -> object:
            calls.append(command)
            environment = kwargs.get("env")
            if isinstance(environment, dict):
                endpoint_settings.append(
                    (environment.get("DOCKER_HOST"), "DOCKER_CONTEXT" in environment)
                )
            return subprocess.CompletedProcess(command, 0)

        project = "miv25-restore-123-123abc456def"
        environment = os.environ.copy()
        docker = self.module.docker_executable(environment)
        self.module.cleanup_resources(
            project,
            container_created=True,
            created_volumes=[
                f"{project}-db-data",
                f"{project}-attachments",
                f"{project}-attachments-restore",
            ],
            env=environment,
            runner=runner,
        )

        self.assertEqual(
            calls,
            [
                [docker, "rm", "--force", f"{project}-db"],
                [
                    docker,
                    "volume",
                    "rm",
                    f"{project}-db-data",
                    f"{project}-attachments",
                    f"{project}-attachments-restore",
                ],
            ],
        )
        self.assertEqual(
            endpoint_settings,
            [(environment.get("DOCKER_HOST"), "DOCKER_CONTEXT" in environment)] * 2,
        )

    def test_cleanup_rejects_a_volume_outside_the_rehearsal(self) -> None:
        with (
            patch.object(self.module.subprocess, "run") as run,
            self.assertRaisesRegex(RuntimeError, "outside the rehearsal project"),
        ):
            self.module.cleanup_resources(
                "miv25-restore-123-123abc456def",
                container_created=True,
                created_volumes=["web-folders_assistant-db-data"],
                env={},
                runner=run,
            )
        run.assert_not_called()

    def test_docker_failure_surfaces_diagnostics_without_echoing_arguments(
        self,
    ) -> None:
        failure = subprocess.CalledProcessError(
            125,
            ["docker", "run", "--env", "SYNTHETIC_VALUE"],
            stderr="daemon rejected synthetic container",
        )
        with (
            patch.object(self.module.subprocess, "run", side_effect=failure),
            self.assertRaisesRegex(RuntimeError, "daemon rejected synthetic container"),
        ):
            self.module._docker({}, "run", "--env", "SYNTHETIC_VALUE")


if __name__ == "__main__":
    unittest.main()
