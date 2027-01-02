"""What the members of a household gain by doing the same, in the app: a number that the model did not have is added with
its rule (ui/formula_edits.py add_gain), listed with the changes, and taken back."""

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui.project_view import Workspace

pytestmark = pytest.mark.slow  # each reads the whole starter, which takes about 3 s of CPU time on GitHub

STEP, SPEC = "activitysim.cdap", "cdap.yaml"
MODELS = "packages/activitysim/models"


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "project.yaml").write_text("name: kid\nextends: activitysim/mtc\n", encoding="utf-8")
    return Workspace(tmp_path)


def add(ws, **args) -> dict:
    return ws.edit(STEP, SPEC, "add_gain", {"value": "0.5", **args})


def number(step: dict, who: list[str] | int, alt: str) -> str:
    """The number of the table for members of these types, or for a whole household of so many."""
    sheet, rows = step["model"]["sheet"], step["model"]["rows"]
    key, held = ("count", sheet["everyone"]) if isinstance(who, int) else ("types", sheet["sets"])
    cell = next(s["cells"] for s in held if s[key] == who)[alt]
    columns = step["model"]["columns"]
    return rows[cell // len(columns)]["values"][columns[cell % len(columns)]]


def test_a_number_for_two_people_is_added_and_goes_with_undo(ws):
    step = add(ws, alt="M", types=["4", "1"])["step"]
    assert number(step, ["1", "4"], "M") == "0.5"
    spec, csv = (ws.root / MODELS / f for f in (SPEC, "cdap.csv"))
    assert spec.read_text(encoding="utf-8").endswith("  - {alt: M, types: [4, 1], coef: coef_M_14}\n")
    assert "coef_M_14,,0.5" in csv.read_text(encoding="utf-8")
    said = {i["name"]: (i["was"], i["now"]) for g in ws.changes()["groups"] for i in g["items"]}
    assert said["interactions"] == ("133 of them", "and {alt: M, types: [4, 1], coef: coef_M_14}")
    assert not ws.state().loaded.graph.problems
    ws.undo({"step": STEP})
    assert not spec.exists() and not csv.exists()


def test_a_whole_household_and_three_people_have_theirs(ws):
    assert number(add(ws, alt="H", all="2", value="-1.5")["step"], 2, "H") == "-1.5"
    assert number(add(ws, alt="M", types=["6", "7", "8"])["step"], ["6", "7", "8"], "M") == "0.5"


@pytest.mark.parametrize(
    "args, why",
    [
        ({"alt": "H", "types": ["2", "1"]}, "has a coefficient for that already"),
        ({"alt": "H", "all": "3"}, "has a coefficient for that already"),
        ({"alt": "H", "all": "1"}, "2 or more"),
        ({"alt": "H", "types": ["1", "1", "1", "1"]}, "at most 3 people"),
        ({"alt": "X", "types": ["1"]}, "changed since"),
    ],
)
def test_what_the_model_cannot_take_is_refused(ws, args, why):
    with pytest.raises(EditError, match=why):
        add(ws, **args)
    assert not (ws.root / "packages").exists()
