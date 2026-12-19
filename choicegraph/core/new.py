"""`choicegraph new NAME`: make a project folder from a starter.

By default the new project gets the starter's files (project.yaml, adapters, and the specs and
coefficients under packages/), to read and edit, resolved the way a run's config/ is (a starter that
extends another is flattened). With `extends=True` its project.yaml instead holds a name and
`extends: <starter>`, so it keeps only what it changes and every fix to the starter reaches it (see
`core.extends`). Either way the folder also gets `inputs/` (with a
note on which files go there), `runs/` and a `.gitignore`.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

import yaml

from ..spec import SpecError
from . import extends, extensions
from .runs import CONFIG, write_config

GITIGNORE = "inputs/\nruns/\nlocal.yaml\n.choicegraph/\n__pycache__/\n"


def starters() -> dict[str, Path]:
    """`extension/starter` -> folder, for every starter of every installed extension."""
    return {
        f"{name}/{p.name}": p
        for name, path in extensions.installed().items()
        for p in sorted((path / "projects").glob("*"))
        if (p / "project.yaml").is_file()
    }


def find_starter(ref: str) -> tuple[Path, str]:
    """The project folder `--from ref` names, and the text for `extends:`. ref is a path to a project
    folder, `extension/starter`, or a starter's own name when one extension has it (`mtc`)."""
    here = Path(ref).expanduser()
    if (here / "project.yaml").is_file():
        return here.resolve(), ""
    known = starters()
    if ref in known:
        return known[ref], ref
    named = [full for full in known if full.partition("/")[2] == ref]
    if len(named) == 1:
        return known[named[0]], named[0]
    shown = ", ".join(sorted(p.partition("/")[2] for p in known)) or "none installed"
    if len(named) > 1:
        raise SpecError(f"--from {ref}: more than one starter has that name ({', '.join(named)}); name the extension")
    raise SpecError(
        f"--from {ref} is no project folder (no {here / 'project.yaml'}) and no starter (starters: {shown})"
    )


def _inputs_note(root: Path) -> str:
    """inputs/README.md: which files the starter's `inputs:` and `skims:` name, from where inputs/ is."""
    raw = extends.resolve(root).raw
    options = {k: ("" if v is None else v) for k, v in (raw.get("options") or {}).items()}

    def show(text: object) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(options.get(m.group(1), m.group(0))), str(text))

    lines = ["# inputs/", "", "What you bring. A run only reads these files; they are not in Git (see .gitignore).", ""]
    for table, entry in (raw.get("inputs") or {}).items():
        file = entry.get("file") if isinstance(entry, dict) else None
        if file:
            lines.append(f"- `{show(file)}` fills the table `{table}` (.parquet or .csv)")
    skims = raw.get("skims")
    if isinstance(skims, dict):
        if skims.get("omx"):
            lines.append(f"- `{show(skims['omx'])}`: the skims, as an OMX file")
        if skims.get("store"):
            lines.append(f"- `{show(skims['store'])}/`: the skim store, made from the OMX file on the first run")
    lines += [
        "",
        "`choicegraph tables .` says what each table holds, and `choicegraph lint .` which columns are missing.",
        "",
    ]
    return "\n".join(lines)


def make(name: str | Path, source: str = "mtc", extends_it: bool = False) -> Path:
    """Make the project folder `name` from the starter `source`; returns the folder."""
    folder = Path(name)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise SpecError(f"{folder} already exists and is not empty: give a new folder name")
    label = folder.resolve().name
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", label):
        raise SpecError(f"{label!r} is not a project name: letters, digits, '-', '_' and '.'")
    start, ref = find_starter(source)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if extends_it:
            ref = ref or Path(os.path.relpath(start, folder.resolve())).as_posix()
            text = yaml.safe_dump({"name": label, "extends": ref}, sort_keys=False)
            (folder / "project.yaml").write_text(
                f"# A project that extends {ref}: it holds only what it changes. `choicegraph config .` says where\n"
                "# each setting comes from; `choicegraph lint .` lists the files it replaces.\n" + text
            )
            about = f"A choicegraph project (extends {ref})."
        else:
            from .project_decl import ProjectDecl

            with tempfile.TemporaryDirectory() as tmp:
                write_config(ProjectDecl.load(start), tmp)
                shutil.copytree(Path(tmp) / CONFIG, folder, dirs_exist_ok=True)
            path = folder / "project.yaml"
            path.write_text(re.sub(r"(?m)^name:.*$", f"name: {label}", path.read_text(), count=1))
            about = (
                f"A choicegraph project (a copy of {ref or start}).\n\n"
                "The model specs and coefficients are in `packages/`: edit them there."
            )
        (folder / "inputs").mkdir(exist_ok=True)
        (folder / "inputs" / "README.md").write_text(_inputs_note(folder))
        (folder / "runs").mkdir(exist_ok=True)
        (folder / ".gitignore").write_text(GITIGNORE)
        (folder / "README.md").write_text(
            f"# {label}\n\n{about}\n\n"
            "```\nchoicegraph lint\nchoicegraph run          # saves to runs/base\nchoicegraph runs         # lists the runs\n```\n\n"
            "Put the input files in `inputs/` (its README.md says which).\n"
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder
