"""The open-file limit: raised at the start of a run, and checked against what a skim store needs; and how many
processes a run can have at once.

Every memory-mapped matrix holds one file handle, so a run with many skims needs more handles than
the usual soft limit of 256 (macOS Terminal) or 1,024 (Linux). ``uv run`` raises the limit for its
children, which is why it used to work only under uv. This module raises it for every entry point.
"""

from __future__ import annotations

import sys

from ..errors import DataError

_TARGET = 1 << 20  # what a run asks for; the hard limit caps it
_MACOS_FALLBACK = 10240  # OPEN_MAX on macOS, where setrlimit refuses larger values
_MARGIN = 256  # handles for Python, numpy, the log and the progress output


def raise_open_file_limit() -> int | None:
    """Raise the soft open-file limit toward the hard limit and return the soft limit in force.

    Never lowers the limit. Returns None on Windows, which has no such limit."""
    if sys.platform == "win32":
        return None
    import resource  # after the check: Windows has no such module

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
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


def most_processes() -> int:
    """The most processes that one can start and hear at once. Windows waits for at most 64 things at a time, which Python
    gets round from 3.13 on. A few of them are left for what Python itself waits for."""
    return 60 if sys.platform == "win32" and sys.version_info < (3, 13) else sys.maxsize


def ensure_open_files(needed: int, purpose: str) -> None:
    """Raise the limit, then stop with a message if the store needs more handles than it allows."""
    soft = raise_open_file_limit()
    if sys.platform == "win32" or soft is None:
        return
    import resource

    need, inf = needed + _MARGIN, resource.RLIM_INFINITY
    if soft == inf or soft >= need:
        return
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    raise DataError(
        f"{purpose} needs about {need} open files, but this process may open {soft} "
        f"(hard limit {hard if hard != inf else 'unlimited'}). "
        "Raise the limit before running, e.g. `ulimit -n 10240` in the same shell "
        "(on macOS the hard limit may need `sudo launchctl limit maxfiles`), then run again."
    )
