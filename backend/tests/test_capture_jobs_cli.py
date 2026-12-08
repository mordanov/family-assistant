import builtins
import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest


def test_health_command_avoids_loading_application_dependencies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    original_import = builtins.__import__

    def reject_application_imports(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> Any:
        if name == "httpx" or name.startswith(("sqlalchemy", "app.")):
            raise AssertionError(f"health command imported {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", reject_application_imports)
    script = Path(__file__).parents[1] / "scripts" / "capture_jobs.py"
    spec = importlib.util.spec_from_file_location("capture_jobs_cli", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    heartbeat = tmp_path / "jobs.heartbeat"
    heartbeat.touch()
    monkeypatch.setattr(module, "HEARTBEAT", heartbeat)
    monkeypatch.setattr(sys, "argv", ["capture_jobs", "health"])
    with pytest.raises(SystemExit) as exc_info:
        module.main()

    assert exc_info.value.code == 0
