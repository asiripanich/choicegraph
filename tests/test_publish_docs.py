"""Which version of the docs the site's address opens (see scripts/publish_docs.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "publish_docs.py"


@pytest.mark.parametrize(
    ("before", "publish", "opens"),
    [
        ([], ["dev"], "dev"),
        (["dev", "stable", "0.4.0"], ["dev"], "dev"),
        (["dev", "stable", "0.4.0"], ["0.10.0", "--stable"], "dev"),
        (["dev", "stable", "0.10.0"], ["1.0.0", "--stable"], "stable"),
        (["dev", "stable", "0.10.0", "1.0.0"], ["dev"], "stable"),
    ],
)
def test_the_site_opens_dev_until_1_0(tmp_path, before, publish, opens):
    site, pages = tmp_path / "site", tmp_path / "pages"
    for folder in (site, *(pages / name for name in before)):
        folder.mkdir(parents=True)
    pages.mkdir(exist_ok=True)
    (site / "index.html").write_text("new")

    subprocess.run([sys.executable, SCRIPT, site, pages, *publish], check=True)

    assert f'url={opens}/"' in (pages / "index.html").read_text()
    names = [v["name"] for v in json.loads((pages / "versions.json").read_text())]
    assert names[0] == opens
    assert set(names) == {*before, publish[0], *(["stable"] if "--stable" in publish else [])}
    assert (pages / publish[0] / "index.html").read_text() == "new"
