"""`choicegraph skills install|list`: copy the agent skills this version ships into a project or a user folder.

The skills are `choicegraph/skills/<name>/` in the package. Each installed copy's SKILL.md gets the version
of choicegraph that wrote it in its front matter, as `metadata: {choicegraph-version: X}` (the Agent Skills
format allows a metadata map; agents ignore keys they do not know). `check` and `run` read that stamp in
the project's `.claude/skills/` and print one warning line when it is not this version: a skill from
another version describes another version's commands and files.
"""

from __future__ import annotations

import shutil
from importlib import resources
from pathlib import Path

import yaml

from .. import __version__
from ..errors import SpecError
from .saved.runs import find_project

PACKAGE = "choicegraph.skills"
STAMP = "choicegraph-version"


def bundled() -> dict[str, resources.abc.Traversable]:
    """Every skill the installed choicegraph ships: name -> its folder in the package."""
    root = resources.files(PACKAGE)
    return {
        p.name: p
        for p in sorted(root.iterdir(), key=lambda p: p.name)
        if p.is_dir() and (p / "SKILL.md").is_file() and not p.name.startswith("_")
    }


def target(project: str | Path | None, user: bool, folder: str | Path | None) -> Path:
    """The folder the skills go in: `.claude/skills` of the project (default: the current folder), of the user, or `folder`."""
    given = [flag for flag, value in [("a project", project), ("--user", user), ("--dir", folder)] if value]
    if len(given) > 1:
        raise SpecError(f"give at most one of a project, --user and --dir; you gave {' and '.join(given)}")
    if folder:
        return Path(folder).expanduser()
    if user:
        return Path.home() / ".claude" / "skills"
    return Path(project or Path.cwd()) / ".claude" / "skills"


def _split(text: str) -> tuple[dict, str]:
    """A SKILL.md's front matter (a dict) and the body after it."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise SpecError("a SKILL.md must start with its front matter (a line of ---)")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise SpecError("a SKILL.md's front matter has no closing line of ---")
    meta = yaml.safe_load("".join(lines[1:end])) or {}
    return meta, "".join(lines[end + 1 :])


def stamped(text: str, version: str) -> str:
    """The SKILL.md with the version of choicegraph that copies it in its metadata."""
    meta, body = _split(text)
    meta["metadata"] = {**(meta.get("metadata") or {}), STAMP: version}
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=4096)
    return f"---\n{front}---\n{body}"


def version_of(skill_md: Path) -> str | None:
    """The version of choicegraph a SKILL.md was installed by, or None when it has no stamp or cannot be read."""
    try:
        meta, _ = _split(skill_md.read_text(encoding="utf-8"))
    except (OSError, SpecError, yaml.YAMLError):
        return None
    stamp = meta.get("metadata") if isinstance(meta, dict) else None
    value = stamp.get(STAMP) if isinstance(stamp, dict) else None
    return str(value) if value else None


def installed(folder: Path) -> dict[str, str | None]:
    """The skills in `folder` (choicegraph-* folders with a SKILL.md): name -> the version that installed it."""
    return {p.parent.name: version_of(p) for p in sorted(folder.glob("choicegraph-*/SKILL.md"))}


def _copy(src, dst: Path, version: str) -> None:
    dst.mkdir(parents=True)
    for child in sorted(src.iterdir(), key=lambda p: p.name):
        if child.name == "__pycache__":
            continue
        if child.is_dir():
            _copy(child, dst / child.name, version)
        elif child.name == "SKILL.md":
            (dst / child.name).write_text(stamped(child.read_text(encoding="utf-8"), version), encoding="utf-8")
        else:
            (dst / child.name).write_bytes(child.read_bytes())


def install(folder: Path) -> list[str]:
    """Copy every bundled skill into `folder`, replacing an older copy of the same name; other skills there stay."""
    folder.mkdir(parents=True, exist_ok=True)
    done = []
    for name, src in bundled().items():
        dst = folder / name
        if dst.is_symlink():
            raise SpecError(
                f"{dst} is a link to {dst.resolve()}; remove the link to install a copy, or leave it as it is"
            )
        if dst.exists():
            shutil.rmtree(dst)
        _copy(src, dst, __version__)
        done.append(name)
    return done


def status_line(folder: Path) -> str | None:
    """The warning for a folder whose skills were installed by another version, or None. Never raises."""
    versions = {v or "an unknown version" for v in installed(folder).values() if v != __version__}
    if not versions:
        return None
    return (
        f"warning: the agent skills in {folder} are from choicegraph {', '.join(sorted(versions))}, "
        f"this is {__version__}: run `choicegraph skills install {folder.parent.parent}`"
    )


def warn(project: str | Path | None) -> str | None:
    """`check` and `run` call this with the project: the warning about its skills, if any."""
    root = Path(project) if project else find_project()
    if root is None:
        return None
    folder = root / ".claude" / "skills"
    return status_line(folder) if folder.is_dir() else None
