"""`choicegraph new NAME`: make a project folder from a starter.

The new project's project.yaml says `extends: <starter>` and nothing else, so it keeps only what it changes and every
fix to the starter reaches it (core.settings.extends); `choicegraph copy STEP` brings in the files of a step to edit
(core.own_files). With `copy_it=True` it gets all the starter's files instead (project.yaml, adapters, and the specs and
coefficients under packages/), resolved the way a run's config/ is (a starter that extends another is flattened).
Either way project.yaml ends with the settings that people change most and that it does not have, as comments
(`often_changed`), and the folder also gets `inputs/` (with a note on which files go there), `runs/` and a `.gitignore`.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

import yaml

from .._yaml import load_yaml
from ..errors import SpecError
from .packages import extensions
from .saved.runs import CONFIG, relative_to, write_config
from .settings import extends
from .world.catalog import parse_catalog

GITIGNORE = "inputs/\nruns/\nlocal.yaml\n.choicegraph/\n__pycache__/\n"
OFTEN = "new.yaml"  # a starter's own part of what people change most: what a project that extends it would write
# the part that any project may write
_OFTEN = """\
sample: 10%                      # run on some of the households: a percent, or how many
seed: 1                          # other random draws (0 when left out)
save: {checkpoints: all}         # keep every step's tables, to carry on from one: run --from base --name other
"""
_OFTEN_HEAD = """
# What people change most. Take the "# " off a line to use it, and `choicegraph lint` checks it. All the settings:
# https://cg.amarin.dev/stable/concepts/packages.html
"""


def often_changed(raw: dict, more: str = "") -> str:
    """The settings that people change most, as comments for the end of a project.yaml that says `raw`: the ones it does
    not have. more: lines of YAML to go below them (a starter's OFTEN)."""
    lines = [line for line in _OFTEN.splitlines() if line.partition(":")[0] not in raw] + more.splitlines()
    return _OFTEN_HEAD + "\n" + "".join(f"# {line}\n" if line else "\n" for line in lines) if lines else ""


def find_starter(ref: str) -> tuple[Path, str]:
    """The project folder `--from ref` names, and the text for `extends:`. ref is a path to a project
    folder, `extension/starter`, or a starter's own name when one extension has it (`mtc`)."""
    here = Path(ref).expanduser()
    if (here / "project.yaml").is_file():
        return here.resolve(), ""
    known = extensions.starters()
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
    for store, omx, _ in parse_catalog(raw.get("skims"), "project.yaml"):
        lines += [f"- `{file}`: the skims, as an OMX file" for file in omx]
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
            from .settings.project_decl import ProjectDecl

            with tempfile.TemporaryDirectory() as tmp:
                write_config(ProjectDecl.load(start), tmp)
                shutil.copytree(Path(tmp) / CONFIG, folder, dirs_exist_ok=True)
            path = folder / "project.yaml"
            # a project goes by its folder's name
            text = re.sub(r"(?m)^name:.*\n", "", path.read_text(encoding="utf-8"), count=1)
            path.write_text(text + often_changed(load_yaml(text)), encoding="utf-8")
            about = (
                f"A choicegraph project (a copy of {ref or start}).\n\n"
                "The model specs and coefficients are in `packages/`: edit them there."
            )
        else:
            ref = ref or relative_to(start, folder)
            own = start / OFTEN
            more = re.sub(r"\A(#.*\n)+", "", own.read_text(encoding="utf-8")) if own.is_file() else ""  # less its head
            (folder / "project.yaml").write_text(
                "# Everything this file does not say comes from the project it extends. `choicegraph config` shows it all.\n"
                + yaml.safe_dump({"extends": ref}, sort_keys=False)
                + often_changed({}, more),
                encoding="utf-8",
            )
            about = (
                f"A choicegraph project that extends {ref}: `project.yaml` and `packages/` hold only what it changes.\n"
                "`choicegraph config` shows every setting and the file it comes from, and `choicegraph copy STEP` brings one\n"
                "step's files here to edit."
            )
        (folder / "inputs").mkdir(exist_ok=True)
        (folder / "inputs" / "README.md").write_text(_inputs_note(folder), encoding="utf-8")
        (folder / "runs").mkdir(exist_ok=True)
        (folder / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
        (folder / "README.md").write_text(
            f"# {label}\n\n{about}\n\n"
            "```\nchoicegraph lint\nchoicegraph run          # saves to runs/base\nchoicegraph list         # lists the runs\n```\n\n"
            "Put the input files in `inputs/` (its README.md says which).\n",
            encoding="utf-8",
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder
