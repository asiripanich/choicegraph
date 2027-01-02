"""The specifications of an estimation in the app: the list of them, two beside each other, and writing one to the project.

    listed     every way that the estimation writes its models, each compared with one of them
    pair       two of them: what differs in their specs, which says better what people chose, their coefficients and shares
    ahead      what writing one to the project would do, in both ways, before anything is written
    replace    one put in place of the project's model, as `choicegraph estimate NAME --specification S --accept` does
    keep       one kept as a scenario, as `--keep-as` does
    undo       the last of these two taken back whole

The files of a specification are made and taken away with the other edits of an estimation (estimation_edit.py), and its terms
are changed on a page like that of a step (specification_terms.py). What is worked out is core.estimation.overview's and
writing's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from ..core.editing import change_log
from ..core.editing.file_changes import changes_between
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import Change
from ..core.estimation import (
    compare_specifications,
    estimate,
    estimation_file,
    overview,
    save_to_project,
    specifications,
)
from ..core.estimation.compare_specifications import Compared
from ..core.estimation.overview import Listed
from ..core.estimation.specifications import PROJECT, Specification
from ..core.settings import scenarios
from ..core.settings.project_settings import ProjectDecl
from ..errors import ChoicegraphError, SpecError
from .calibration_results import _cell_said, _number, _rows
from .plain_names import Words, plain_name
from .settings_folders import Texts

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded


AT_ONCE = 4  # comparisons, each with the data of two fits in memory


# ---------------------------------------------------------------------------- the list
def listed(ws: "Workspace", loaded: "_Loaded", name: str, with_: str = "") -> dict:
    """Every specification of an estimation. with_: the one that each is compared with; the project's model without it."""
    all_ = _listing(ws, name)
    fitted = [x for x in all_ if x.side is not None]
    first = next((x for x in fitted if x.name == with_), None)
    first = first or next((x for x in fitted if x.in_project), None) or next(iter(fitted), None)
    est = estimation_file.read(loaded.decl.chain, name)
    tests: dict[str, dict] = {}
    if first is not None:
        others = [x for x in fitted if x is not first]
        with ThreadPoolExecutor(AT_ONCE) as pool:  # the first time takes a second or two for each
            tests = dict(zip([x.name for x in others], pool.map(partial(_test, first), others)))
    out = []
    for x in all_:
        spec = None if x.specification is None or x.error else specifications.read(est, x.specification)
        out.append(
            {
                "name": x.name,
                "description": x.description or "",
                "state": x.state,
                "error": x.error,
                "side": None if x.side is None else asdict(x.side),
                "choices": x.choices,
                "in_project": x.in_project,
                "same_choices": x.same_choices,
                "test": tests.get(x.name),
                "steps": [] if spec is None else _steps_of(loaded, spec),
                "run": _run_of(ws, loaded, name, x),
            }
        )
    return {
        "specifications": out,
        "with": None if first is None else first.name,
        "models": [{"name": w.model, "said": plain_name(w.model.rpartition(".")[2])} for w in est.models],
        "undo": _undo_of(ws, name),
    }


def _listing(ws: "Workspace", name: str) -> list[Listed]:
    """The specifications of an estimation, each looked at again only when its files, those of the project or its fit are
    others than the last time."""
    files = {p.resolve(): _stamp(p) for p in ws._watched()}
    inside = (Path("estimations") / name / specifications.FOLDER).parts

    def its(path: Path, one: str) -> bool:
        """Whether a file is not one of another specification."""
        at = next((i for i in range(len(path.parts)) if path.parts[i : i + 3] == inside), None)
        return at is None or path.parts[at + 3] == one

    def known(one: str, look: Callable[[], Listed]) -> Listed:
        fit = estimation_file.results(ws.root, name, None if one == PROJECT else one) / estimate.FIT
        now = (*((p, s) for p, s in files.items() if its(p, one)), _stamp(fit))
        before = ws.compared.get((name, one))
        if before is None or before[0] != now:
            before = ws.compared[name, one] = now, look()
        return before[1]

    return overview.listing(ws.root, name, known)


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        seen = path.stat()
    except OSError:
        return None
    return seen.st_mtime_ns, seen.st_size


def _steps_of(loaded: "_Loaded", spec: Specification) -> list[dict]:
    """The steps whose own spec a specification has: those whose terms can be changed in it, the first of those that share one."""
    out, seen = [], set()
    for sid, (package, index) in loaded.ids.items():
        pkg = loaded.declarations.packages[package]
        step = pkg.steps[index]
        if loaded.kind(step) != "model":
            continue
        file = f"{package}/{pkg.relative(Path(step.target)).as_posix()}"
        if file in spec.specs.files and file not in seen:
            seen.add(file)
            out.append({"id": sid, "said": plain_name(step.label)})
    return out


def _run_of(ws: "Workspace", loaded: "_Loaded", name: str, x: Listed) -> dict | None:
    """The saved run in which a specification was tried, and that of the project to read it against; None without one that
    finished."""
    from ..core.saved import runs
    from .commands import finished, tried_as

    if x.specification is None:
        return None
    run, base = tried_as(name, x.specification), runs.default_name(loaded.decl)
    there = [finished(runs.run_folder(ws.root, n)) for n in (run, base)]
    return {"name": run, "base": base} if all(there) else None


def _test(first: Listed, second: Listed) -> dict:
    """How the second stands beside the first, in a few words, over the first models that the two write
    otherwise."""
    each = overview.apart(overview.beside(first, second))
    return _in_words(each[0]) | {"more": len(each) - 1}


SURE = 1.96  # standard errors either side of a value: 95 of 100
WORSE, BETTER, EQUAL = "worse", "better", ""


def _in_words(c: Compared) -> dict:
    """What a comparison says of the second of the two. tone: whether that speaks for it."""
    if c.why is not None:
        word, tone = "Can't be compared", EQUAL
    elif c.test == compare_specifications.SAME:
        word, tone = "The same", EQUAL
    elif c.better is None:
        word, tone = "Can't tell", EQUAL
    elif c.better == "second":
        assert c.first is not None and c.second is not None
        simpler = c.test == compare_specifications.RATIO and c.second.fitted < c.first.fitted
        word, tone = ("As good, and simpler" if simpler else "Better"), BETTER
    else:
        assert c.first is not None and c.second is not None
        adds = c.test == compare_specifications.RATIO and c.second.fitted > c.first.fitted
        word, tone = ("Adds nothing", EQUAL) if adds else ("Worse", WORSE)
    return {"word": word, "tone": tone, "chance": c.chance}


# ---------------------------------------------------------------------------- two of them
def pair(ws: "Workspace", loaded: "_Loaded", name: str, first: str, second: str) -> dict:
    """Two specifications: what the second says otherwise, and once both are fitted how they compare."""
    est, all_ = estimation_file.read(loaded.decl.chain, name), _listing(ws, name)
    one, two = (_one(all_, n) for n in (first, second))
    out: dict = {
        "first": one.name,
        "second": two.name,
        "differs": _differs(
            loaded, *(None if x.specification is None else specifications.read(est, x.name) for x in (one, two))
        ),
        "compared": [],
        "same": [],  # the models that both write in the same way
        "rows": [],
        "shares": [],
    }
    if one.side is None or two.side is None:
        return out
    names = [_called(x) for x in (one, two)]
    each = overview.beside(one, two)
    told = overview.apart(each)
    out["compared"] = [{**asdict(c), **_in_words(c), "said": c.said(*names).partition(": ")[2]} for c in told]
    out["same"] = [plain_name(m.rpartition(".")[2]) for c in each if c not in told for m in c.models]
    out["rows"] = [
        _row(r, loaded.words) for r in overview.by_difference(overview.numbers(one, two)).iter_rows(named=True)
    ]
    models = [m for c in told for m in c.models]
    out["rows"].sort(key=lambda r: models.index(r["model"]))
    out["shares"] = [s for s in _shares(one, two, loaded.words) if s["model"] in models]
    return out


def _called(x: Listed) -> str:
    return "the project's model" if x.name == PROJECT else x.name


def _one(all_: Iterable[Listed], name: str) -> Listed:
    found = next((x for x in all_ if x.name == name or name == PROJECT and x.in_project), None)
    if found is None:
        raise SpecError(f"the estimation has no specification {name}")
    return found


def _differs(loaded: "_Loaded", first: Specification | None, second: Specification | None) -> list[dict]:
    """What the specs of the second say otherwise than those of the first. A spec that one of them doesn't have is the
    project's there. Their coefficients are compared by what the fits found, in the rows."""

    def text(spec: Specification | None, rel: str) -> str:
        package, _, file = rel.partition("/")
        path = (spec.specs.files.get(rel) if spec is not None else None) or loaded.declarations.packages[package].find(
            file
        )
        return "" if path is None else plain(read(path))

    rels = dict.fromkeys(
        rel for s in (first, second) if s is not None for rel in s.specs.files if rel.endswith(".yaml")
    )
    out = []
    for rel in rels:
        was, now = text(first, rel), text(second, rel)
        try:
            found = changes_between(was, now, ".yaml")
        except (yaml.YAMLError, SpecError, ValueError, LookupError):  # being edited by hand
            out.append({"file": rel, "name": "the file", "was": None, "now": None, "kind": "file"})
            continue
        out += [{"file": rel, "kind": c.kind, "name": c.name, "was": c.was, "now": c.now} for c in found]
    return out


def _row(r: Mapping[str, Any], words: Words) -> dict:
    at, _, keys = r["coefficient"].removesuffix("]").partition("[")
    index = ",".join(keys.split("/"))
    sides = {}
    for side in ("first", "second"):
        value, before = r[f"{side}_value"], _start(r[f"{side}_before"])
        sides[side] = None if r[f"{side}_fitted"] is None else {
            "value": before if value is None else value,
            "error": r[f"{side}_error"],
            "fitted": r[f"{side}_fitted"],
            "why": r[f"{side}_why"] or "",  # not
            "turned": _turned(before, value, r[f"{side}_error"]) if r[f"{side}_fitted"] else False,
        }  # fmt: skip
    said = _cell_said({"model": r["model"], "name": at, "index": index, "alt": ""}, words)
    return {"name": r["coefficient"], "said": said, "model": r["model"], **sides}


def _turned(before: float | None, value: float | None, error: float | None) -> bool:
    """Whether a fit took a coefficient to the other side of 0, surely."""
    return bool(before and value and error and value * before < 0 and abs(value) > SURE * error)


def _start(before: object) -> float | None:
    """The value that a fit began with, None for a group of several values."""
    return _number(str(before)) if before is not None else None


def _shares(one: Listed, two: Listed, words: Words) -> list[dict]:
    """What people chose and what each of the two says, by alternative."""
    out: dict[str, dict[str, dict]] = {}
    for side, x in (("first", one), ("second", two)):
        for r in _rows(x.folder / "shares.csv"):
            row = out.setdefault(r["model"], {}).setdefault(
                r["alternative"],
                {"name": r["alternative"], "said": words.name(r["alternative"], r["model"]), "observed": _number(r["observed"]), "first": None, "second": None},
            )  # fmt: skip
            row[side] = _number(r["fitted"])
    return [{"model": m, "said": plain_name(m), "rows": [*rows.values()]} for m, rows in out.items()]


# ---------------------------------------------------------------------------- writing one to the project
def ahead(ws: "Workspace", loaded: "_Loaded", name: str, one: str) -> dict:
    """What replacing the project's model with a specification does and leaves to do, and what keeping it as a scenario
    does. An `error` where it can't be written so."""
    fit = save_to_project.fit_of(ws.root, name, one)
    out: dict = {"same_model": save_to_project.SAME_MODEL, "scenarios": len(scenarios.names(loaded.decl.chain))}
    try:
        it = save_to_project.replacing(ws.root, fit)
        out["replace"] = {"lines": it.lines, "after": it.after, "kept": it.kept, "error": None}
    except ChoicegraphError as exc:
        out["replace"] = {"lines": [], "after": [], "kept": "", "error": str(exc)}
    free, k = one, 2
    while True:
        try:
            save_to_project.not_taken(loaded.decl, free)
            break
        except SpecError:
            free, k = f"{one}_{k}", k + 1
    files = save_to_project.scenario_files(fit, free)
    return out | {"keep": {"name": free, "files": [f"{scenarios.FOLDER}/{rel}" for rel in files]}}


def _page(name: str) -> tuple[str, str]:
    """What the session keeps the writings of an estimation under, so that one can be taken back whole."""
    return f"estimations/{name}", specifications.FOLDER


def _undo_of(ws: "Workspace", name: str) -> bool:
    return bool(ws.session.last(_page(name)))


def replace(ws: "Workspace", name: str, one: str) -> dict:
    """A specification put in place of the project's model. Answers with what was done and what to do then."""
    _nothing_goes(ws)
    it = save_to_project.replacing(ws.root, save_to_project.fit_of(ws.root, name, one))
    texts = Texts()
    for path, data in it.texts.items():
        texts.put(path, None if data is None else data.decode("utf-8"))

    def write(changes: list[Change]) -> None:
        ws.session.write(changes)
        it.right()

    with change_log.written(ws.root, change_log.ESTIMATED, one), ws.session.edit_of(_page(name)):
        ws._write_if_it_loads(texts.changes, write)
    it.copy_results()
    return {"name": name, "done": it.lines, "after": it.after, "kept": it.kept, "changes": ws.changes()}


def keep(ws: "Workspace", name: str, one: str, scenario: str, description: str = "") -> dict:
    """A specification kept as a scenario of the project."""
    decl = ProjectDecl.load(ws.root)
    save_to_project.not_taken(decl, scenario)
    files = save_to_project.scenario_files(save_to_project.fit_of(ws.root, name, one), scenario, description)
    texts = Texts()
    for rel, text in files.items():
        texts.put(Path(ws.root).resolve() / scenarios.FOLDER / rel, text)

    def write(changes: list[Change]) -> None:
        ws.session.write(changes)
        ProjectDecl.load(ws.root, scenario=scenario).declarations()

    kept = f"kept as the scenario {scenario}"
    with change_log.written(ws.root, change_log.ESTIMATED, kept), ws.session.edit_of(_page(name)):
        ws._write_if_it_loads(texts.changes, write)
    done = [f"{scenarios.FOLDER}/{rel}" for rel in files]
    return {
        "name": name,
        "scenario": scenario,
        "done": done,
        "after": [save_to_project.SAME_MODEL],
        "changes": ws.changes(),
    }


def undo(ws: "Workspace", name: str) -> dict:
    changes = ws.session.last(_page(name))
    if not changes:
        raise SpecError("its files have changed since, so it can't be taken back whole: see the changes on Models")
    ws._write_if_it_loads(changes, partial(ws.session.turn, _page(name), False))
    return {"name": name, "changes": ws.changes()}


def _nothing_goes(ws: "Workspace") -> None:
    if ws.estimating.running():
        raise SpecError("an estimation is going; write to the project once it has ended")
