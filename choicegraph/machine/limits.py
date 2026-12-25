"""The open-file limit: raised at the start of a run, and checked against what a skim store needs.

Every memory-mapped matrix holds one file handle, so a run with many skims needs more handles than
the usual soft limit of 256 (macOS Terminal) or 1,024 (Linux). ``uv run`` raises the limit for its
children, which is why it used to work only under uv. This module raises it for every entry point.
"""

from __future__ import annotations

_TARGET = 1 << 20  # what a run asks for; the hard limit caps it
_MACOS_FALLBACK = 10240  # OPEN_MAX on macOS, where setrlimit refuses larger values
_MARGIN = 256  # handles for Python, numpy, the log and the progress output


def _limits():
    """(soft, hard) for this process, or None where the platform has no such limit (Windows)."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrlimit(resource.RLIMIT_NOFILE)


def raise_open_file_limit() -> int | None:
    """Raise the soft open-file limit toward the hard limit and return the soft limit in force.

    Never lowers the limit. Returns None where the platform has no such limit."""
    limits = _limits()
    if limits is None:
        return None
    import resource  # after the check: Windows has no such module

    soft, hard = limits
    inf = resource.RLIM_INFINITY
    if soft == inf or (hard != inf and soft >= hard):
        return soft
    wants = [_TARGET if hard == inf else min(hard, _TARGET)]
    if hard == inf:
        wants.append(_MACOS_FALLBACK)  # macOS refuses values above kern.maxfilesperproc
    for want in wants:
        if want <= soft:
            break
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
            break
        except (ValueError, OSError):
            continue
    return resource.getrlimit(resource.RLIMIT_NOFILE)[0]


def ensure_open_files(needed: int, purpose: str) -> None:
    """Raise the limit, then stop with a message if the store needs more handles than it allows."""
    from ..errors import DataError

    soft = raise_open_file_limit()
    if soft is None or soft == _inf():
        return
    need = needed + _MARGIN
    if soft >= need:
        return
    hard = _limits()[1]
    raise DataError(
        f"{purpose} needs about {need} open files, but this process may open {soft} "
        f"(hard limit {hard if hard != _inf() else 'unlimited'}). "
        "Raise the limit before running, e.g. `ulimit -n 10240` in the same shell "
        "(on macOS the hard limit may need `sudo launchctl limit maxfiles`), then run again."
    )


def _inf() -> int:
    import resource

    return resource.RLIM_INFINITY
