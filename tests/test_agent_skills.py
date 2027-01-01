"""`choicegraph skills install|list`: copies stamped with the version, kept apart from other skills, and the check warning."""

import re

import pytest

import choicegraph
from choicegraph.cli import main as cli
from choicegraph.core import agent_skills as skills
from choicegraph.errors import SpecError
from citydata import copy_city

SOURCE = skills.bundled()["choicegraph-specs"]


def _meta(path):
    return skills._split(path.read_text(encoding="utf-8"))[0]


def test_install_copies_every_bundled_skill_stamped_with_this_version(tmp_path):
    folder = tmp_path / "skills"
    assert cli(["skills", "install", "--dir", str(folder)]) == 0
    installed = folder / "choicegraph-specs"
    assert _meta(installed / "SKILL.md")["metadata"] == {"choicegraph-version": choicegraph.__version__}
    assert _meta(installed / "SKILL.md")["name"] == "choicegraph-specs"
    assert (installed / "reference" / "spec.md").read_bytes() == (SOURCE / "reference" / "spec.md").read_bytes()
    assert skills.installed(folder) == dict.fromkeys(skills.bundled(), choicegraph.__version__)


def test_stamping_keeps_the_front_matter_and_the_body():
    text = "---\nname: x\ndescription: a thing with a colon\n---\n# Body\n\ntext\n"
    out = skills.stamped(text, "9.9")
    meta, body = skills._split(out)
    assert meta == {"name": "x", "description": "a thing with a colon", "metadata": {"choicegraph-version": "9.9"}}
    assert body == "# Body\n\ntext\n"
    assert skills.stamped(out, "9.8").count("choicegraph-version") == 1  # restamping replaces, never doubles


def test_install_keeps_other_skills_and_replaces_an_older_copy(tmp_path):
    folder = tmp_path / "skills"
    (folder / "other").mkdir(parents=True)
    (folder / "other" / "SKILL.md").write_text("---\nname: other\ndescription: mine\n---\n", encoding="utf-8")
    (folder / "choicegraph-specs").mkdir()
    (folder / "choicegraph-specs" / "old.md").write_text("old", encoding="utf-8")
    assert cli(["skills", "install", "--dir", str(folder)]) == 0
    assert (folder / "other" / "SKILL.md").is_file()
    assert not (folder / "choicegraph-specs" / "old.md").exists()


def test_install_refuses_a_link_to_the_package_and_leaves_it_alone(tmp_path, capsys):
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "choicegraph-specs").symlink_to(SOURCE, target_is_directory=True)
    assert cli(["skills", "install", "--dir", str(folder)]) == 2
    assert "is a link to" in capsys.readouterr().err
    assert SOURCE.joinpath("SKILL.md").is_file()


def test_a_project_left_out_is_the_one_this_folder_is_in(tmp_path, monkeypatch):
    (tmp_path / "project.yaml").write_text("run: [travel]\n", encoding="utf-8")
    inside = tmp_path / "packages" / "travel"
    inside.mkdir(parents=True)
    monkeypatch.chdir(inside)
    assert cli(["skills", "install"]) == 0
    assert skills.installed(tmp_path / ".claude" / "skills") == dict.fromkeys(skills.bundled(), choicegraph.__version__)
    assert not (inside / ".claude").exists()


def test_list_says_which_skills_are_installed_at_this_version(tmp_path, capsys):
    folder = tmp_path / "skills"
    assert cli(["skills", "list", "--dir", str(folder)]) == 0
    assert "not installed" in capsys.readouterr().out
    cli(["skills", "install", "--dir", str(folder)])
    assert cli(["skills", "list", "--dir", str(folder)]) == 0
    assert f"installed, choicegraph {choicegraph.__version__}" in capsys.readouterr().out


def test_one_target_at_most(tmp_path):
    with pytest.raises(SpecError, match="at most one"):
        skills.target(str(tmp_path), True, None)


def test_check_warns_when_a_project_has_skills_from_another_version(tmp_path, capsys):
    city = copy_city(tmp_path / "city")
    skills.install(city / ".claude" / "skills")
    assert cli(["check", str(city)]) == 0
    assert "warning" not in capsys.readouterr().err
    skill = city / ".claude" / "skills" / "choicegraph-specs" / "SKILL.md"
    skill.write_text(
        re.sub(r"choicegraph-version: .*", "choicegraph-version: 0.0.1", skill.read_text()), encoding="utf-8"
    )
    assert cli(["check", str(city)]) == 0  # a warning, never a stop
    err = capsys.readouterr().err
    assert err.count("warning:") == 1
    assert f"from choicegraph 0.0.1, this is {choicegraph.__version__}" in err
    assert f"choicegraph skills install {city}" in err
