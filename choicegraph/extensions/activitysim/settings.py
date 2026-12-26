"""Checks of a step's `with:` settings, for the kinds' `options` functions (core.packages.extensions.Kind) and the
shipped steps'. Each raises SpecError in words that start at the setting; who calls says which step it is."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any

from choicegraph.extend import Declarations, SpecError, near


def takes(given: dict[str, Any], allowed: Collection[str], says: str, needs: Collection[str] = ()) -> None:
    """Refuse a setting that is not one of `allowed`, or one of `needs` that is not given. says: what they are."""
    unknown = sorted(str(k) for k in set(given) - set(allowed))
    missing = [k for k in needs if given.get(k) is None]
    if unknown or missing:
        raise SpecError(
            (f"with: takes {says}" if allowed else "takes no with:")
            + (f"; unknown: {', '.join(unknown)}" if unknown else "")
            + (f"; missing: {', '.join(missing)}" if missing else "")
        )


def whole(given: dict[str, Any], key: str, least: int = 0) -> None:
    """Refuse a setting that is given and is not a whole number, `least` or more."""
    value = given.get(key, least)
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise SpecError(f"with: {key}: is a whole number, {least} or more, not {value!r}")


def name(at: str, value: Any) -> str:
    """The one name, such as a column's, that a setting gives. at: the setting, as with: round:."""
    if not isinstance(value, str) or not value.strip():
        raise SpecError(f"{at} is one name, not {value!r}")
    return value


def names(at: str, value: Any) -> list[str]:
    """The names that a setting lists. One name may stand without its list."""
    listed = [value] if isinstance(value, str) else value
    if not isinstance(listed, list) or not listed or not all(isinstance(v, str) and v.strip() for v in listed):
        raise SpecError(f"{at} is a name or a list of names, not {value!r}")
    return listed


def one_value(at: str, value: Any) -> None:
    """Refuse a list or a map where one value belongs: a number, a text, true, false or null."""
    if isinstance(value, list | dict):
        raise SpecError(f"{at} is one value, not {value!r}")


def not_among(at: str, names: Iterable[object], have: Collection[str], what: str) -> list[str]:
    """What is wrong with the names of a setting that are not among those there are. what: one of those there are."""
    return [f"{at} {n!r} is not {what}{near(str(n), have, f': {list(have)}')}" for n in names if n not in have]


def not_model_steps(decl: Declarations, named: dict[str, str]) -> list[str]:
    """What is wrong with settings that name a model step of the project. named: the setting -> the name it gives."""
    steps = {s.label for p in decl.packages.values() for s in p.models}
    return [f"{at} {name!r} is not a model step of the project" for at, name in named.items() if name not in steps]


def yes_no(given: dict[str, Any], key: str) -> None:
    """Refuse a setting that is given and is not true or false."""
    if not isinstance(given.get(key, False), bool):
        raise SpecError(f"with: {key}: is true or false, not {given[key]!r}")
