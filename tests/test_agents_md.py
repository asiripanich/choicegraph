"""AGENTS.md and its developer pages match the code, and it stays short (see scripts/update_agents_md.py)."""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "update_agents_md.py"


def test_agents_md_is_current():
    out = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_a_class_name_the_code_does_not_have_is_named_with_its_line():
    spec = importlib.util.spec_from_file_location("update_agents_md", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    text = "`World.load`, `World._rows`, `Save.state` and README.md exist\n`World.in_slice` and `Gone.away` do not"
    assert script.unknown_names({"AGENTS.md": text}) == [
        "AGENTS.md line 2 names World.in_slice, which choicegraph/ does not have (class World has no in_slice)",
        "AGENTS.md line 2 names Gone.away, which choicegraph/ does not have (no class Gone)",
    ]


def test_agents_md_is_short_and_says_when_to_read_each_page():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(text.split()) <= 2_000, "move what not every change needs to a page in docs/develop/rules/"
    missing = [
        p.name
        for p in (ROOT / "docs" / "develop" / "rules").glob("*.md")
        if p.name != "index.md" and f"| `{p.name}` |" not in text
    ]
    assert not missing, f"add these pages to the table of AGENTS.md: {missing}"
