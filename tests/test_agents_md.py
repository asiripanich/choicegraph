"""AGENTS.md's generated blocks match the code, and the classes it names exist (see scripts/update_agents_md.py)."""

import importlib.util
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update_agents_md.py"


def test_agents_md_is_current():
    out = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_a_class_name_the_code_does_not_have_is_named_with_its_line():
    spec = importlib.util.spec_from_file_location("update_agents_md", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    text = "`World.load`, `World._rows` and `Save.state` exist\n`World.in_slice` and `Gone.away` do not; README.md is a file"
    assert script.unknown_names(text) == [
        "AGENTS.md line 2 names World.in_slice, which choicegraph/ does not have (class World has no in_slice)",
        "AGENTS.md line 2 names Gone.away, which choicegraph/ does not have (no class Gone)",
    ]
