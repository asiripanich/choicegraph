"""What scripts/preview_link.py leaves in a pull request's description."""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "preview_link.py"


def test_the_links_are_added_once_and_then_brought_up_to_date(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "scenarios.html").write_text("page")
    files = [
        {"filename": "docs/scenarios.md", "status": "modified"},
        {"filename": "docs/gone.md", "status": "removed"},
        {"filename": "docs/whats-new/next-part.md", "status": "added"},  # has no page of its own
    ]
    (tmp_path / "files.json").write_text(json.dumps(files))

    body = "What it does."
    for commit in ("1111111aaa", "2222222bbb"):
        (tmp_path / "pull.json").write_text(json.dumps({"body": body}))
        command = [sys.executable, SCRIPT, tmp_path / "pull.json", tmp_path / "files.json", site]
        done = subprocess.run(
            [*command, "https://pr-1.x.pages.dev/", commit], check=True, capture_output=True, encoding="utf-8"
        )
        body = json.loads(done.stdout)["body"]

    assert body.startswith("What it does.\n\n<!-- preview -->")
    assert body.count("**Preview**") == 1
    assert "2222222" in body and "1111111" not in body
    assert "Changed pages: [scenarios](https://pr-1.x.pages.dev/scenarios.html)\n" in body
