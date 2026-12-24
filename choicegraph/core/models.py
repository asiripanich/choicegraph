"""The models of a project's steps, compiled with what the project lays over them."""

from __future__ import annotations

from pathlib import Path

from ..engine import SAMPLE_KEY
from ..errors import SpecError
from ..spec import ChoiceModel
from ..spec_files import load_logsum_spec, load_sample_spec
from .choice import EntityChoice, ExtensionModel, compile_any, overlay_constants, specs_of
from .constants import Constants
from .decl import PackageDecl


def _overlay_coefficients(model: ChoiceModel | EntityChoice | ExtensionModel, pkg: PackageDecl, spec_path: str) -> None:
    """The specs read the coefficients files whose rows the project changes (core.coefficient_rows)."""
    if not pkg.changed:
        return
    for spec in specs_of(model):
        if not spec.coefficients:
            continue
        rel = pkg.relative(spec_path).parent / Path(spec.coefficients).name
        found = pkg.changed.get(rel)
        if found is not None:
            object.__setattr__(spec, "coefficients", str(found.resolve()))


def _logsum_models(model, pkg: PackageDecl, constants: Constants, seen: tuple[str, ...] = ()) -> dict:
    """The compiled models whose logsums a spec reads (logsums: name: file.yaml), each
    with its own logsum models and the project's coefficients overlay."""
    if isinstance(model, (EntityChoice, ExtensionModel)):
        return {}
    wanted = sorted({r.name for r in model.requires() if r.ns == "logsum"})
    missing = [n for n in wanted if n not in model.logsums]
    if missing:
        raise SpecError(
            f"{model.name}: reads logsum.{missing[0]}; name its spec under logsums:, "
            f"e.g. logsums: {{{missing[0]}: {missing[0]}.yaml}}"
        )
    out = {}
    for name, path in model.logsums.items():
        if name in seen:
            raise SpecError(f"{model.name}: logsums go round in a loop through {name}")
        sub = load_logsum_spec(model, name)
        _overlay_coefficients(sub, pkg, path)
        overlay_constants(sub, constants)
        out[name] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    if model.sample:
        sub = load_sample_spec(model)
        _overlay_coefficients(sub, pkg, model.sample.spec)
        overlay_constants(sub, constants)
        out[SAMPLE_KEY] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    return out
