"""Make a scenario the project: `choicegraph promote 2050 --keep-as today`, and "Make it the project…" in the Scenarios tab.

It is the tree of scenarios, turned so that this one is on top:

    the project                                the project, as 2050 was
    ├── dearer_driving                         ├── 2050_dearer_driving
    └── 2050                                   └── today, as the project was
        └── 2050_dearer_driving                    └── dearer_driving

Every scenario keeps its numbers, only what it starts from moves, and to make `today` the project is the way back. The scenarios
that started from the project start from `today` then, or go on from the project, on top of its new values (`follow`).

A scenario that starts from another one takes its place step by step: each on the way down to it changes places with the project
in turn (`swapped`), and is kept with what it had. What every scenario reads is compared before and after, and nothing is
written when a number would be another one. The studies that run the scenario run `today` in its place. The saved runs go along
(`promote_runs`), so that none has to run again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .._yaml import load_yaml
from ..core.editing import change_log
from ..core.editing.spec_edits import EditError
from ..core.editing.step_edits import set_value
from ..core.reporting.colour import mark
from ..core.reporting.text_format import few, note, rows_of
from ..core.saved import runs
from ..core.settings import calibration, extends, local, scenarios, validation
from ..core.settings.project_settings import ProjectDecl
from ..errors import SpecError
from ..machine import interrupt
from . import scenario_sheet as sheet
from .numbers_read import Read, every, settle
from .scenario_sheet import DESCRIPTION, OPTIONS, Column
from .swap_with_project import Files, columns_of, files_of, outside, swap

if TYPE_CHECKING:
    from .promote_runs import Moved


@dataclass(frozen=True)
class Turn:
    """How the tree is turned."""

    path: tuple[str, ...]  # the scenarios from the project down to the one that is the project afterwards
    keep: str = (
        ""  # what the project was is the scenario of this name; "" and nothing of what is above that one is kept
    )
    follow: tuple[str, ...] = ()  # those that started from the project and go on from it, with other numbers

    @property
    def steps(self) -> Iterable[tuple[str, str]]:
        """Each scenario on the way, and what the project is kept as that it takes the place of."""
        return zip(self.path, (self.keep, *self.path) if self.keep else ("",) * len(self.path))

    def now(self, chain: Sequence[str]) -> list[str]:
        """The scenarios on the way from the project down to one, as they are afterwards. chain: as they were, [] for the
        project itself."""
        if chain and chain[0] in self.follow:
            return list(chain)
        shared = next((i for i, (x, y) in enumerate(zip(chain, self.path)) if x != y), min(len(chain), len(self.path)))
        kept = (self.keep, *self.path)[shared : len(self.path)]
        return [*reversed(kept), *chain[shared:]]


@dataclass
class Promoted:
    """What a promotion wrote, to say it and to take it back."""

    turn: Turn
    files: Files
    runs: "Moved"  # what became of the saved runs
    on_top: list[str]  # the scenarios that start from the project now
    kept: list[str]  # and those that start from what the project was, by its new name
    others: list[str]  # those with other numbers, as they go on from the project (`Turn.follow`), or from one that does
    studies: list[str]  # the studies that run what the project was in the place of the promoted one
    observed: list[str]  # the calibrations and estimations, where the project has more than other coefficients now
    validates: str = ""  # the saved run that validation.yaml reads from now on, where this changed it

    @property
    def name(self) -> str:
        return self.turn.path[-1]

    def back(self) -> None:
        """Put every file and every saved run back as it was."""
        with interrupt.held():
            self.runs.back()
            self.files.back()


def promote(root: Path, name: str, keep: str, follow: Collection[str] = ()) -> Promoted:
    """Make a scenario the project. keep: the scenario that the project is from then on. follow: those that start from the
    project, and go on from it. All of it is written, or nothing."""
    with change_log.written(root, change_log.PROMOTED, name):
        return _promoted(Path(root).resolve(), name, keep, follow)


def _promoted(root: Path, name: str, keep: str, follow: Collection[str]) -> Promoted:
    from . import promote_runs

    turn = _turn(root, name, keep, follow)
    was, files = every(root, root, scenarios.names(extends.resolve(root).chain)), Files(root)
    were = {c.name: files_of(c) for c in columns_of(root) if c.name in turn.path}
    try:
        others = turned(files, root, turn, was)
        studies, now = _studies(files, turn), columns_of(root)
        observed = matched(root) if was[name].values != was[""].values else []
        on_top, kept = ([c.name for c in now if c.extends == below] for below in ("", keep))
        validates = keep if _validation_run(files, turn) else ""
        moved = promote_runs.move(root, turn, were)
        out = Promoted(turn, files, moved, on_top, kept, others, studies, observed, validates)
    except SpecError as exc:
        files.back()
        raise EditError(f"{name} can't be made the project: {exc}") from None
    except BaseException:
        files.back()
        raise
    return out


def turned(files: Files, root: Path, turn: Turn, was: Mapping[str, Read]) -> list[str]:
    """Turn the tree in the files of a folder, the project's own or those that a run keeps, and have each scenario read what it did.
    was: that, by the scenarios as they were. Those that follow the project get other numbers, and are read once, to see
    that they can be. Returns them."""
    below = ""
    for name, keep in turn.steps:
        swap(files, root, name, keep, turn.follow)
        settle(files, root, {"": was[name], **({keep: was[below]} if keep else {})})
        below = name
    columns = columns_of(files.folder)
    others = [c.name for c in columns if [c, *sheet._starts_from(c, columns)][-1].name in turn.follow]
    gone = [] if turn.keep else ["", *turn.path[:-1]]
    now = {"": turn.keep, turn.path[-1]: ""}
    settle(files, root, {now.get(name, name): its for name, its in was.items() if name not in (*others, *gone)})
    every(root, files.folder, others)
    return others


def _validation_run(files: Files, turn: Turn) -> bool:
    """The validation reads the base year, which another scenario is about to take the place of: run: says which saved run
    holds it from now on, and no longer where it is the project's own again. True when it was `keep` that it wrote."""
    text = files.text(validation.REL)
    if not text or not turn.keep:
        return False
    run = (load_yaml(text) or {}).get("run", runs.DEFAULT_NAME)
    if run == runs.DEFAULT_NAME:
        files.put(validation.REL, set_value(text, ("run",), turn.keep))
        return True
    if run == turn.path[-1]:
        files.put(validation.REL, set_value(text, ("run",), None))
    return False


def default_name(root: Path) -> str:
    """What the project may be called once it is a scenario: what it is said to be, where that is a name; else ""."""
    said = str(extends.resolve(root).raw.get(DESCRIPTION) or "")
    return "" if not_free(root, said) else said


def beside(root: Path, name: str) -> list[str]:
    """The scenarios that start from the project, but the one that this one is or starts from."""
    first = scenarios.read(extends.resolve(root).chain, name).layers[0].name
    return [c.name for c in columns_of(root) if not c.extends and c.name != first]


def lines(out: Promoted) -> list[str]:
    """What a promotion did, as the command says it."""
    name, keep, moved = out.name, out.turn.keep, out.runs
    said = [
        f"{mark('good', f'{name} is the project now')}, and what the project was is the scenario {mark('strong', keep)}"
    ]
    rows = [("start from the project", few(out.on_top, 6))] if out.on_top else []
    rows += [(f"start from {keep}", few(out.kept, 6))] if out.kept else []
    rows += (
        [("saved runs", ", ".join(f"{run} is {new} now" for run, new in moved.names.items()))] if moved.names else []
    )
    said.append(rows_of(rows))
    if out.others:
        said.append(note(f"{few(out.others)} got other numbers, those of the project now: run each again"))
    else:
        said.append("every scenario kept its numbers" + (", so no saved run has to run again" if moved.along else ""))
    for run, why in moved.left.items():
        said.append(note(f"the run {run} stays as it was: {why}"))
    if out.studies:
        said.append(f"{few([f'studies/{s}.yaml' for s in out.studies])}: {keep} in place of {name}")
    if moved.studies:
        said.append(
            note(
                f"the runs of the study {few(moved.studies)} are of the project as it was, so it runs all of them again"
            )
        )
    if out.observed:
        said.append(
            note(
                f"{few(out.observed)}: what was observed is of {keep}, while they run the project, which is {name} now"
            )
        )
    if out.validates:
        said.append(f"{validation.REL} reads the run of {out.validates} from now on, which is the year of its data")
    if moved.compared:
        said.append(
            note(
                f"the tables that `choicegraph compare` wrote to {few(moved.compared)} are gone, as they had the old names"
            )
        )
    return [*said, f"the way back: {mark('next', f'choicegraph promote {keep} --keep-as {name}')}"]


# ---------------------------------------------------------------------- what can't be
def _turn(root: Path, name: str, keep: str, follow: Collection[str]) -> Turn:
    """The turn of the tree; an error for one that can't be made, with the reason."""
    turn = Turn(way_to(root, name), keep, tuple(follow))
    if why := not_free(root, keep):
        raise EditError(why)
    own = beside(root, name)
    if other := next((one for one in turn.follow if one not in own), None):
        raise EditError(f"{other} is no scenario that starts from the project" + (f": {', '.join(own)}" if own else ""))
    return turn


def way_to(root: Path, name: str) -> tuple[str, ...]:
    """The scenarios on the way from the project down to one that is to be the project; an error where it can't be."""
    if scenarios.is_path(name):
        raise EditError(f"{name} is a file: name a scenario of the project, as `choicegraph promote 2050`")
    decl = ProjectDecl.load(root, scenario=name)
    assert decl.scenario is not None
    path = tuple(layer.name for layer in decl.scenario.layers)
    if problems := scenarios.problems(decl.chain):
        raise EditError("the project has a scenario that can't be read: " + "; ".join(problems))
    every = {c.name: c for c in columns_of(root)}
    if why := _not_movable(root, [every[one] for one in path], decl):
        raise EditError(why)
    if going := next((r["name"] for r in runs.list_runs(root) if runs.going(r["meta"])), None):
        raise EditError(f"the run {going} is still going: wait until it ends, or stop it")
    return path


def _not_movable(root: Path, path: list[Column], decl: ProjectDecl) -> str:
    """Why these scenarios, on the way down to one, can't change places with the project; "" when they can."""
    last = path[-1]
    if not (root / last.rel).is_file():
        return f"{last.name} is of a project that this one extends: copy it, and make the copy the project"
    if any((layer.folder / last.rel).is_file() for layer in decl.chain[1:]):
        return (
            f"a project that this one extends has a scenario {last.name} too, which would come in its place: give this one "
            "another name first"
        )
    for column in path:
        if (made := sheet._maker(column)) and made["kind"] != "search":  # what a search found is nobody's to accept
            return f"{column.name} holds what the {made['kind']} {made['name']} found: accept that first, or copy the scenario"
    here = local.read(root).options
    for column in path:
        for option in sheet._mapping(column.raw, OPTIONS):
            if option in here:
                return (
                    f"local.yaml sets {option}, which would hide what {column.name} says of it: take it out there first"
                )
    return outside(root, decl)


def not_free(root: Path, name: str) -> str:
    """Why what the project was can't be a scenario of this name; "" when it can."""
    if not sheet._NAME.fullmatch(name) or name.endswith((".yaml", ".yml")):
        return "say what the project is called as a scenario from then on: letters, digits, '-', '_' and '.', such as today"
    if name.lower() in {other.lower() for other in scenarios.names(extends.resolve(root).chain)}:
        return f"the project has a scenario {name} already: another name for what the project is now"
    if name == runs.DEFAULT_NAME or runs.run_folder(root, name).exists():
        return f"runs/{name} is a run of the project already: another name for what the project is now"
    return ""


# ---------------------------------------------------------------------- the studies
def _studies(files: Files, turn: Turn) -> list[str]:
    """The studies that ran the scenario run what the project was in its place, as they compare each with the project."""
    out = []
    for path in _files_of(files.folder / "studies"):
        rel = f"studies/{path.name}"
        text = files.text(rel)
        if (now := sheet._names_it(text, turn.path[-1], turn.keep)) != text:
            files.put(rel, now)
            out.append(path.stem)
    return out


def _files_of(folder: Path) -> Iterable[Path]:
    return sorted(folder.glob("*.yaml"))


def matched(root: Path) -> list[str]:
    """The calibrations and the estimations of a project, which match the project itself with what was observed."""
    from ..core.estimation import estimation_file

    chain = extends.resolve(root).chain
    each = {"calibration": calibration.names(chain), "estimation": estimation_file.names(chain)}
    return [f"the {kind} {name}" for kind, names in each.items() for name in names]
