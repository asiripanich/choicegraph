"""`choicegraph new NAME`: make a project folder from a starter or an example (examples.py).

The new project is a full copy: it has every file the starter is made of (project.yaml, constants, adapters, and the specs
and coefficients under packages/) and changes them in place. A starter that extends another is flattened, the way a run's
config/ is. With `extend=True` its project.yaml says `extends: <starter>` and nothing else, so it keeps only what it changes
and every fix to the starter reaches it (core.settings.extends); `choicegraph copy STEP` brings in the files of a step to
edit (core.copy_step_files). Either way project.yaml ends with the settings that people change most and that it does not have, as
comments (`often_changed`), and the folder also gets `inputs/` (with a note on which files go there), `runs/` and a
`.gitignore`.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

import yaml

from .. import __version__
from .._yaml import load_yaml
from ..errors import SpecError
from .estimation import estimation_file
from .examples import Example, copy_into, examples
from .packages import extensions
from .saved.runs import CONFIG, relative_to, write_config
from .settings import calibration, extends, scenarios, segments, studies
from .tables import constants
from .world.skim_catalog import parse_catalog

GITIGNORE = "inputs/\nruns/\nbenchmarks/\nlocal.yaml\n.choicegraph/\n__pycache__/\n"
OFTEN = "new.yaml"  # a starter's own part of what people change most: what a project that extends it would write
# what a project may hold beside its models, looked up along `extends:` file by file: a copy has these too
_FOLDERS = [Path(part) for part in (scenarios.FOLDER, studies.FOLDER, calibration.FOLDER, estimation_file.FOLDER)]
# the part that any project may write
_OFTEN = """\
sample: 10%                      # run on some of the households: a percent, or how many
seed: 1                          # other random draws (0 when left out)
save: {checkpoints: all}         # keep every step's tables, to carry on from one: run --from base --name other
map: {zones: inputs/zones.shp, id: TAZ}   # the shapes of the zones, for the maps of `choicegraph ui`
"""
_OFTEN_HEAD = """
# What people change most. Take the "# " off a line to use it, and `choicegraph check` checks it. All the settings:
# https://cg.amarin.dev/stable/concepts/packages.html
"""


def often_changed(raw: dict, more: str = "") -> str:
    """The settings that people change most, as comments for the end of a project.yaml that says `raw`: the ones it does
    not have. more: YAML to go below them (a starter's OFTEN), whose blank lines set its groups of settings apart."""
    groups = [re.split(r"(?m)^(?=\w+:)", group) for group in (_OFTEN.strip(), *more.strip().split("\n\n"))]
    left = ["".join(f"{s.rstrip()}\n" for s in group if s and s.partition(":")[0] not in raw) for group in groups]
    text = "\n".join(group for group in left if group)
    return _OFTEN_HEAD + "\n" + re.sub(r"(?m)^(?=.)", "# ", text) if text else ""


def find_starter(ref: str) -> tuple[Path, str]:
    """The project folder that ref names, and the text for `extends:`. ref is a path to a project folder,
    `extension/starter`, or a starter's own name when one extension has it (`mtc`)."""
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
        raise SpecError(f"{ref}: more than one starter has that name ({', '.join(named)}); name the extension")
    raise SpecError(
        f"{ref} is no project folder (no {here / 'project.yaml'}), starter or example (starters: {shown}; examples: "
        f"{', '.join(examples())})"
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
        "`choicegraph tables .` says what each table holds, and `choicegraph check .` which columns are missing.",
        "",
    ]
    return "\n".join(lines)


def _often_changed_of(start: Path) -> str:
    """A starter's own part of what people change most, less the comment that heads it."""
    own = start / OFTEN
    return re.sub(r"\A(#.*\n)+", "", own.read_text(encoding="utf-8")) if own.is_file() else ""


def copy_whole(start: Path, folder: Path) -> None:
    """Every file that the project `start` is made of, into `folder`: all but its data, its runs, its README and what is
    this machine's (local.yaml). Of a project that extends another it is one project with the files of both, and the
    rows of coefficients: in the packages' CSVs."""
    from .settings.project_settings import ProjectDecl

    decl = ProjectDecl.load(start.resolve())
    layers = [layer.folder for layer in decl.chain]
    rows = {named.file for named in decl.changed_rows if named.value is None}  # the CSVs that coefficients: names
    alone = len(layers) == 1 and all(csv.is_relative_to(layers[0]) for csv in rows)
    with tempfile.TemporaryDirectory() as tmp:
        write_config(replace(decl, changed_rows=[]) if alone else decl, tmp)  # alone: project.yaml as it is
        shutil.copytree(Path(tmp) / CONFIG, folder, dirs_exist_ok=True)
    more = [(layers[0], csv.relative_to(layers[0])) for csv in rows] if alone else []
    for layer in layers:
        for part in _FOLDERS:
            if (layer / part).is_dir():
                more += [(layer, part / rel) for rel in extends.package_files(layer / part)]
    for layer, rel in more:  # nearest first: a file already copied is the one that wins
        if not (folder / rel).exists():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(layer / rel, folder / rel)
    united = {
        constants.FILE: lambda: constants.dump(decl.constants),
        segments.FILE: lambda: "".join(f"{line}\n" for s in segments.read(decl.chain).values() for line in s.lines()),
    }
    for name, text in united.items():
        have = [layer / name for layer in layers if (layer / name).is_file()]
        if len(have) == 1:
            shutil.copyfile(have[0], folder / name)  # as it is, with its comments
        elif have:
            (folder / name).write_text(text(), encoding="utf-8")


def _where(folder: Path) -> str:
    """Where to look in a project that has its own models, as a table of its README."""
    names = [p.name for p in (folder / "packages").glob("*") if p.is_dir()]
    package = f"packages/{names[0] if len(names) == 1 else '*'}"
    rows = [
        ("a model, and its coefficients beside it", f"{package}/models", "`NAME.yaml` and `NAME.csv` in "),
        ("which steps run, in order", f"{package}/package.yaml", ""),
        ("fixed numbers, such as a cost per mile", constants.FILE, ""),
        ("the columns of the tables", f"{package}/entities.yaml", ""),
        ("the input files, and the settings of a run", extends.OWN, ""),
    ]
    here = [f"| {what} | {more}`{file}` |" for what, file, more in rows if next(folder.glob(file), None)]
    return "\n".join(["| to see or change | look in |", "| --- | --- |", *here])


def why_not(folder: Path) -> str:
    """Why no project can be made in this folder; "" when one can."""
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        return f"{folder} already exists and is not empty: give a new folder name"
    label = folder.resolve().name
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", label):
        return f"{label!r} is not a project name: letters, digits, '-', '_' and '.'"
    return ""


def unnamed(text: str) -> str:
    """A project.yaml without its name:, as a project goes by that of its folder."""
    return re.sub(r"(?m)^name:.*\n", "", text, count=1)


def make(name: str | Path, source: str = "mtc", extend: bool = False) -> Path:
    """Make the project folder `name` from the starter `source`; returns the folder. extend: only what it changes will be
    in it, and the starter gives the rest."""
    folder = Path(name)
    if why := why_not(folder):
        raise SpecError(why)
    if (example := examples().get(source)) is not None and not (Path(source) / "project.yaml").is_file():
        if extend:
            raise SpecError(f"{source} is an example, which is copied whole: there is nothing to extend")
        return _make_example(folder, example)
    start, ref = find_starter(source)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        path, more = folder / extends.OWN, _often_changed_of(start)
        if not extend:
            copy_whole(start, folder)
            text = unnamed(path.read_text(encoding="utf-8"))
            if _OFTEN_HEAD not in text:  # it is there in a copy of a project that this command made
                text += often_changed(load_yaml(text), more)
            path.write_text(text, encoding="utf-8")
            about = (
                f"A choicegraph project. It began as a copy of {ref or start.name} (choicegraph {__version__}), and every\n"
                f"file in it is yours to change.\n\n{_where(folder)}"
            )
        else:
            ref = ref or relative_to(start, folder)
            path.write_text(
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
        furnish(folder, about)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def _make_example(folder: Path, example: Example) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    try:
        copy_into(example, folder)
        path = folder / extends.OWN
        # not the line that says where the folders were: the project is whole, and they are no part of it
        text = re.sub(r"\A# the project's project.yaml .*\n", "", unnamed(path.read_text(encoding="utf-8")))
        path.write_text(text + often_changed(load_yaml(text)), encoding="utf-8")
        about = (
            f"A choicegraph project. It began as a copy of the example {example.title} (choicegraph {__version__}), and\n"
            f"every file in it is yours to change.\n\n{_where(folder)}"
        )
        furnish(
            folder, about, "Bring the input files with `choicegraph fetch --all --run` (`inputs/README.md` lists them)."
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def furnish(
    folder: Path, about: str, inputs: str = "Put the input files in `inputs/` (its README.md says which)."
) -> None:
    """What a new project has beside its settings: `inputs/` with a note on which files go there, `runs/`, a `.gitignore` and a
    README. about, inputs: what the README says of the project, and of its input files."""
    (folder / "inputs").mkdir(exist_ok=True)
    (folder / "inputs" / "README.md").write_text(_inputs_note(folder), encoding="utf-8")
    (folder / "runs").mkdir(exist_ok=True)
    (folder / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    (folder / "README.md").write_text(
        f"# {folder.resolve().name}\n\n{about}\n\n"
        "```\nchoicegraph check\nchoicegraph run          # saves to runs/base\nchoicegraph list         # lists the runs\n```\n\n"
        f"{inputs}\n",
        encoding="utf-8",
    )
