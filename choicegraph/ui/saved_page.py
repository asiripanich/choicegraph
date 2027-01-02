"""Save as a page: the graph, or what the tables hold, as one HTML file that opens in any browser without a network. They are the
files of `choicegraph graph -o` and `choicegraph tables -o`; the browser saves them where it saves its downloads."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace


def page(ws: Workspace, of: str, flow: str | None = None) -> dict | None:
    """{name, text} of the file. of: graph or tables; flow: another flow of run: than the app shows."""
    from ..core.check import draw_graph, tables_page

    state = ws.on_flow(flow).state()
    if state.loaded is None:
        raise SpecError(state.error or "the project could not be read")
    graph, root = state.loaded.graph, ws.root.name
    if of == "graph":
        other = f"-{flow}" if flow and flow != ws.project().get("flow") else ""
        return {"name": f"{root}{other}-graph.html", "text": draw_graph.to_html(graph)}
    if of == "tables":
        text = tables_page.to_html(graph.name, state.loaded.declarations, graph.needs)
        return {"name": f"{root}-tables.html", "text": text}
    return None
