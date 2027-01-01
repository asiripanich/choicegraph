"""The agent skills in choicegraph/skills: valid front matter, specs that check, commands that exist, fresh references."""

import argparse
import fnmatch
import functools
import importlib.util
import re
import runpy
import shlex
from pathlib import Path

import pytest
import yaml

from choicegraph.cli import build_parser
from choicegraph.core import new
from choicegraph.core.check.graph import describe
from citydata import copy_city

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
    assert [p.name for p in FOLDERS] == [
        "choicegraph-calibrate",
        "choicegraph-import-activitysim",
        "choicegraph-own-step",
        "choicegraph-projects",
        "choicegraph-scenarios",
        "choicegraph-specs",
    ]


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_front_matter_and_size(skill):
    meta = _front_matter(skill)
    assert meta["name"] == skill.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill.name) and len(skill.name) <= 64
    assert 0 < len(meta["description"]) <= 1024
    assert "<" not in meta["description"] and ">" not in meta["description"]
    # about 5,000 tokens: what an agent keeps of a skill when its conversation is shortened
    assert len((skill / "SKILL.md").read_bytes()) <= 20_000


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_a_skill_names_each_of_its_pages(skill):
    """An agent opens only the pages that SKILL.md names, and each name is a file."""
    named = set(re.findall(r"reference/([\w-]+\.md)", (skill / "SKILL.md").read_text(encoding="utf-8")))
    assert named == {p.name for p in (skill / "reference").iterdir()}


@pytest.mark.parametrize("name", ["choicegraph-projects", "choicegraph-calibrate"])
def test_the_skills_that_open_data_say_how_to_treat_people(name):
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    assert "Survey and household files can hold real people" in text[:5000]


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
    assert "(https://cg.amarin.dev/stable/models/inputs.html#constants)" in out
    assert "(https://x.org/a)" in out
    assert "```csv\nname,note\nasc,*\n```" in out
    assert "> **Planned:** a thing." in out
    assert "link: [x](spec.md)" in out  # inside a fence, nothing is rewritten
    assert "toctree" not in convert("a\n\n```{toctree}\n:hidden:\n\nx\n```\n\nb\n", "models/page.md", {})
    for bad in ("```{figure} x.png\n```\n", ":::{warning}\nx\n:::\n", "see {doc}`other`\n"):
        with pytest.raises(SystemExit):
            convert(bad, "models/page.md", {})


def test_a_literalinclude_becomes_the_code_it_quotes():
    convert = _script().convert
    page = (
        "```{literalinclude} ../examples/own_code/packages/mysteps/steps.py\n:pyobject: cars_per_worker\n"
        ":caption: steps.py\n```\n\n"
        '```{literalinclude} ../examples/own_code/packages/mysteps/package.yaml\n:start-at: "  av:"\n```\n\n'
        '```{literalinclude} ../examples/own_code/project.yaml\n:start-at: "extends:"\n:end-before: "# mysteps"\n```\n\n'
        "```{raw} html\n:file: picture.html\n```\n\n(label)=\nafter\n\n:::{important}\nCare.\n:::\n"
    )
    out = convert(page, "page.md", {})
    assert "`steps.py`:\n\n```python\ndef cars_per_worker(households: pl.DataFrame)" in out
    assert "```yaml\n  av: [av_ownership]\n  cars: [cars_per_worker]" in out
    assert "```yaml\nextends: activitysim/mtc\n```" in out
    assert "picture.html" not in out and "(label)=" not in out and "> Care." in out
    with pytest.raises(SystemExit):
        convert(
            "```{literalinclude} ../examples/own_code/project.yaml\n:start-at: nothing like this\n```\n", "page.md", {}
        )


def test_a_planned_section_is_left_out_of_a_copy():
    page = "# T\n\n:::{note}\n**Planned:** x\n:::\n\n## Built\n\nyes\n\n## Later\n\n:::{note}\n**Planned**\n:::\n\n```sh\n# not a heading\n```\n\n## Next\n\nkept\n"
    out = _script().drop_planned(page)
    assert "# T" in out and "yes" in out and "kept" in out
    assert "Later" not in out and "not a heading" not in out


def test_the_own_step_skill_shows_the_tested_example_code():
    """The snippets of choicegraph-own-step that are examples/own_code's own are copied from it, not retyped."""
    skill = (SKILLS / "choicegraph-own-step" / "SKILL.md").read_text(encoding="utf-8")
    code = (ROOT / "examples" / "own_code" / "packages" / "mysteps" / "steps.py").read_text(encoding="utf-8")
    for name in ("cars_per_worker", "car_sufficiency"):
        snippet = next(body for info, body in BLOCK.findall(skill) if f"def {name}(" in body)
        assert snippet.split("\n\n\n", 1)[-1].strip() in code, name
    step = next(yaml.safe_load(body) for info, body in BLOCK.findall(skill) if "python: steps.cars_per_worker" in body)
    example = ROOT / "examples" / "own_code" / "packages" / "mysteps" / "models" / "cars_per_worker.yaml"
    assert step == yaml.safe_load(example.read_text(encoding="utf-8"))
    summaries = (ROOT / "examples" / "own_code" / "packages" / "mysteps" / "models" / "summaries.yaml").read_text()
    assert (
        "  car_sufficiency: {python: steps.car_sufficiency, reads: [households.auto_ownership, households.cars_per_worker]}"
        in summaries
    )
    assert (
        "  car_sufficiency: {python: steps.car_sufficiency, reads: [households.auto_ownership, households.cars_per_worker]}"
        in skill
    )


@pytest.mark.slow  # reads the starter's 33 specs
def test_the_own_step_page_works_when_followed(tmp_path):
    """The files that sections 1 and 2 of Write your own step show, put in a new project, make one that checks."""
    page = (SKILLS / "choicegraph-own-step" / "reference" / "write-your-own-step.md").read_text(encoding="utf-8")
    page = page[page.index("\n## 1. ") : page.index("\n## 3. ")]
    files: dict[str, str] = {}
    for caption, first, rest in re.findall(
        r"(?:^`([^`\n]+)`:\n\n)?^```(?:python|yaml)\n([^\n]*\n)(.*?)^```", page, re.S | re.M
    ):
        path = caption or first.removeprefix("# ").strip()  # the caption above the block, or the comment it opens with
        files[path] = files.get(path, "") + first + rest + "\n"
    assert sorted(files) == [
        "packages/mysteps/models/cars_per_worker.yaml",
        "packages/mysteps/models/summaries.yaml",
        "packages/mysteps/package.yaml",
        "packages/mysteps/steps.py",
        "project.yaml",
    ]
    root = new.make(tmp_path / "myregion")
    (run,) = [line for line in files.pop("project.yaml").splitlines() if line.startswith("run:")]
    project = (root / "project.yaml").read_text(encoding="utf-8")
    assert "\nrun: [activitysim]\n" in project  # the line that the page changes
    (root / "project.yaml").write_text(project.replace("run: [activitysim]", run), encoding="utf-8")
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    d = describe(root)
    assert not d.problems, d.problems
    assert d.order_text.endswith("→ mysteps → activitysim.outputs")
    functions = runpy.run_path(str(root / "packages" / "mysteps" / "steps.py"))
    assert {"cars_per_worker", "car_sufficiency"} <= functions.keys()


def test_the_projects_skill_commands_make_and_check_a_project(tmp_path, monkeypatch):
    """`choicegraph new NAME --from FOLDER`, then `choicegraph check`, as the skill's steps 1 and 3 say."""
    from choicegraph.cli import main

    monkeypatch.chdir(tmp_path)
    assert main(["new", "mine", "--from", str(ROOT / "tests" / "data" / "city")]) == 0
    assert (tmp_path / "mine" / "project.yaml").is_file()
    assert main(["check", "mine"]) == 0


@pytest.mark.slow  # reads the starter's 33 specs, twice
def test_the_settings_of_the_skills_check_on_the_starter(tmp_path):
    """The `steps:` of the projects skill, the scenario of the scenarios skill and the calibration of its own are ones the MTC starter takes."""

    from choicegraph.cli import main

    def blocks(skill):
        text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
        return [yaml.safe_load(body) for info, body in BLOCK.findall(text) if info == "yaml"]

    steps = next(b["steps"] for b in blocks("choicegraph-projects") if "steps" in b)
    scenario = next(b for b in blocks("choicegraph-scenarios") if "constants" in b)
    text = (SKILLS / "choicegraph-calibrate" / "SKILL.md").read_text(encoding="utf-8")
    targets = next(body for info, body in BLOCK.findall(text) if info == "csv")
    calibration = next(b for b in blocks("choicegraph-calibrate") if "targets" in b)
    assert steps.pop("my_step") == {"after": "auto_ownership"}  # it has no file here
    assert None in steps.values()  # one that is taken out
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({"extends": "activitysim/mtc", "steps": steps}))
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "scenarios" / "dearer.yaml").write_text(yaml.safe_dump(scenario))
    (tmp_path / "scenarios" / "dearer.csv").write_text("name,index,value\ncoef_ivt,work,-0.03\n")
    assert describe(tmp_path).problems == []
    assert describe(tmp_path, scenario="dearer").problems == []
    folder = tmp_path / "calibrations" / "cars"
    folder.mkdir(parents=True)
    (folder / "calibration.yaml").write_text(yaml.safe_dump(calibration))
    (folder / "cars.csv").write_text(targets)
    assert main(["check", str(tmp_path), "--calibration", "cars"]) == 0


def test_every_command_is_in_a_skill():
    """A new command gets its line in the skill that fits, so an agent knows when to use it."""
    named = {
        words.split()[0]
        for folder in FOLDERS
        for _, words in _commands((folder / "SKILL.md").read_text(encoding="utf-8"))
    }
    # schema serves editors, and skills installs these pages: no task of an agent calls for either
    missing = {command.split()[0] for command in _subparsers(_parser())} - named - {"schema", "skills"}
    assert not missing, f"no SKILL.md names: {sorted(missing)}"


@pytest.mark.parametrize("skill", FOLDERS, ids=lambda p: p.name)
def test_spec_examples_pass_check(skill, tmp_path):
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
        assert spec.startswith("# tour_mode.yaml, with its coefficients in tour_mode.csv\n")
        (models / "tour_mode.yaml").write_text(spec, encoding="utf-8")
        (models / "tour_mode.csv").write_text(coefficients, encoding="utf-8")
        assert describe(root).problems == []


_parser = functools.cache(build_parser)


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
        if m and m.group(1) and not re.match(r" [a-z]+:", m.group(1)):  # `choicegraph ui: FOLDER` is what it prints
            yield span.strip(), m.group(1)


@pytest.mark.parametrize("path", [p for p in FILES if p.suffix == ".md"], ids=lambda p: str(p.relative_to(SKILLS)))
def test_every_command_a_skill_names_exists(path):
    """The command, any subcommand and every flag in a `choicegraph ...` that a page writes are in the parser."""
    for written, words in _commands(path.read_text(encoding="utf-8")):
        try:
            tokens = shlex.split(words.replace("[", " ").replace("]", " ").replace("...", " "))
        except ValueError:
            continue
        parser = _parser()
        parser_flags = _flags(parser)
        if (two := " ".join(tokens[:2])) in _subparsers(parser):  # compare activitysim: one command of two words
            tokens = [two, *tokens[2:]]
        for token in tokens:
            subs = _subparsers(parser)
            if token in subs:
                parser = subs[token]
                parser_flags = _flags(parser)
            elif token.startswith("-") and not re.match(r"---|-\d", token):  # -5% is a value
                flag = token.split("=")[0]
                assert flag in parser_flags, f"{written!r}: {parser.prog} has no {flag}"
        first = tokens[0] if tokens else ""
        assert first.startswith("-") or first in _subparsers(_parser()) or not first.islower(), (
            f"{written!r}: no such command {first!r}"
        )
