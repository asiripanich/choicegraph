"""`choicegraph ui`: the model reader, the workspace the screens read, and the server's token and host checks."""

import hashlib
import http.client
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from choicegraph.core.editing import spec_reader as ui_model
from choicegraph.errors import SpecError
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import SHARED, STATIC, App, serve
from citydata import copy_city


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    return copy_city(tmp_path_factory.mktemp("ui") / "city")


@pytest.fixture(scope="module")
def ws(city):
    return Workspace(city)


def kinds(text):
    return [(t.kind, t.text) for t in ui_model.tokens(text) if t.kind != "space"]


def test_tokens_tell_coefficients_constants_data_and_functions_apart():
    got = kinds("p.b_cost[alt] * clip(od.DIST - 1, 0, c.cap) + where(x, 'a', 2.5e-3)")
    assert got == [
        ("coefficient", "p.b_cost"), ("op", "["), ("keyword", "alt"), ("op", "]"), ("op", "*"),
        ("function", "clip"), ("op", "("), ("data", "od.DIST"), ("op", "-"), ("number", "1"), ("op", ","),
        ("number", "0"), ("op", ","), ("constant", "c.cap"), ("op", ")"), ("op", "+"), ("function", "where"),
        ("op", "("), ("name", "x"), ("op", ","), ("text", "'a'"), ("op", ","), ("number", "2.5e-3"), ("op", ")"),
    ]  # fmt: skip
    assert [t.name for t in ui_model.tokens("p.asc[alt] * c.k") if t.name] == ["asc", "k"]


def test_a_term_runs_from_its_item_to_the_next_without_the_comments_between(city):
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    view = ui_model.read_model(spec, lambda name: spec.parent / name, "tour_mode.yaml")
    lines = spec.read_text().splitlines()
    first, second = view.terms[0], view.terms[1]
    assert lines[first.lines[0] - 1].strip() == "- p.asc[income_group, alt]" and first.lines[0] == first.lines[1]
    assert (
        lines[second.lines[0] - 1].strip() == "- >-" and second.lines[1] == second.lines[0] + 2
    )  # a >- block is one term
    assert second.text.startswith("p.b_cost * (cost + p.wtp_auto_time") and "\n" not in second.text
    assert second.coefficients == ["b_cost", "wtp_auto_time", "wtp_ivt", "wtp_wait", "wtp_xfer"]


def test_rows_know_the_terms_that_use_them_and_terms_know_their_missing_rows(tmp_path):
    (tmp_path / "m.csv").write_text(
        "name,index,value,a,b,note\n# a comment\nasc,,,,1.0,\nb_x,,-0.5,,,per x\nunused,,1,,,\n"
    )
    (tmp_path / "m.yaml").write_text(
        "model: m\nunit: persons\ncoefficients: m.csv\nalternatives: [a, b]\nutilities:\n"
        "  - p.asc[alt]\n  - p.b_x * chooser.x\n  - p.b_y * chooser.y\n"
    )
    view = ui_model.read_model(tmp_path / "m.yaml", lambda name: tmp_path / name, "m.yaml")
    rows = {r.key: r for r in view.rows}
    assert view.columns == ["value", "a", "b"] and list(rows) == ["asc", "b_x", "unused"]
    assert rows["asc"].used_by == [0] and rows["b_x"].used_by == [1] and rows["unused"].used_by == []
    assert (
        rows["asc"].line == 3
        and rows["b_x"].note == "per x"
        and rows["asc"].values == {"value": "", "a": "", "b": "1.0"}
    )
    assert view.terms[2].missing == ["b_y"] and not view.terms[0].missing


def test_the_run_order_is_checks_plan(ws):
    from choicegraph.core.check.graph import describe

    got = ws.steps()
    plan = describe(ws.root).plan
    assert [s["position"] for s in got["steps"]] == list(range(len(plan)))
    assert [s["label"] for s in got["steps"]] == ["make_tours", "tour_mode", "accessibility"]
    assert [s["kind"] for s in got["steps"]] == ["own code", "model", "own code"]


def test_a_model_step_has_its_spec_coefficients_and_who_reads_it(ws):
    step = ws.step("travel.tour_mode")
    assert step["error"] is None and step["kind"] == "model" and step["problems"] == []
    model = step["model"]
    assert model["file"] == "packages/travel/models/tour_mode.yaml" and model["owned"]
    assert model["coefficients_shown"] == "packages/travel/models/tour_mode.csv"
    assert {r["name"] for r in model["rows"]} >= {"asc", "b_cost"}
    assert any(d["step"] == "travel.make_tours" for d in step["reads_from"])
    assert ws.step("travel.nothing")["error"] == "the run has no step travel.nothing"


def test_a_problem_shows_at_the_step_it_is_about_and_names_the_file_without_its_folder(tmp_path):
    root = copy_city(tmp_path / "city")
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("p.b_pass * transit_pass", "p.b_pass * transit_past"))
    ws = Workspace(root)
    assert [s["label"] for s in ws.steps()["steps"] if s["problems"]] == ["tour_mode"]
    (problem,) = ws.project()["problems"]
    assert problem["steps"] == ["travel.tour_mode"] and problem["text"] == ws.step("travel.tour_mode")["problems"][0]
    assert "(packages/travel/models/tour_mode.yaml" in problem["text"] and str(root) not in problem["text"]


@pytest.mark.slow  # reads the whole MTC starter
def test_a_problem_of_a_spec_that_several_steps_read_is_listed_once_at_the_steps_whose_spec_it_is(tmp_path):
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n")
    ws = Workspace(tmp_path)
    modes = ["activitysim.tour_mode_choice", "activitysim.atwork_subtour_mode_choice"]
    row = next(r for r in ws.step(modes[0])["model"]["rows"] if r["key"] == "mu/SHAREDRIDE2")
    ws.edit(
        modes[0], None, "set_cells",
        {"cells": [{"line": row["line"], "expect": row["key"], "column": "value", "value": "0.9"}]},
    )  # fmt: skip
    (problem,) = ws.project()["problems"]
    assert problem["steps"] == modes and "SHAREDRIDE2" in problem["text"] and str(tmp_path) not in problem["text"]
    assert [s["id"] for s in ws.steps()["steps"] if s["problems"]] == modes
    reader = ws.step("activitysim.workplace_location")  # it takes a logsum from that spec
    assert reader["problems"] == [] and reader["reads_unfit"] == modes


def test_the_graph_screen_gets_what_the_exported_page_draws_and_which_step_has_a_problem(tmp_path):
    from choicegraph.core.check.draw_graph import as_dict
    from choicegraph.core.check.graph import describe

    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    got = ws.graph()
    assert got["error"] is None and got["marks"] == {} and got["graph"] == as_dict(describe(root))
    called = {n["id"]: n["label"] for n in got["graph"]["nodes"] if n["order"]}
    assert {node: sid.split(".")[1] for node, sid in got["ids"].items()} == called
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    was = spec.read_text()
    spec.write_text(was.replace("p.asc[income_group, alt]", "p.asc[income_group, alt] + make_tours"))
    marks = ws.graph()["marks"]
    assert [called[node] for node in marks] == ["tour_mode"] and "make_tours" in "".join(marks.values())
    (root / "project.yaml").write_text("name: [")
    assert ws.graph()["error"]


def test_an_edit_to_a_file_is_read_on_the_next_request(tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    assert len(ws.step("travel.tour_mode")["model"]["terms"]) == 6
    before = ws.signature()
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(spec.read_text().replace("  - p.b_bike_dist[alt] * od.dist\n", ""))
    assert ws.signature() != before
    assert len(ws.step("travel.tour_mode")["model"]["terms"]) == 5


@pytest.fixture(scope="module")
def app(ws):
    server = App(ws, 0, token="t0ken")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def get(app, path, token=True, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}{path}")
    if token:
        req.add_header("X-Token", app.token)
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def test_the_page_and_the_api_need_the_token(app):
    assert get(app, "/")[0] == 403
    status, body = get(app, f"/?token={app.token}")
    assert status == 200 and b"/static/app.js" in body
    assert get(app, "/api/steps", token=False)[0] == 403
    status, body = get(app, "/api/steps")
    assert status == 200 and [s["label"] for s in json.loads(body)["steps"]][1] == "tour_mode"


def test_another_host_name_and_paths_outside_static_are_refused(app):
    assert get(app, "/api/steps", host="evil.example:80")[0] == 403  # a name that points here
    assert get(app, "/static/../server.py")[0] == 404
    for name in ("//evil.example/share/x.js", "/etc/hosts", "c:/x.js", "a%5Cb.js", "vendor/../app.js"):
        assert get(app, f"/static/{name}")[0] == 404
    assert get(app, "/static/app.js")[0] == 200
    assert get(app, "/static/graph/page.html")[0] == 404  # of the shared folder only what the app uses


def test_the_app_and_the_exported_page_draw_the_graph_with_the_same_files(app):
    for name, path in SHARED.items():
        assert get(app, f"/static/{name}") == (200, path.read_bytes())


def test_the_vendored_library_is_the_one_its_readme_names():
    readme = (STATIC / "vendor" / "README.md").read_text()
    want = re.search(r"SHA-256 `([0-9a-f]{64})`", readme).group(1)
    assert hashlib.sha256((STATIC / "vendor" / "preact-htm.js").read_bytes()).hexdigest() == want


def test_the_page_imports_only_files_that_ship():
    for js in Path(STATIC).glob("*.js"):
        for ref in re.findall(r'from "(\./[^"]+)"', js.read_text(encoding="utf-8")):
            path = ref.removeprefix("./")
            assert SHARED.get(path, STATIC / path).is_file(), f"{js.name} imports {ref}"


def test_a_port_that_is_taken_is_a_plain_message(ws, app):
    with pytest.raises(SpecError, match="leave --port out for a free one"):
        serve(ws.root, port=app.server_address[1], open_browser=False)


def test_a_page_may_ask_for_all_its_files_at_once(ws):
    """The page has some twenty scripts. On Windows a connection is refused when the queue of them is full, and the page
    then stays empty."""
    server = App(ws, 0, token="t0ken")  # it accepts none yet: they all wait
    asked = []
    try:
        for _ in range(40):
            asked.append(socket.create_connection(("127.0.0.1", server.port), timeout=0.5))
    finally:
        for one in asked:
            one.close()
        server.server_close()


def test_a_page_keeps_its_connection_and_a_refused_post_ends_it(app):
    """A page asks for some thirty files. With a connection for each, Windows now and then has no room for the next."""
    page = http.client.HTTPConnection("127.0.0.1", app.port, timeout=5)

    def ask(method: str, path: str, **more) -> tuple[int, bool]:
        page.request(method, path, **more)
        answer = page.getresponse()
        answer.read()
        return answer.status, page.sock is not None  # http.client drops the socket when the answer ends the connection

    token = {"X-Token": app.token}
    assert ask("GET", "/static/app.js") == (200, True)
    first = page.sock
    assert ask("GET", "/static/nothing.js") == (404, True)
    assert ask("GET", "/api/signature", headers=token) == (200, True)
    assert ask("POST", "/api/no-route", body="{}", headers={**token, "Content-Type": "application/json"}) == (404, True)
    assert page.sock is first
    # a body that is not read must not pass for the next request
    assert ask("POST", "/api/edit", body="GET /static/app.js HTTP/1.1\r\n\r\n") == (403, False)
    assert ask("POST", "/api/edit", body="text", headers={**token, "Content-Type": "text/plain"}) == (415, False)
    page.close()


def test_a_refused_post_may_still_send_its_body(app):
    """Else the connection is reset under it, and on Windows the answer can be lost with it."""
    with socket.create_connection(("127.0.0.1", app.port), timeout=5) as page:
        page.sendall(f"POST /api/edit HTTP/1.1\r\nHost: 127.0.0.1:{app.port}\r\nContent-Length: 8\r\n\r\n".encode())
        answer = b""
        while more := page.recv(4096):  # until the server says that no more is coming
            answer += more
        assert answer.startswith(b"HTTP/1.1 403 ") and b"no token" in answer
        for part in (b"four", b"more"):
            page.sendall(part)
            time.sleep(0.05)


def test_a_browser_that_hangs_up_is_not_an_error_on_the_console(app, capfd):
    for error, said in ((ConnectionResetError(), False), (KeyError("a fault of ours"), True)):
        try:
            raise error
        except Exception:
            app.handle_error(None, ("127.0.0.1", 1))
        assert bool(capfd.readouterr().err) is said


@pytest.mark.parametrize("icon, mark", [("icon.svg", "mark-light.svg"), ("icon-dark.svg", "mark-dark.svg")])
def test_the_app_has_the_mark_of_the_docs_logo(icon, mark):
    docs = STATIC.parents[2] / "docs" / "_static" / "logo" / mark
    assert (STATIC / icon).read_text(encoding="utf-8") == docs.read_text(encoding="utf-8")


COLOUR = r"#[\da-fA-F]{3,8}\b|\brgba?\([^)]*\)"


def test_every_colour_has_one_for_a_dark_page():
    """light-dark(LIGHT, DARK), or a name such as var(--ink) that is said so. One alone is for what is the same on both."""
    alone = {
        "#000": "a mask, and what lies behind a film",
        "rgb(23 23 28 / .6)": "the page behind a film",
        "rgba(23, 23, 28, .38)": "the page behind a question",
        "#1b1d24": "the land of a dark map",
        "#7b2ff7 #ff2e7e #ffb21e #2a1052": "the logo with eyes",
    }
    left = []
    for sheet in STATIC.glob("*.css"):
        text = re.sub(r"/\*.*?\*/|url\([^)]*\)", "", sheet.read_text(encoding="utf-8"), flags=re.DOTALL)
        text = re.sub(rf"light-dark\((?:{COLOUR}), (?:{COLOUR})\)", "", text)
        left += [
            f"{sheet.name}: {colour}" for colour in re.findall(COLOUR, text) if not any(colour in one for one in alone)
        ]
    assert left == []


def test_a_script_gives_the_page_no_colour_without_one_for_a_dark_page():
    """onPage(colour) of light-dark.js does it."""
    raw = re.compile(rf"""(?:background|color|fill|stroke)\s*[:=]\s*[`"'{{$]*(?:{COLOUR})""")
    found = [
        f"{script.name}: {one}"
        for script in STATIC.glob("*.js")
        for one in raw.findall(script.read_text(encoding="utf-8"))
    ]
    assert found == []


def test_every_text_has_one_of_the_shared_sizes():
    """They are said once, at the top of graph.css. A drawing on a canvas has its own."""
    tab = Path(__file__).resolve().parents[1] / "scripts" / "ui_tab" / "page.css"
    sheets = [*STATIC.glob("*.css"), SHARED["graph/graph.css"], tab]
    other = [
        f"{sheet.name}: {size}"
        for sheet in sheets
        for size in re.findall(r"\bfont(?:-size)?:[^;}]*", sheet.read_text(encoding="utf-8"))
        if not re.search(r"var\(--t-(title|head|body|small|code|field)\)|: ?inherit$", size)
    ]
    assert len(sheets) > 5 and other == []
