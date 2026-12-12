"""AGENTS.md's generated blocks match the code (see scripts/update_agents_md.py)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_agents_md_is_current():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "update_agents_md.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
