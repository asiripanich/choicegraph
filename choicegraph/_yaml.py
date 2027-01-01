"""YAML reading for the whole package, and the YAML that an import writes: libyaml's C code where PyYAML has it.

The C parser builds the same Python objects as ``yaml.safe_load`` about ten times
faster, which matters because a project's check reads every spec and package file.
"""

from __future__ import annotations

import copy
import functools
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from .errors import SpecError
from .machine.files import read_text

NOT_YAML = "not valid YAML:"


class _Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):  # type: ignore[misc]
    """A safe loader that refuses a mapping with the same key twice. PyYAML keeps the last one without a word."""

    def get_single_data(self):
        node = self.get_single_node()
        if node is None:
            return None
        _refuse_repeated(node)  # before `<<` is filled in, which may bring in a key that the mapping sets itself
        return self.construct_document(node)


# YAML 1.1, which PyYAML reads, takes a number with an exponent for text unless it has a dot and the exponent a sign:
# 1e-3 is a number here too, as in YAML 1.2, in a CSV and in an expression
EXPONENT: tuple[str, re.Pattern[str], list[str]] = (
    "tag:yaml.org,2002:float",
    re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)[eE][-+]?[0-9]+$"),
    list("-+.0123456789"),
)
_Loader.add_implicit_resolver(*EXPONENT)


def _refuse_repeated(root: yaml.Node) -> None:
    left, seen = [root], set()
    while left:
        node = left.pop()
        if id(node) in seen or isinstance(node, yaml.ScalarNode):  # an alias is the node of its anchor
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            left += node.value
            continue
        first: dict[str, int] = {}
        for key, value in node.value:
            left.append(value)
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value in first:
                said = f"the key {key.value!r} is written twice, first on line {first[key.value]}"
                raise yaml.constructor.ConstructorError(None, None, said, key.start_mark)
            first[key.value] = key.start_mark.line + 1


# models/<step>.yaml holds a step's settings as top-level keys beside its spec's: no spec uses these names
STEP_KEYS = (
    "use",
    "python",
    "od_matrices",
    "kind",
    "as",
    "link",
    "then",
    "reads",
    "writes",
    "skims",
    "chunk_mb",
    "blocks",
    "description",
    "spec",
    "with",
    "like",
)
# in a spec's shadow_pricing: block, how the step finds the prices; the block's other keys say what they fit
SOLVE_KEYS = (
    "method",
    "max_iterations",
    "damping",
    "tolerance",
    "max_iterations_saved",
    "scale_targets",
    "size_threshold",
    "target_threshold",
    "percent_tolerance",
    "fail_threshold",
    "daysim_absolute_tolerance",
    "daysim_percent_tolerance",
)


def load_yaml(text: str) -> Any:
    """yaml.safe_load(text), with the C parser when it is there. A key written twice is an error."""
    return yaml.load(text, Loader=_Loader)  # a safe loader, C or Python


def load_foreign_yaml(text: str) -> Any:
    """yaml.safe_load, by the C parser where PyYAML has it, for another tool's file: a key written twice keeps its last
    value, which that tool reads."""
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))  # a safe loader


class Dumper(getattr(yaml, "CDumper", yaml.Dumper)):  # type: ignore[misc]
    """PyYAML's dumper, with libyaml's emitter where PyYAML has it. A representer added here is of these files alone."""


def to_yaml(body: Any, **style: Any) -> str:
    """The body as YAML text, its keys in their order. style: what else yaml.dump takes."""
    return yaml.dump(body, Dumper=Dumper, sort_keys=False, **{"width": 110, **style})


def compose(text: str) -> yaml.Node | None:
    """The document as YAML nodes, which know the lines they are on. A key written twice is no error here."""
    return yaml.compose(text, Loader=_Loader)


def scan(text: str) -> Iterator[yaml.Token]:
    """The tokens of a YAML text, each with where it starts and ends."""
    return yaml.scan(text, Loader=_Loader)


def split_step(raw: dict) -> tuple[dict, dict, dict]:
    """A model's file in its three parts: the step's settings, the spec, and how the spec's shadow prices are found."""
    settings = {k: v for k, v in raw.items() if k in STEP_KEYS}
    spec = {k: v for k, v in raw.items() if k not in STEP_KEYS}
    solve: dict = {}
    block = spec.get("shadow_pricing")
    if isinstance(block, dict):
        solve = {k: v for k, v in block.items() if k in SOLVE_KEYS}
        if solve:
            spec["shadow_pricing"] = {k: v for k, v in block.items() if k not in SOLVE_KEYS}
    return settings, spec, solve


_COEFFICIENT = re.compile(r"\bp\.[A-Za-z_]")


def with_names(raw: dict, path: Path) -> dict:
    """A model's file with the two names that it may leave out, as they are the file's own: `model:`, and `coefficients:`,
    the CSV of that name, where the spec reads a coefficient. A file that holds no spec comes back as it is."""
    if not (isinstance(raw.get("unit") or raw.get("chooser"), str) or "." in str(raw.get("type", ""))):
        return raw
    out = {"model": path.stem, **raw}
    if "coefficients" not in out and _reads_coefficients(split_step(raw)[1]):
        out["coefficients"] = f"{path.stem}.csv"
    return out


def _reads_coefficients(value: Any, key: object = "") -> bool:
    """Whether anything in a spec is a coefficient: p.x in an expression, the scale of a nest, or coef: of a term that an
    extension's own kind of spec has."""
    if isinstance(value, dict):
        return any(k == "nests" or _reads_coefficients(v, k) for k, v in value.items())
    if isinstance(value, list):
        return any(_reads_coefficients(v) for v in value)
    return isinstance(value, str) and (key == "coef" or _COEFFICIENT.search(value) is not None)


def read_spec_yaml(path: str | Path) -> Any:
    """The spec of a model's file, with its names (`with_names`) and without the step's settings (which
    core.steps.package_files reads)."""
    raw = read_yaml(path, kind="model")
    return split_step(with_names(raw, Path(path)))[1] if isinstance(raw, dict) else raw


def model_file(path: Path) -> tuple[dict, dict, dict]:
    """A model's file in its three parts (`split_step`), with the spec's names (`with_names`), parsed once for as long as
    its text stays the same. Everyone who asks gets the same mappings: read them, never change them (`read_spec_yaml`
    gives a copy to change)."""
    return _parts(path, read_text(path))


@functools.lru_cache(maxsize=512)
def _parts(path: Path, text: str) -> tuple[dict, dict, dict]:
    raw = parsed(path, text) or {}
    if not isinstance(raw, dict):
        from .yaml_lines import shown  # here, as it reads YAML too

        raise SpecError(f"{shown(path)}: is not a mapping")
    return split_step(with_names(raw, path))


@functools.lru_cache(maxsize=512)
def parsed(path: Path, text: str) -> Any:
    """`read_yaml` of a file with this text, parsed once and shared as `model_file` is."""
    return read_yaml(path, text)


_NAMED_INSIDE = re.compile(r"""[{,]\s*[^\s{},:"']+\[[^\]]*\]\s*:""")  # {coef_ivt[work]: -0.02}


def read_yaml(path: str | Path, text: str | None = None, kind: str = "") -> Any:
    """What a YAML file holds. A file that is not valid YAML is a SpecError of one line, `file:line: not valid YAML:
    what is wrong there`. text: the file's content, when it is read already. kind: the kind of file it is
    (`schema.KINDS`); one that is not made as its kind is a SpecError too (`schema.expect`)."""
    path = Path(path)
    text = read_text(path) if text is None else text
    if kind:
        from .schema import expect  # here, as it reads YAML too

        expect(path, text, kind)
        return copy.deepcopy(parsed(path, text))  # the check has it parsed; what is returned may be changed
    try:
        raw = load_yaml(text)
    except yaml.YAMLError as exc:
        from .yaml_lines import shown  # here, as it reads YAML too

        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        what = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        if line and _NAMED_INSIDE.search("".join(text.splitlines()[line - 1 : line])):
            what += "; between { and } a name with [ ] needs quotes, or give it a line of its own"
        error = SpecError(f"{shown(path)}{f':{line}' if line else ''}: {NOT_YAML} {what}")
        error.file, error.line = str(path), line  # type: ignore[attr-defined]
        raise error from None
    return raw
