import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows redirected stream code page")
@pytest.mark.parametrize("platform", ["twitter", "reddit"])
def test_single_platform_help_is_utf8_when_redirected(platform):
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / f"run_{platform}_simulation.py"), "--help"],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHON_DOTENV_DISABLED": "true"},
        check=True,
        timeout=30,
    )
    output = result.stdout.decode("utf-8")
    assert f"OASIS {platform.title()} simulation" in output
    assert "--config" in output
