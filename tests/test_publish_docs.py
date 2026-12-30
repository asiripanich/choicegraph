"""What scripts/publish_docs.py leaves on the docs site: which version its address opens, and what is kept once."""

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
    kept = "stable" if "--stable" in publish else publish[0]
    assert (pages / kept / "index.html").read_text() == "new"


def test_the_versions_that_have_the_app_in_a_tab_say_so(tmp_path):
    site, pages = tmp_path / "site", tmp_path / "pages"
    (site / "in-your-browser").mkdir(parents=True)
    (site / "in-your-browser" / "tab.json").write_text("{}")
    (pages / "0.3.1").mkdir(parents=True)

    subprocess.run([sys.executable, SCRIPT, site, pages, "dev"], check=True)

    versions = json.loads((pages / "versions.json").read_text())
    assert {v["name"]: v.get("app", False) for v in versions} == {"dev": True, "0.3.1": False}


@pytest.mark.parametrize(
    ("with_app", "goes_to"),
    [(["dev", "stable"], "dev"), (["stable", "0.4.0"], "stable"), ([], None)],
)
def test_the_short_address_opens_the_app_of_a_version_that_has_it(tmp_path, with_app, goes_to):
    site, pages = tmp_path / "site", tmp_path / "pages"
    site.mkdir()
    for name in {"stable", "0.4.0", *with_app} - {"dev"}:
        (pages / name).mkdir(parents=True)
    for folder in [site if name == "dev" else pages / name for name in with_app]:
        (folder / "in-your-browser").mkdir(parents=True, exist_ok=True)
        (folder / "in-your-browser" / "tab.json").write_text("{}")

    subprocess.run([sys.executable, SCRIPT, site, pages, "dev"], check=True)

    short = pages / "app" / "index.html"
    if goes_to is None:
        assert not short.exists()
    else:
        url = f"../{goes_to}/in-your-browser/index.html"
        assert f'location.replace("{url}" + location.search + location.hash)' in short.read_text()
        assert f'content="0; url={url}"' in short.read_text()


def _publish(tmp_path, name, *flags):
    site = tmp_path / f"site-{name}"
    for path, text in {"index.html": name, "a/page.html": name, "_images/x.png": name, ".doctrees/x": name}.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    subprocess.run([sys.executable, SCRIPT, site, tmp_path / "pages", name, *flags], check=True)
    return tmp_path / "pages"


def test_the_latest_release_is_kept_once_in_stable(tmp_path):
    pages = _publish(tmp_path, "0.1.0", "--stable")

    assert (pages / "stable" / "_images" / "x.png").read_text() == "0.1.0"
    assert (
        'location.replace("../../stable/a/page.html" + location.search + location.hash)'
        in (pages / "0.1.0" / "a" / "page.html").read_text()
    )
    assert not (pages / "0.1.0" / "_images").exists()

    _publish(tmp_path, "0.2.0", "--stable")

    assert (pages / "stable" / "a" / "page.html").read_text() == "0.2.0"
    assert (pages / "0.1.0" / "a" / "page.html").read_text() == "0.1.0"  # it has its files again
    assert (pages / "0.1.0" / "_images" / "x.png").read_text() == "0.1.0"
    assert not (pages / "0.2.0" / "_images").exists()
    assert not list(pages.rglob(".doctrees"))


def test_a_site_published_before_is_made_smaller(tmp_path):
    pages = tmp_path / "pages"
    for folder in ("stable", "0.1.0", "0.0.9"):
        (pages / folder / ".doctrees").mkdir(parents=True)
        (pages / folder / ".doctrees" / "x").write_text("cache")
        (pages / folder / "index.html").write_text("0.0.9" if folder == "0.0.9" else "0.1.0")

    _publish(tmp_path, "dev")

    assert not list(pages.rglob(".doctrees"))
    assert "../stable/index.html" in (pages / "0.1.0" / "index.html").read_text()
    assert (pages / "0.0.9" / "index.html").read_text() == "0.0.9"
