"""The agent skills in choicegraph/skills: valid front matter, specs that lint, commands that exist, fresh references."""

import argparse
import fnmatch
import importlib.util
import re
import runpy
import shlex
from pathlib import Path

import pytest
import yaml
from citydata import copy_city

from choicegraph.cli import build_parser
from choicegraph.core.graph import describe

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "choicegraph" / "skills"
FOLDERS = sorted(p for p in SKILLS.iterdir() if p.is_dir() and not p.name.startswith("_"))
FILES = sorted(p for folder in FOLDERS for p in folder.rglob("*") if p.is_file())
BLOCK = re.compile(r"^```([^\n`]*)\n(.*?)^```", re.S | re.M)


def _script():
    spec = importlib.util.spec_from_file_location("update_skills", ROOT / "scripts" / "update_skills.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _front_matter(skill: Path) -> dict:
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n"), "SKILL.md starts with its front matter"
    return yaml.safe_load(text.split("---\n", 2)[1])


def test_there_are_skills():
    assert [p.name for p in FOLDERS] == ["choicegraph-import-activitysim", "choicegraph-specs"]


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_front_matter_and_size(skill):
    meta = _front_matter(skill)
    assert meta["name"] == skill.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill.name) and len(skill.name) <= 64
    assert 0 < len(meta["description"]) <= 1024
    assert "<" not in meta["description"] and ">" not in meta["description"]
    assert len((skill / "SKILL.md").read_text(encoding="utf-8").splitlines()) <= 300


def test_the_wheel_holds_every_skill_file():
    """pyproject's package-data for choicegraph.skills matches every file a skill has."""
    import tomllib

    patterns = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"][
        "package-data"
    ]["choicegraph.skills"]
    for path in FILES:
        rel = path.relative_to(SKILLS).as_posix()
        assert any(fnmatch.fnmatchcase(rel, pattern) for pattern in patterns), rel


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_the_repo_links_the_skill_for_claude_code(skill):
    link = ROOT / ".claude" / "skills" / skill.name
    assert link.resolve() == skill.resolve()


def test_reference_pages_are_current():
    assert _script().main(["--check"]) == 0


def test_a_docs_page_becomes_plain_markdown():
    convert = _script().convert
    page = (
        "# Page\n\nSee [the spec](spec.md#keys), [inputs](../models/inputs.md#constants) and [web](https://x.org/a).\n\n"
        "```{csv-table}\n:header-rows: 1\n\nname,note\nasc,``*``\n```\n\n"
        ":::{note}\n**Planned:** a thing.\n:::\n\n"
        "```yaml\nlink: [x](spec.md)\n```\n"
    )
    out = convert(page, "models/page.md", {"models/spec.md": "spec.md"})
    assert "[the spec](spec.md#keys)" in out
    assert "(https://cg.amarin.dev/models/inputs.html#constants)" in out
    assert "(https://x.org/a)" in out
    assert "```csv\nname,note\nasc,*\n```" in out
    assert "> **Planned:** a thing." in out
    assert "link: [x](spec.md)" in out  # inside a fence, nothing is rewritten
    assert "toctree" not in convert("a\n\n```{toctree}\n:hidden:\n\nx\n```\n\nb\n", "models/page.md", {})
    for bad in ("```{figure} x.png\n```\n", ":::{warning}\nx\n:::\n", "see {doc}`other`\n"):
        with pytest.raises(SystemExit):
            convert(bad, "models/page.md", {})


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_spec_examples_lint_clean(skill, tmp_path):
    """Each ```yaml spec block, with the ```csv coefficients block after it, replaces the test city's tour mode."""
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    blocks = BLOCK.findall(text)
    pairs = [
        (body, blocks[i + 1][1])
        for i, (info, body) in enumerate(blocks)
        if info.split() == ["yaml", "spec"]
        and i + 1 < len(blocks)
        and blocks[i + 1][0].split() == ["csv", "coefficients"]
    ]
    assert len([1 for info, _ in blocks if info.split() == ["yaml", "spec"]]) == len(pairs), "a spec has its CSV next"
    for n, (spec, coefficients) in enumerate(pairs):
        root = copy_city(tmp_path / f"city{n}")
        models = root / "packages" / "travel" / "models"
        assert yaml.safe_load(spec)["model"] == "tour_mode"
        (models / "tour_mode.yaml").write_text(spec, encoding="utf-8")
        (models / "tour_mode.csv").write_text(coefficients, encoding="utf-8")
        assert describe(root).problems == []


def _subparsers(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _flags(parser: argparse.ArgumentParser) -> set[str]:
    return {flag for action in parser._actions for flag in action.option_strings}


def _commands(text: str):
    """Each `choicegraph ...` in a code span or code block of a page: (the command's words, as written)."""
    spans = [m.group(1) for m in re.finditer(r"(?<!`)`([^`\n]+)`(?!`)", text)]
    spans += [line for _, body in BLOCK.findall(text) for line in body.splitlines()]
    for span in spans:
        m = re.match(r"\s*(?:uv run |\$ )?choicegraph( .*)?$", span)
        if m and m.group(1):
            yield span.strip(), m.group(1)


@pytest.mark.parametrize("path", [p for p in FILES if p.suffix == ".md"], ids=lambda p: str(p.relative_to(SKILLS)))
def test_every_command_a_skill_names_exists(path):
    """The command, any subcommand and every flag in a `choicegraph ...` that a page writes are in the parser."""
    for written, words in _commands(path.read_text(encoding="utf-8")):
        try:
            tokens = shlex.split(words.replace("[", " ").replace("]", " ").replace("...", " "))
        except ValueError:
            continue
        parser = build_parser()
        parser_flags = _flags(parser)
        for token in tokens:
            subs = _subparsers(parser)
            if token in subs:
                parser = subs[token]
                parser_flags = _flags(parser)
            elif token.startswith("-") and not token.startswith("---"):
                flag = token.split("=")[0]
                assert flag in parser_flags, f"{written!r}: {parser.prog} has no {flag}"
        first = tokens[0] if tokens else ""
        assert first.startswith("-") or first in _subparsers(build_parser()) or not first.islower(), (
            f"{written!r}: no such command {first!r}"
        )


def test_the_import_skills_compare_script_runs(tmp_path, monkeypatch, capsys):
    """The ```python compare block of the import skill reads two sides' final tables and flags a cell whose ranges do not overlap."""
    import polars as pl

    text = (SKILLS / "choicegraph-import-activitysim" / "SKILL.md").read_text(encoding="utf-8")
    script = next(body for info, body in BLOCK.findall(text) if info.split() == ["python", "compare"])
    path = tmp_path / "compare.py"
    path.write_text(script, encoding="utf-8")

    def side(name, tours_by_type, suffix):
        folder = tmp_path / name
        (folder / "outputs" / "activitysim").mkdir(parents=True)
        tours = pl.DataFrame(
            {
                "tour_type": [t for t, n in tours_by_type.items() for _ in range(n)],
                "tour_mode": ["WALK"] * sum(tours_by_type.values()),
            }
        )
        trips = pl.DataFrame({"purpose": ["work", "shop"], "trip_mode": ["WALK", "BIKE"]})
        persons = pl.DataFrame({"person_id": range(10)})
        target = folder / "outputs" / "activitysim" if suffix == "parquet" else folder
        for table, df in (("tours", tours), ("trips", trips), ("persons", persons)):
            (df.write_parquet if suffix == "parquet" else df.write_csv)(target / f"final_{table}.{suffix}")
        return str(folder)

    cg = [side("cg1", {"work": 10, "shop": 5}, "parquet"), side("cg2", {"work": 11, "shop": 5}, "parquet")]
    asim = [side("a1", {"work": 10, "shop": 9}, "csv"), side("a2", {"work": 12, "shop": 9}, "csv")]
    monkeypatch.setattr("sys.argv", [str(path), ",".join(cg), ",".join(asim)])
    runpy.run_path(str(path), run_name="__main__")
    out = capsys.readouterr().out
    assert "tours.tour_type work: 10-11 | 10-12\n" in out  # overlapping ranges are chance
    assert "tours.tour_type shop: 5-5 | 9-9 <- ranges do not overlap" in out
    assert "tours per person, choicegraph: 1.500-1.600" in out
