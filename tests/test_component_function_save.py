from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def test_component_function_save_legacy_service_fallback():
    luau = shutil.which("luau")
    if luau is None:
        pytest.skip("Luau CLI is required for the component-save service harness")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [luau, str(root / "tests" / "test_component_function_save.luau")],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert "COMPONENT_FUNCTION_SAVE_OK" in result.stdout
