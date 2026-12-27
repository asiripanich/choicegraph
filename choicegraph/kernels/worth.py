"""Whether a compiled kernel is worth using: Numba is here, and there is enough to compute.

NumPy gives the same choices as the kernels, more slowly, so choicegraph runs where Numba does not exist, such as in a browser tab.
This module imports nothing heavy: Numba is looked for, not loaded.
"""

from __future__ import annotations

from importlib.util import find_spec

NUMBA = find_spec("numba") is not None
WITHOUT = (
    "Numba is not installed, so NumPy computes everything. The choices are the same; a large run takes much longer"
)


def pays(n: int, least: int) -> bool:
    """Whether a kernel computes n things (rows, pairs or cells), where NumPy is quicker below `least`."""
    return NUMBA and n >= least
