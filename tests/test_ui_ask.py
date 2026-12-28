"""Ask in plain words (ui/ask.py, ui/answer.py), against a stand-in for a language model's server: what goes to it and what must
never, what becomes of its answer, and the key of local.yaml."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from choicegraph.cli import main
from choicegraph.core.settings.local import Local
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import answer, ask, settings
from choicegraph.ui.answer import Fact
from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

pytest.importorskip("anthropic")  # the extra `ask`

KEY = "sk-of-this-machine"
MARK = 0.71234321  # what every household's income ends in
SCENARIO = "# Asked: What if fuel cost more?\ndescription: dearer fuel\nconstants: {fuel: 25}\n"
PROJECT = "Hush"  # what the project and its folder are called


class Server(HTTPServer):
    """A server that takes Claude's requests: keeps them, whole, and answers from a list."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.got: list[dict] = []
        self.next: list = []


class _Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.server.got.append({"headers": dict(self.headers), "body": body, "path": self.path})
        said = self.server.next.pop(0)
        if isinstance(said, int):  # an error of the server, which repeats the key
            status, out = said, {"type": "error", "error": {"type": "x", "message": f"no {KEY}"}}
        else:
            text = said if isinstance(said, str) else json.dumps(said)
            of = {"id": "m", "type": "message", "role": "assistant", "model": "mine", "stop_sequence": None}
            block = [{"type": "text", "text": text}]
            use = {"input_tokens": 1, "output_tokens": 1}
            status, out = 200, {**of, "content": block, "stop_reason": "end_turn", "usage": use}
        sent = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(sent)))
        self.end_headers()
        self.wfile.write(sent)


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-of-the-environment")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-of-the-environment")
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Mine: header-of-the-environment")
    its = Server()
    threading.Thread(target=its.serve_forever, daemon=True).start()
    yield its
    its.shutdown()
    its.server_close()


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    """The test city with marks in what must not be sent (its name and folder, its zones and its households' incomes), a
    constant, a scenario, and a run of each."""
    root = copy_city(tmp_path_factory.mktemp("ask") / PROJECT)
    edits = {
        root / "data.py": (
            ("np.arange(401, 426)", "np.arange(7770001, 7770026)"),
            ("CBD = 412", "CBD = 7770012"),
            ("rng.lognormal(11.3, 0.5, n_hh).round()", f"rng.lognormal(11.3, 0.5, n_hh).round() + {MARK}"),
        ),
        root / "packages/travel/models/tour_mode.yaml": (("od.dist <= 3", "od.dist <= c.fuel / 10"),),
        root / "packages/travel/package.yaml": (("models/tour_mode.yaml\n", "models/tour_mode.yaml\n    as: mode\n"),),
        root / "packages/travel/models/summaries.yaml": (
            (
                "summaries:\n",
                "summaries:\n  modes: {from: tours, share_of: mode}\n  by_zone: {from: tours, share_of: dest_zone}\n",
            ),
        ),
    }
    for path, swaps in edits.items():
        text = path.read_text(encoding="utf-8")
        for was, now in swaps:
            assert was in text
            text = text.replace(was, now)
        path.write_text(text, encoding="utf-8")
    project = root / "project.yaml"
    lines = [x for x in project.read_text(encoding="utf-8").splitlines() if not x.startswith("name:")]
    project.write_text("\n".join([f"name: {PROJECT}", *lines, ""]), encoding="utf-8")
    (root / "constants.yaml").write_text("fuel: 90    # cents a litre\n", encoding="utf-8")
    (root / "scenarios").mkdir()
    (root / "scenarios" / "dearer.yaml").write_text(SCENARIO, encoding="utf-8")
    (root / "local.yaml").write_text(f"ask: {{model: mine, address: 'http://127.0.0.1:1', key: {KEY}}}\n")
    opt = ["--option", "households=300", "-q", "--no-compile"]
    assert main(["run", str(root), *opt]) == 0
    assert main(["run", str(root), "--scenario", "dearer", *opt]) == 0
    return root


@pytest.fixture
def app(city, server):
    local = city / "local.yaml"
    was = local.read_text(encoding="utf-8")
    local.write_text(was.replace("127.0.0.1:1'", f"127.0.0.1:{server.server_port}'"), encoding="utf-8")
    yield Answers(Workspace(city))
    local.write_text(was, encoding="utf-8")


def asked(app, **body) -> dict:
    status, text = app.to_order("ask", body)
    return {"status": status, **json.loads(text)}


def drafts(*changes, **more) -> dict:
    said = {"name": "x", "changes": [{"of": a, "by": b} for a, b in changes], "cannot": [], "assumed": []}
    return {**said, "scenario": "", **more}


def test_nothing_of_a_person_a_zone_a_path_or_the_projects_name_is_sent(app, city, server):
    """Both requests, headers and all, for a project whose data are marked."""
    server.next = [
        drafts(("constants/fuel", "+10%")),
        {"sentences": [], "missing": ""},
        {"sentences": [], "missing": ""},
    ]
    asked(app, question="What if fuel cost more?")
    asked(app, scenario="dearer")
    assert len(server.got) == 3
    assert "What if fuel cost more?" in server.got[0]["body"] and "constants/fuel = 90" in server.got[0]["body"]
    assert '\\"fact\\"' in server.got[1]["body"]  # the totals are there
    whole = json.dumps(server.got)
    for never in (PROJECT, str(city), "/tmp", "77700", str(MARK)[1:7], "data.py", "runs/"):
        assert never not in whole, never


def test_only_the_key_of_local_yaml_goes_to_a_server_of_ones_own(app, server, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")  # nor is a proxy asked, which has no server
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    server.next = [drafts()]
    asked(app, question="What if?")
    headers = json.dumps(server.got[0]["headers"])
    assert KEY in headers and "of-the-environment" not in headers


def test_the_page_can_show_all_that_would_be_sent_before_anything_is(app, server):
    dry = asked(app, question="What if fuel cost more?", dry=True)
    assert server.got == [] and dry["model"] == "mine" and dry["here"] and dry["where"] == "this computer"
    server.next = [drafts()]
    asked(app, question="What if fuel cost more?")
    body = json.loads(server.got[0]["body"])
    assert dry["sent"] == f"{body['system']}\n{body['messages'][0]['content']}"
    assert set(body) == {"model", "max_tokens", "system", "messages"}


def test_a_draft_comes_back_checked_with_what_the_model_could_not_say(app, city, server):
    more = {"cannot": ["Not for one street."], "assumed": ["Half as much again."], "scenario": "dearer"}
    server.next = [f"Here it is:\n{json.dumps(drafts(('constants/fuel', '+50%'), **more))}\nBye."]
    out = asked(app, question=" What if fuel\ncost more? ")
    assert out["draft"]["changes"] == [{"of": "constants/fuel", "by": "+50%"}]
    assert out["draft"]["question"] == "What if fuel cost more?"
    assert {k: out[k] for k in ("cannot", "assumed", "scenario", "tries", "problems")} == {
        **more,
        "tries": 1,
        "problems": [],
    }
    assert [p.name for p in (city / "scenarios").iterdir()] == ["dearer.yaml"]  # nothing is written


def test_a_draft_that_the_check_refuses_goes_back_once(app, server):
    bad = drafts(("constants/petrol", "+50%"))
    server.next = [bad, drafts(("constants/fuel", "+50%"))]
    out = asked(app, question="What if?")
    assert out["tries"] == 2 and out["problems"] == []
    assert "the project has no constant petrol" in server.got[1]["body"]
    server.next = [bad, bad]
    out = asked(app, question="What if?")
    assert "no constant petrol" in out["problems"][0] and len(server.got) == 4  # and not a third time


@pytest.mark.parametrize(
    "of, by", [("constants/fuel", "c.fuel * 2"), ("options/households", "5"), ("../local.yaml", "1"), ("run", "[x]")]
)
def test_a_model_can_only_give_numbers_for_things_that_exist(app, server, of, by):
    server.next = [drafts((of, by), run=True, python="x.py", description="d")] * 2
    out = asked(app, question="What if?")
    assert out["problems"] and set(out["draft"]) == {"name", "description", "question", "changes"}


@pytest.mark.parametrize(
    "said, says",
    [
        ("I would rather not.", "did not answer in the form"),
        ("[1, 2]", "did not answer in the form"),
        (401, "does not take the key"),
        (404, "has no model 'mine'"),
        (400, "answered with an error"),
    ],
)
def test_what_goes_wrong_is_said_in_words_and_without_the_key(app, server, said, says):
    server.next = [said] * 2
    out = asked(app, question="What if?")
    assert out["status"] >= 400 and says in out["error"] and KEY not in out["error"]


def test_nobody_at_the_address(city):
    out = asked(Answers(Workspace(city)), question="What if?")
    assert "nothing answers at this computer" in out["error"]


# ---------------------------------------------------------------------- the answer
def test_choicegraph_answers_by_itself_from_the_newest_run(app, server):
    out = json.loads(app.to_question("whatif/answer", {"scenario": "dearer"})[1])
    assert out["base"] == "base" and out["run"] == "dearer" and not out["old"]
    assert out["sentences"] and all("{" not in s for s in out["sentences"]) and server.got == []


def test_what_starts_from_another_scenario_is_told_beside_that_ones_run(city):
    later = city / "scenarios" / "dearer_and_slower.yaml"
    later.write_text("extends: dearer\nconstants: {walk: 3}\n", encoding="utf-8")
    runs = [
        {"name": name, "kind": "run", "study": None, "scenario": of, "ended": name}
        for name, of in (("base", None), ("dearer", "dearer"), ("both", "dearer_and_slower"))
    ]
    board = SimpleNamespace(runs=lambda: runs)

    def view(base, those, _filters):
        return {"base": base, "columns": [{"name": x} for x in those]}

    dashboard = SimpleNamespace(workspace=Workspace(city), board=board, view=view)
    try:
        assert answer._runs(dashboard, "dearer_and_slower")[0]["base"] == "dearer"
        assert answer._runs(dashboard, "dearer")[0]["base"] == "base"
        assert "dearer_and_slower (starts from dearer)" in ask._of_the_project(dashboard.workspace)[0]
        del runs[1]
        with pytest.raises(ChoicegraphError, match="there is no run of dearer to compare it with"):
            answer._runs(dashboard, "dearer_and_slower")
    finally:
        later.unlink()


def test_a_model_chooses_what_to_tell_and_choicegraph_says_the_numbers(app, server):
    server.next = [{"sentences": ["The trips by bus are now 12%."], "missing": ""}]
    server.next += [{"sentences": ["Here {f1}."], "missing": "Nothing on noise."}]
    out = asked(app, scenario="dearer")
    first = json.loads(app.to_question("whatif/answer", {"scenario": "dearer"})[1])["facts"][0]
    assert first["was"] in out["sentences"][0] and first["now"] in out["sentences"][0]
    assert out["missing"] == "Nothing on noise." and not out["own"]
    assert "a number is written outside a hole" in server.got[1]["body"]
    server.next = [{"sentences": ["It {f999}."], "missing": ""}] * 2
    assert asked(app, scenario="dearer")["own"]  # choicegraph's own sentences stand


FACTS = [
    Fact("f1", "Trips by mode", "Bus", 0.04, 0.116, True, False, True, "trips"),
    Fact("f2", "Vehicle miles", "", 1000.0, 1000.0, False, True, None, "vmt"),
    Fact("f3", "Trips by mode", "Shared car, 2", 200.0, 190.0, False, True, False, "trips"),
]


def test_a_hole_becomes_the_numbers_of_its_fact():
    assert answer.filled(["Bus {f1}.", "Miles {f2}.", "Shared {f3}."], FACTS) == [
        "Bus went from 4.0% to 11.6% (+7.6 points).",
        "Miles stayed at 1,000.",
        "Shared went from 200 to 190 (\u22125.0%, which could be chance).",
    ]


@pytest.mark.parametrize(
    "sentence, says",
    [
        ("Trips by bus {f1}.", ""),
        ("Shared car, 2 {f3}.", ""),  # the name of a row may hold a digit
        ("Trips by bus {f9}.", "no fact f9"),
        ("Trips by bus rose by 8%.", "a number is written"),
        ("More people take the bus: {f1}.", "'More' says how much"),
        ("Trips by bus {f1}, about twice as many.", "'twice' says how much"),
        ("Trips by bus {share}.", "a hole is written {f1}"),
    ],
)
def test_a_sentence_that_says_a_number_or_a_direction_itself_is_refused(sentence, says):
    found = answer.faults([sentence], FACTS)
    assert (says in found[0]) if says else found == []


# ---------------------------------------------------------------------- the key and the switch
def test_the_key_of_local_yaml_is_in_no_run_no_command_and_no_answer_of_the_app(city, app, capsys):
    for path in (p for p in (city / "runs").rglob("*") if p.is_file()):
        assert KEY.encode() not in path.read_bytes(), path
    main(["config", str(city)])
    assert KEY not in "".join(capsys.readouterr())
    with pytest.raises(ChoicegraphError, match="type the whole key"):
        app.workspace.edit("", "local.yaml", "set_key", {"path": ["ask", "key"], "value": f"{settings.DOTS}x"})
    typed = {"path": ["ask", "key"], "value": "sk-another", "was": settings.DOTS}
    app.workspace.edit("", "local.yaml", "set_key", typed)
    try:
        for route, page in (("project", ""), ("steps", ""), ("changes", ""), ("ask", ""), ("settings", "machine")):
            status, text = app.to_question(route, {"page": page})
            assert status == 200
            assert KEY not in str(text) and "sk-another" not in str(text), route
    finally:
        local = city / "local.yaml"
        local.write_text(local.read_text(encoding="utf-8").replace("sk-another", KEY), encoding="utf-8")
    assert KEY not in repr(Local(ask={"key": KEY}))


def test_ask_is_off_until_a_model_is_named(city, tmp_path):
    root = copy_city(tmp_path / "city")
    ws = Workspace(root)
    assert ask.status(ws) == {"on": False, "model": "", "where": "", "here": False, "lacks": ""}
    with pytest.raises(ChoicegraphError, match="Ask is off"):
        ask.do(ws, None, {"question": "What if?"})


def test_what_is_missing_is_said(tmp_path, monkeypatch):
    root = copy_city(tmp_path / "city")
    (root / "local.yaml").write_text("ask: {model: claude-opus-5-6}\n")
    for name in ("API_KEY", "AUTH_TOKEN", "PROFILE", "BASE_URL", "CUSTOM_HEADERS"):
        monkeypatch.delenv(f"ANTHROPIC_{name}", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert "ant auth login" in ask.status(Workspace(root))["lacks"]
    monkeypatch.setenv("ANTHROPIC_PROFILE", "of_nobody")
    assert "of_nobody" in ask.status(Workspace(root))["lacks"]  # what the library says of its own settings
    monkeypatch.setitem(sys.modules, "anthropic", None)  # as where the extra is not installed
    assert 'pip install "choicegraph[ask]"' in ask.status(Workspace(root))["lacks"]


def test_the_library_is_imported_only_when_somebody_asks():
    code = "import sys, choicegraph.ui.answers, choicegraph.ui.ask; sys.exit('anthropic' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
