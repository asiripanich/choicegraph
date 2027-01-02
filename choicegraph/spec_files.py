"""The files that specs are in: finding, reading and keeping them.

`load_spec` gives the model of a file, and parses it again only when a file it was read from has other content. The
parsed specs and compiled models of a process (`kept`) can be handed to the processes it starts, and `forget` drops them.
`named_file` says where a file that a spec names is, and `files_of_spec` which files its choices come from.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import pickle
import re
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar

from . import group_values
from .errors import SpecError
from .spec import _ALTERNATIVES, ChoiceModel, own_sample, parse_spec
from .spec_expressions import ALT

T = TypeVar("T")

_loaded: ContextVar[dict | None] = ContextVar("choicegraph_loaded_specs", default=None)
_digests: ContextVar[dict | None] = ContextVar("choicegraph_file_digests", default=None)


@contextmanager
def reuse_loaded_specs() -> Iterator[None]:
    """Inside the block, a spec or coefficients file loaded again (`reused`) gives what it gave the first time, rather
    than being read again. A project's check reads the same spec for several steps, logsums and samples; this halves its
    time. Only for code that reads models and changes none of them. The same block hashes each file once: its digests
    are kept with the models."""
    if _loaded.get() is not None:
        yield
        return
    token = _loaded.set({})
    digest_token = _digests.set({})
    try:
        yield
    finally:
        _digests.reset(digest_token)
        _loaded.reset(token)


def reused(kind: str, path: Path, load: Callable[[], T], *how: Any) -> T:
    """load(), or what it gave before for the same file, loaded in the same way, inside reuse_loaded_specs."""
    cache = _loaded.get()
    if cache is None:
        return load()
    key = (kind, path.resolve(), group_values.now(), *how)
    if key not in cache:
        cache[key] = load()
    return cache[key]


def _candidates(spec_path: Path, name: str, folders: tuple[Path, ...]) -> Iterator[Path]:
    """Where a file that a spec names can be, nearest folder first and beside the spec last."""
    beside = (spec_path.parent / name).resolve()
    roots = [r.resolve() for r in folders]
    inside = next((beside.relative_to(r) for r in roots if beside.is_relative_to(r)), None)
    if inside is not None:
        yield from (r / inside for r in roots)
    elif not beside.exists() and (at := next((r for r in roots if spec_path.resolve().is_relative_to(r)), None)):
        # a file outside the package: a copy of the spec in another place names it as the one it stands for does
        its = spec_path.resolve().relative_to(at).parent
        yield from ((r / its / name).resolve() for r in roots if r != at)
    yield beside


def named_file(spec_path: Path, name: str, folders: tuple[Path, ...] = ()) -> Path:
    """The file a spec names (its coefficients, another spec, a table), whose path starts from the spec's own folder.
    folders: those of the spec's package, nearest first. The first one that has the file gives it, as for every file
    of a package, so a project can hold its own copy of the spec and not of the files it names, or the reverse."""
    *near, beside = _candidates(spec_path, name, folders)
    return next((p for p in near if p.exists()), beside)


def with_named_specs(path: str | Path, folders: tuple[Path, ...] = ()) -> list[Path]:
    """The spec at path and the specs it names, and those that they name: its logsums, its sample, the models of its
    members. Each is a value that ends in .yaml and a file that holds a spec, so an extension's own keys count too."""
    from ._yaml import model_file

    out: list[Path] = []
    left = [Path(path)]
    while left:
        f = left.pop(0)
        try:
            raw = model_file(f)[1]
        except (SpecError, OSError):
            raw = {}  # reported where the spec is loaded
        if not out or "model" in raw:
            out.append(f)
            named = [named_file(f, name, folders) for name in file_names(raw) if name.endswith(".yaml")]
            left += [n for n in dict.fromkeys(named) if n not in out and n not in left and n.exists()]
    return out


def files_of_spec(path: str | Path, folders: tuple[Path, ...] = ()) -> list[Path]:
    """Every file the choices of a spec come from: the spec, the specs it names, and the other files that each of them
    names (coefficients, a table of probabilities or of alternatives)."""
    out: list[Path] = []
    for f in with_named_specs(path, folders):
        out += [f, *(p for name in names_in_spec(f) if (p := named_file(f, name, folders)).is_file())]
    return list(dict.fromkeys(out))


def coefficients_of(path: str | Path, folders: tuple[Path, ...] = ()) -> list[Path]:
    """The coefficients files among `files_of_spec`."""
    from ._yaml import model_file

    out: list[Path] = []
    for f in with_named_specs(path, folders):
        try:
            name = model_file(f)[1].get("coefficients")
        except (SpecError, OSError):
            continue
        if isinstance(name, str) and (file := named_file(f, name, folders)).is_file():
            out.append(file)
    return list(dict.fromkeys(out))


def names_in_spec(path: Path) -> list[str]:
    """The names of the files that a spec names, as it writes them; none for one that cannot be read."""
    from ._yaml import model_file

    try:
        raw = model_file(path)[1]
    except (SpecError, OSError):
        return []
    table = raw.get("probabilities", {}).get("table") if isinstance(raw.get("probabilities"), dict) else None
    return list(dict.fromkeys([*file_names(raw), *([str(table)] if table else [])]))


_FILE_NAME = re.compile(r"[\w./-]+\.(csv|yaml|yml|parquet|json)(?=#|$)")


def file_names(value: Any) -> Iterator[str]:
    """The values in YAML that are written as a file's name: probs.csv, classes.yaml#classes."""
    if isinstance(value, str) and (found := _FILE_NAME.match(value)):
        yield found[0]
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from file_names(v)


def load_spec(
    path: str | Path, filter: str | None = None, name: str | None = None, folders: tuple[Path, ...] = ()
) -> ChoiceModel:
    """The spec at path. filter: an extra chooser filter (an extension model's, which
    says which of its choosers choose), joined to the spec's own filter with and.
    name: the model's name in place of the spec's (the extension model's, so two
    models sharing one spec are logged apart).
    folders: where the files it names are looked up (`named_file`); beside the spec when left out."""
    path = Path(path)
    return reused("spec", path, lambda: _kept_spec(path, filter, name, folders), filter, name, folders)


def _kept_spec(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]) -> ChoiceModel:
    """The spec, parsed once while the file and the probabilities table it reads keep their content. The files it
    names are looked up each time, since a project may have got its own copy of one since."""
    folders = tuple(f.resolve() for f in folders)  # as the blocks give them, whatever path the project was opened by

    def files(model: ChoiceModel) -> list[Path]:
        lookup = model.prepare.lookup if model.prepare is not None else None
        if lookup is None:
            return [path]
        # with the nearer places that have no such table yet: one made there is then read
        return [path, *dict.fromkeys(_candidates(path, lookup.named, folders))]

    own = group_values.now()
    key = ("spec", str(path.resolve()), filter, name, tuple(str(f) for f in folders), own)
    model = kept(key, lambda: _of_content(path, filter, name, folders), files)
    model = copy.copy(model)  # callers may point their copy at other coefficients
    object.__setattr__(model, "_parsed", (key, tuple(files(model))))
    object.__setattr__(model, "folders", folders)
    object.__setattr__(model, "own", own)
    if model.coefficients:
        object.__setattr__(model, "coefficients", str(named_file(path, model.coefficients, folders)))
    if model.logsums:
        found = {n: str(named_file(path, f, folders)) for n, f in model.logsums.items()}
        object.__setattr__(model, "logsums", found)
    if model.sample and model.sample.spec:
        object.__setattr__(
            model, "sample", replace(model.sample, spec=str(named_file(path, model.sample.spec, folders)))
        )
    if model.logsum_via:
        object.__setattr__(model, "logsum_via", str(named_file(path, model.logsum_via, folders)))
    if model.files:
        object.__setattr__(model, "files", {t: str(named_file(path, f, folders)) for t, f in model.files.items()})
    return model


def _of_content(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]) -> ChoiceModel:
    """The spec parsed, or what a file with the same name and content gave: every saved run has its own copy of the
    project's specs, and a process that compares runs reads them all."""
    digest = file_digest(path)
    same = (digest, path.stem, filter, name, group_values.now())
    model = _BY_CONTENT.get(same)
    if model is None:
        model = _load_spec(path, filter, name, folders)
        lookup = model.prepare.lookup if model.prepare is not None else None
        if lookup is None and digest is not None and file_digest(path) == digest:  # a table beside it can be another
            _BY_CONTENT[same] = model
    return model


# (a spec's digest, its file's name, filter, name) -> the model, for as long as _KEPT has it for some file
_BY_CONTENT: weakref.WeakValueDictionary[tuple, ChoiceModel] = weakref.WeakValueDictionary()
_KEPT: dict[tuple, tuple] = {}  # key -> (the files it was built from with their digests, the value)
_ANSWERS: list = []  # the caches `until_forgotten` made
F = TypeVar("F", bound=Callable)


def until_forgotten(function: F) -> F:
    """`function` with every answer it gives kept, for what is worked out from the text of a project's files: its
    answers go when `forget` is called."""
    cached: Any = functools.lru_cache(maxsize=None)(function)
    _ANSWERS.append(cached)
    return cached


def forget() -> None:
    """Drop the parsed specs, compiled models and expressions this process keeps for the files it read. A run reads one
    project and has no need of it; a process that opens hundreds, such as a test run, would hold them all to its end,
    millions of objects for every full garbage collection to walk."""
    _KEPT.clear()
    _BY_CONTENT.clear()
    _ALTERNATIVES.clear()
    for cached in _ANSWERS:
        cached.cache_clear()


def file_digest(path: str | Path) -> str | None:
    """A hash of the file's bytes, or None when it cannot be read. File times and sizes
    are not enough: a coefficient edited to a value of the same length within the
    filesystem's time granularity keeps both. Inside reuse_loaded_specs a file is
    hashed once."""
    memo = _digests.get()
    key = str(path)
    if memo is not None and key in memo:
        return memo[key]
    try:
        with open(path, "rb") as f:
            digest = hashlib.file_digest(f, "blake2b").hexdigest()
    except OSError:
        digest = None
    if memo is not None:
        memo[key] = digest
    return digest


def kept(key: tuple, make, files):
    """make() for key, built again only once a file it was built from differs in content.
    files(value) names those files, which are known only after reading the first one.
    One cache serves parsed specs and compiled models, so both follow the same rule."""
    found = _KEPT.get(key)
    if found is not None and all(file_digest(f) == d for f, d in found[0]):
        return found[1]
    value = make()
    _KEPT[key] = (tuple((f, file_digest(f)) for f in files(value)), value)
    return value


def save_kept(path: str | Path) -> bool:
    """Write everything `kept` holds in this process (parsed specs, compiled models) to one file, for the
    processes this one starts: each takes it over with `take_kept` rather than parse and compile every spec
    again. False, and no file, when nothing is kept or something kept cannot be pickled (the processes then
    parse for themselves, as before)."""
    if not _KEPT:
        return False
    try:
        data = pickle.dumps(_KEPT, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:  # whatever an extension's own spec may hold; nothing depends on the file
        return False
    Path(path).write_bytes(data)
    return True


def take_kept(path: str | Path) -> int:
    """Take over what `save_kept` wrote in the process that started this one; the number of entries taken.
    An entry is still checked against its files' content when it is asked for (`kept`), so a file edited since
    is read again. A file that is not there, or cannot be read, gives nothing: this process parses its specs."""
    try:
        with open(path, "rb") as f:
            found = pickle.load(f)
    except Exception:  # a missing or unreadable file only costs the parsing it would have saved
        return 0
    taken = 0
    for key, value in found.items():
        if key not in _KEPT:
            _KEPT[key] = value
            taken += 1
    return taken


def _load_spec(path: Path, filter: str | None, name: str | None, folders: tuple[Path, ...]) -> ChoiceModel:
    """The spec parsed, with the files it names as it writes them."""
    from ._yaml import read_spec_yaml
    from .yaml_lines import at_file

    with at_file(path):
        raw = read_spec_yaml(path)
        if filter is not None:
            own = raw.get("filter")
            raw = {**raw, "filter": f"({own}) and ({filter})" if own is not None else filter}
        if name is not None:
            raw = {**raw, "model": name}
        own = group_values.now()
        reader = own.of(str(raw.get("unit"))) if own is not None else None
        return parse_spec(raw, lambda file: named_file(path, file, folders), reader)


def load_logsum_spec(model: ChoiceModel, name: str) -> ChoiceModel:
    """The model a spec names under logsums: as `name`. One spec may serve two logsums (to and from a stop)."""
    sub = _named_spec(model, f"logsums.{name}", model.logsums[name], name)
    if sub.sample:
        raise SpecError(
            f"{model.name}: logsums: {name}: {Path(model.logsums[name]).name} has a sample:, but a logsum read by "
            f"another model is worked out over every alternative; name a copy of that spec without its sample:"
        )
    return sub


def _named_spec(model: ChoiceModel, key: str, path: str | Path, name: str | None = None) -> ChoiceModel:
    """A spec that a spec names, which must be there, looked up in the same folders and with the same numbers of a group."""
    if not Path(path).is_file():
        raise SpecError(f"{model.name}.{key}: {path} not found")
    with group_values.reading(model.own):
        return load_spec(path, name=name, folders=model.folders)


def load_via_spec(model: ChoiceModel) -> ChoiceModel:
    """The model a spec names under logsum_via:, checked to choose a zone as od.via."""
    if model.logsum_via is None:
        raise SpecError(f"{model.name} has no logsum_via: to load")
    sub = _named_spec(model, "logsum_via", model.logsum_via)
    where = f"{model.name}: logsum_via: {Path(model.logsum_via).name}"
    if not sub.alternatives_from or sub.od.get("via") != ALT:
        raise SpecError(f"{where} must choose the via zone: a spec with alternatives_from: zones and od.via: alt")
    if sub.sample or sub.logsums or sub.shadow_pricing or sub.sequence:
        raise SpecError(f"{where} is worked out for every destination, so it has no sample, logsums, prices or rounds")
    return sub


def load_sample_spec(model: ChoiceModel) -> ChoiceModel:
    """The model that a destination model draws its sample with: its own utility (`own_sample`), or the spec that sample:
    names, checked to choose among the same alternatives for the same choosers."""
    if model.sample is None:
        raise SpecError(f"{model.name} has no sample: to load")
    if model.sample.spec is None:
        sub = own_sample(model)
        if (parsed := getattr(model, "_parsed", None)) is not None:  # compiled once for its file's content (`kept`)
            object.__setattr__(sub, "_parsed", ((*parsed[0], "sample"), parsed[1]))
        return sub
    sub = _named_spec(model, "sample", model.sample.spec)
    where = f"{model.name}: sample: {Path(model.sample.spec).name}"
    if sub.choosers != model.choosers or sub.alternatives_from != model.alternatives_from:
        raise SpecError(
            f"{where} must choose among {model.alternatives_from} for {model.choosers}, "
            f"as {model.name} does; it chooses among {sub.alternatives_from} for {sub.choosers}"
        )
    if sub.sample:
        raise SpecError(f"{where} has a sample of its own; a sample model chooses among every alternative")
    if sub.prepare:
        raise SpecError(
            f"{where} has a prepare: block, which never runs; it reads the columns {model.name}'s prepare: makes"
        )
    return sub
