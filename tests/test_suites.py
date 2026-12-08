"""Runs each JARVIS check script as its own pytest test.

The check_*.py scripts print one line per check (✅ pass / ❌ fail).
A suite passes only if it exits cleanly and prints zero ❌ lines.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SUITES = sorted(p.stem for p in (ROOT / "tests").glob("check_*.py")
                if p.stem != "check_live_server")


def _voice_libs_installed():
    try:
        import pyaudio, torch  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.parametrize("suite", SUITES)
def test_suite(suite, isolated_env):
    if suite == "check_voice_v40" and not _voice_libs_installed():
        pytest.skip("voice extras not installed (pip install '.[voice]' torch)")
    r = subprocess.run([sys.executable, "-m", f"tests.{suite}"], cwd=ROOT,
                       env=isolated_env, capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    failures = [l for l in out.splitlines() if "❌" in l]
    passes = out.count("✅")
    assert r.returncode == 0, f"{suite} crashed:\n{out[-2000:]}"
    assert not failures, f"{suite} failed checks:\n" + "\n".join(failures)
    assert passes > 0, f"{suite} ran no checks"


@pytest.mark.skipif(os.getenv("JARVIS_LIVE") != "1",
                    reason="needs JARVIS running; set JARVIS_LIVE=1")
def test_live_server():
    r = subprocess.run([sys.executable, "-m", "tests.check_live_server"], cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    assert "❌" not in r.stdout, r.stdout
