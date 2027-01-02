# The drawing of the model system

One drawing, in two places: the page of `choicegraph graph -o page.html` and the Run screen of `choicegraph ui`.

| file | is |
|---|---|
| `graph.js` | the drawing: what stands where, and what a click does |
| `graph.css` | its colours and layout, light and dark |
| `page.html` | the page around it, with slots (`{{data}}` and so on) that `to_html` in `../draw_graph.py` fills, so that a page is one file that needs no network |

The app serves the first two as `/static/graph/...` (`choicegraph/ui/server.py`).
