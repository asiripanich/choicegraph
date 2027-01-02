"""What the app's screens show, read from the project's files: the run order, one step, its model, and whether
it fits. Every answer is plain JSON (dicts and lists).

A step is named `package.label`, as a saved run names it (core.packages.run_order.step_id). The run order is
`describe()`'s plan, the one check and `run` use; whether a step fits is what check says about it. The files are
read again whenever one of the project's own files (or a parent's, through `extends:`) has changed, so an edit
made by hand or by an agent shows on the next request.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .. import running_version
from .._yaml import NOT_YAML, load_yaml, with_names
from ..core.editing import new_defaults
from ..core.editing.change_log import ChangeLog
from ..core.editing.files import plain, read, settings_files
from ..core.editing.spec_edits import Change, EditError, NotRead, Session, change
from ..core.packages.run_order import label_in, name_in_list, package_of
from ..errors import ChoicegraphError, SpecError
from ..spec_files import named_file
from ..yaml_lines import key_lines, shown
from .plain_names import Words, plain_name, words_for
from .settings import GONE, kind_of
from .step_settings import settings_of, starter_value

PRICES = "shadow_pricing"  # the setting of a step that says how its spec's shadow prices are found
BESIDE = ("calibrations", "estimations", "validation")  # the folders of settings that the run does not read
_GONE = object()  # Workspace._order: the project's own steps: has no entry for the step

if TYPE_CHECKING:
    from ..core.check.graph import SystemGraph
    from ..core.check.missing_files import ToGet
    from ..core.check.problems import Problem
    from ..core.editing import spec_parts
    from ..core.editing.spec_parts import Meaning, Part
    from ..core.editing.spec_reader import ModelView
    from ..core.packages.declarations import Declarations, PackageDecl, StepDecl
    from ..core.packages.step_changes import Names
    from ..core.project import Project
    from ..core.settings.project_settings import ProjectDecl
    from .background_command import Child
    from .change_history import Item
    from .number_table import Naming
    from .project_coefficients import Given
    from .promote_in_app import Turned
    from .specification_terms import Specified

# the edits of what is no step's -> the module of this folder that has a function of that name: (workspace, step, file,
# args) -> what the page gets back
OPS = {
    "set_key": "settings",
    "set_text": "settings",
    "set_row": "step_settings",
    "set_column": "tables",
    **dict.fromkeys(("set_table", "set_skims"), "data_page"),
    **dict.fromkeys(
        (
            "set_cell",
            "new_scenario",
            "describe_scenario",
            "name_parts",
            "start_scenario",
            "rename_scenario",
            "delete_scenario",
            "set_study",
        ),
        "scenario_sheet",
    ),
    "set_numbers": "scenario_numbers",
    "keep_found": "find",
}


@dataclass
class _Loaded:
    decl: "ProjectDecl"
    declarations: "Declarations"
    graph: "SystemGraph"  # check's answer: the plan, the steps' nodes, what reads what, the problems
    ids: dict[str, tuple[str, int]]  # package.label -> (package, index)
    words: Words  # plain names, from the extensions the project's packages are of
    _names: "dict[str, Names] | None" = None
    _files: dict[Path, list[str]] | None = None
    _readers: dict[Path, dict[str, list[str]]] | None = None
    _writers: dict[str, list[str]] | None = None
    _listed: dict[str, set[str]] = field(default_factory=dict)  # a package -> Workspace.lists' answer for it
    given: "Given | None" = None  # what coefficients: says (project_coefficients.py), once it is asked for
    _below: dict | None = None
    _things: list[dict] | None = None
    _choose: list[str] | None = None
    _project: "Project | None" = None
    _numbers: "list[Item] | None" = None  # the numbers that differ from the starter's (change_history.py)
    named: "dict[str, Naming]" = field(default_factory=dict)  # a model -> what its numbers are called (number_table.py)
    _once: threading.RLock = field(default_factory=threading.RLock)  # held while `project` makes it

    def project(self) -> "Project":
        """The project with no data read, for questions that change nothing of it: it is made once, and so are its models."""
        with self._once:
            if self._project is None:
                from ..core.calibration import calibrate
                from ..core.project import Project

                self._project = Project(self.decl, None, build=False, graph=self.graph)
                with suppress(ChoicegraphError):  # one that does not read is said by whoever asks for it
                    for _, _, step in calibrate._model_steps(self._project):
                        self._project._compiled(step)
            return self._project

    def things(self) -> list[dict]:
        """What the Run form can tick: the project as it is, its scenarios and its studies (commands.things)."""
        if self._things is None:
            from .commands import things

            self._things = things(self.decl)
        return self._things

    def choose(self) -> list[str]:
        """The steps that need one choice for each chooser, so that a fractional run is refused."""
        if self._choose is None:
            packages, found = self.declarations.packages, {}
            for package, i in self.graph.plan.steps:
                step = packages[package].steps[i]
                with suppress(ChoicegraphError):  # a model that does not read is one of check's problems
                    if step.micro_only(self.declarations):
                        found[step.label] = True
            self._choose = list(found)
        return self._choose

    def files(self, ws: "Workspace") -> dict[Path, list[str]]:
        """The files of each step's model and settings -> the steps that read them."""
        if self._files is None:
            from .change_history import files_of

            self._files = files_of(ws, self)
            ws.session.steps_of.update(self._files)
        return self._files

    def readers(self) -> dict[Path, dict[str, list[str]]]:
        """Coefficients file -> name -> the steps that read it, as check counts them."""
        if self._readers is None:
            from ..core.check.unused_settings import row_readers
            from ..core.steps.step_checks import BAD_SPEC

            models = []
            for package, pkg in self.declarations.packages.items():
                for step in pkg.models:
                    with suppress(*BAD_SPEC):  # one of check's problems
                        models.append((f"{package}.{step.label}", step.load()))
            self._readers = row_readers(models)
        return self._readers

    def below(self) -> dict:
        """What project.yaml of the project that this one extends says, over those it extends itself; {} for none."""
        if self._below is None:
            from ..core.settings.extends import resolve

            chain = self.decl.chain
            self._below = resolve(chain[1].folder).raw if len(chain) > 1 else {}
        return self._below

    def writers(self) -> dict[str, list[str]]:
        """`table.column` -> every step of the run that writes it."""
        if self._writers is None:
            self._writers = {}
            for sid, (package, index) in self.ids.items():
                node = self.graph.nodes.get(f"s:{package}:{index}")
                for column in node.writes if node else ():
                    self._writers.setdefault(column, []).append(sid)
        return self._writers

    @staticmethod
    def kind(step: "StepDecl") -> str:
        return Workspace._kind(step)

    def step_names(self) -> "dict[str, Names]":
        """The names each package's steps go by, for a step that steps: names without its package."""
        if self._names is None:
            from ..core.packages.extensions import package_roots
            from ..core.steps.package_files import step_names

            self._names = {p: step_names(p, package_roots(self.decl.folders, p)) for p in self.decl.packages}
        return self._names


@dataclass
class _State:
    signature: str  # of its files
    error: str | None = None  # project.yaml or a package could not be read at all
    loaded: _Loaded | None = None  # None when error is set
    checked: bool = True  # False: read again after an edit, with check's answer from before it
    lacks: "list[ToGet]" = field(default_factory=list)  # what a run needed and did not find when it was read


@dataclass
class _Fault:
    """One of check's problems."""

    text: str
    steps: list[str]  # the steps to mend it in
    readers: list[str]  # those that only read a file it is in, such as the mode choice a logsum comes from


@dataclass
class _Opened:
    """The spec of a model step that the app shows: the step's own, or another one that it reads."""

    own: "ModelView"  # the step's own
    view: "ModelView"
    file: Path
    files: dict[str, Path]  # every spec of the step by its name, its own first
    names: "spec_parts.Names"  # what the names in the one that is shown mean


def _stamp(files: str, lacks: "list[ToGet]") -> str:
    """The signature the page compares: of the project's files, and of what a run lacks."""
    return f"{files} {hashlib.sha1(repr(lacks).encode()).hexdigest()}" if lacks else files


class Workspace:
    """One project, read for the app."""

    def __init__(self, root: str | Path, flow: str | None = None) -> None:
        self.root = Path(root).resolve()
        if not (self.root / "project.yaml").exists():
            raise SpecError(f"{root}: no project.yaml")
        self.flow = flow
        self._flows: dict[str, Workspace] = {}  # flow -> the project read with that one, for the Run screen
        self.specified: dict[
            tuple[str, str], Specified
        ] = {}  # an estimation and one of its specifications -> the project with it
        self.compared: dict[
            tuple[str, str], tuple
        ] = {}  # the same -> (its files, what its fit found), for the list of them
        self._state: _State | None = None
        self._folders: list[Path] = [self.root]
        self._answering = False  # in an edit: its answer may come before check has checked the project again
        self._lock = threading.RLock()  # held while the files are read, and from reading to writing in an edit
        self._checking = threading.Lock()  # held while check checks the project after an edit; never inside _lock
        self.session = Session()  # what the app has written, to show as lines and to undo
        self._log = ChangeLog(self.root)  # a reader of its own: it waits for no edit that holds the log
        self.base: new_defaults.Base | None = (
            None  # what the changes are counted from; None: no log yet, so from when the app started
        )
        self.turned: Turned | None = None  # a scenario that the app made the project, until it is another's turn
        from .compare_activitysim import Against
        from .data_check import Checking
        from .fetch_files import Getting
        from .run_estimation import Estimating
        from .run_queue import Runner
        from .run_validation import Validating

        self.runner = Runner(self.root)  # the run the app started, if any
        self.beside: list[Child] = []  # what the app starts that is no run, one of them at a time
        self.estimating = Estimating(self.root, self.runner, self.beside)
        self.validating = Validating(self.root, self.runner, "the validation", self.beside)
        self.against = Against(self.root, self.runner, self.beside)  # the comparison with an ActivitySim run
        self.getting = Getting(self.root, self.runner, self.beside)  # a command of fetch: that brings files
        self.checking = Checking(self.root, self.runner, self.beside)  # the check of the input data

    # ------------------------------------------------------------------ reading
    def signature(self) -> str:
        """Changes when any config file of the project, or of a project it extends, changes, and when something that a run
        needs arrives: check then reads the input files' columns."""
        state = self._state
        return _stamp(self._files_signature(), self._lacks(state.loaded if state is not None else None))

    def as_read(self) -> str:
        """The signature of the project as it was last read: after an edit, the one with what the edit wrote."""
        with self._lock:
            state = self._current()
            return _stamp(state.signature, state.lacks)

    def _files_signature(self, without: Collection[Path] = ()) -> str:
        h = hashlib.sha1()
        for p in self._watched():
            if p in without:
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            h.update(f"{p}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
        return h.hexdigest()

    def _beside(self, path: Path) -> bool:
        """Whether a file is of one of the project's calibrations or estimations, or of its validation, which no step of
        the run reads."""
        return path.is_relative_to(self.root) and path.relative_to(self.root).parts[0] in BESIDE

    def changed_since(self, when: float) -> bool:
        """Whether a config file of the project, or of one it extends, was written after `when`."""
        for p in self._watched():
            with suppress(OSError):
                if p.stat().st_mtime > when:
                    return True
        return False

    def _lacks(self, loaded: _Loaded | None) -> "list[ToGet]":
        """What a run needs and does not find now, whenever the project was read. While the app brings some of it, what it lacked
        before: a file that is there by then may not be whole yet."""
        from ..core.check.missing_files import to_get

        if self.getting.running():
            return self.getting.lacks
        return [] if loaded is None else to_get(loaded.graph, loaded.declarations, loaded.decl, loaded.decl.options)

    def _watched(self) -> Iterator[Path]:
        """Every config file of the project and of the projects it extends."""
        from ..core.saved.runs import run_folder

        try:  # runs_dir: of local.yaml may name another folder of the project, whose runs hold copies of the config
            runs = [run_folder(self.root, None).parent]
        except (SpecError, OSError):  # local.yaml does not read; loading the project says so
            runs = []
        for folder in self._folders:
            yield from settings_files(folder, runs)

    def state(self) -> _State:
        """The project as its files are now. After an edit, check checks it again here; an edit meanwhile doesn't wait."""
        with self._lock:
            state = self._current()
            if state.checked or self._answering:
                return state
        with self._checking:  # one check at a time; the ones that waited find it done
            for _ in range(3):  # again when the files changed during the check
                with self._lock:
                    state = self._current()
                if state.checked:
                    return state
                checked = self._read(state.signature)
                with self._lock:
                    if self._files_signature() == checked.signature:
                        self._state = checked
                        return checked
        with self._lock:
            return self._current()

    def _current(self) -> _State:
        """What was last read, or the files read now when they have changed since. Called holding the lock."""
        sig = self._files_signature()
        state = self._state
        if state is None or state.signature != sig or state.lacks != self._lacks(state.loaded):
            self._count()
            state = self._state = self._read(sig)
            loaded = state.loaded
            folders = [layer.folder.resolve() for layer in loaded.decl.chain] if loaded else []
            if folders and folders != self._folders:
                self._folders = folders
                state.signature = self._files_signature()
        return state

    def _count(self) -> None:
        """Count what changed from the base that the change log has, when it has one."""
        from ..core.editing.change_log import _reads, _stands_in_for

        log = self._log
        try:
            self.base = base = new_defaults.counted(log)
            now = {} if base is None else log.now()
        except OSError:
            return
        if base is None:
            return

        def came(path: Path) -> str | None:
            rel = path.relative_to(self.root)
            kind = kind_of(rel.as_posix())
            if kind in ("constants", "entities") or rel.suffix == ".csv" and rel.parts[0] != "packages":
                return ""  # it only says what is otherwise, so each of its lines is a change
            if (held := _stands_in_for(self.root, rel)) is not None:
                return held
            text = new_defaults.first_held(log, rel.as_posix())
            return "\n".join(text) if isinstance(text, list) else None

        began = dict(base.files)
        for rel, text in base.files.items():
            if text != now.get(rel) and not _reads(rel, text):
                began[rel] = new_defaults.first_that_reads(log, base, rel) or text
        whole = [r for r in {**began, **now} if not any(isinstance(x.get(r), str) for x in (began, now))]
        then, is_now = ({self.root / r: "\n".join(x[r]) for r in whole if r in x} for x in (began, now))
        self.session.count_from(then, is_now, came)

    def from_starter(self, loaded: _Loaded) -> bool:
        """Whether changes are counted from the project that this one extends: until it has defaults of its own."""
        return len(loaded.decl.chain) > 1 and (self.base is None or self.base.mark is None)

    def _decl(self) -> "ProjectDecl":
        from ..core.settings.project_settings import ProjectDecl

        return ProjectDecl.load(self.root, flow=self.flow)

    def _reread(self) -> None:
        """After an edit: the files as they are now, with check's answer from before it, so that the edit shows at once;
        the next question has the project checked again. An edit of the steps themselves is read whole."""
        old = self._state.loaded if self._state is not None else None
        self._count()
        self._state = None  # unless the files read below, the whole reading says what is wrong
        if old is None:
            return
        try:
            decl = self._decl()
            declarations = decl.declarations()
        except (yaml.YAMLError, SpecError, OSError, KeyError, ValueError, TypeError):
            return
        if _run_of(old.declarations) != _run_of(declarations) or old.decl.flows != decl.flows:
            return
        loaded = _Loaded(decl, declarations, old.graph, old.ids, old.words, _listed=old._listed)
        self._state = _State(self._files_signature(), loaded=loaded, checked=False, lacks=self._lacks(loaded))

    @contextmanager
    def _at_once(self) -> Iterator[None]:
        """Inside the block, holding the lock, what an edit answers with may be from before check's next check."""
        with self._lock:
            before, self._answering = self._answering, True  # one such block may stand in another
            try:
                yield
            finally:
                self._answering = before

    @contextmanager
    def writing(self) -> Iterator[None]:
        """Held from reading a file to writing it, so two edits at once are both kept."""
        with self._lock:
            yield

    def _read(self, sig: str) -> _State:
        from ..core.check.graph import describe
        from ..core.packages.run_order import step_id

        try:
            decl = self._decl()
            graph = describe(self.root, decl=decl)
            declarations = decl.declarations()
        except yaml.YAMLError as exc:  # a file being edited by hand
            return _State(sig, error=self._unreadable() or str(exc))
        except (SpecError, OSError, KeyError, ValueError, TypeError) as exc:
            return _State(sig, error=shorter(str(exc), self.root))
        if any(NOT_YAML in p for p in graph.problems):  # check goes on without the file; the page keeps what it shows
            return _State(sig, error=self._unreadable() or graph.problems[0])
        folders = [Path(root) for p in declarations.packages.values() for root in p.roots]
        try:
            words = words_for(folders)
        except yaml.YAMLError as exc:
            return _State(sig, error=self._unreadable() or str(exc))
        ids = {step_id(declarations.packages[p].steps[i]): (p, i) for p, i in graph.plan.steps}
        loaded = _Loaded(decl, declarations, graph, ids, words)
        return _State(sig, loaded=loaded, lacks=self._lacks(loaded))

    def _unreadable(self) -> str:
        """The first YAML file of the project, or of one it extends, that does not read, with the line and why."""
        for path in self._watched():
            if path.suffix not in (".yaml", ".yml"):
                continue
            try:
                load_yaml(plain(read(path)))
            except yaml.MarkedYAMLError as exc:
                line = f":{exc.problem_mark.line + 1}" if exc.problem_mark else ""
                return f"{shorter(str(path), self.root)}{line}: {exc.problem or 'not YAML'}"
            except (yaml.YAMLError, OSError, ValueError) as exc:
                return f"{shorter(str(path), self.root)}: {exc}"
        return ""

    def _shown(self, path: str | Path) -> str:
        """A path relative to the project when it is inside it, else relative to the project it extends that holds
        it, named as `extends:` names it ("activitysim/mtc: packages/..."), else whole."""
        p = Path(path).resolve()
        if p.is_relative_to(self.root):
            return p.relative_to(self.root).as_posix()
        loaded = self._state.loaded if self._state is not None else None
        for layer in loaded.decl.chain[1:] if loaded else []:
            if p.is_relative_to(layer.folder.resolve()):
                return f"{layer.label}: {p.relative_to(layer.folder.resolve()).as_posix()}"
        return p.as_posix()

    def _faults(self, loaded: _Loaded) -> list[_Fault]:
        """Check's problems, each once: two steps that use one spec have the same one."""
        graph = loaded.graph
        out: dict[str, _Fault] = {}
        for p in graph.problems:
            at, touched = [], []
            for sid, (package, index) in loaded.ids.items():
                step = loaded.declarations.packages[package].steps[index]
                own = shown(step.file) if step.folder and step.file else None
                if p.step == f"s:{package}:{index}" or p.step is None and own and p.file == own:
                    at.append(sid)
                elif re.search(rf", which {re.escape(step.label)} reads| first by {re.escape(step.label)}$", p):
                    at.append(sid)  # a column or a table nobody has, at the first step to read it
                elif own and p.file == own:
                    at.append(sid)  # two steps in one file
                elif p in graph.problems_of(f"s:{package}:{index}"):
                    touched.append(sid)
            if not at:  # of no step's own file: those that read it have to show it
                at, touched = touched, []
            text = self._fault_text(loaded, p, at)
            fault = out.setdefault(text, _Fault(text, [], []))
            fault.steps += [s for s in at if s not in fault.steps]
            fault.readers += [s for s in touched if s not in fault.readers]
        for fault in out.values():
            fault.readers = [s for s in fault.readers if s not in fault.steps]
        return list(out.values())

    def _fault_text(self, loaded: _Loaded, p: "Problem", at: list[str]) -> str:
        """What is wrong, without the step's place in its package, and (the file) as the page names files."""
        said, where = str(p), ""
        if p.file:
            line = f":{p.line}" if p.line else ""
            said = said.removeprefix(f"{p.file}{line}: ")
            where = f" ({self._shown(p.file) if Path(p.file).exists() else p.file}{line})"
        said = re.sub(r"^\w+\.steps\[\d+\](?: \S+)?: ", "", said)
        for sid in at:
            said = said.removeprefix(f"{label_in(sid)}: ")
        for layer in loaded.decl.chain[1:]:
            for folder in (str(layer.folder.resolve()), shown(layer.folder)):
                said = _within(said, folder, f"{layer.label}: ")
        return shorter(said, self.root) + where

    def owned(self, path: str | Path) -> bool:
        return Path(path).resolve().is_relative_to(self.root)

    # ------------------------------------------------------------------ answers
    def project(self) -> dict:
        from . import fetch_files, open_folder

        s = self.state()
        out: dict = {
            "root": str(self.root),
            "folder": open_folder.said(self.root),
            "name": self.root.name,
            "error": s.error,
            "signature": _stamp(s.signature, s.lacks),
            **running_version.said(),
        }
        if s.loaded is not None:
            decl, graph = s.loaded.decl, s.loaded.graph
            out.update(
                name=decl.name,
                extends=[layer.label for layer in decl.chain[1:]],
                flow=graph.flow,
                flows=list(decl.flows),
                order=graph.order_text,
                problems=[{"text": f.text, "steps": f.steps} for f in self._faults(s.loaded)],
                to_get=[fetch_files.said(self, t) for t in s.lacks],
                choose=s.loaded.choose(),
            )
        return out

    def steps(self) -> dict:
        """The run order: every step in the order it runs, with its stage and loop."""

        from . import loop_settings
        from .removed_steps import left_out

        loaded = self.state().loaded
        if loaded is None:
            return {"error": self.state().error, "steps": [], "loops": [], "taken_out": []}
        plan = loaded.graph.plan
        at = [sid for f in self._faults(loaded) for sid in f.steps]
        steps = []
        scopes = {name: "stage" if self._in_place(loaded, name) else "package" for name in loaded.declarations.packages}
        for k, (package, index) in enumerate(plan.steps):
            step = loaded.declarations.packages[package].steps[index]
            loop = plan.loop_of(k)
            steps.append(
                {
                    "id": f"{package}.{step.label}",
                    "position": k,
                    "number": k + 1,
                    "index": index,
                    "package": package,
                    "label": step.label,
                    "kind": self._kind(step),
                    "stage": plan.stages[k],
                    "loop": None if loop is None else loop.name,
                    "problems": at.count(f"{package}.{step.label}"),
                    "scope": scopes[package],
                    "list": {"owned": scopes[package] == "stage"} if step.file else None,
                }
            )
        taken_out = [
            {"id": name, "package": package_of(name), "label": label_in(name)}
            for name, change in self._own_changes(loaded).items()
            if change is None
        ]
        taken_out += [{"id": sid, "package": package_of(sid), "label": label_in(sid)} for sid in left_out(self, loaded)]
        copied = loop_settings.inherited(self, loaded) if plan.loops else None
        over = [
            {
                "name": lp.name,
                "first": lp.first,
                "last": lp.last,
                **{
                    key: loop_settings.shown(value, key)
                    for key, value in loop_settings.settings_of(lp.settings).items()
                },
                "from": copied,
            }
            for lp in plan.loops
        ]
        return {"error": None, "steps": steps, "loops": over, "taken_out": taken_out}

    def graph(self, flow: str | None = None) -> dict:
        """The model system as the Run screen draws it, the id each of its steps has in the app, and what is wrong with
        a step. flow: of another flow of run: than the app shows."""
        from ..core.check.draw_graph import as_dict
        from ..core.packages.step_dependencies import node_id

        if (other := self.on_flow(flow)) is not self:
            return other.graph()
        state = self.state()
        if state.loaded is None:
            return {"error": state.error}
        loaded = state.loaded
        ids = {node_id(package, index): sid for sid, (package, index) in loaded.ids.items()}
        wrong: dict[str, list[str]] = {}
        for fault in self._faults(loaded):
            for sid in fault.steps:
                wrong.setdefault(sid, []).append(fault.text)
        marks = {node: "\n".join(wrong[sid]) for node, sid in ids.items() if sid in wrong}
        return {"error": None, "graph": as_dict(loaded.graph), "ids": ids, "marks": marks}

    @staticmethod
    def _kind(step: "StepDecl") -> str:
        """What the page calls the step: a choice model, a step of an extension's code, or the project's own code."""
        from ..core.steps.steps import PythonStep, ShippedStep

        if _is_model(step):
            return "model"
        if isinstance(step, ShippedStep):
            return "code"
        return "own code" if isinstance(step, PythonStep) else "matrices"

    def step(self, step_id: str, file: str | None = None) -> dict:
        """One step: where it runs, what it reads and writes, whether it fits, its settings, and its model (the
        spec `file`, a path relative to the step's own spec, else the step's own spec)."""
        from ..core.editing.spec_parts import sets_of
        from . import model_numbers
        from .formula_names import Vocabulary
        from .model_table import lay_out, nests_of
        from .option_formulas import option_formulas
        from .step_description import io_tables, sentence

        state = self.state()
        loaded = state.loaded
        if loaded is None:
            return {"error": state.error, "unread": True}  # the project, not this step: the page keeps what it shows
        if step_id not in loaded.ids:
            return {"error": f"the run has no step {step_id}"}
        graph = loaded.graph
        package, index = loaded.ids[step_id]
        pkg = loaded.declarations.packages[package]
        step = pkg.steps[index]
        node = graph.nodes.get(f"s:{package}:{index}")
        position = graph.plan.position(package, index)
        loop = None if position is None else graph.plan.loop_of(position)
        feeds = _feeds(graph, f"s:{package}:{index}", _nodes(loaded))
        faults = self._faults(loaded)
        told = str((self._own_changes(loaded).get(step_id) or {}).get("description") or "")
        out: dict = {
            "error": None,
            "id": step_id,
            "package": package,
            "label": step.label,
            "kind": self._kind(step),
            "stage": step.stage,
            "loop": None if loop is None else loop.name,
            "declared": {"file": self._shown(step.file) if step.file else None, "line": step.line},
            "says": sentence(loaded.words, step.label, step, list(node.detail[:1]) if node else [], told),
            "uses": str(step.options.get("use") or step.target),
            "writes": list(node.writes) if node else [],
            "reads_from": feeds["from"],
            "read_by": feeds["to"],
            "problems": [f.text for f in faults if step_id in f.steps],
            "reads_unfit": list(dict.fromkeys(sid for f in faults if step_id in f.readers for sid in f.steps)),
            "checked": state.checked,
            "settings": settings_of(self, loaded, package, step),
            "list": self._list_json(loaded, package, index, step) if step.file else None,
            "model": None,
            "files": [],
            **self._turns(step_id, ""),
        }
        if not _is_model(step):
            out["io"] = io_tables(step, loaded.declarations, loaded.words, feeds, loaded.writers())
            return out
        opened = self.opened(loaded, step_id, file, feeds)
        if opened is None:
            return {**out, "error": f"{step_id} reads no spec {file}"}
        own, view, wanted, files, names_in = opened.own, opened.view, opened.file, opened.files, opened.names
        out["files"] = [
            {
                "file": name, "shown": self._shown(f), "owned": self.owned(f), "open": f == wanted,
                "role": own.roles.get(name, ""), "borrowed": name in own.borrowed, "count": _entries_in(f), "name": _table_name(own.roles.get(name, ""), own.raw),
            }
            for name, f in files.items()
        ]  # fmt: skip
        out |= self._turns(step_id, next(f["file"] for f in out["files"] if f["open"]))
        words, folders = loaded.words, tuple(pkg.roots)

        def beside(name: str) -> Path | None:
            found = named_file(wanted, name, folders)
            return found if found.exists() else None

        sheet = lay_out(view, words, step.label, beside, self._shown, names_in)
        for key in sheet["keys"] if sheet is not None and sheet["shape"] == "shares" else ():
            key["standard"] = names_in.standard(key["key"])
            if not key["written"]:
                key["source"] = key["standard"]
            key["steps"], key["inputs"] = names_in.sources(key["key"], key["source"])
        formulas = option_formulas(view, names_in)
        in_words = Vocabulary(names_in, words, [t.text for t in view.terms])
        in_words.mark()
        view.names = names_in.json()
        model = view.to_json()
        model["whose"] = {w: in_words.whose[w] for w in sorted({m.whose for m in names_in.found.values()})}
        model["sheet"] = sheet
        model["formulas"] = formulas
        model["options"] = [{"code": a, "name": words.name(a, step.label)} for a in view.alternatives]
        model["sets"] = sets_of(view.raw)
        model["brief"] = {k: self._brief(loaded, view.parts, k, v) for k, v in names_in.found.items()}
        model["tree"] = nests_of(view, words, step.label)
        csv = Path(view.coefficients_path).resolve() if view.coefficients_path else None
        if sheet is not None and csv and sheet.get("unused"):
            # a row that no term of this spec names may be read all the same: by another step that shares the CSV, or
            # by this one outside its terms (no other step then)
            read = loaded.readers().get(csv, {})
            names = {i: view.rows[i].name for i in sheet["unused"]}
            sheet["elsewhere"] = [
                {"row": i, "steps": [s for s in read[n] if s != step_id]} for i, n in names.items() if n in read
            ]
            sheet["unused"] = [i for i, n in names.items() if n not in read]
        belongs = loaded.files(self)
        model["shared_with"] = [s for s in belongs.get(csv, []) if s != step_id] if csv else []
        model["spec_shared_with"] = [s for s in belongs.get(wanted.resolve(), []) if s != step_id]
        model["owned"] = self.owned(wanted)
        model["overrides"] = self._overrides(pkg, wanted)
        model["coefficients_owned"] = csv is not None and self.owned(csv)
        model["coefficients_overrides"] = None
        if csv:
            model["coefficients_shown"] = self._shown(csv)
            model["coefficients_overrides"] = self._overrides(pkg, csv)
            model["coefficients_changed"] = model_numbers.over(self, loaded, pkg, csv)
            if not self.owned(csv):
                model["numbers_go_to"] = model_numbers.goes_to(self, loaded, pkg, csv, step.label)
        out["model"] = model
        return out

    def opened(self, loaded: _Loaded, step_id: str, file: str | None, feeds: dict | None = None) -> _Opened | None:
        """The spec of a model step that the app shows, `file` or its own, read with what its names mean; None when the step
        has no such spec."""
        from ..core.editing.spec_parts import Names, choosers, given_by
        from ..core.editing.spec_reader import read_model, tokens
        from . import model_numbers

        package, index = loaded.ids.get(step_id, ("", 0))
        pkg = loaded.declarations.packages.get(package)
        if pkg is None or not _is_model(pkg.steps[index]):
            return None
        spec = Path(pkg.steps[index].target)

        def model_of(file: Path) -> "ModelView":
            rows_of = partial(model_numbers.rows_of, self, loaded, pkg)
            return read_model(file, lambda name: _coefficients(pkg, file, name), self._shown(file), rows_of)

        own = model_of(spec)
        folders = tuple(pkg.roots)  # a run looks in all of them, so a project may hold its own copy of one spec only
        files = {spec.name: spec, **{name: named_file(spec, name, folders) for name in own.related}}
        if file is None and "interactions" in own.raw:  # a household's joint choice: open on what each member adds
            file = next((n for n, role in own.roles.items() if role == "member_model" and n in files), None)
        if (file or spec.name) not in files:
            return None
        wanted = files[file or spec.name]
        view = own if wanted == spec else model_of(wanted)
        if feeds is None:
            feeds = _feeds(loaded.graph, f"s:{package}:{index}", _nodes(loaded))
        written: dict[str, list[str]] = {}
        for d in feeds["from"]:
            for column in d["columns"] if d["step"] else ():
                written.setdefault(column, []).append(d["step"])
        constants = loaded.decl.constants
        names = Names(
            view.raw,
            view.parts,
            tokens,
            loaded.declarations,
            constants.values,
            constants.origins,
            written,
            (choosers(view.raw) if str(file) not in own.borrowed else None) or choosers(own.raw),
            given_by(own.raw, str(file)) if str(file) in own.borrowed else None,
        )
        view.explain(names)
        return _Opened(own, view, wanted, files, names)

    @staticmethod
    def _brief(loaded: _Loaded, parts: "list[Part]", name: str, meaning: "Meaning") -> str:
        """A name in an expression in a few words, for the line under a term."""
        from .step_description import meaning as column_meaning

        said = loaded.words.data.get(name)
        if said:
            return said
        if len(meaning.parts) == 1:
            return parts[meaning.parts[0]].text
        if meaning.parts and meaning.kind == "attribute":
            return "a formula for each alternative"
        if meaning.column:
            said = column_meaning(loaded.declarations, loaded.words, *meaning.column)
        if not said and meaning.formula:
            said = "".join(t.text for t in meaning.formula)
        if not said and meaning.steps:
            said = "written by " + ", ".join(label_in(s) for s in meaning.steps[:2])
        return said or ("" if meaning.kind == "column" and meaning.column else meaning.says)

    def _overrides(self, pkg, path: Path) -> str | None:
        """The starter's file that the project's own copy at `path` stands in for, or None."""
        if not self.owned(path):
            return None
        try:
            rel = pkg.relative(path)
        except SpecError:
            return None
        below = [r / rel for r in pkg.roots if not Path(r).resolve().is_relative_to(self.root) and (r / rel).exists()]
        return self._shown(below[0]) if below else None

    # ------------------------------------------------------------------ edits
    def _spec_of(self, step_id: str, file: str | None) -> tuple:
        """(package, spec, coefficients CSV) of a model step's spec `file` (None: its own spec)."""
        loaded = self.state().loaded
        if loaded is None:
            raise EditError(self.state().error or "the project could not be read")
        if step_id not in loaded.ids:
            raise EditError(f"the run has no step {step_id}")
        package, index = loaded.ids[step_id]
        pkg = loaded.declarations.packages[package]
        step = pkg.steps[index]
        if not _is_model(step):
            raise EditError(f"{step_id} has no model spec to edit")
        own = spec = Path(step.target)
        if file and file != own.name:
            from ..core.editing.spec_reader import read_model

            if file not in read_model(own, lambda name: None, "").related:
                raise EditError(f"{step_id} reads no spec {file}")
            spec = named_file(own, file, tuple(pkg.roots))
        raw = load_yaml(plain(read(spec))) or {}
        name = with_names(raw, spec).get("coefficients") if isinstance(raw, dict) else None
        return pkg, spec, (_coefficients(pkg, spec, name) if isinstance(name, str) else None)

    def edit(self, step_id: str, file: str | None, op: str, args: dict) -> dict:
        """Make one edit (spec_edits.py, model_numbers.py, formula_edits.py), write it, and answer with the step as it now reads and every change so
        far."""
        if not step_id:
            return self._edit(step_id, file, op, args)
        with self._at_once(), self.session.edit_of(self._page(step_id, file)):  # which `undo` can take back whole
            return self._edit(step_id, file, op, args)

    def _edit(self, step_id: str, file: str | None, op: str, args: dict) -> dict:
        from ..core.editing.step_edits import LIST_OPS, SETTING_OPS
        from . import add_step, arrange, formula_edits, model_numbers

        if op in OPS:
            return getattr(import_module(f".{OPS[op]}", __package__), op)(self, step_id, file or "", args)
        if op in SETTING_OPS or op in LIST_OPS:
            return self.step_edit(step_id, op, args)
        if op == "set_value":
            return self._set_value(step_id, file, args)
        if op == "set_loop":
            return self._set_loop(args)
        if op == add_step.OP:
            with self._at_once():
                sid, made = add_step.added(self, self._loaded(), args)
                self._write_if_it_loads(made, self.session.write)
                self.session.made_for.update({c.path: sid for c in made if c.before is None})
                return {"added": sid, "step": self.step(sid), "changes": self.changes()}
        if op in arrange.OPS:
            with self._at_once():
                self._write_if_it_loads([arrange.edited(self, self._loaded(), op, args)], self.session.write)
                return {"changes": self.changes()}
        with self._at_once():  # held from reading the files to writing them, so two edits at once are both kept
            found = self._spec_of(step_id, file)
            plan = formula_edits.plan if op in formula_edits.OPS else model_numbers.plan
            self._write(plan(self, self._loaded(), label_in(step_id), found, op, args))
            return {"step": self.step(step_id, file), "changes": self.changes()}

    def _page(self, step_id: str, file: str | None) -> tuple[str, str]:
        """A step, and the spec that its page shows: the one that it opens with when none is named, "" where there is none."""
        loaded = None if file else self.state().loaded
        opened = None if loaded is None else self.opened(loaded, step_id, None)
        return step_id, file or (next(n for n, f in opened.files.items() if f == opened.file) if opened else "")

    def _turns(self, step_id: str, file: str) -> dict:
        """Whether the last edit of a step's page can be taken back, and one that was, made again."""
        return {k: bool(self.session.last((step_id, file), again)) for k, again in (("undo", False), ("redo", True))}

    def _loaded(self) -> _Loaded:
        loaded = self.state().loaded
        if loaded is None:
            raise EditError(self.state().error or "the project could not be read")
        return loaded

    def _write(self, changes: list[Change]) -> None:
        """Write one edit of a model and read the files again. A copy that the edit made the same as the starter's
        file again goes, so that the starter's later changes reach the project."""
        from .change_history import needless

        self._write_if_it_loads(changes, self.session.write)
        gone = needless(self, [c.path for c in changes])
        if gone:
            self.session.write(gone)
            self._reread()

    def _write_if_it_loads(
        self,
        changes: list[Change],
        write: Callable[[list[Change]], None],
        also: Callable[[], None] | None = None,
        whole: bool = False,
    ) -> None:
        """Write the changes (write: a way of the session's) and read the files again. When the project loaded before them
        and does not now, they are taken back at once and refused with the loader's reason. also: raises NotRead when a
        file that the project loads without does not read with them. whole: the files were written as text, and the reason
        says at which line of them."""
        state = self._current()
        loaded = state.loaded is not None
        # of a calibration or an estimation alone: no step reads them, so all that was read of the project stays
        beside = loaded and also is None and all(self._beside(c.path) for c in changes)
        others = self._files_signature({c.path for c in changes}) if beside else ""
        try:
            with self.session.all_or_nothing(changes):
                write(changes)
                if beside and others == self._files_signature({c.path for c in changes}):
                    state.signature = self._files_signature()
                    if state.loaded is not None:
                        state.loaded._things = None  # a study may name an estimation
                    return
                self._reread()
                if loaded and self._current().loaded is None:
                    raise EditError(self._current().error or "the project does not load with it")
                if also is not None:
                    also()
        except NotRead:
            self._state = None
            raise
        except EditError as exc:
            self._state = None
            # the line is that of a starter which the value is merged into, or of the text that was not written
            why = str(exc) if whole else re.sub(r"^\S+?:\d+: ", "", str(exc))
            what = "taken back" if write == self.session.revert else "written"
            raise EditError(f"the project would not load, so nothing was {what}: {why}") from None
        except BaseException:
            self._state = None
            raise

    def _set_value(self, step_id: str, file: str | None, args: dict) -> dict:
        """One entry of the step's spec, or of the file of a step without one, set to a value ("" takes it out)."""
        from ..core.editing.spec_edits import own_change
        from ..core.editing.step_edits import entry_value, set_value

        path = tuple(str(k) for k in args.get("path") or ())
        value = entry_value(str(args.get("value") or ""), bool(args.get("text")))
        with self._at_once():
            _, _, _, pkg, step = self._find(step_id)
            if _is_model(step):
                pkg, target, _ = self._spec_of(step_id, file)
            elif step.folder and step.file:
                target = Path(step.file)
            else:
                raise EditError(f"{step_id} has no file of its own to change")
            self._write([own_change(target, lambda text: set_value(text, path, value), pkg, self.root)])
            return {"step": self.step(step_id, file), "changes": self.changes()}

    def _set_loop(self, args: dict) -> dict:
        """A loop's most passes or the share of demand it stops under, written in project.yaml (loop_settings.py)."""
        from . import loop_settings

        was = args.get("was")
        with self._at_once():
            loaded = self.state().loaded
            if loaded is None:
                raise EditError(self.state().error or "the project could not be read")
            made = loop_settings.edited(
                self,
                loaded,
                str(args.get("loop")),
                str(args.get("key")),
                str(args.get("value", "")),
                None if was is None else str(was),
                str(args.get("flow") or "") or None,
            )
            self._write_if_it_loads([made], self.session.write)
            return {"changes": self.changes()}

    # ------------------------------------------------------------------ step settings and the step list
    def _find(self, step_id: str) -> tuple:
        loaded = self.state().loaded
        if loaded is None:
            raise EditError(self.state().error or "the project could not be read")
        if step_id not in loaded.ids:
            raise EditError(f"the run has no step {step_id}")
        package, index = loaded.ids[step_id]
        pkg = loaded.declarations.packages[package]
        return loaded, package, index, pkg, pkg.steps[index]

    def _own_changes(self, loaded: _Loaded) -> dict:
        """steps: of the project's own project.yaml, each step by its full name, <package>.<step>."""
        return self._full_names(loaded, self._steps_written())

    @staticmethod
    def _full_names(loaded: _Loaded, steps: dict) -> dict:
        from ..core.packages import step_changes

        return step_changes.full_names(steps, loaded.step_names)

    def _key(self, loaded: _Loaded, name: str) -> str:
        """How steps: of project.yaml names the step <package>.<step>: as it does already, else by the step's name
        alone where that is enough."""
        from ..core.packages import step_changes

        label = label_in(name)
        if "." in label or name in self._steps_written():
            return name
        try:
            return label if name in step_changes.full_names({label: None}, loaded.step_names) else name
        except SpecError:  # several packages have a step of that name
            return name

    def _steps_written(self) -> dict:
        """steps: of the project's own project.yaml, as written."""
        raw = load_yaml(plain(read(self.root / "project.yaml"))) or {}
        steps = raw.get("steps") if isinstance(raw, dict) else None
        return steps if isinstance(steps, dict) else {}

    def _parent_changes(self, loaded: _Loaded, package: str) -> dict:
        """steps: changes of the projects this one extends, for one package: what "the starter's value" means."""
        chain = loaded.decl.chain
        if len(chain) < 2:
            return {}
        from ..core.packages import step_changes
        from ..core.settings import extends

        raw = extends.resolve(chain[1].folder).raw
        return step_changes.parse(raw.get(step_changes.KEY), loaded.decl.packages).get(package, {})

    def _with(self, loaded: _Loaded, package: str, step: "StepDecl") -> tuple[dict, dict, dict]:
        """(with: as the project reads it, with: as the starter gives it, the project's own steps: change of the
        step), each before what the extension fills in."""
        from ..core.packages import step_changes

        item = self._item(loaded, package, step)
        mine = loaded.decl.step_changes.get(package, {}).get(step.label) or {}
        theirs = self._parent_changes(loaded, package).get(step.label) or {}
        written = dict(step_changes.merge(item, mine)).get("with") or {}  # type: ignore[call-overload]
        base = dict(step_changes.merge(item, theirs)).get("with") or {}  # type: ignore[call-overload]
        own = self._own_changes(loaded).get(f"{package}.{step.label}") or {}
        return written, base, own

    def starter_settings(self, loaded: _Loaded, step_id: str) -> tuple[dict, dict]:
        """(with:, how shadow prices are found) of a step as the project it extends has them; empty for a step that
        is not in the run."""
        if step_id not in loaded.ids:
            return {}, {}
        package, index = loaded.ids[step_id]
        step = loaded.declarations.packages[package].steps[index]
        return self._with(loaded, package, step)[1], self._prices(loaded, package, step)[0] or {}

    def starter_key(self, loaded: _Loaded, step_id: str, key: str) -> object:
        """What another key of a step is as the project it extends has it (blocks, chunk_mb); GONE where it says none."""
        package, index = loaded.ids.get(step_id, ("", -1))
        if index < 0:
            return GONE
        return starter_value(self, loaded, package, loaded.declarations.packages[package].steps[index], key)

    def _item(self, loaded: _Loaded, package: str, step: "StepDecl") -> dict:
        """The step as its files write it, before project.yaml's steps: changes it: the settings of models/<step>.yaml
        for a step listed by its name, else its item in package.yaml ({} for one that steps: writes out)."""
        from ..core.steps.package_files import _named_step

        pkg = loaded.declarations.packages[package]
        if step.folder:
            return _named_step(step.label.removeprefix("od_matrices."), package, step.label, pkg.find)[0]
        at = self._listed_at(pkg, step)
        if at is None:
            return {}
        item = _at(load_yaml(plain(read(self._list_file(pkg)))), at)
        return {"use": item} if isinstance(item, str) else dict(item)

    def _prices(self, loaded: _Loaded, package: str, step: "StepDecl") -> tuple[dict | None, dict, dict]:
        """How the step's shadow prices are found: (as the starter has them, None when it takes them out; as the
        step's file has them; what a change in project.yaml merges into)."""
        from ..core.steps.package_files import _AS_WRITTEN, _solve

        theirs = self._parent_changes(loaded, package).get(step.label) or {}
        file = _solve(Path(step.target), _AS_WRITTEN, step.label) if _is_model(step) else {}
        if "shadow_pricing" not in theirs:
            return file or None, file, file
        base = _solve(Path(step.target), theirs["shadow_pricing"], step.label)
        return base or None, file, base or file

    def _own_file(self, loaded: _Loaded, package: str, step: "StepDecl") -> tuple[Path, tuple] | None:
        """The file of the project's own where the step's with: is changed in place, and where in it the step is: its
        models/<step>.yaml (()), or a package.yaml that writes it out as an item of a list. None: a change goes to
        steps: in project.yaml."""
        file = Path(str(step.file))
        if not step.file or not self.owned(file):
            return None
        pkg = loaded.declarations.packages[package]
        if (
            step.folder
        ):  # one that starts from another step's settings (like:) or has no file of its own changes in steps:
            raw = {} if file == self._list_file(pkg) else load_yaml(plain(read(file))) or {}
            return (file, ()) if raw and "like" not in raw else None
        at = self._listed_at(pkg, step)
        return (file, at) if at is not None and len(at) == 2 else None

    @staticmethod
    def _list_file(pkg: "PackageDecl") -> Path:
        """The package.yaml that lists the package's steps."""
        found = pkg.find("package.yaml")
        assert found is not None  # the package loaded from it
        return found

    def _listed_at(self, pkg: "PackageDecl", step: "StepDecl") -> tuple | None:
        """Where package.yaml lists the step: ("steps", i), or ("steps", stage, i) when the list is by stage; None
        when project.yaml's steps: adds it."""
        from ..core.editing.step_edits import label_of

        text = plain(read(self._list_file(pkg)))
        steps = (load_yaml(text) or {}).get("steps") or []
        places = (
            [("steps", str(stage), i) for stage, items in steps.items() for i in range(len(items))]
            if isinstance(steps, dict)
            else [("steps", i) for i in range(len(steps))]
        )
        raw = {"steps": steps}
        if step.folder:  # listed by its name alone
            names = (step.label, step.label.removeprefix("od_matrices."))
            return next((at for at in places if _at(raw, at) in names), None)
        lines = key_lines(text)
        here = [at for at in places if lines.get(at) == step.line and Path(str(step.file)) == self._list_file(pkg)]
        if len(here) > 1:  # several on one line: `[activitysim.cdap, activitysim.free_parking]`
            here = [at for at in here if label_of(_at(raw, at)) == name_in_list(step.label)]
        return here[0] if len(here) == 1 else None

    def _in_place(self, loaded: _Loaded, package: str) -> bool:
        """Whether a move in the package edits its package.yaml in place: the project owns that file and no
        steps: entry takes out, moves or adds one of its steps. Otherwise a move is a line of steps:."""
        from ..core.packages import step_changes

        pkg = loaded.declarations.packages[package]
        if not pkg.steps or not self.owned(self._list_file(pkg)):
            return False
        changes = loaded.decl.step_changes.get(package, {})
        return all(step_changes.kind_of(c) == "changes" for c in changes.values())

    def _list_json(self, loaded: _Loaded, package: str, index: int, step: "StepDecl") -> dict:
        steps = loaded.declarations.packages[package].steps
        if self._in_place(loaded, package):
            lo = hi = index
            while lo > 0 and steps[lo - 1].stage == step.stage:
                lo -= 1
            while hi + 1 < len(steps) and steps[hi + 1].stage == step.stage:
                hi += 1
            listed = self._list_file(loaded.declarations.packages[package])
            return {"file": self._shown(listed), "owned": True, "scope": "stage", "index": index,
                    "first": lo, "last": hi}  # fmt: skip
        return {"file": "project.yaml", "owned": False, "scope": "package", "index": index, "first": 0,
                "last": len(steps) - 1}  # fmt: skip

    def _order(
        self, loaded: _Loaded, package: str, name: str, change: object, last: bool = False
    ) -> list[tuple[str, str]] | None:
        """The package's steps, (label, stage) in order, were the project's own steps: entry `name` set to change
        (_GONE: no entry), where it stands or after the others (last); None when that does not read."""
        own = dict(self._own_changes(loaded))
        if change is _GONE or last:
            own.pop(name, None)
        if change is not _GONE:
            own[name] = change
        return self._arranged(loaded, package, own)

    def _arranged(self, loaded: _Loaded, package: str, own: dict) -> list[tuple[str, str]] | None:
        """The package's steps, (label, stage) in order, were the project's own steps: these; None when that does not
        read."""
        from ..core.packages import step_changes
        from ..core.packages.extensions import package_roots
        from ..core.steps.package_files import load_package

        try:
            mine = step_changes.parse(own, loaded.decl.packages).get(package, {})
            changes = step_changes.combine(self._parent_changes(loaded, package), mine)
            pkg = load_package(package_roots(loaded.decl.folders, package), changes)
        except SpecError:
            return None
        return [(s.label, s.stage) for s in pkg.steps]

    def lists(self, loaded: _Loaded, step_id: str) -> bool:
        """Whether the package has the step in its order without the project's own steps:."""
        package = package_of(step_id)
        if package not in loaded._listed:
            order = self._arranged(loaded, package, {}) if package in loaded.decl.packages else None
            loaded._listed[package] = {f"{package}.{label}" for label, _ in order or ()}
        return step_id in loaded._listed[package]

    def _place_change(
        self, loaded: _Loaded, package: str, index: int, step: "StepDecl", op: str, args: dict
    ) -> tuple[object, bool] | None:
        """What the project's own steps: entry of the step becomes for a move or a take out: TAKE_OUT, a mapping, or
        None (no entry: the order the project wants is the one the files give without it); and whether it goes
        after the other entries. They apply in the order they are written, so a second move of a step may only come
        out right once the moves written after its first have been made. None when no entry of the step gives the
        order."""
        from ..core.editing.step_edits import TAKE_OUT
        from ..core.packages import step_changes

        steps = loaded.declarations.packages[package].steps
        name = f"{package}.{step.label}"
        own = self._own_changes(loaded).get(name) or {}
        rest = {k: v for k, v in own.items() if k not in step_changes.PLACES}
        want = [(s.label, s.stage) for s in steps]
        del want[index]
        candidates: list[tuple[object, bool]]
        if op == "take_out_step":
            candidates = [(_GONE, False), (TAKE_OUT, False)]  # no entry when the project's own entry added the step
        else:
            to = int(args.get("to", index))
            if not 0 <= to < len(steps):
                raise EditError(f"the package has no place {to + 1}")
            stage = steps[to].stage
            want.insert(to, (step.label, stage))

            def ref(name: str) -> str:
                return f"{package}.{name}" if "." in name else name  # od_matrices.trips would read as a package's

            places = [{"first_in": ref(stage)}]
            if to > 0 and want[to - 1][1] == stage:
                places = [{"after": ref(want[to - 1][0])}]
            if to + 1 < len(want) and want[to + 1][1] == stage:
                places.append({"before": ref(want[to + 1][0])})
            candidates = [(rest or _GONE, False)]
            candidates += [({**rest, **place}, last) for last in (False, True) for place in places]
        for entry, last in candidates:
            got = self._order(loaded, package, name, None if entry is TAKE_OUT else entry, last)
            if got == want:
                return (None if entry is _GONE else entry), last
        return None

    def _other_move(self, loaded: _Loaded, package: str, index: int, to: int) -> str:
        """What to do in place of a move that no line of the step itself can say: the same change of places as a move
        of the step beside it, else a move first of those whose own lines put them beside it."""
        from ..core.packages.step_changes import PLACES

        steps = loaded.declarations.packages[package].steps
        label = steps[index].label
        if abs(to - index) == 1 and self._place_change(loaded, package, to, steps[to], "move_step", {"to": index}):
            return f"move {steps[to].label} {'up' if to > index else 'down'} instead, which gives the same order"
        held = [
            label_in(name)
            for name, entry in self._own_changes(loaded).items()
            if name.startswith(f"{package}.") and isinstance(entry, dict)
            if any(str(entry.get(word)).removeprefix(f"{package}.") == label for word in PLACES[:2])
        ]
        if held:
            names = " and ".join(held)
            return f"steps: puts {names} right beside {label}, so move {names} first, or edit project.yaml"
        return "edit project.yaml"

    def step_edit(self, step_id: str, op: str, args: dict) -> dict:
        """A change of a step's settings or of its place in its package (step_edits.py), written, and the step as
        it now reads (None when it was taken out)."""
        from .removed_steps import note

        with self._at_once():  # from reading the files to writing them, so two edits at once are both kept
            made = self._put_back(step_id) if op == "put_back_step" else self._plan_step_edit(step_id, op, args)
            lost = self._loses(step_id, made) if made.path.name == "project.yaml" else None
            if op == "take_out_step" and made.path.name != "project.yaml" and made.before is not None:
                note(self.root, step_id, plain(made.before))  # first, so that no step goes without its Put back
            self._write_if_it_loads([made], self.session.write)
            if made.path.name == "project.yaml":
                self.session.nulled.pop(step_id, None)
                self.session.lost.pop(step_id, None)
                if lost:
                    self.session.lost[step_id] = lost
                if op == "take_out_step":
                    self.session.nulled[step_id] = made
        loaded = self.state().loaded
        there = op != "take_out_step" and (loaded is None or step_id in loaded.ids)
        return {"step": self.step(step_id) if there else None, "changes": self.changes()}

    def _entry_change(self, step_id: str, name: str, entry: object, last: bool = False) -> Change:
        """The step's entry in steps: of project.yaml set to this (step_edits.set_step_change), with the comments that
        it lost before."""
        from ..core.editing.step_edits import set_step_change

        def put(text: str) -> str:
            key, text = self._fuller(step_id, name, text) if entry is not None else (name, text)
            return set_step_change(text, key, entry, last)

        return change(self.root / "project.yaml", put)

    def _fuller(self, step_id: str, name: str, text: str) -> tuple[str, str]:
        """(the key of the step's entry in steps:, project.yaml's text) with the comments that the entry lost to the
        app's edits, unless someone wrote in it since."""
        from ..core.editing.file_changes import with_its_comments

        lost = self.session.lost.get(step_id)
        return with_its_comments(text, name, *lost) if lost else (name, text)

    def _loses(self, step_id: str, made: Change) -> tuple[str, str, str] | None:
        """What to keep in Session.lost of an edit of the step's entry; None when no comment of it goes."""
        from ..core.editing.step_edits import _comments

        loaded, after = self._current().loaded, plain(made.after or "")
        name = self._key(loaded, step_id) if loaded else step_id
        key, fuller = self._fuller(step_id, name, plain(made.before or ""))
        return (key, fuller, after) if len(_comments(after)) < len(_comments(fuller)) else None

    def _plan_step_edit(self, step_id: str, op: str, args: dict) -> Change:
        from ..core.editing.step_edits import (
            keeping,
            merge_patch,
            parse_value,
            reorder,
            reorder_stage,
            set_file_with,
            set_step_with,
            with_value,
        )

        loaded, package, index, pkg, step = self._find(step_id)
        if not step.file:
            raise EditError(f"{step_id} is not listed in a package.yaml or in project.yaml")
        name = self._key(loaded, f"{package}.{step.label}")
        if op == "set_entry":  # the step's whole entry in steps:, as step_settings.py makes it
            made = self._entry_change(step_id, name, args["entry"] or None)
        elif op in ("set_setting", "unset_setting", "restore_setting"):
            key = str(args.get("key") or "").strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                raise EditError(f"{key!r} is not a setting's name: letters, digits and _")
            inner = tuple(str(k) for k in args.get("path") or ())
            value = parse_value(str(args.get("value", ""))) if op == "set_setting" and args.get("value") else None
            entered = value
            if op == "set_setting" and inner:  # one entry of a setting that is a mapping
                held = self._prices(loaded, package, step)[0] if key == PRICES else None
                now = step.options.get(PRICES) if key == PRICES else (step.options.get("with") or {}).get(key)
                value = with_value(now if isinstance(now, dict) else held or {}, inner, value)
            elif op == "set_setting" and value is None:
                op = "unset_setting"
            if key == PRICES:
                entry = self._prices_change(loaded, package, step, op, value)
                return self._entry_change(step_id, name, entry or None)
            written, base, own = self._with(loaded, package, step)
            desired = dict(written)
            if op == "set_setting":
                desired[key] = value
            elif op == "unset_setting" or key not in base:
                desired.pop(key, None)
            else:
                desired[key] = base[key]
            changed_here = key in (own.get("with") or {})
            mine = self._own_file(loaded, package, step)
            if mine is not None and not changed_here and op != "restore_setting":
                file, item = mine

                def put_with(text: str) -> str:
                    now = _at(load_yaml(text), item)
                    new = dict(now.get("with") or {}) if isinstance(now, dict) else {}
                    if op == "set_setting" and inner and isinstance(new.get(key), dict):  # as the file writes the rest
                        new[key] = with_value(new[key], inner, entered)
                    elif op == "set_setting":
                        new[key] = value
                    else:
                        new.pop(key, None)
                    return set_step_with(text, item[1], new or None) if item else set_file_with(text, new or None)

                made = change(file, put_with)
            else:
                patch = keeping(own.get("with"), merge_patch(base, desired), desired)
                entry = {k: v for k, v in own.items() if k != "with"}
                if patch:
                    entry["with"] = patch
                made = self._entry_change(step_id, name, entry or None)
        elif op in ("move_step", "take_out_step"):
            if op == "take_out_step" and len(pkg.steps) == 1:
                raise EditError(f"it is the only step of package {package}; take the package out of run: instead")
            if self._in_place(loaded, package):
                from ..core.editing.step_edits import AS_A_BLOCK

                at = self._listed_at(pkg, step)
                if at is None:
                    raise EditError(AS_A_BLOCK)
                to = None if op == "take_out_step" else int(args.get("to", index))
                if len(at) == 3:  # by stage: the place in the stage's own list
                    _, stage, k = at
                    to = None if to is None else k + to - index
                    made = change(self._list_file(pkg), lambda text: reorder_stage(text, stage, k, to))
                else:
                    made = change(self._list_file(pkg), lambda text: reorder(text, at[1], to))
            else:
                found = self._place_change(loaded, package, index, step, op, args)
                if found is None:
                    said = self._other_move(loaded, package, index, int(args.get("to", index)))
                    what = "move" if op == "move_step" else "take out"
                    raise EditError(f"this {what} can't be written as one line of steps: in project.yaml; {said}")
                place, last = found
                made = self._entry_change(step_id, name, place, last)
        else:
            raise EditError(f"no step edit {op}")
        return made

    def _prices_change(self, loaded: _Loaded, package: str, step: "StepDecl", op: str, value: object) -> dict:
        """The project's own steps: entry of the step once how its shadow prices are found is set to value, taken out
        (`shadow_pricing: null`, no shadow prices) or put back. It goes there whoever owns the step's file: what the
        prices must fit stays in the spec."""
        from ..core.editing.step_edits import keeping, merge_patch
        from ..core.packages.step_changes import afresh

        own = self._own_changes(loaded).get(f"{package}.{step.label}") or {}
        entry = {k: v for k, v in own.items() if k != PRICES}
        starter, file, below = self._prices(loaded, package, step)
        if op == "set_setting":
            if not isinstance(value, dict):
                raise EditError("shadow_pricing is a mapping, such as {method: simulation, max_iterations: 10}")
            if value != (starter or {}):
                patch = keeping(own.get(PRICES), merge_patch(below, value), value)
                entry[PRICES] = value if afresh(patch) else patch  # one that names its method is all there is
        elif op == "unset_setting" and starter is not None:
            entry[PRICES] = None
        return entry

    def _put_back(self, step_id: str) -> Change:
        """Put what the project's own steps: said of a step back in place of its `null` there (nothing, for one that
        was null when the app started: the step runs where its files put it); or name it again in the project's own
        package.yaml. When its place cannot be had there, such as after a step that is out of the run too, the entry
        goes after the others, or says its settings alone."""
        from ..core.editing.file_changes import as_it_stood
        from ..core.editing.files import put_back
        from ..core.editing.step_edits import put_last, set_step_change
        from ..core.packages.step_changes import PLACES
        from .change_history import entries_of, moved_beside
        from .removed_steps import left_out

        loaded = self.state().loaded
        if loaded is None:
            raise EditError(self.state().error or "the project could not be read")
        own = self._own_changes(loaded)
        missing = {} if step_id in own else left_out(self, loaded)
        if step_id in missing:
            return change(*missing[step_id])
        if step_id not in own or own[step_id] is not None:
            raise EditError(f"this project's steps: does not take {step_id} out")
        key, project = self._key(loaded, step_id), self.root / "project.yaml"
        out = self.session.nulled.get(step_id)
        before = plain((out and out.before) or self.session.original(project) or "")
        held = entries_of(self, loaded, before).get(step_id)
        settings = {k: v for k, v in (held or {}).items() if k not in PLACES}
        ways = [(held, False), (held, True), (settings, False)]
        package = package_of(step_id)
        reads = (w for w in ways if self._order(loaded, package, step_id, w[0] or _GONE, w[1]) is not None)
        entry, last = next(reads, ways[0])

        def put(text: str) -> str:
            back = in_place(text)
            return put_last(back, key) if last else back

        def in_place(text: str) -> str:
            back = set_step_change(text, key, entry)
            if entry != held:
                return back
            whole = put_back(before, plain(out.after or ""), text, apart=False) if out else None  # comments and all
            with suppress(yaml.YAMLError):  # the lines beside it are others now
                if whole is not None and load_yaml(whole) == load_yaml(back):
                    return whole
            late = moved_beside(key, before, plain(self.session.mine(project) or text), text)
            return as_it_stood(before, set_step_change(text, key, None), ("steps", key), back, late)

        return change(project, put)

    # ------------------------------------------------------------------ runs
    def on_flow(self, flow: str | None) -> "Workspace":
        """The project read with a flow of run:, which may be another than the app shows."""
        if not flow or flow == self.project().get("flow"):
            return self
        with self._lock:
            return self._flows.setdefault(flow, Workspace(self.root, flow))

    def of_flow(self, flow: str) -> dict:
        """The run order, check's problems and what a run lacks, of a flow of run:."""
        ws = self.on_flow(flow)
        project = ws.project()
        return {
            "flow": flow,
            "error": project["error"],
            "problems": project.get("problems", []),
            "to_get": project.get("to_get", []),
            "choose": project.get("choose", []),
            "order": ws.steps(),
        }

    def arranged(self, flow: str | None) -> dict:
        """What a flow of run: runs, as the page arranges it (arrange.py), with its steps."""
        from . import arrange

        ws = self.on_flow(flow)
        return {**arrange.view(ws), "order": ws.steps()}

    def calibrations(self) -> dict:
        """The calibrations the project can run, for the Run screen."""
        from .calibration_list import listed

        loaded = self.state().loaded
        return {"calibrations": listed(loaded) if loaded else []}

    def calibration(self, name: str) -> dict:
        """What a calibration would do: calibration_list.plan, with the flow the calibration runs."""
        from ..core.settings import calibration
        from .calibration_list import plan

        loaded = self.state().loaded
        if loaded is None:
            raise SpecError(self.state().error or "the project could not be read")
        # one that names no flow runs the first
        ws = self.on_flow(calibration.read(loaded.decl.chain, name).flow or next(iter(loaded.decl.flows), None))
        state = ws.state()
        if state.loaded is None:
            raise SpecError(state.error or "the project could not be read")
        return plan(ws, state.loaded, name)

    def runs(self) -> dict:
        """The project's saved runs (as `choicegraph list` lists them), its scenarios, what the Run form can tick (things) and what a run
        has where that is empty (holds), whether runs may go side by side, and what the app was asked to run."""
        from ..core.saved import runs as saved, seeds
        from . import calibration_results, commands, continue_run

        loaded = self.state().loaded
        folders = [layer.folder for layer in loaded.decl.chain] if loaded else [self.root]
        scenarios = sorted({p.stem for f in folders for p in Path(f).glob("scenarios/*.yaml")})
        rows = []
        for r in saved.list_runs(self.root):
            row, folder = _run_row(r["name"], r["meta"], r["bytes"]), saved.run_folder(self.root, r["name"])
            keeps = row["times"] and continue_run.places(folder, r["meta"])
            validated = (folder / "validation" / "about.json").is_file()  # what choicegraph validate found of it
            rows.append(
                {**row, "calibration": calibration_results.met(folder), "places": keeps, "validated": validated}
            )
            if "seeds" in r["meta"]:  # run --seeds: the row of the whole, then one for each seed's own run
                metas = seeds.run_metas(saved.run_folder(self.root, r["name"]))
                rows += [_run_row(f"{r['name']}/{seeds.PREFIX}{k}", meta, None) for k, meta in metas.items()]
        return {
            "runs": rows,
            "scenarios": scenarios,
            "things": [t for t in loaded.things() if self.runner.several or t["draws"] is None] if loaded else [],
            "holds": commands.holds(loaded.decl) if loaded else {},
            "several": self.runner.several,
            "active": self.runner.status(),
        }

    def run(self, name: str) -> dict:
        from . import calibration_results
        from .one_run_results import run_view, saved_folder

        state = self.state()
        graph = state.loaded.graph if state.loaded is not None and state.checked else None  # else from before an edit
        view = run_view(self.root, name, graph)
        return {**view, "calibration": calibration_results.view(saved_folder(self.root, name), state.loaded)}

    def undo(self, args: dict) -> dict:
        """Take changes back: {items: [ids]}, {step: the changes of one step}, {all: true}; made_here: only those the
        app made. {bring_back: true} undoes the last revert. open: {step, file}: the step the page shows, to answer with
        as it now reads; {last: true} takes back the last edit made on it, whole, and again: true makes it again."""
        from . import change_history

        with self._at_once():
            if args.get("last"):
                here, again = args.get("open") or {}, bool(args.get("again"))
                page = self._page(str(here.get("step", "")), here.get("file") or None)
                if changes := self.session.last(page, again):
                    self._write_if_it_loads(changes, partial(self.session.turn, page, again))
            elif args.get("bring_back"):
                self._write_if_it_loads(self.session.brought_back(), self.session.bring_back)
            else:
                ids, step = args.get("items"), None if args.get("all") else args.get("step")
                if ids is None and step is None and not args.get("all"):
                    raise EditError("say which changes to take back")
                changes = change_history.take_back(self, ids, step, made_here=bool(args.get("made_here")))
                self._write_if_it_loads(changes, self.session.revert)
            out: dict = {"changes": self.changes()}
            shown = args.get("open")
            if isinstance(shown, dict):
                out["step"] = self.step(str(shown.get("step", "")), shown.get("file") or None)
            return out

    def changes(self) -> dict:
        """What the project changes in its models and steps, one change at a time (change_history.py). turned: the scenario that was
        made the project just now, which one Undo takes back (promote_in_app.py)."""
        from .change_history import listing
        from .promote_in_app import said

        return {**listing(self), "turned": said(self)}


def _at(raw: Any, path: tuple) -> Any:
    """What a YAML document holds at a path of keys and places."""
    for key in path:
        raw = raw[key]
    return raw


def _entries_in(spec: Path) -> int:
    """How many terms or interactions a spec has."""
    try:
        raw = load_yaml(plain(read(spec))) or {}
    except (yaml.YAMLError, OSError, ValueError):
        return 0
    return next((len(raw[k]) for k in ("utilities", "utility", "interactions") if isinstance(raw.get(k), list)), 0)


def _table_name(role: str, raw: dict) -> str:
    """What the page calls the table of a spec that a step reads, by the setting that names it; "" for the step's own
    spec, unless that is a joint choice."""
    if role == "overflow_model" and isinstance(raw.get("max_members"), int):
        n = raw["max_members"]
        return (
            f"{('First', 'Second', 'Third', 'Fourth', 'Fifth', 'Sixth', 'Seventh')[n]} person on" if n < 7 else "Others"
        )
    said = {"member_model": "Individual", "group_option": "Joint tour"}
    return said.get(role) or (plain_name(role) if role else "Interactions" if raw.get("interactions") else "")


def _run_of(declarations: "Declarations") -> dict[str, list[tuple]]:
    """What the run order and the links between steps come from; not which copy of a spec a step reads."""
    return {name: [(s.label, s.stage, s.options) for s in pkg.steps] for name, pkg in declarations.packages.items()}


def _is_model(step: "StepDecl") -> bool:
    """Whether the step has a spec to show and change."""
    from ..core.steps.steps import ModelStep

    return isinstance(step, ModelStep)


def _run_row(name: str, meta: dict, size: int | None) -> dict:
    """A saved run in the list the Run and Results screens show. outcome: its status in one word, also for a run of
    several seeds or a study; opens: whether the Results screen has something to show of it; times: whether it has steps
    of its own, for the Run screen; study: a study, which the Run screen lists as one, not by its runs; whole: whether it ran every step itself, so that its time says how long one takes; batch: the kind of a batch of test runs (core.extra_runs), whose question has a page of its own."""
    from ..core.saved import runs

    scenario = meta.get("scenario")
    outcome = meta.get("outcome") or runs.status(meta)
    several = "seeds" in meta or "wanted" in meta  # run --seeds, a study or a batch: their runs are in the folder
    batch = meta.get("kind") if "wanted" in meta else None
    return {
        "name": name,
        **{k: meta.get(k) for k in ("started", "seconds", "peak_gb", "message", "flow")},
        "status": meta.get("status") if several else outcome,
        "outcome": outcome,
        # of a study there is nothing to show before it has numbers, and of any other run how far it got
        "opens": outcome != "unreadable" and not batch and ("wanted" not in meta or outcome == "finished"),
        "times": not several and outcome != "unreadable",
        "study": "wanted" in meta and not batch and outcome != "unreadable",
        "whole": "carried_on" not in meta,
        "batch": batch,
        "scenario": scenario.get("name") if isinstance(scenario, dict) else scenario,
        "mb": None if size is None else round(size / 1e6, 1),
    }


def shorter(message: str, root: Path) -> str:
    """A check message with the project's own paths relative to it."""
    return _within(message, str(root), "")


def _within(message: str, folder: str, said: str) -> str:
    """The message with `said` for the folder in front of each path in it, and "/" in the path as the project's files
    write it."""
    return re.sub(re.escape(folder) + r"""[\\/]([^\s:,'"()]*)""", lambda m: said + m[1].replace("\\", "/"), message)


def _coefficients(pkg, spec: Path, name: str) -> Path | None:
    """The coefficients CSV that a spec names, in the nearest folder of the package that has it. project.yaml may give
    some of its numbers (model_numbers.py)."""
    found = named_file(spec, name, tuple(pkg.roots))
    return found if found.exists() else None


def _nodes(loaded: _Loaded) -> dict[str, str]:
    """A step's node in check's graph -> its id."""
    return {f"s:{package}:{index}": sid for sid, (package, index) in loaded.ids.items()}


def _feeds(graph, node_id: str, names: dict[str, str]) -> dict:
    """The steps this one reads from and those that read it, with the columns, from check's dependencies. names:
    node id -> step id."""

    def one(other: str, d) -> dict:
        return {"step": names.get(other), "columns": list(d.columns), "next_pass": bool(d.feedback)}

    return {
        "from": [one(d.src, d) for d in graph.depends if d.dst == node_id],
        "to": [one(d.dst, d) for d in graph.depends if d.src == node_id],
    }
