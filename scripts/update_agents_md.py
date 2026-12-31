"""Keep the generated parts of AGENTS.md and its developer pages in step with the code.

AGENTS.md and the pages in docs/develop/rules/ have generated blocks, each between
``<!-- BEGIN GENERATED: name -->`` and ``<!-- END GENERATED: name -->``:

- ``checks`` (AGENTS.md): setup, the quick tests, the CI checks and the docs build.
- ``commands``: setup extras from pyproject.toml, test tiers from tests/conftest.py,
  CLI subcommands from choicegraph.cli, the CI test command and the docs build from
  .github/workflows.
- ``map``: one line per folder. Top-level folders, packages under choicegraph/ and
  project folders (holding project.yaml) must be listed; descriptions are kept from
  the file, lines for paths that no longer exist are dropped, and new folders get a
  placeholder that has to be replaced by hand. A folder of core, kernels or machine is
  described by the first line of its own docstring.

Everything outside the blocks is written by hand; ``--check`` also lists each ``Class.name``
in these files that choicegraph/ does not have. Run from anywhere:

    python scripts/update_agents_md.py          # rewrite the blocks
    python scripts/update_agents_md.py --check  # exit 1 if a block is stale (tests run this)
"""

from __future__ import annotations

import argparse
import ast
import glob
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / "AGENTS.md"
PAGES = ROOT / "docs" / "develop" / "rules"  # what an agent reads only when its work touches it
PLACEHOLDER = "(describe this folder)"
CODE_FOLDERS = ("choicegraph/core", "choicegraph/kernels", "choicegraph/machine")
MODELS_TO_READ = re.compile(r"examples/activitysim/[^/]+/model/")  # written by model_files.py: one line says them all
BLOCK = re.compile(r"(<!-- BEGIN GENERATED: (\w+) -->\n)(.*?)(<!-- END GENERATED: \2 -->)", re.S)
CLASS_NAME = re.compile(r"(?<![\w./])([A-Z][a-z]\w*)\.(\w+)")  # World.load, but not AGENTS.md or a path's Name.ext


def _code(lines: list[tuple[str, str]]) -> str:
    width = max(len(cmd) for cmd, _ in lines) + 2
    body = "\n".join(f"{cmd:<{width}}# {note}" if note else cmd for cmd, note in lines)
    return f"```\n{body}\n```\n"


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _step_run(workflow: dict, step_name: str, required: bool = True) -> str | None:
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") == step_name:
                return step["run"].strip()
    if required:
        raise SystemExit(f"no step named {step_name!r} in the workflow")
    return None


# CI checks listed in AGENTS.md, by step name in tests.yml; run them before pushing.
CHECKS = {
    "Lint": "lint (bug rules, unused noqa comments, import order); CI fails on any finding",
    "Format check": "formatting; run `uv run ruff format .` to fix",
    "Type check": "mypy on choicegraph/, untyped functions included; CI fails on any error",
    "Coverage": "tests with coverage; a manual CI job fails below the floor in pyproject.toml",
}


def _pytest_options() -> list[tuple[str, str]]:
    tree = ast.parse((ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "addoption":
            said = {k.arg: k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}
            flag, help_ = f"{node.args[0].value} {said.get('metavar', '')}".strip(), said["help"]
            found.append((flag, help_))
    return found


def commands(short: bool = False) -> str:
    """Every command, or with `short` only what every change needs."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    extras = ", ".join(project.get("optional-dependencies", {}))
    groups = ", ".join(g for g in pyproject.get("dependency-groups", {}) if g != "dev")
    lines = [
        (
            "uv sync",
            f"setup: environment from uv.lock, Python {project['requires-python']}; "
            f"add --extra ({extras}) or --group ({groups})",
        ),
        ("uv run pytest", "quick suite on every core; run this while developing (tiers in tests/conftest.py)"),
        ("uv run pytest -n 0", "the same in one process, for pdb or a single test"),
    ]
    tests, docs = _workflow("tests.yml"), _workflow("docs.yml")
    checks = [(run, note) for name, note in CHECKS.items() if (run := _step_run(tests, name, required=False))]
    if short:
        lines += [(run, note) for run, note in checks if "--cov" not in run]
        return _code(lines + [(_step_run(docs, "Build"), "docs build")])
    lines += [(f"uv run pytest {flag}", help_) for flag, help_ in _pytest_options()]
    lines.append((_step_run(tests, "Run tests"), "every test, as CI runs them (checks.md has the Python versions)"))
    lines += checks

    sys.path.insert(0, str(ROOT))
    from choicegraph.cli import build_parser

    sub = next(a for a in build_parser()._actions if a.__class__.__name__ == "_SubParsersAction")
    helps = {c.dest: c.help for c in sub._choices_actions}
    for name, parser in sub.choices.items():
        args = " ".join(a.dest.upper() for a in parser._actions if not a.option_strings)
        lines.append((f"uv run choicegraph {name} {args}", helps.get(name, "")))

    triggers = docs.get("on", docs.get(True)) or {}
    when = "manual-only workflow" if list(triggers) == ["workflow_dispatch"] else "also run by the docs workflow"
    lines.append((_step_run(docs, "Build"), f"docs build; {when}"))
    return _code(lines)


def _required_folders() -> list[str]:
    files = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True
    ).stdout.split()
    folders = {f.split("/")[0] + "/" for f in files if "/" in f and not f.startswith(".")}
    folders |= {f.rsplit("/", 1)[0] + "/" for f in files if f.startswith("choicegraph/") and f.endswith("/__init__.py")}
    projects = {f.rsplit("/", 1)[0] + "/" for f in files if f.endswith("/project.yaml")}
    folders |= {p for p in projects if not MODELS_TO_READ.fullmatch(p)}
    return sorted(folders)


def _exists(path: str) -> bool:
    return bool(glob.glob(str(ROOT / path)))


def folder_map(current: str) -> str:
    entries = {}
    for line in current.strip().strip("`").strip().splitlines():
        path, _, note = line.partition(" ")
        if path and _exists(path):
            entries[path] = note.strip().removeprefix("# ")
    for path in CODE_FOLDERS:  # these say what they hold in their own docstring
        for init in (ROOT / path).glob("**/__init__.py"):
            if doc := ast.get_docstring(ast.parse(init.read_text(encoding="utf-8"))):
                entries[f"{init.parent.relative_to(ROOT).as_posix()}/"] = doc.splitlines()[0]
    for path in _required_folders():
        entries.setdefault(path, PLACEHOLDER)
    return _code(sorted(entries.items()))


def render(text: str) -> str:
    def fill(m: re.Match) -> str:
        name = m.group(2)
        blocks = {"checks": lambda _: commands(short=True), "commands": lambda _: commands(), "map": folder_map}
        body = blocks[name](m.group(3))
        return m.group(1) + body + m.group(4)

    return BLOCK.sub(fill, text)


def unknown_names(texts: dict[str, str]) -> list[str]:
    """A problem for each ``Class.name`` in the texts ({file: text}) that choicegraph/ does not have, with its file and
    line. An inherited name counts as missing: the text names the class that defines it. All the texts at once, as
    reading the package once for each takes seconds."""
    found = [
        (file, n, *m)
        for file, text in texts.items()
        for n, line in enumerate(text.splitlines(), 1)
        for m in CLASS_NAME.findall(line)
    ]
    classes = dict.fromkeys((cls for *_, cls, _ in found), "")  # the source of every class of that name
    for path in (ROOT / "choicegraph").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if classes.keys().isdisjoint(re.findall(r"^class (\w+)", source, re.M)):
            continue  # parsing every file takes seconds
        for node in ast.parse(source).body:
            if isinstance(node, ast.ClassDef) and node.name in classes:
                classes[node.name] += (ast.get_source_segment(source, node) or "") + "\n"
    problems = []
    for file, n, cls, name in found:
        # a method or a field in the class's body, or an attribute its methods use
        if not re.search(rf"^    (def )?{name}\b|\bself\.{name}\b", classes[cls], re.M):
            why = f"class {cls} has no {name}" if classes[cls] else f"no class {cls}"
            problems.append(f"{file} line {n} names {cls}.{name}, which choicegraph/ does not have ({why})")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if a block is stale instead of rewriting it")
    args = ap.parse_args(argv)
    problems, texts = [], {}
    for path in [AGENTS, *sorted(PAGES.glob("*.md"))]:
        file = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        new = render(text)
        texts[file] = text
        if args.check:
            if new != text:
                problems.append(f"{file} is stale: run python scripts/update_agents_md.py and commit the result")
            if PLACEHOLDER in new:
                problems.append(f"{file} has a new folder marked {PLACEHOLDER}: describe it in a few words")
        elif new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
            print(f"{file} updated" + (f"; describe the folders marked {PLACEHOLDER}" if PLACEHOLDER in new else ""))
    if args.check:
        problems += unknown_names(texts)
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
