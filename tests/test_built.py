"""Which commit the code is, where it is not a release (choicegraph/built.py)."""

import subprocess

from choicegraph import __version__, built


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
    assert built.commit(tmp_path) == head

    built.commit.cache_clear()
    git("tag", f"v{__version__}")
    assert built.commit(tmp_path) is None


def test_without_a_checkout_there_is_no_commit(tmp_path):
    assert built.commit(tmp_path) is None
