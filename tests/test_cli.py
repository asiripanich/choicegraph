"""The model system as a graph, and the choicegraph command."""

import shutil
from pathlib import Path

from choicegraph.cli import main as cli
from choicegraph.core.graph import describe, to_dot, to_html, to_json, to_mermaid, to_svg

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"


def test_graph_of_the_example_city():
    g = describe(URBAN)
    assert g.problems == []
    kinds = {n.kind for n in g.nodes.values()}
    assert kinds == {"entity", "model", "python", "measure", "skims"}
    edges = {(e.kind, e.src, e.dst) for e in g.edges}
    assert ("chooser", "e:firms", "s:landuse:2") in edges
    assert ("alternatives", "s:landuse:2", "e:buildings") in edges
    assert ("reads", "m:travel.logsum", "s:landuse:2") in edges
    assert ("publishes", "s:travel:2", "m:travel.logsum") in edges
    assert ("skims", "skims", "s:travel:1") in edges
    assert ("link", "e:firms", "e:buildings") in edges
    assert g.run_order == "2025: travel; 2026–2040, each year: demography → landuse → travel"
    assert to_mermaid(g).startswith("flowchart LR")
    assert to_dot(g).startswith('digraph "urban"')
    assert '"edges"' in to_json(g)
    svg = to_svg(g)
    assert svg.startswith("<svg") and svg.count('class="box"') >= len(g.nodes)
    assert "<svg" in to_html(g) and "Mermaid" in to_html(g)


def test_lint_finds_problems(tmp_path):
    root = tmp_path / "urban"
    shutil.copytree(URBAN, root)
    model = root / "packages" / "landuse" / "models" / "firm_location.yaml"
    model.write_text(model.read_text().replace("p.rent   * price", "p.rent   * prise"))
    pkg = root / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("steps.accessibility", "steps.acessibility"))
    problems = describe(root).problems
    assert any("'prise'" in p for p in problems)
    assert any("acessibility" in p for p in problems)
    assert cli(["lint", str(root)]) == 1


def test_cli(tmp_path, capsys):
    assert cli(["lint", str(URBAN)]) == 0
    capsys.readouterr()
    assert cli(["graph", str(URBAN)]) == 0
    assert capsys.readouterr().out.startswith("flowchart LR")
    for ext in ("html", "svg", "dot", "json", "md"):
        assert cli(["graph", str(URBAN), "-o", str(tmp_path / f"g.{ext}")]) == 0
    assert (tmp_path / "g.md").read_text().startswith("```mermaid")
    out = tmp_path / "run"
    assert (
        cli(
            [
                "run",
                str(URBAN),
                "--years",
                "2026",
                "--option",
                "households=300",
                "--option",
                "firms=200",
                "--out",
                str(out),
                "-q",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert cli(["explain", str(out), "firm_location", "--year", "2026"]) == 0
    assert "firms made the firm_location choice" in capsys.readouterr().out
    assert cli(["explain", str(out), "tour_mode", "--year", "2026", "--shares"]) == 0


def test_svg_layout():
    g = describe(URBAN)
    plain, io = to_svg(g), to_svg(g, io=True)
    # step-to-entity lines only with io (the legend swatch adds one marker each)
    assert plain.count("url(#a-chooser)") == 0 and plain.count("url(#a-writes)") == 0
    assert io.count("url(#a-chooser)") > 1 and io.count("url(#a-writes)") > 1
    assert "writes firms, buildings" in plain  # the boxes list what each step writes instead
    assert "……" not in plain and "a......" not in plain
    assert describe(URBAN, packages=["travel"]).name == "urban: travel"
    assert describe(URBAN).name == "urban"
