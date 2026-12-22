"""Checks of a kind's `with:` settings, shared by the kinds' `check` functions (core.extensions.Kind): lint calls them
before a run, and the run before the step."""

from __future__ import annotations

from choicegraph.extend import SpecError


def takes(options: dict, allowed, says: str, needs=()) -> None:
    """Refuse a setting the kind does not know, or one it needs that is not there. says: what it takes, in words."""
    unknown = sorted(str(k) for k in set(options) - set(allowed))
    missing = [k for k in needs if options.get(k) in (None, [], {})]
    if unknown or missing:
        raise SpecError(
            (f"with: takes {says}" if allowed else "takes no with:")
            + (f"; unknown: {', '.join(unknown)}" if unknown else "")
            + (f"; missing: {', '.join(missing)}" if missing else "")
        )


def whole(options: dict, key: str, least: int = 0) -> None:
    """Refuse a setting that is there and is not a whole number, `least` or more."""
    value = options.get(key, least)
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise SpecError(f"with: {key}: is a whole number, {least} or more, not {value!r}")


def yes_no(options: dict, key: str) -> None:
    """Refuse a setting that is there and is not true or false."""
    if not isinstance(options.get(key, False), bool):
        raise SpecError(f"with: {key}: is true or false, not {options[key]!r}")
