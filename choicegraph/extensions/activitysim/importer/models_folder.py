"""The project's packages/activitysim/models folder, held in memory until every model is imported and written once.

A spec can only be finished when all of them are known: which columns it reads of its chooser's household, which of
them a logsum's spec makes, and which logsum a later model reads. `complete` does that on the specs as dicts, so nothing
reads a file back, and how a file looks (its comment, a step's settings on top, long strings) is known here alone.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from choicegraph._yaml import to_yaml

from ...._yaml import with_names
from .annotate import LINKS
from .configs import extension_yaml
from .park_and_ride import LINK
from .spec import OF_A_TOUR, Imported, change_strings, dump_yaml, with_keys
from .tables import CHOOSER_PARENTS, PERSONS_MERGED, Tables

_READS = (  # (table, how a spec names a column of it)
    ("zones", re.compile(r"\b(?:dest|orig)\.(\w+)")),
    ("persons", re.compile(r"\bperson\.(\w+)")),
    ("households", re.compile(r"\b(?:person\.)?household\.(\w+)")),
)
_OWN = re.compile(r"\bchooser\.(\w+)")  # ... and one of its chooser


@dataclass
class _Yaml:
    body: dict
    comment: str = ""  # a line above the body
    folded: bool = False  # long strings run over several lines, not as | blocks
    settings: dict = field(default_factory=dict)  # the step's, above them all

    def text(self, name: str) -> str:
        """name: the file's, without .yaml."""
        head = _folded(self.settings) if self.settings else ""
        if not self.body:
            return head
        comment = f"# {self.comment}\n" if self.comment else ""
        return (head and head + "\n") + comment + (_folded if self.folded else dump_yaml)(_said_once(self.body, name))


def _folded(body: dict) -> str:
    return to_yaml(body)


def _said_once(body: dict, name: str) -> dict:
    """A spec without what its file's name says, its own name and that of its CSV, and without the one alternative that
    stands for the rows of a table."""
    out = dict(body)
    if isinstance(out.get("alternatives_from"), str) and "alternatives" in out:
        (row,) = out.pop("alternatives")
        if "availability" in out:
            out["availability"] = out["availability"][row]
    for key in ("model", "coefficients"):
        less = {k: v for k, v in out.items() if k != key}
        if with_names(less, Path(f"{name}.yaml")).get(key) == out.get(key):
            out = less
    return out


class ModelsFolder:
    """The models `add` their files, then `complete` and `write` run once each."""

    def __init__(self) -> None:
        self._specs: dict[str, _Yaml] = {}  # by the file's name without .yaml
        self._others: dict[str, pl.DataFrame | bytes] = {}
        self.not_tour: dict[str, float] = {}  # a mode choice's column -> its number for a chooser that is no tour
        self.absent: dict[str, Any] = {}  # a column that a mode choice reads if there is one -> what it reads without
        self.logsum_columns: dict[
            str, dict[str, str]
        ] = {}  # a mode choice -> columns that a logsum of it reads otherwise
        self.later: dict[str, set[str]] = {}  # model -> the columns of persons_merged that are made after it runs
        self.priced: set[str] = set()  # the ActivitySim models whose specs have shadow prices
        self.logsum_names: dict[str, str] = {}  # location model -> the column a later model may read its logsum by

    def __contains__(self, name: str) -> bool:
        return name in self._others

    # ---- what the models put in it
    def add(self, name: str, body: dict, comment: str = "", folded: bool = False) -> None:
        """<name>.yaml. A second one of the same name takes its place."""
        self._specs[name] = _Yaml(body, comment, folded)

    def add_file(self, name: str, content: pl.DataFrame | bytes) -> None:
        """A table, for a CSV file, or a file as it is."""
        self._others[name] = content

    def add_spec(self, got: Imported) -> None:
        """A spec and the coefficients that it names."""
        self.add(got.yaml["model"], got.yaml, got.header)
        self.add_file(got.yaml["coefficients"], got.coefficients)

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, spec in self._specs.items():
            (folder / f"{name}.yaml").write_text(spec.text(name), encoding="utf-8")
        for name, content in self._others.items():
            if isinstance(content, bytes):
                (folder / name).write_bytes(content)
            else:
                content.write_csv(folder / name)

    def spec(self, name: str) -> dict:
        """The body of <name>.yaml, {} where no model has added it."""
        return self._specs[name].body if name in self._specs else {}

    # ---- what the specs need of each other
    def missing_logsums(self) -> dict[str, str]:
        """The mode choices that the specs compute logsums with and that no model has added -> the table of their choosers."""
        bodies = [spec.body for spec in self._specs.values()]
        asked = {Path(str(file)).stem: body["unit"] for body in bodies for file in (body.get("logsums") or {}).values()}
        return {name: unit for name, unit in asked.items() if name not in self._specs}

    def complete(self, tables: Tables, steps: list[dict]) -> list[str]:
        """Finish the specs and the tables' columns, once every model is here, and put the settings of the steps with
        their files. Returns the names that package.yaml lists the steps by."""
        self._store_logsums(tables, steps)
        self._discover_inputs(tables)
        self._complete_choosers(tables)
        return [self._add_step(step) for step in steps]

    def _store_logsums(self, tables: Tables, steps: list[dict]) -> None:
        """A location model's DEST_CHOICE_LOGSUM_COLUMN_NAME, when another spec reads it (MWCOG's work from home reads
        workplace_location_logsum): the step stores the model's logsum there (with: logsum_as:)."""
        for step in steps:
            label = Path(str(step.get("spec", ""))).stem
            column = self.logsum_names.get(label)
            if column and any(column in _own_reads(s.body) for name, s in self._specs.items() if name != label):
                step.setdefault("with", {})["logsum_as"] = column
                unit = self._specs[label].body["unit"]
                if column not in tables.written.setdefault(unit, []):
                    tables.written[unit].append(column)
                tables.done.setdefault(unit, set()).add(column)

    def _discover_inputs(self, tables: Tables) -> None:
        """Columns the specs read of an input table whose settings list no columns (MWCOG's files have whatever the
        file has): they are the file's, and entities.yaml declares them."""
        later: list[tuple[str, str]] = []  # a model's chooser.X: its table's own column, or a parent's
        for _name, spec in sorted(self._specs.items()):
            body, text = spec.body, _text(spec.body)
            prepare = body.get("prepare") or {}
            # a python hook's columns (the time windows' overlaps) are the step's own, not the input file's
            made = {*(prepare.get("derived") or ()), *(prepare.get("adds") or ()), *(body.get("names") or ())}
            if body.get("unit") in tables.open:
                later += [(body["unit"], c) for c in _OWN.findall(text) if c not in made]
            for table, pattern in _READS:
                for column in pattern.findall(text):
                    tables.discover(table, column)
        later.sort(key=lambda read: read[0] in LINKS)  # a person's last: its household may be found to have the column
        for table, column in later:
            if not tables.through(table, column):
                tables.discover(table, column)

    def _complete_choosers(self, tables: Tables) -> None:
        """A spec, and the specs of the logsums it computes, read `chooser.X` for columns that ActivitySim's merged
        tables have on the chooser (a tour's person's age, its household's size): the columns are prepare: columns
        that reach them through the links, when the chooser's own table has no such column."""
        bodies = {name: spec.body for name, spec in self._specs.items()}
        reads = {name: _own_reads(body) for name, body in bodies.items()}
        members = {  # the specs a joint model reads its members' utilities from: they have no prepare:, so a column they
            # need of the household is read through the link (household.hht)
            Path(body[key]).stem
            for body in bodies.values()
            if body.get("type") == "activitysim.joint"
            for key in ("member_model", "overflow_model")
            if body.get(key)
        }
        lots = {name: Path(body["logsum_via"]).stem for name, body in bodies.items() if body.get("logsum_via")}
        # a logsum that draws a lot for each destination reads what the choice of the lot does, and not the tour's own lot
        asked = {
            name: (reads[name] | reads.get(lots[name], set())) - {LINK} if name in lots else reads[name]
            for name in reads
        }
        for name, body in bodies.items():
            unit = body.get("unit")
            if unit not in CHOOSER_PARENTS or name.endswith("_sample"):
                continue
            logsums = {key: Path(str(file)).stem for key, file in (body.get("logsums") or {}).items()}
            inputs = {key: dict(given) for key, given in (body.get("logsum_inputs") or {}).items()}
            of_zones = body.get("alternatives_from") == "zones" and unit in ("persons", "tours")
            for key, logsum in logsums.items() if of_zones else ():
                # ActivitySim works out the tour mode logsum of a zone for a person, even for a tour's zones: the chooser has
                # what the preprocessor sets for one that is no tour (`df.tour_type == 'work' if _DF_IS_TOUR else False`),
                # or for one with no such column
                there = set().union(*map(tables.all_columns, PERSONS_MERGED)) - self.later.get(name, set())
                absent = {c: v for c, v in self.absent.items() if c not in there}
                none = {"tour_type": "", "tour_category": "", **dict.fromkeys(OF_A_TOUR, False)}
                known = {**none, **self.not_tour, **absent, **inputs.get(key, {})}
                if read := {c: v for c, v in known.items() if c in asked.get(logsum, ())}:
                    inputs[key] = read
                    body = with_keys(body, {"logsum_inputs": inputs}, after="logsums")
            derived = (body.get("prepare") or {}).get("derived") or {}
            given = {column for values in inputs.values() for column in values}
            wanted = reads[name].union(*(asked.get(logsum, set()) - given for logsum in logsums.values()))
            through = [file for logsum in logsums.values() for file in (logsum, lots.get(logsum)) if file]
            borrowed = _logsum_columns(body, [bodies.get(file) or {} for file in through])
            for logsum in logsums.values():
                borrowed |= self.logsum_columns.get(logsum, {})
            if unit == "persons":  # who has no tour yet, and so no lot, in a logsum that draws none
                borrowed.setdefault(LINK, "None")
            add = {}
            for column in sorted(wanted - tables.all_columns(unit) - set(derived)):
                if reach := borrowed.get(column) or tables.through(unit, column):
                    add[column] = reach
            if add and name in members:
                body = _through_links(body, add)
            elif add:
                prepare = {"prepare": {**(body.get("prepare") or {}), "derived": {**derived, **add}}}
                body = {**body, **prepare} if "prepare" in body else with_keys(body, prepare)
            if body is not bodies[name]:
                self._specs[name] = _Yaml(body, self._specs[name].comment)

    def _add_step(self, step: dict) -> str:
        """The name package.yaml lists a step by. What the step says beyond its name goes to the top of <name>.yaml: the
        model's spec, or a file of the step's own."""
        model = str(step["use"]).partition(".")[2]
        body = extension_yaml("models.yaml")["models"].get(model) or {}
        spec = Path(str(step.get("spec", ""))).stem
        name = spec if spec and "filter" not in body else model  # as core.packages.declarations.StepDecl.label
        settings = {
            **({"use": model} if name != model else {}),
            **({"spec": f"{spec}.yaml"} if spec and spec not in (name, body.get("spec")) else {}),
            **({"with": step["with"]} if step.get("with") else {}),
        }
        if settings:
            self._specs.setdefault(name, _Yaml({})).settings = settings
        return name


def _strings(node: object) -> Iterator[str]:
    """Every key and string of a spec, in its order."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node


def _text(body: dict) -> str:
    return "\n".join(_strings(body))


def _own_reads(body: dict) -> set[str]:
    """The columns that a spec reads of its chooser."""
    return set(_OWN.findall(_text(body)))


def _through_links(body: dict, reach: dict[str, str]) -> dict:
    """The spec with `chooser.X` as reach has it, for each X there."""
    return change_strings(body, lambda text: _OWN.sub(lambda m: reach.get(m[1], m[0]), text))


def _logsum_columns(spec: dict, logsums: list[dict]) -> dict[str, str]:
    """The columns the specs of its logsums make for their own choosers (a prepare: column, or an attribute
    that reads the zones the logsum's od: names), written for the model's chooser. ActivitySim's logsum calculation
    leaves them on the chooser's table, where a spec after it reads them (destination_in_cbd)."""
    made: dict[str, str] = {}
    for other in logsums:
        if other.get("unit") != spec.get("unit"):
            continue
        made.update(((other.get("prepare") or {}).get("derived")) or {})
        od = other.get("od") or {}
        zones = {"orig": od.get("orig"), "dest": od.get("dest")}
        for name, expr in (other.get("attributes") or {}).items():
            text = str(expr)
            for ns, source in zones.items():
                if source is None or not str(source).startswith("chooser."):
                    continue
                text = re.sub(rf"\b{ns}\.", f"{str(source)[len('chooser.') :]}.", text)
            if re.search(r"\b(orig|dest|od|do)\.", text) or re.search(r"\b(alt|p|c)\.", text):
                continue  # reads the pair of zones, an alternative or a coefficient: not a column of the chooser
            made.setdefault(name, text.replace("chooser.", ""))
    return made
