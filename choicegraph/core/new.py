"""`choicegraph new NAME`: make a project folder from a starter.

The new project's project.yaml holds `extends: <starter>` and nothing else, so it keeps only what it changes and every
fix to the starter reaches it (core.extends); `choicegraph copy STEP` brings in the files of a step to edit
(core.own_files). With `copy_it=True` it gets all the starter's files instead (project.yaml, adapters, and the specs and
coefficients under packages/), resolved the way a run's config/ is (a starter that extends another is flattened).
Either way the folder also gets `inputs/` (with a note on which files go there), `runs/` and a `.gitignore`.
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
from .catalog import parse_catalog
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
    lines = ["# inputs/", "", "What you bring. A run only reads these files; they are not in Git (see .gitignore).", ""]
    for table, entry in (raw.get("inputs") or {}).items():
        file = entry.get("file") if isinstance(entry, dict) else None
        if file:
            lines.append(f"- `{file}` fills the table `{table}` (.parquet or .csv)")
    store, omx, _ = parse_catalog(raw.get("skims"), "project.yaml") or (None, [], None)
    lines += [f"- `{file}`: the skims, as an OMX file" for file in omx]
    if store is not None:
        lines.append(f"- `{store}/`: the skim store" + (", made from the OMX file on the first run" if omx else ""))
    lines += [
        "",
        "`choicegraph tables .` says what each table holds, and `choicegraph lint .` which columns are missing.",
        "",
    ]
    return "\n".join(lines)


def make(name: str | Path, source: str = "mtc", copy_it: bool = False) -> Path:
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
        if copy_it:
            from .project_decl import ProjectDecl

            with tempfile.TemporaryDirectory() as tmp:
                write_config(ProjectDecl.load(start), tmp)
                shutil.copytree(Path(tmp) / CONFIG, folder, dirs_exist_ok=True)
            path = folder / "project.yaml"
            path.write_text(
                re.sub(r"(?m)^name:.*\n", "", path.read_text(), count=1)
            )  # a project goes by its folder's name
            about = (
                f"A choicegraph project (a copy of {ref or start}).\n\n"
                "The model specs and coefficients are in `packages/`: edit them there."
            )
        else:
            ref = ref or Path(os.path.relpath(start, folder.resolve())).as_posix()
            (folder / "project.yaml").write_text(
                "# Everything this file does not say comes from the project it extends. `choicegraph config` shows it all.\n"
                + yaml.safe_dump({"extends": ref}, sort_keys=False)
            )
            about = (
                f"A choicegraph project that extends {ref}: `project.yaml` and `packages/` hold only what it changes.\n"
                "`choicegraph config` shows every setting and the file it comes from, and `choicegraph copy STEP` brings one\n"
                "step's files here to edit."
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
