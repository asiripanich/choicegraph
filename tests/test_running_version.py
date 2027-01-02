"""Which commit the code is, where it is not a release (choicegraph/running_version.py)."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from choicegraph import __version__, running_version


def test_a_checkout_is_its_commit_until_its_version_is_tagged_there(tmp_path):
    def git(*args):
        who = (
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
        )
        return subprocess.run(
            ["git", "-C", tmp_path, *who, *args], capture_output=True, encoding="utf-8", check=True
        ).stdout

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "one")
    head = git("rev-parse", "HEAD").strip()
    assert running_version.commit(tmp_path) == head

    running_version.commit.cache_clear()
    git("tag", f"v{__version__}")
    assert running_version.commit(tmp_path) is None


@pytest.mark.parametrize(
    ("installed", "commit"),
    [
        ({"dir_info": {"editable": True}}, None),  # no git to ask
        ({"vcs_info": {"commit_id": "abc"}}, "abc"),
        ({"vcs_info": {"commit_id": "abc", "requested_revision": "main"}}, "abc"),
        ({"vcs_info": {"commit_id": "abc", "requested_revision": f"v{__version__}"}}, None),  # the release
    ],
)
def test_without_a_checkout_the_install_says_the_commit(tmp_path, monkeypatch, installed, commit):
    said = SimpleNamespace(read_text=lambda name: json.dumps(installed) if name == "direct_url.json" else None)
    monkeypatch.setattr(running_version, "distribution", lambda name: said)
    running_version.commit.cache_clear()
    assert running_version.commit(tmp_path) == commit
    running_version.commit.cache_clear()
