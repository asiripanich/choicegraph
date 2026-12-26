"""as: makes a column from the choices just made, without reading the log back."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choices.choice import ChoiceResult
from choicegraph.core.lint.graph import describe
from choicegraph.core.world.log import ChoiceLog, choice_column
from choicegraph.errors import DataError
from prepare_project import MODEL, make


def _run(tmp_path, as_="going", second=None, first=MODEL, as_second=None):
    root = make(tmp_path, first)
    if second is not None:  # a second model writes the same column with other labels
        pkg = root / "packages" / "travel"
        (pkg / "models" / "go2.yaml").write_text(
            second.replace("model: go\n", "model: go2\n").replace("[stay, go]", "[stay, go, maybe]")
        )
        (pkg / "package.yaml").write_text(
            f"package: travel\nsteps:\n  - model: models/go.yaml\n    as: {as_}\n  - model: models/go2.yaml\n    as: {as_second or as_}\n"
        )
    elif as_ != "going":
        pkg = root / "packages" / "travel"
        (pkg / "package.yaml").write_text(f"package: travel\nsteps:\n  - model: models/go.yaml\n    as: {as_}\n")
    cg = choicegraph.open(root)
    cg.simulate()
    return cg


def test_the_column_is_made_without_reading_the_log(tmp_path, monkeypatch):
    def refuse(self, *a, **k):
        raise AssertionError("as: read the log back")

    monkeypatch.setattr(ChoiceLog, "view", refuse)
    monkeypatch.setattr(ChoiceLog, "labelled", refuse)
    cg = _run(tmp_path)
    persons = cg.view("persons").sort("person_id")
    assert persons["going"].to_list() == ["go", "stay", "stay", "stay"]
    # kept narrow in the columns the run attached, and given to steps as text
    assert isinstance(cg.view("persons", wide=False)["going"].dtype, pl.Enum)
    assert persons["going"].dtype == pl.String


@pytest.mark.parametrize(
    "name, says",
    [
        ("person_id", "the key of persons"),
        ("weight", "the weight of a row of persons"),
        ("household", "a link of persons"),
        ("adult", "a derived column of persons"),
    ],
)
def test_lint_refuses_the_name_of_a_column_that_the_choice_cannot_have(tmp_path, name, says):
    root = make(tmp_path)
    package, entities = root / "packages/travel/package.yaml", root / "packages/travel/entities.yaml"
    package.write_text(package.read_text().replace("as: going", f"as: {name}"))
    entities.write_text(entities.read_text().replace("attrs: [age]", "attrs: [age], derived: {adult: age >= 18}"))
    (problem,) = [p for p in describe(root).problems if "as: " in p]
    assert f"go: as: {name} is {says}" in problem


def test_a_view_joins_only_the_columns_asked_for(tmp_path):
    cg = _run(tmp_path)
    assert "going" in cg.view("persons").columns
    assert "going" not in cg.view("persons", columns=frozenset({"age"})).columns
    assert "going" not in cg.view("persons", columns=frozenset()).columns
    asked = cg.view("persons", columns=frozenset({"going"}))
    assert "going" in asked.columns and "age" not in asked.columns


def test_a_flag_column_is_true_for_the_label_and_false_elsewhere(tmp_path):
    cg = _run(tmp_path, as_="{going: go}")
    persons = cg.view("persons").sort("person_id")
    assert persons["going"].dtype == pl.Boolean
    assert persons["going"].to_list() == [True, False, False, False]
    # a person the model did not choose for is False, not null
    cg._held = cg._held.part(lambda entity: pl.Series([1, 3, 4]))
    assert cg.view("persons").sort("person_id")["going"].to_list() == [True, False, False, False]


def test_a_second_model_may_write_the_column_with_other_labels(tmp_path):
    cg = _run(tmp_path, second=MODEL)
    persons = cg.view("persons").sort("person_id")
    assert persons["going"].to_list() == ["go", "stay", "stay", "stay"]  # the later step's labels replaced them


@pytest.mark.parametrize(
    ("as_", "want"),
    [("going", ["go", "stay", "stay", "stay"]), ("{going: go}", [True, False, False, False])],
)
def test_two_models_that_choose_for_different_rows_fill_one_column(tmp_path, as_, want):
    older, younger = (MODEL.replace("prepare:", f"filter: chooser.age {side} 35\nprepare:") for side in (">=", "<"))
    cg = _run(tmp_path, as_, first=older, second=younger)
    assert cg.log.view("go").height == 2 and cg.log.view("go2").height == 2
    assert cg.view("persons").sort("person_id")["going"].to_list() == want


@pytest.mark.parametrize(
    ("as_", "as_second", "message"),
    [
        ("going", "{going: go}", "persons.going holds text and these rows are true/false; give one of them another"),
        ("{going: go}", "going", "persons.going holds true/false and these rows are text; give one of them another"),
    ],
)
def test_a_column_is_not_labels_for_some_rows_and_a_flag_for_others(tmp_path, as_, as_second, message):
    older, younger = (MODEL.replace("prepare:", f"filter: chooser.age {side} 35\nprepare:") for side in (">=", "<"))
    with pytest.raises(DataError, match=message):
        _run(tmp_path, as_, first=older, second=younger, as_second=as_second)


@pytest.mark.parametrize("labels", [["car", "bus", "walk"], ["0", "1", "2"], None])
def test_the_column_equals_what_the_log_view_gives(labels):
    keys, options = np.array([5, 7, 9, 11]), np.array([0, 2, 2, 1])
    log = ChoiceLog()
    log._record(
        ChoiceResult(
            model="m",
            chooser="tours",
            keys=keys,
            options=options,
            prob=[0.5] * 4,
            logsum=[0.1] * 4,
            weight=[1.0] * 4,
            labels=labels,
            kind="micro",
        ),
        run="r",
    )
    assert choice_column(keys, options, labels, "m").equals(log.view("m").select("key", "m"))
    assert log.choices("m")["margin"].null_count() == 4  # no margin: null, as before
