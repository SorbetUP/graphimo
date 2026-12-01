from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LUAU = shutil.which("luau") or next(
    (candidate for candidate in (Path("/opt/homebrew/bin/luau"), Path("/usr/local/bin/luau")) if candidate.exists()),
    None,
)


@pytest.mark.skipif(LUAU is None, reason="Luau CLI is required for interaction tests")
def test_run_completion_tracks_target_and_reactive_descendants() -> None:
    result = subprocess.run(
        [str(LUAU), "tests/test_run_refresh.luau"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RUN_REFRESH_OK" in result.stdout
