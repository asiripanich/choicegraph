"""What the app's screens show, read from the project's files: the run order, one step, its model, and whether
it fits. Every answer is plain JSON (dicts and lists).

A step is named `package:label`, as a saved run names it (core.runplan.step_id). The run order is
`describe()`'s plan, the one lint and `run` use; whether a step fits is what lint says about it. The files are
read again whenever one of the project's own files (or a parent's, through `extends:`) has changed, so an edit
made by hand or by an agent shows on the next request.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import NOT_YAML, load_yaml
from ..spec import SpecError, named_file
from ..yaml_lines import key_lines, shown
from .edits import Change, EditError, Session, change
from .files import plain, read

PRICES = "shadow_pricing"  # the setting of a step that says how its spec's shadow prices are found
_GONE = object()  # Workspace._order: the project's own steps: has no entry for the step

if TYPE_CHECKING:
    from ..core.decl import Declarations, PackageDecl, StepDecl
    from ..core.graph import SystemGraph
    from ..core.step_changes import Names
    from ..core.project_decl import ProjectDecl

SKIP = frozenset({"runs", "inputs", ".git", "__pycache__", ".choicegraph", ".venv", "node_modules"})
WATCHED = frozenset({".yaml", ".yml", ".csv", ".py"})


@dataclass
class _Loaded:
    decl: "ProjectDecl"
    declarations: "Declarations"
    graph: "SystemGraph"  # lint's answer: the plan, the steps' nodes, what reads what, the problems
    ids: dict[str, tuple[str, int]]  # package:label -> (package, index)
    _names: "dict[str, Names] | None" = None

    def step_names(self) -> "dict[str, Names]":
        """The names each package's steps go by, for a step that steps: names without its package."""
        if self._names is None:
            from ..core.decl import step_names
            from ..core.extensions import package_roots

            self._names = {p: step_names(p, package_roots(self.decl.folders, p)) for p in self.decl.packages}
        return self._names


@dataclass
class _State:
    signature: str
    error: str | None = None  # project.yaml or a package could not be read at all
    loaded: _Loaded | None = None  # None when error is set


class Workspace:
    """One project, read for the app."""

    def __init__(self, root: str | Path, flow: str | None = None) -> None:
        self.root = Path(root).resolve()
        if not (self.root / "project.yaml").exists():
            raise SpecError(f"{root}: no project.yaml")
        self.flow = flow
        self._state: _State | None = None
        self._folders: list[Path] = [self.root]
        self._lock = threading.RLock()  # held while the files are read, and from reading to writing in an edit
        self.session = Session()  # what the app has written, to show as lines and to undo
        from .runner import Runner

        self.runner = Runner(self.root)  # the run the app started, if any

    # ------------------------------------------------------------------ reading
    def signature(self) -> str:
        """Changes when any config file of the project, or of a project it extends, changes."""
        h = hashlib.sha1()
        for p in self._watched():
            try:
                st = p.stat()
            except OSError:
                continue
            h.update(f"{p}\0{st.st_mtime_ns}\0{st.st_size}\n".encode())
        return h.hexdigest()

    def _watched(self) -> Iterator[Path]:
        """Every config file of the project and of the projects it extends."""
        from ..core.runs import run_folder

        try:  # runs: of local.yaml may name another folder of the project, whose runs hold copies of the config
            runs = run_folder(self.root, None).parent.resolve()
        except (SpecError, OSError):  # local.yaml does not read; loading the project says so
            runs = None
        for folder in self._folders:
            for dirpath, dirnames, filenames in os.walk(folder):
                here = Path(dirpath)
                dirnames[:] = sorted(
                    d for d in dirnames if d not in SKIP and not d.startswith(".") and (here / d).resolve() != runs
                )
                yield from (Path(dirpath) / name for name in sorted(filenames) if Path(name).suffix in WATCHED)

    def state(self) -> _State:
        with self._lock:
            sig = self.signature()
            if self._state is None or self._state.signature != sig:
                self._state = self._read(sig)
                loaded = self._state.loaded
                folders = [layer.folder.resolve() for layer in loaded.decl.chain] if loaded else []
                if folders and folders != self._folders:
                    self._folders = folders
                    self._state.signature = self.signature()
            return self._state

    def _read(self, sig: str) -> _State:
        from ..core.graph import describe
        from ..core.project_decl import ProjectDecl
        from ..core.runplan import step_id

        try:
            decl = ProjectDecl.load(self.root, flow=self.flow)
            graph = describe(self.root, flow=self.flow)
            declarations = decl.declarations()
        except yaml.YAMLError as exc:  # a file being edited by hand
            return _State(sig, error=self._unreadable() or str(exc))
        except (SpecError, OSError, KeyError, ValueError, TypeError) as exc:
            return _State(sig, error=shorter(str(exc), self.root))
        if any(NOT_YAML in p for p in graph.problems):  # lint goes on without the file; the page keeps what it shows
            return _State(sig, error=self._unreadable() or graph.problems[0])
        ids = {step_id(declarations.packages[p].steps[i]): (p, i) for p, i in graph.plan.steps}
        return _State(sig, loaded=_Loaded(decl, declarations, graph, ids))

    def _unreadable(self) -> str:
        """The first YAML file of the project, or of one it extends, that does not read, with the line and why."""
        for path in self._watched():
            if path.suffix not in (".yaml", ".yml"):
                continue
            try:
                yaml.safe_load(plain(read(path)))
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
            return str(p.relative_to(self.root))
        loaded = self._state.loaded if self._state is not None else None
        for layer in loaded.decl.chain[1:] if loaded else []:
            if p.is_relative_to(layer.folder.resolve()):
                return f"{layer.label}: {p.relative_to(layer.folder.resolve())}"
        return str(p)

    def owned(self, path: str | Path) -> bool:
        return Path(path).resolve().is_relative_to(self.root)

    # ------------------------------------------------------------------ answers
    def project(self) -> dict:
        s = self.state()
        out: dict = {"root": str(self.root), "name": self.root.name, "error": s.error, "signature": s.signature}
        if s.loaded is not None:
            decl, graph = s.loaded.decl, s.loaded.graph
            out.update(
                name=decl.name,
                extends=[layer.label for layer in decl.chain[1:]],
                flow=graph.flow,
                flows=list(decl.flows),
                order=graph.order_text,
                problems=[shorter(p, self.root) for p in graph.problems],
            )
        return out

    def steps(self) -> dict:
        """The run order: every step in the order it runs, with its stage and loop."""
        loaded = self.state().loaded
        if loaded is None:
            return {"error": self.state().error, "steps": [], "loops": [], "taken_out": []}
        plan = loaded.graph.plan
        steps = []
        scopes = {name: "stage" if self._in_place(loaded, name) else "package" for name in loaded.declarations.packages}
        for k, (package, index) in enumerate(plan.steps):
            step = loaded.declarations.packages[package].steps[index]
            loop = plan.loop_of(k)
            steps.append(
                {
                    "id": f"{package}:{step.label}",
                    "position": k,
                    "number": k + 1,
                    "index": index,
                    "package": package,
                    "label": step.label,
                    "kind": self._kind(step),
                    "stage": plan.stages[k],
                    "loop": None if loop is None else loop.name,
                    "problems": len(_problems(loaded.graph, step, index)),
                    "scope": scopes[package],
                    "list": {"owned": scopes[package] == "stage"} if step.file else None,
                }
            )
        taken_out = [
            {"id": name.replace(".", ":", 1), "package": name.partition(".")[0], "label": name.partition(".")[2]}
            for name, change in self._own_changes(loaded).items()
            if change is None
        ]
        loops = [
            {"name": lp.name, "first": lp.first, "last": lp.last, "max_iterations": lp.max_iterations}
            for lp in plan.loops
        ]
        return {"error": None, "steps": steps, "loops": loops, "taken_out": taken_out}

    @staticmethod
    def _kind(step: "StepDecl") -> str:
        """What the page calls the step: a choice model, a step of an extension's code, or the project's own code."""
        from ..core.steps import PythonStep, ShippedStep

        if _is_model(step):
            return "model"
        if isinstance(step, ShippedStep):
            return "code"
        return "own code" if isinstance(step, PythonStep) else "matrices"

    def step(self, step_id: str, file: str | None = None) -> dict:
        """One step: where it runs, what it reads and writes, whether it fits, its settings, and its model (the
        spec `file`, a path relative to the step's own spec, else the step's own spec)."""
        from .model import read_model, tokens
        from .parts import Names, choosers, given_by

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
        names = {f"s:{p}:{i}": sid for sid, (p, i) in loaded.ids.items()}
        feeds = _feeds(graph, f"s:{package}:{index}", names)
        out: dict = {
            "error": None,
            "id": step_id,
            "package": package,
            "label": step.label,
            "kind": self._kind(step),
            "stage": step.stage,
            "loop": None if loop is None else loop.name,
            "declared": {"file": self._shown(step.file) if step.file else None, "line": step.line},
            "summary": list(node.detail[:1]) if node else [],
            "detail": list(node.detail[1:]) if node else [],
            "writes": list(node.writes) if node else [],
            "reads_from": feeds["from"],
            "read_by": feeds["to"],
            "problems": [shorter(p, self.root) for p in _problems(graph, step, index)],
            "settings": self._settings_json(loaded, package, step),
            "list": self._list_json(loaded, package, index, step) if step.file else None,
            "model": None,
            "files": [],
        }
        if not _is_model(step):
            return out
        spec = Path(step.target)
        own = read_model(spec, lambda name: _coefficients(pkg, spec, name), self._shown(spec))
        folders = tuple(pkg.roots)  # a run looks in all of them, so a project may hold its own copy of one spec only
        files = {spec.name: spec, **{name: named_file(spec, name, folders) for name in own.related}}
        if (file or spec.name) not in files:
            return {**out, "error": f"{step_id} reads no spec {file}"}
        wanted = files[file or spec.name]
        view = (
            own if wanted == spec else read_model(wanted, lambda n: _coefficients(pkg, wanted, n), self._shown(wanted))
        )
        out["files"] = [
            {"file": name, "shown": self._shown(f), "owned": self.owned(f), "open": f == wanted}
            for name, f in files.items()
        ]
        written: dict[str, list[str]] = {}
        for d in feeds["from"]:
            for column in d["columns"] if d["step"] else ():
                written.setdefault(column, []).append(d["step"])
        constants = loaded.decl.constants
        view.explain(
            Names(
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
        )
        model = view.to_json()
        model["owned"] = self.owned(wanted)
        model["overrides"] = self._overrides(pkg, wanted)
        model["coefficients_owned"] = view.coefficients_path is not None and self.owned(view.coefficients_path)
        model["coefficients_overrides"] = None
        if view.coefficients_path is not None:
            csv_path = Path(view.coefficients_path)
            if _changed_rows(pkg, wanted, csv_path.name) is not None:  # the cache folder's file: name the package's
                csv_path = pkg.find(pkg.relative(wanted).parent / csv_path.name) or csv_path
                model["coefficients_changed"] = True
            model["coefficients_shown"] = self._shown(csv_path)
            model["coefficients_owned"] = self.owned(csv_path)
            model["coefficients_overrides"] = self._overrides(pkg, csv_path)
        out["model"] = model
        return out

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
            from .model import read_model

            if file not in read_model(own, lambda name: None, "").related:
                raise EditError(f"{step_id} reads no spec {file}")
            spec = named_file(own, file, tuple(pkg.roots))
        raw = yaml.safe_load(plain(read(spec))) or {}
        name = raw.get("coefficients") if isinstance(raw, dict) else None
        return pkg, spec, (_coefficients(pkg, spec, name) if isinstance(name, str) else None)

    def edit(self, step_id: str, file: str | None, op: str, args: dict) -> dict:
        """Make one edit (edits.py), write it, and answer with the step as it now reads and every change so far."""
        from .edits import ROW_OPS, plan_edit
        from .step_edits import LIST_OPS, SETTING_OPS

        if op in SETTING_OPS or op in LIST_OPS:
            return self.step_edit(step_id, op, args)
        with self._lock:  # from reading the files to writing them, so two edits at once are both kept
            pkg, spec, csv_path = self._spec_of(step_id, file)
            if op in ROW_OPS and csv_path is not None and _changed_rows(pkg, spec, csv_path.name) is not None:
                raise EditError(
                    f"coefficients: in project.yaml changes rows of {csv_path.name}, and the app does not edit those "
                    f"yet; change them in the CSV that project.yaml names"
                )
            changes = plan_edit(op, spec, csv_path, pkg, self.root, args)
            self.session.write(changes)
            self._state = None  # read again: a copy changes which file the run finds
        return {"step": self.step(step_id, file), "changes": self.changes()}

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
        from ..core import step_changes

        return step_changes.full_names(self._steps_written(), loaded.step_names)

    def _key(self, loaded: _Loaded, name: str) -> str:
        """How steps: of project.yaml names the step <package>.<step>: as it does already, else by the step's name
        alone where that is enough."""
        from ..core import step_changes

        label = name.partition(".")[2]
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
        from ..core import extends, step_changes

        raw = extends.resolve(chain[1].folder).raw
        return step_changes.parse(raw.get(step_changes.KEY), loaded.decl.packages).get(package, {})

    def _with(self, loaded: _Loaded, package: str, step: "StepDecl") -> tuple[dict, dict, dict]:
        """(with: as the project reads it, with: as the starter gives it, the project's own steps: change of the
        step), each before what the extension fills in."""
        from ..core import step_changes

        item = self._item(loaded, package, step)
        mine = loaded.decl.step_changes.get(package, {}).get(step.label) or {}
        theirs = self._parent_changes(loaded, package).get(step.label) or {}
        written = dict(step_changes.merge(item, mine)).get("with") or {}  # type: ignore[call-overload]
        base = dict(step_changes.merge(item, theirs)).get("with") or {}  # type: ignore[call-overload]
        own = self._own_changes(loaded).get(f"{package}.{step.label}") or {}
        return written, base, own

    def _item(self, loaded: _Loaded, package: str, step: "StepDecl") -> dict:
        """The step as its files write it, before project.yaml's steps: changes it: the settings of models/<step>.yaml
        for a step listed by its name, else its item in package.yaml ({} for one that steps: writes out)."""
        from ..core.decl import named_step

        pkg = loaded.declarations.packages[package]
        if step.folder:
            return named_step(step.label.removeprefix("od_matrices."), package, step.label, pkg.find)[0]
        at = self._listed_at(pkg, step)
        if at is None:
            return {}
        item = _at(load_yaml(plain(read(self._list_file(pkg)))), at)
        return {"use": item} if isinstance(item, str) else dict(item)

    def _prices(self, loaded: _Loaded, package: str, step: "StepDecl") -> tuple[dict | None, dict, dict]:
        """How the step's shadow prices are found: (as the starter has them, None when it takes them out; as the
        step's file has them; what a change in project.yaml merges into)."""
        from ..core.decl import AS_WRITTEN, solve_settings

        theirs = self._parent_changes(loaded, package).get(step.label) or {}
        file = solve_settings(Path(step.target), AS_WRITTEN, step.label) if _is_model(step) else {}
        if "shadow_pricing" not in theirs:
            return file or None, file, file
        base = solve_settings(Path(step.target), theirs["shadow_pricing"], step.label)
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

    def _settings_json(self, loaded: _Loaded, package: str, step: "StepDecl") -> dict:
        from ..core.extensions import find_step
        from .step_edits import flow

        if not step.file:
            return {"rows": [], "goes_to": None}
        written, base, own = self._with(loaded, package, step)
        ext_step = find_step(step.options["use"]) if "use" in step.options else None
        in_file = ext_step.rest if ext_step is not None and step.folder else ""  # write_tables' tables: the whole file
        gone = object()

        def row(key: str, now: object, starter: object, restorable: bool) -> dict:
            return {
                "key": key,
                "value": None if now is gone else flow(now),
                "starter": None if starter is gone else flow(starter),
                "changed": now != starter,
                "restorable": restorable,
                "filled": False,
            }

        rows = [
            row(k, written.get(k, gone), base.get(k, gone), k in (own.get("with") or {}))
            for k in dict.fromkeys([*base, *written])
            if k != in_file
        ]
        for k, v in (step.options.get("with") or {}).items():  # what the extension fills in
            if k not in written and k not in base:
                rows.append({"key": k, "value": flow(v), "starter": None, "changed": False, "restorable": False,
                             "filled": True, "fixed": _is_model(step)})  # fmt: skip
        starter, file, _ = self._prices(loaded, package, step)
        now = step.options.get("shadow_pricing")
        if now is not None or starter is not None or file:
            prices = row(PRICES, now or gone, starter or gone, PRICES in own)
            rows.append({**prices, "goes_to": "project.yaml"})
        mine = self._own_file(loaded, package, step)
        return {
            "rows": rows,
            "goes_to": self._shown(mine[0]) if mine else "project.yaml",
            "in_file": self._shown(step.file) if in_file and in_file in written else None,
            "in_file_owned": self.owned(step.file),
        }

    @staticmethod
    def _list_file(pkg: "PackageDecl") -> Path:
        """The package.yaml that lists the package's steps."""
        found = pkg.find("package.yaml")
        assert found is not None  # the package loaded from it
        return found

    def _listed_at(self, pkg: "PackageDecl", step: "StepDecl") -> tuple | None:
        """Where package.yaml lists the step: ("steps", i), or ("steps", stage, i) when the list is by stage; None
        when project.yaml's steps: adds it."""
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
            here = [at for at in here if str(_at(raw, at)).rpartition(".")[2] == step.label]
        return here[0] if len(here) == 1 else None

    def _in_place(self, loaded: _Loaded, package: str) -> bool:
        """Whether a move in the package edits its package.yaml in place: the project owns that file and no
        steps: entry takes out, moves or adds one of its steps. Otherwise a move is a line of steps:."""
        from ..core import step_changes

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
        from ..core import step_changes
        from ..core.decl import load_package
        from ..core.extensions import package_roots

        own = dict(self._own_changes(loaded))
        if change is _GONE or last:
            own.pop(name, None)
        if change is not _GONE:
            own[name] = change
        try:
            mine = step_changes.parse(own, loaded.decl.packages).get(package, {})
            changes = step_changes.combine(self._parent_changes(loaded, package), mine)
            pkg = load_package(package_roots(loaded.decl.folders, package), changes)
        except SpecError:
            return None
        return [(s.label, s.stage) for s in pkg.steps]

    def _place_change(
        self, loaded: _Loaded, package: str, index: int, step: "StepDecl", op: str, args: dict
    ) -> tuple[object, bool]:
        """What the project's own steps: entry of the step becomes for a move or a take out: TAKE_OUT, a mapping, or
        None (no entry: the order the project wants is the one the files give without it); and whether it goes
        after the other entries. They apply in the order they are written, so a second move of a step may only come
        out right once the moves written after its first have been made."""
        from ..core import step_changes
        from .step_edits import TAKE_OUT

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
        raise EditError("this move can't be written as one line of steps: in project.yaml; edit project.yaml")

    def step_edit(self, step_id: str, op: str, args: dict) -> dict:
        """A change of a step's settings or of its place in its package (step_edits.py), written, and the step as
        it now reads (None when it was taken out)."""
        with self._lock:  # from reading the files to writing them, so two edits at once are both kept
            made = self._put_back(step_id) if op == "put_back_step" else self._plan_step_edit(step_id, op, args)
            self.session.write([made])
            self._state = None
        loaded = self.state().loaded
        there = op != "take_out_step" and (loaded is None or step_id in loaded.ids)
        return {"step": self.step(step_id) if there else None, "changes": self.changes()}

    def _plan_step_edit(self, step_id: str, op: str, args: dict) -> Change:
        from .step_edits import (
            merge_patch,
            parse_value,
            reorder,
            reorder_stage,
            set_file_with,
            set_step_change,
            set_step_with,
        )

        loaded, package, index, pkg, step = self._find(step_id)
        if not step.file:
            raise EditError(f"{step_id} is not listed in a package.yaml or in project.yaml")
        project = self.root / "project.yaml"
        name = self._key(loaded, f"{package}.{step.label}")
        if op in ("set_setting", "unset_setting", "restore_setting"):
            key = str(args.get("key") or "").strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                raise EditError(f"{key!r} is not a setting's name: letters, digits and _")
            value = parse_value(str(args.get("value", ""))) if op == "set_setting" else None
            if key == PRICES:
                entry = self._prices_change(loaded, package, step, op, value)
                return change(project, lambda text: set_step_change(text, name, entry or None))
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
                    if op == "set_setting":
                        new[key] = value
                    else:
                        new.pop(key, None)
                    return set_step_with(text, item[1], new or None) if item else set_file_with(text, new or None)

                made = change(file, put_with)
            else:
                patch = merge_patch(base, desired)
                entry = {k: v for k, v in own.items() if k != "with"}
                if patch:
                    entry["with"] = patch
                made = change(project, lambda text: set_step_change(text, name, entry or None))
        elif op in ("move_step", "take_out_step"):
            if op == "take_out_step" and len(pkg.steps) == 1:
                raise EditError(f"it is the only step of package {package}; take the package out of run: instead")
            if self._in_place(loaded, package):
                at = self._listed_at(pkg, step)
                assert at is not None
                to = None if op == "take_out_step" else int(args.get("to", index))
                if len(at) == 3:  # by stage: the place in the stage's own list
                    _, stage, k = at
                    to = None if to is None else k + to - index
                    made = change(self._list_file(pkg), lambda text: reorder_stage(text, stage, k, to))
                else:
                    made = change(self._list_file(pkg), lambda text: reorder(text, at[1], to))
            else:
                place, last = self._place_change(loaded, package, index, step, op, args)

                def put(text: str) -> str:
                    return set_step_change(set_step_change(text, name, None) if last else text, name, place)

                made = change(project, put)
        else:
            raise EditError(f"no step edit {op}")
        return made

    def _prices_change(self, loaded: _Loaded, package: str, step: "StepDecl", op: str, value: object) -> dict:
        """The project's own steps: entry of the step once how its shadow prices are found is set to value, taken out
        (`shadow_pricing: null`, no shadow prices) or put back. It goes there whoever owns the step's file: what the
        prices must fit stays in the spec."""
        from .step_edits import merge_patch

        own = self._own_changes(loaded).get(f"{package}.{step.label}") or {}
        entry = {k: v for k, v in own.items() if k != PRICES}
        starter, file, below = self._prices(loaded, package, step)
        if op == "set_setting":
            if not isinstance(value, dict):
                raise EditError("shadow_pricing is a mapping, such as {method: simulation, max_iterations: 10}")
            if value != (starter or {}):
                entry[PRICES] = merge_patch(below, value)
        elif op == "unset_setting" and starter is not None:
            entry[PRICES] = None
        return entry

    def _put_back(self, step_id: str) -> Change:
        """Drop the project's own `null` of a step in steps:, so the step runs again where its files put it."""
        from .step_edits import set_step_change

        name = step_id.replace(":", ".", 1)
        loaded = self.state().loaded
        if loaded is None:
            raise EditError(self.state().error or "the project could not be read")
        own = self._own_changes(loaded)
        if name not in own or own[name] is not None:
            raise EditError(f"this project's steps: does not take {name} out")
        key = self._key(loaded, name)
        return change(self.root / "project.yaml", lambda text: set_step_change(text, key, None))

    # ------------------------------------------------------------------ runs
    def runs(self) -> dict:
        """The project's saved runs (as `choicegraph runs` lists them), the scenarios it can run, and the run the
        app started."""
        from ..core import runs as saved, seeds
        from .runner import free_name

        loaded = self.state().loaded
        folders = [layer.folder for layer in loaded.decl.chain] if loaded else [self.root]
        scenarios = sorted({p.stem for f in folders for p in Path(f).glob("scenarios/*.yaml")})
        rows = []
        for r in saved.list_runs(self.root):
            rows.append(_run_row(r["name"], r["meta"], r["bytes"]))
            if "seeds" in r["meta"]:  # run --seeds: the row of the whole, then one for each seed's own run
                metas = seeds.run_metas(saved.run_folder(self.root, r["name"]))
                rows += [_run_row(f"{r['name']}/{seeds.PREFIX}{k}", meta, None) for k, meta in metas.items()]
        return {
            "runs": rows,
            "free_name": free_name(self.root),
            "scenarios": scenarios,
            "flows": list(loaded.decl.flows) if loaded else [],
            "active": self.runner.status(),
        }

    def run(self, name: str) -> dict:
        from .results import run_view

        return run_view(self.root, name)

    def compare(self, base: str, scenario: str, save: bool = False, anyway: bool = False) -> dict:
        from .results import compare_view

        return compare_view(self.root, base, scenario, save, anyway)

    def undo(self, everything: bool = False) -> dict:
        kept: list[str] = []  # why an edit could not be undone
        with self._lock:
            if everything:
                done, kept = self.session.undo_all()
            else:
                done = self.session.undo_last()
            self._state = None
        return {"undone": [self._shown(p) for p in done], "kept": kept, "changes": self.changes()}

    def changes(self) -> list[dict]:
        """Every file the app has written since it started, as the lines that changed."""
        self.state()  # the chain, to name a starter's files
        return self.session.changes(self._shown)


def _at(raw: Any, path: tuple) -> Any:
    """What a YAML document holds at a path of keys and places."""
    for key in path:
        raw = raw[key]
    return raw


def _is_model(step: "StepDecl") -> bool:
    """Whether the step has a spec to show and change."""
    from ..core.steps import ModelStep

    return isinstance(step, ModelStep)


def _problems(graph: "SystemGraph", step: "StepDecl", index: int) -> list[str]:
    """Lint's problems with a step: those about it or in a spec it reads, and those in the file of its settings."""
    found = graph.problems_of(f"s:{step.package}:{index}")
    own = shown(step.file) if step.folder and step.file else None
    return [*found, *(p for p in graph.problems if own and p.file == own and p not in found)]


def _run_row(name: str, meta: dict, size: int | None) -> dict:
    """A saved run in the list the Run and Results screens show."""
    scenario = meta.get("scenario")
    return {
        "name": name,
        **{k: meta.get(k) for k in ("status", "started", "seconds", "peak_gb", "message")},
        "scenario": scenario.get("name") if isinstance(scenario, dict) else scenario,
        "mb": None if size is None else round(size / 1e6, 1),
    }


def shorter(message: str, root: Path) -> str:
    """A lint message with the project's own paths relative to it."""
    return message.replace(f"{root}/", "")


def _changed_rows(pkg, spec: Path, name: str) -> Path | None:
    """The coefficients CSV with the rows that coefficients: in project.yaml changes, when it changes any."""
    try:
        found = pkg.changed.get(pkg.relative(spec).parent / Path(name).name)
    except SpecError:
        return None
    return None if found is None else Path(found)


def _coefficients(pkg, spec: Path, name: str) -> Path | None:
    """The coefficients CSV a run reads for the spec: the one with the rows project.yaml changes, else the nearest
    folder's of the package."""
    found = _changed_rows(pkg, spec, name) or named_file(spec, name, tuple(pkg.roots))
    return found if found.exists() else None


def _feeds(graph, node_id: str, names: dict[str, str]) -> dict:
    """The steps this one reads from and those that read it, with the columns, from lint's dependencies. names:
    node id -> step id."""

    def one(other: str, d) -> dict:
        return {"step": names.get(other), "columns": list(d.columns), "next_pass": bool(d.feedback)}

    return {
        "from": [one(d.src, d) for d in graph.depends if d.dst == node_id],
        "to": [one(d.dst, d) for d in graph.depends if d.src == node_id],
    }
