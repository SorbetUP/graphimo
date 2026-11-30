"""Run the production Luau code-editor save scenarios directly."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "tests" / "test_code_editor_save.luau"
LUAU = shutil.which("luau") or next(
    (
        str(candidate)
        for candidate in (Path("/opt/homebrew/bin/luau"), Path("/usr/local/bin/luau"))
        if candidate.is_file()
    ),
    None,
)


@pytest.mark.skipif(not LUAU, reason="install the Luau CLI to exercise code-editor save behavior")
def test_code_editor_save_scenarios() -> None:
    result = subprocess.run(
        [LUAU, str(SCENARIO)],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0 and "CODE_EDITOR_SAVE_OK" in result.stdout, (
        f"code editor save scenarios failed:\n{result.stdout}\n{result.stderr}"
    )
