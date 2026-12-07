"""The shell that launches SARSim need not inherit the installer's PATH."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("custom_env", [False, True])
def test_installed_launcher_does_not_require_uv_on_path(tmp_path: Path, custom_env: bool) -> None:
    checkout = tmp_path / "SARSim checkout"
    checkout.mkdir()
    script = checkout / "run.sh"
    shutil.copy2(Path(__file__).resolve().parents[1] / "run.sh", script)
    tool_dir = tmp_path / "path"
    tool_dir.mkdir()
    dirname = shutil.which("dirname")
    assert dirname
    (tool_dir / "dirname").symlink_to(dirname)
    env = {**os.environ, "PATH": str(tool_dir)}
    env.pop("UV_PROJECT_ENVIRONMENT", None)
    location = "custom env" if custom_env else ".venv"
    if custom_env:
        env["UV_PROJECT_ENVIRONMENT"] = location
    launcher = checkout / location / "bin" / "sarsim"
    launcher.parent.mkdir(parents=True)
    launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    launcher.chmod(0o755)

    run = subprocess.run([script, "--port", "9000"], cwd=tmp_path, env=env,
                         capture_output=True, text=True, check=True)
    assert run.stdout.splitlines() == ["--port", "9000"]
