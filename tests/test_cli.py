"""The model system as a graph, and the choicegraph command."""

import argparse
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import choicegraph
from choicegraph.cli import build_parser, main as cli
from choicegraph.core.check.draw_graph import FORMATS, to_dot, to_html, to_json, to_mermaid, to_svg
from choicegraph.core.check.graph import describe
from choicegraph.core.settings.project_settings import ProjectDecl
from citydata import CITY

EXTENSION = Path(__file__).resolve().parents[1] / "choicegraph" / "extensions" / "activitysim"


def test_graph_of_the_example_city():
    g = describe(CITY)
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
    assert g.run_order == "travel → landuse → housing"
    assert to_mermaid(g).startswith("flowchart LR")
    assert to_dot(g).startswith('digraph "city"')
    assert '"edges"' in to_json(g)
    svg = to_svg(g)
    assert svg.startswith("<svg") and svg.count('class="box"') >= len(g.nodes)


def slot(page, tag):
    """The text of the page's element that opens with `tag`."""
    return page.split(tag, 1)[1].split("</script>", 1)[0]


def test_the_html_page_holds_everything_it_needs():
    g = describe(CITY)
    g.problems.append("a </script><b>problem</b> with {{name}} in it")
    page = to_html(g)
    data = json.loads(slot(page, '<script type="application/json" id="data">'))
    assert data == json.loads(to_json(g))  # whole: the </script> in it did not end the script
    assert "<li>a &lt;/script&gt;&lt;b&gt;problem&lt;/b&gt; with {{name}} in it</li>" in page
    assert html.escape(to_mermaid(g)) in page
    assert (
        "function drawGraph(" in slot(page, '<script type="module">') and ".g-draw" in page
    )  # the drawing and its styles
    # nothing is fetched: no src, no stylesheet, no import, no link out
    assert not re.search(r"""(src|href)=["'](?!#)|@import|^import """, page, re.M)
    assert page.count("<script") == page.count("</script>") == 2


@pytest.mark.slow
def test_a_starter_passes_check_and_draws_in_every_format():
    g = describe(EXTENSION / "projects" / "sandag")  # the starter mtc passes check as the parent of the examples
    assert not g.problems, g.problems
    for draw in FORMATS.values():
        assert draw(g)


def test_check_finds_problems(tmp_path):
    root = tmp_path / "city"
    shutil.copytree(CITY, root)
    model = root / "packages" / "landuse" / "models" / "firm_location.yaml"
    model.write_text(model.read_text().replace("p.rent   * price", "p.rent   * prise"))
    pkg = root / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text().replace("steps.accessibility", "steps.acessibility"))
    problems = describe(root).problems
    assert any("'prise'" in p for p in problems)
    assert any("acessibility" in p for p in problems)
    assert cli(["check", str(root)]) == 1


def parsers(parser):
    """`parser` and the parser of every command under it."""
    yield parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from parsers(sub)


def test_every_commands_help_formats():
    """argparse reads `%` in a help string as a format, so a bare one breaks --help (and, on 3.14, every command)."""
    for parser in parsers(build_parser()):
        assert parser.format_help().startswith("usage:")


def test_cli(tmp_path, capsys):
    assert cli(["check", str(CITY)]) == 0
    capsys.readouterr()
    assert cli(["graph", str(CITY)]) == 0
    assert capsys.readouterr().out.startswith("flowchart LR")
    for ext in ("html", "svg", "dot", "json", "md"):
        assert cli(["graph", str(CITY), "-o", str(tmp_path / f"g.{ext}")]) == 0
    assert (tmp_path / "g.md").read_text(encoding="utf-8").startswith("```mermaid")
    out = tmp_path / "run"
    assert (
        cli(
            [
                "run",
                str(CITY),
                "--option",
                "households=300",
                "--option",
                "firms=200",
                "--out",
                str(out),
                "-q",
                "--no-compile",  # compiling the kernels ahead takes seconds; tests/test_compile.py covers it
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert cli(["explain", str(out), "firm_location"]) == 0
    assert "firms chose.\n" in capsys.readouterr().out
    assert cli(["explain", str(out), "tour_mode", "--shares"]) == 0
    capsys.readouterr()

    # shares print every option, however many
    assert cli(["explain", str(out), "firm_location", "--shares"]) == 0
    chosen = choicegraph.load(out).log.where(model="firm_location").shares()
    assert chosen.height > 10
    printed = capsys.readouterr().out
    assert all(f"  {label} " in printed for label in chosen["label"])

    # an unknown model or filter is one line on stderr, not a traceback or an empty answer
    for args, says in [
        (["nosuch"], "has no model 'nosuch'; its models: tour_mode, "),
        (["nosuch", "--shares"], "has no model 'nosuch'"),
        (["firm_location", "--where", "foo=1"], "unknown filter 'foo'; use model, run, "),
        (["firm_location", "--where", "chosen_foo=1"], "buildings has no attribute 'foo'"),
        (["tour_mode", "--where", "chosen_zone=1"], "options are named alternatives"),
        (["firm_location", "--where", "chosen_zone=abc"], "cannot compare string"),
        (["firm_location", "--where", "key=-1"], "firm_location: the run has no choice of key -1"),
        (["firm_location", "--where", "chosen_zone=-1"], "firm_location: no option has chosen_zone -1"),
    ]:
        assert cli(["explain", str(out), *args]) == 2
        said = capsys.readouterr()
        assert says in said.err and said.err.count("\n") == 1 and not said.out


@pytest.mark.skipif(sys.platform == "win32", reason="a closed pipe is another error there")
def test_a_reader_that_has_all_it_wants_is_no_error():
    """`choicegraph graph | head -1`: the pipe is closed before the command has written it all."""
    code = "import sys; from choicegraph.cli import main; raise SystemExit(main(['graph', sys.argv[1]]))"
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(CITY)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    child.stdout.close()
    said = child.stderr.read()
    child.stderr.close()
    assert (child.wait(), said) == (141, "")


def test_svg_layout():
    g = describe(CITY)
    plain, io = to_svg(g), to_svg(g, io=True)
    # step-to-entity lines only with io (the legend swatch adds one marker each)
    assert plain.count("url(#a-chooser)") == 0 and plain.count("url(#a-writes)") == 0
    assert io.count("url(#a-chooser)") > 1 and io.count("url(#a-writes)") > 1
    assert "writes firms, buildings" in plain  # the boxes list what each step writes instead
    assert "……" not in plain and "a......" not in plain
    assert describe(CITY, packages=["travel"]).name == "city: travel"
    assert describe(CITY).name == "city"


def test_the_graph_page_gets_every_step_in_run_order():
    g = describe(CITY)
    steps = [n for n in json.loads(to_json(g))["nodes"] if n["order"]]
    assert sorted(n["position"] for n in steps) == list(range(len(steps)))
    at = {n["id"]: n["position"] for n in steps}
    assert all(at[d.src] < at[d.dst] for d in g.depends if not d.feedback)


def test_the_page_of_the_tables_says_what_each_column_holds_and_what_the_inputs_must_have(tmp_path):
    page = tmp_path / "tables.html"
    assert cli(["tables", str(CITY), "-o", str(page)]) == 0
    text = page.read_text(encoding="utf-8")
    assert "{{" not in text and "--t-body: 13px" in text and "city: tables" in text
    for table in ProjectDecl.load(CITY).declarations().entities.values():
        section = text.split(f'<section id="{table.name}">')[1].split("</section>")[0]
        assert all(f"<code>{column}</code>" in section for column in [table.key, *table.attrs, *table.derived])
    assert '<span class="fill">input</span> <span class="from">first read by' in text
    assert cli(["tables", str(CITY), "-o", str(tmp_path / "tables.md")]) == 0
    assert (tmp_path / "tables.md").read_text(encoding="utf-8").startswith("## ")
