"""Finding packages: a project's own folder, or an installed extension.

An extension is a package (package.yaml, entities.yaml, models, python
steps) that ships inside an installed Python distribution. Each one is
registered under the entry point group ``choicegraph.packages``; the value
is an importable module whose folder holds the package:

    [project.entry-points."choicegraph.packages"]
    activitysim = "choicegraph.extensions.activitysim"

choicegraph registers its own built-in extensions the same way, so an
outside extension is found exactly like a built-in one.

A project names packages in project.yaml as before. For each name the
search path is:

    <project>/packages/<name>/     the project's own files (optional)
    the installed extension        (optional)

and every file is looked up in that order, so a project can replace any
file of an extension (a spec, its coefficients, the step list in
package.yaml) by putting a file with the same relative path in its own
folder, the way ActivitySim stacks config folders. A name with neither is
an error.
"""
from __future__ import annotations

import importlib
import importlib.metadata
from pathlib import Path

from ..spec import SpecError

GROUP = "choicegraph.packages"
_BUILTIN = Path(__file__).resolve().parent.parent / "extensions"


def installed() -> dict[str, Path]:
    """name -> folder of every installed extension."""
    found: dict[str, Path] = {}
    for ep in importlib.metadata.entry_points(group=GROUP):
        if ep.name in found:
            continue
        try:
            mod = importlib.import_module(ep.value.split(":")[0])
        except ImportError as exc:
            raise SpecError(f"extension {ep.name!r}: cannot import {ep.value!r}: {exc}") from None
        found[ep.name] = Path(mod.__file__).resolve().parent
    # a source checkout that was never installed has no entry points yet
    if _BUILTIN.is_dir():
        for p in sorted(_BUILTIN.iterdir()):
            if (p / "package.yaml").exists() and p.name not in found:
                found[p.name] = p
    return found


def package_roots(project_root: str | Path, name: str) -> list[Path]:
    """The folders a package's files are looked up in, first match wins."""
    roots = []
    local = Path(project_root) / "packages" / name
    if local.is_dir():
        roots.append(local)
    ext = installed().get(name)
    if ext is not None:
        roots.append(ext)
    if not roots:
        raise SpecError(f"package {name!r}: no folder packages/{name} in the project and no installed "
                        f"extension of that name (installed: {sorted(installed())})")
    if not any((r / "package.yaml").exists() for r in roots):
        raise SpecError(f"package {name!r}: no package.yaml in {', '.join(str(r) for r in roots)}")
    return roots
