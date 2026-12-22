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
from typing import TYPE_CHECKING

import yaml

from ..spec import SpecError
from ..yaml_lines import key_lines
from .edits import Change, EditError, Session, change
from .files import plain, read

_GONE = object()  # Workspace._order: the project's own steps: has no entry for the step

if TYPE_CHECKING:
    from ..core.decl import Declarations, StepDecl
    from ..core.graph import SystemGraph
    from ..core.project_decl import ProjectDecl

SKIP = frozenset({"runs", "inputs", ".git", "__pycache__", ".choicegraph", ".venv", "node_modules"})
WATCHED = frozenset({".yaml", ".yml", ".csv", ".py"})


@dataclass
class _Loaded:
    decl: "ProjectDecl"
    declarations: "Declarations"
    graph: "SystemGraph"  # lint's answer: the plan, the steps' nodes, what reads what, the problems
    ids: dict[str, tuple[str, int]]  # package:label -> (package, index)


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
        for folder in self._folders:
            for dirpath, dirnames, filenames in os.walk(folder):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP and not d.startswith("."))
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
            return _State(sig, error=str(exc))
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
                    "problems": len(_problems(loaded.graph, step)),
                    "scope": scopes[package],
                    "list": {"owned": scopes[package] == "stage"} if step.file else None,
                }
            )
        taken_out = [
            {"id": name.replace(".", ":", 1), "package": name.partition(".")[0], "label": name.partition(".")[2]}
            for name, change in self._own_changes().items()
            if change is None and "." in str(name)
        ]
        loops = [
            {"name": lp.name, "first": lp.first, "last": lp.last, "max_iterations": lp.max_iterations}
            for lp in plan.loops
        ]
        return {"error": None, "steps": steps, "loops": loops, "taken_out": taken_out}

    @staticmethod
    def _kind(step: "StepDecl") -> str:
        """What the page calls the step: a choice model, a step of an extension's code, or the project's own code."""
        if step.kind == "model":
            return "model"
        if step.kind == "python":
            return "code" if "use" in step.options else "own code"
        return "matrices"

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
            "problems": [shorter(p, self.root) for p in _problems(graph, step)],
            "settings": self._settings_json(loaded, package, index, step),
            "list": self._list_json(loaded, package, index, step) if step.file else None,
            "model": None,
            "files": [],
        }
        if step.kind != "model":
            return out
        spec = Path(step.target)
        files = [spec]
        wanted = spec
        if file:
            wanted = (spec.parent / file).resolve()
        view = read_model(wanted, lambda name: _coefficients(pkg, wanted, name), self._shown(wanted))
        own = read_model(spec, lambda name: _coefficients(pkg, spec, name), self._shown(spec))
        files += [(spec.parent / r).resolve() for r in own.related]
        if wanted not in files:
            return {**out, "error": f"{step_id} reads no spec {file}"}
        out["files"] = [
            {
                "file": str(Path(f).relative_to(spec.parent)) if Path(f).is_relative_to(spec.parent) else str(f),
                "shown": self._shown(f),
                "owned": self.owned(f),
                "open": f == wanted,
            }
            for f in files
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
            model["coefficients_shown"] = self._shown(view.coefficients_path)
            model["coefficients_overrides"] = self._overrides(pkg, Path(view.coefficients_path))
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
        if step.kind != "model":
            raise EditError(f"{step_id} has no model spec to edit")
        own = Path(step.target)
        spec = (own.parent / file).resolve() if file else own
        if spec != own:
            from .model import read_model

            related = read_model(own, lambda name: None, "").related
            if spec not in {(own.parent / r).resolve() for r in related}:
                raise EditError(f"{step_id} reads no spec {file}")
        raw = yaml.safe_load(plain(read(spec))) or {}
        name = raw.get("coefficients") if isinstance(raw, dict) else None
        return pkg, spec, (_coefficients(pkg, spec, name) if isinstance(name, str) else None)

    def edit(self, step_id: str, file: str | None, op: str, args: dict) -> dict:
        """Make one edit (edits.py), write it, and answer with the step as it now reads and every change so far."""
        from .edits import plan_edit
        from .step_edits import LIST_OPS, SETTING_OPS

        if op in SETTING_OPS or op in LIST_OPS:
            return self.step_edit(step_id, op, args)
        with self._lock:  # from reading the files to writing them, so two edits at once are both kept
            pkg, spec, csv_path = self._spec_of(step_id, file)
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

    def _own_changes(self) -> dict:
        """steps: of the project's own project.yaml, as written."""
        from .._yaml import load_yaml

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

    def _with(self, loaded: _Loaded, package: str, index: int, step: "StepDecl") -> tuple[dict, dict, dict, dict]:
        """(the step's item's with: as package.yaml writes it, with: as the project reads it, with: as the starter
        gives it, the project's own steps: change of the step)."""
        from .._yaml import load_yaml
        from ..core import step_changes

        at = self._item_index(step)
        item = {} if at is None else (load_yaml(plain(read(Path(str(step.file))))) or {})["steps"][at]
        item = {"use": item} if isinstance(item, str) else dict(item or {})
        mine = loaded.decl.step_changes.get(package, {}).get(step.label) or {}
        theirs = self._parent_changes(loaded, package).get(step.label) or {}
        written = dict(step_changes.merge(item, mine)).get("with") or {}  # type: ignore[call-overload]
        base = dict(step_changes.merge(item, theirs)).get("with") or {}  # type: ignore[call-overload]
        own = self._own_changes().get(f"{package}.{step.label}") or {}
        return item.get("with") or {}, written, base, own

    def _settings_json(self, loaded: _Loaded, package: str, index: int, step: "StepDecl") -> dict:
        from .step_edits import flow

        if not step.file:
            return {"rows": [], "goes_to": None}
        _, written, base, own = self._with(loaded, package, index, step)
        gone = object()
        rows = [
            {
                "key": k,
                "value": flow(written[k]) if k in written else None,
                "starter": flow(base[k]) if k in base else None,
                "changed": written.get(k, gone) != base.get(k, gone),
                "restorable": k in (own.get("with") or {}),
                "filled": False,
            }
            for k in dict.fromkeys([*base, *written])
        ]
        for k, v in (step.options.get("with") or {}).items():  # what the extension fills in
            if k not in written and k not in base:
                rows.append({"key": k, "value": flow(v), "starter": None, "changed": False, "restorable": False,
                             "filled": True, "fixed": step.kind == "model"})  # fmt: skip
        listed = Path(step.file)
        return {"rows": rows, "goes_to": self._shown(listed) if self.owned(listed) else "project.yaml"}

    @staticmethod
    def _item_index(step: "StepDecl") -> int | None:
        """The step's place in the steps: of the package.yaml that lists it (None: project.yaml's steps: adds it)."""
        if not step.file or Path(step.file).name != "package.yaml":
            return None
        lines = key_lines(plain(read(Path(step.file))))
        return next((k[1] for k, v in lines.items() if len(k) == 2 and k[0] == "steps" and v == step.line), None)

    def _in_place(self, loaded: _Loaded, package: str) -> bool:
        """Whether a move in the package edits its package.yaml in place: the project owns that file and no
        steps: entry takes out, moves or adds one of its steps. Otherwise a move is a line of steps:."""
        from ..core import step_changes

        steps = loaded.declarations.packages[package].steps
        if not steps or not all(s.file and Path(s.file).name == "package.yaml" for s in steps):
            return False
        if not self.owned(str(steps[0].file)):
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
            listed = Path(str(step.file))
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

        own = dict(self._own_changes())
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
        own = self._own_changes().get(name) or {}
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
            places = [{"first_in": f"{package}.{stage}"}]
            if to > 0 and want[to - 1][1] == stage:
                places = [{"after": f"{package}.{want[to - 1][0]}"}]
            if to + 1 < len(want) and want[to + 1][1] == stage:
                places.append({"before": f"{package}.{want[to + 1][0]}"})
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
        from .step_edits import merge_patch, parse_value, reorder, set_step_change, set_step_with

        loaded, package, index, pkg, step = self._find(step_id)
        if not step.file:
            raise EditError(f"{step_id} is not listed in a package.yaml or in project.yaml")
        listed = Path(step.file)
        at = self._item_index(step)
        project = self.root / "project.yaml"
        name = f"{package}.{step.label}"
        if op in ("set_setting", "unset_setting", "restore_setting"):
            key = str(args.get("key") or "").strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                raise EditError(f"{key!r} is not a setting's name: letters, digits and _")
            item_with, written, base, own = self._with(loaded, package, index, step)
            value = parse_value(str(args.get("value", ""))) if op == "set_setting" else None
            desired = dict(written)
            if op == "set_setting":
                desired[key] = value
            elif op == "unset_setting" or key not in base:
                desired.pop(key, None)
            else:
                desired[key] = base[key]
            changed_here = key in (own.get("with") or {})
            if at is not None and self.owned(listed) and not changed_here and op != "restore_setting":
                new_with = dict(item_with)
                if op == "set_setting":
                    new_with[key] = value
                else:
                    new_with.pop(key, None)
                made = change(listed, lambda text: set_step_with(text, at, new_with or None))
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
                assert at is not None
                to = None if op == "take_out_step" else int(args.get("to", index))
                made = change(listed, lambda text: reorder(text, at, to))
            else:
                place, last = self._place_change(loaded, package, index, step, op, args)

                def put(text: str) -> str:
                    return set_step_change(set_step_change(text, name, None) if last else text, name, place)

                made = change(project, put)
        else:
            raise EditError(f"no step edit {op}")
        return made

    def _put_back(self, step_id: str) -> Change:
        """Drop the project's own `null` of a step in steps:, so the step runs again where its files put it."""
        from .step_edits import set_step_change

        package, _, label = step_id.partition(":")
        name = f"{package}.{label}"
        own = self._own_changes()
        if name not in own or own[name] is not None:
            raise EditError(f"this project's steps: does not take {name} out")
        return change(self.root / "project.yaml", lambda text: set_step_change(text, name, None))

    # ------------------------------------------------------------------ runs
    def runs(self) -> dict:
        """The project's saved runs (as `choicegraph runs` lists them), the scenarios it can run, and the run the
        app started."""
        from ..core import runs as saved
        from .runner import free_name

        loaded = self.state().loaded
        folders = [layer.folder for layer in loaded.decl.chain] if loaded else [self.root]
        scenarios = sorted({p.stem for f in folders for p in Path(f).glob("scenarios/*.yaml")})
        rows = []
        for r in saved.list_runs(self.root):
            meta = r["meta"]
            rows.append(
                {
                    "name": r["name"],
                    "status": meta.get("status"),
                    "started": meta.get("started"),
                    "seconds": meta.get("seconds"),
                    "peak_gb": meta.get("peak_gb"),
                    "message": meta.get("message"),
                    "scenario": (meta.get("scenario") or {}).get("name")
                    if isinstance(meta.get("scenario"), dict)
                    else meta.get("scenario"),
                    "mb": round(r["bytes"] / 1e6, 1),
                    "study": r["study"],
                }
            )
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


def _problems(graph: "SystemGraph", step: "StepDecl") -> list[str]:
    """Lint's problems that name this step: its label, or its spec's file name."""
    names = {step.label}
    if step.kind == "model":
        names.add(Path(step.target).name)
    return [p for p in graph.problems if any(_names(p, n) for n in names)]


def shorter(message: str, root: Path) -> str:
    """A lint message with the project's own paths relative to it."""
    return message.replace(f"{root}/", "")


def _names(message: str, name: str) -> bool:
    """Whether a lint message names `name` as a whole word (a file or a step label)."""
    import re

    return re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", message) is not None


def _coefficients(pkg, spec: Path, name: str) -> Path | None:
    """The coefficients CSV a run reads for the spec: the nearest folder of the package with the same relative
    path (core.project._overlay_coefficients), else the one beside the spec."""
    try:
        found = pkg.find(pkg.relative(spec).parent / Path(name).name)
    except SpecError:
        found = None
    if found is not None:
        return Path(found)
    beside = spec.parent / name
    return beside if beside.exists() else None


def _feeds(graph, node_id: str, names: dict[str, str]) -> dict:
    """The steps this one reads from and those that read it, with the columns, from lint's dependencies. names:
    node id -> step id."""

    def one(other: str, d) -> dict:
        return {"step": names.get(other), "columns": list(d.columns), "next_pass": bool(d.feedback)}

    return {
        "from": [one(d.src, d) for d in graph.depends if d.dst == node_id],
        "to": [one(d.dst, d) for d in graph.depends if d.src == node_id],
    }
