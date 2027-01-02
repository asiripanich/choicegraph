"""Save as a page: what the tables hold, as one HTML file that opens in any browser without a network. It is the file of
`choicegraph tables -o`; the browser saves it where it saves its downloads."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace


def tables(ws: Workspace) -> dict:
    """{name, text} of the file."""
    from ..core.check import tables_page

    state = ws.state()
    if state.loaded is None:
        raise SpecError(state.error or "the project could not be read")
    graph = state.loaded.graph
    text = tables_page.to_html(graph.name, state.loaded.declarations, graph.needs)
    return {"name": f"{ws.root.name}-tables.html", "text": text}
