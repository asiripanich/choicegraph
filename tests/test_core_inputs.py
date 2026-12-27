"""inputs: in project.yaml: which file fills which table, renames, links and adapters; draws and the sample."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import DataError, SpecError
from projects import rewrite

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households:
    key: household_id
    attrs: {income: , noise: {type: float, draw: {normal: noise}}, choice: }
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    attrs: [age]
    links: {household: {to: households, back: members}, work_zone: {to: zones}}
  alts: {key: alt_id, attrs: [name]}
"""
INPUTS = """
inputs:
  zones: {file: zones, rename: {TAZ: zone_id}}
  households:
    file: households
    rename: {HHID: household_id, TAZ: home_zone, INC: income}
  persons:
    file: persons
    rename: {PERID: person_id}
  alts: {file: alts.csv, comment: "#", number_rows: true}
"""
N = 200


STEPS = """package: base
steps:
  - python: steps.use
    reads: [persons.age, households.income, zones.area, persons.work_zone]
    writes: [households.choice]
  - python: steps.after
    reads: [households.choice]
    writes: [households.noise]
"""
STEPS_PY = "def use(step):\n    pass\n\n\ndef after(step):\n    pass\n"


def project(tmp_path, inputs=INPUTS, more="", steps=STEPS):
    (tmp_path / "packages" / "base").mkdir(parents=True, exist_ok=True)
    (tmp_path / "packages" / "base" / "entities.yaml").write_text(ENTITIES)
    (tmp_path / "packages" / "base" / "package.yaml").write_text(steps)
    (tmp_path / "packages" / "base" / "steps.py").write_text(STEPS_PY)
    (tmp_path / "project.yaml").write_text(f"run: [base]\nseed: 3\n{inputs}{more}")
    folder = tmp_path / "inputs"
    folder.mkdir(exist_ok=True)
    pl.DataFrame({"TAZ": [1, 2, 3], "area": [1.0, 2.0, 3.0], "extra": [0, 0, 0]}).write_csv(folder / "zones.csv")
    hh = pl.DataFrame({"HHID": np.arange(1, N + 1), "TAZ": 1 + np.arange(N) % 3, "INC": np.arange(N) * 10.0})
    hh.write_parquet(folder / "households.parquet")
    n = 2 * N
    per = pl.DataFrame({"PERID": np.arange(1, n + 1), "household_id": 1 + np.arange(n) % N, "age": np.arange(n) % 90})
    per = per.with_columns(work_zone=pl.when(pl.col("age") > 20).then(1 + pl.col("PERID") % 3))
    per.write_csv(folder / "persons.csv")
    (folder / "alts.csv").write_text("# alternatives\nname\nstay\ngo\n")
    return tmp_path


def rows(cg, name):
    return cg.world._rows[name]


def test_tables_links_renames_draws_and_numbered_rows(tmp_path):
    cg = choicegraph.open(project(tmp_path))
    hh, per = rows(cg, "households"), rows(cg, "persons")
    assert hh.height == N and hh["household_id"].to_list()[:2] == [1, 2]
    assert hh["income"].to_list()[:3] == [0.0, 10.0, 20.0] and hh["home_zone"].to_list()[:4] == [1, 2, 3, 1]
    assert hh["choice"].null_count() == N  # a column the input lacks starts empty
    assert abs(hh["noise"].mean()) < 0.3 and 0.7 < hh["noise"].std() < 1.3
    assert per["household"].to_list()[:3] == [1, 2, 3]
    assert per["work_zone"].null_count() == (per["age"] <= 20).sum()  # a null leaves the link unset
    assert rows(cg, "zones").columns == ["zone_id", "area"]  # `extra` is not declared, so it is left out
    assert rows(cg, "alts")["alt_id"].to_list() == [0, 1] and rows(cg, "alts")["name"].to_list() == ["stay", "go"]
    (tmp_path / "inputs" / "alts.csv").write_text("alt_id,name\n3,stay\n5,go\n")  # a file with its own key keeps it
    assert rows(choicegraph.open(tmp_path), "alts")["alt_id"].to_list() == [3, 5]


def test_a_sample_of_households_takes_its_persons_along(tmp_path):
    cg = choicegraph.open(project(tmp_path), sample=20)
    hh, per = rows(cg, "households"), rows(cg, "persons")
    assert hh.height == 20 and per.height == 40
    assert set(per["household"].to_list()) == set(hh["household_id"].to_list())
    assert cg.sample_rate("persons") == 0.1
    again = choicegraph.open(tmp_path, sample=20)
    assert rows(again, "households")["household_id"].to_list() == hh["household_id"].to_list()


@pytest.mark.parametrize("sample", [None, 20])
def test_a_person_whose_household_is_not_in_the_file_is_an_error(tmp_path, sample):
    households = project(tmp_path) / "inputs" / "households.parquet"
    rewrite(households, lambda df: df.head(N // 2))  # a file cut short
    says = rf"persons.household: {N} rows point to households that don't exist \(101, 102"
    with pytest.raises(DataError, match=says):
        choicegraph.open(tmp_path, sample=sample)


def test_rows_an_adapter_drops_take_the_rows_that_link_to_them(tmp_path):
    adapters = "def few(world, df):\n    return df.head(50)\n"
    inputs = INPUTS.replace("INC: income}\n", "INC: income}\n    python: adapters.py:few\n")
    (tmp_path / "adapters.py").write_text(adapters)
    cg = choicegraph.open(project(tmp_path, inputs))
    assert rows(cg, "households").height == 50 and rows(cg, "persons").height == 100
    persons = tmp_path / "inputs" / "persons.csv"
    persons.write_text(persons.read_text() + "9999,7777,30,1\n")  # a household that was never there
    with pytest.raises(DataError, match=r"1 row points to households that don't exist \(7777\)"):
        choicegraph.open(tmp_path)


def test_a_sample_is_a_key_of_project_yaml_and_may_be_a_file_of_ids(tmp_path):
    project(tmp_path, more="sample: 10%\n")
    drawn = rows(choicegraph.open(tmp_path), "households")["household_id"].to_list()
    assert 0 < len(drawn) < N / 4
    assert rows(choicegraph.open(tmp_path, sample="all"), "households").height == N  # the run's own word wins
    pl.DataFrame({"household_id": [4, 9]}).write_csv(tmp_path / "inputs" / "mine.csv")
    project(tmp_path, more="sample: mine.csv\n")
    cg = choicegraph.open(tmp_path)
    assert rows(cg, "households")["household_id"].to_list() == [4, 9] and rows(cg, "persons").height == 4
    pl.DataFrame({"id": [4]}).write_csv(tmp_path / "inputs" / "mine.csv")
    with pytest.raises(DataError, match="mine.csv has no column 'household_id'; it has id"):
        choicegraph.open(tmp_path)


def test_the_files_may_be_in_another_folder(tmp_path):
    project(tmp_path)
    (tmp_path / "inputs").rename(tmp_path / "elsewhere")
    assert rows(choicegraph.open(tmp_path, inputs_dir=str(tmp_path / "elsewhere")), "households").height == N


@pytest.mark.parametrize(
    "key, says",
    [("sample: 5", "set once, at the top of project.yaml"), ("draw: {noise: {normal: n}}", "in entities.yaml")],
)
def test_keys_that_moved_say_where(tmp_path, key, says):
    bad = INPUTS.replace("    file: households\n", f"    file: households\n    {key}\n")
    with pytest.raises(SpecError, match=says):
        choicegraph.open(project(tmp_path, bad))


def test_a_draw_does_not_depend_on_the_sample(tmp_path):
    whole = rows(choicegraph.open(project(tmp_path)), "households")
    some = rows(choicegraph.open(tmp_path, sample=20), "households")
    both = some.join(whole, on="household_id", suffix="_all")
    assert both["noise"].to_list() == both["noise_all"].to_list()


def test_an_adapter_makes_the_table(tmp_path):
    adapted = INPUTS.replace(
        "    rename: {PERID: person_id}\n",
        '    rename: {PERID: person_id}\n    python: adapters.py:adults\n    args: {above: "{limit}"}\n',
    )
    project(tmp_path, adapted, "options: {limit: 30}\n")
    (tmp_path / "adapters.py").write_text(
        "def adults(world, table, above, project):\n"
        "    assert (project / 'project.yaml').exists()\n"
        "    return table.filter(table['age'] > above)\n"
    )
    cg = choicegraph.open(tmp_path)
    assert rows(cg, "persons")["age"].min() == 31
    assert set(rows(cg, "persons")["household"].to_list()) <= set(rows(cg, "households")["household_id"].to_list())


ADAPTED = INPUTS.replace(
    "    rename: {PERID: person_id}\n",
    "    rename: {PERID: person_id}\n    python: adapters.py:adults\n    args: {above: 30, below: 80}\n",
)


@pytest.fixture
def child(tmp_path):
    """A project that extends one whose persons go through an adapter, and reads that one's files."""
    parent = project(tmp_path / "parent", ADAPTED)
    (parent / "adapters.py").write_text(
        "def adults(world, table, above, below):\n    return table.filter(table['age'].is_between(above + 1, below))\n"
    )
    out = tmp_path / "child"
    (out / "scenarios").mkdir(parents=True)
    (out / "local.yaml").write_text("inputs_dir: ../parent/inputs\n")

    def write(inputs: str = "", scenario: str = "") -> Path:
        (out / "project.yaml").write_text(f"extends: ../parent\n{inputs}")
        (out / "scenarios" / "later.yaml").write_text(scenario or "description: nothing changes\n")
        return out

    return write


def test_a_project_and_a_scenario_change_only_the_keys_they_name(child):
    """A file alone keeps the parent's renames and adapter, a mapping in an entry merges too, and null takes a key or a
    table out."""
    root = child(
        "inputs: {zones: zones_2030, persons: {args: {above: 50}}, alts: {number_rows: null}}\n",
        "inputs: {persons: {file: persons_2030, args: {below: null, above: 60}}, alts: null}\n",
    )
    files = root.parent / "parent" / "inputs"
    pl.read_csv(files / "zones.csv").with_columns(pl.lit(9.0).alias("area")).write_csv(files / "zones_2030.csv")
    pl.read_csv(files / "persons.csv").with_columns(pl.col("age") + 1).write_csv(files / "persons_2030.csv")
    base, later = (ProjectDecl.load(root, scenario=s) for s in (None, "later"))
    assert base.inputs["zones"].file == "zones_2030" and base.inputs["zones"].rename == {"TAZ": "zone_id"}
    persons = base.inputs["persons"]
    assert (persons.file, persons.python, persons.args) == ("persons", "adapters.py:adults", {"above": 50, "below": 80})
    assert not base.inputs["alts"].number_rows and base.inputs["alts"].comment == "#"
    assert list(base.inputs) == ["zones", "households", "persons", "alts"]
    assert list(later.inputs) == ["zones", "households", "persons"] and later.inputs["persons"].args == {"above": 60}
    (files / "alts.csv").write_text("alt_id,name\n3,stay\n")
    cg = choicegraph.open(root)
    assert rows(cg, "zones")["area"].to_list() == [9.0] * 3 and rows(cg, "alts")["alt_id"].to_list() == [3]
    assert (rows(cg, "persons")["age"].min(), rows(cg, "persons")["age"].max()) == (51, 80)

    source = {key: where for key, _, where in config_rows(later)}
    assert source["inputs.zones"] == "project.yaml; rename: ../parent" and source["inputs.households"] == "../parent"
    assert (
        source["inputs.persons"] == "scenarios/later.yaml; rename:, python: ../parent" and "inputs.alts" not in source
    )


def said_of_renames(root: Path) -> list[str]:
    """What the run refuses, line by line without the folder, once lint has said the same."""
    with pytest.raises(DataError) as refused:
        choicegraph.open(root)
    lines = [line.partition("people.csv ")[2] for line in str(refused.value).splitlines()]
    assert [p.partition("inputs.persons.rename: people.csv ")[2] for p in describe(root).problems] == lines
    return lines


def test_a_file_with_other_names_than_the_parents(child):
    """The parent's rename is for a column that this file does not have: it is left out when the file fills the table's
    column otherwise. Lint and the run take the same files."""
    root = child("inputs: {persons: {file: people, rename: {id: person_id}}}\n")
    files = root.parent / "parent" / "inputs"
    people = pl.read_csv(files / "persons.csv")
    for name in ("id", "person_id"):  # renamed by this project, and as the table has it
        people.rename({"PERID": name}).write_csv(files / "people.csv")
        assert describe(root).problems == [] and rows(choicegraph.open(root), "persons")["person_id"].min() == 32
    people.rename({"PERID": "nr"}).write_csv(files / "people.csv")
    parents, own = said_of_renames(root)
    assert parents.startswith("has no 'PERID'; it has nr, ") and "Name the column that is person_id under" in parents
    assert own.startswith("has no 'id'; ")
    people.with_columns(id=pl.col("PERID")).write_csv(files / "people.csv")
    (twice,) = said_of_renames(root)
    assert twice.startswith("has two columns for person_id, PERID and id; take one rename out (PERID: null, ")
    pl.read_parquet(files / "households.parquet").rename({"TAZ": "home_zone_id"}).write_csv(files / "homes.csv")
    child("inputs: {households: homes}\n")  # a link is filled by the column of its name with _id, too
    assert describe(root).problems == []
    assert rows(choicegraph.open(root), "households")["home_zone"].to_list()[:4] == [1, 2, 3, 1]


def test_a_mistake_in_a_scenarios_entry_names_its_file(child):
    root = child("", "inputs: {persons: {links: {housewhold: hh}}}\n")
    problems = describe(root, decl=ProjectDecl.load(root, scenario="later")).problems
    assert any(p.startswith("scenarios/later.yaml: inputs.persons.links: ") for p in problems), problems
    child("", "inputs: {person: {rename: {a: b}}}\n")
    with pytest.raises(SpecError, match="later.yaml: inputs.person: needs a file: .*did you mean 'persons'"):
        ProjectDecl.load(root, scenario="later")


def test_lint_reports_names_that_cannot_be_right(tmp_path):
    bad = INPUTS.replace("rename: {PERID: person_id}", "links: {housewhold: household_id}").replace(
        "households:\n", "housholds:\n", 1
    )
    problems = describe(project(tmp_path, bad), None, None).problems
    assert any("housholds is not a table" in p for p in problems), problems
    assert any("no one-target link 'housewhold'" in p and "household" in p for p in problems), problems


def test_a_mistyped_key_is_named(tmp_path):
    with pytest.raises(SpecError, match="did you mean 'rename'"):
        choicegraph.open(project(tmp_path, INPUTS.replace("rename: {TAZ", "renmae: {TAZ")))


def test_a_missing_option_or_file_or_column_says_so(tmp_path):
    with pytest.raises(SpecError, match="options \\['data'\\]"):
        choicegraph.open(project(tmp_path, INPUTS.replace("file: zones", "file: '{data}/zones'")))
    with pytest.raises(DataError, match="zones.csv has no 'NOPE'; it has TAZ, .* the column that is zone_id under"):
        choicegraph.open(project(tmp_path, INPUTS.replace("TAZ: zone_id", "NOPE: zone_id")))
    (tmp_path / "inputs" / "zones.csv").unlink()
    with pytest.raises(DataError, match="zones.csv: the input file is not there"):
        choicegraph.open(tmp_path)


def test_what_steps_read_before_writing_is_what_inputs_must_fill(tmp_path):
    g = describe(project(tmp_path))
    wanted = {"persons.age", "persons.work_zone", "households.income", "zones.area"}
    assert {n.name for n in g.needs} == wanted  # households.choice is written before it is read
    assert next(n for n in g.needs if n.name == "persons.work_zone").link
    assert not g.problems, g.problems


def test_lint_says_which_column_a_file_lacks(tmp_path):
    lacking = INPUTS.replace(", INC: income", "")
    problems = describe(project(tmp_path, lacking)).problems
    assert any("households.parquet has no 'income', which use reads" in p for p in problems), problems
    problems = describe(
        project(tmp_path / "x", INPUTS.replace("  alts:", "  other:").replace("alts.csv", "x.csv"))
    ).problems
    assert not any("households" in p for p in problems)
    without = "\n".join(line for line in INPUTS.splitlines() if "zones" not in line) + "\n"
    assert any("no entry fills zones" in p for p in describe(project(tmp_path / "y", without)).problems)


def test_a_run_stops_before_the_first_step_when_an_input_holds_nothing_a_step_reads(tmp_path):
    root = project(tmp_path)
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(INC=pl.lit(None, pl.Float64)))
    with pytest.raises(DataError, match=r"households.income: no row has a value; use reads it"):
        choicegraph.open(root)
    persons = pl.read_csv(root / "inputs" / "persons.csv").drop("work_zone")
    persons.write_csv(root / "inputs" / "persons.csv")
    with pytest.raises(DataError, match=r"(?s)households.income.*link persons.work_zone: no row has one"):
        choicegraph.open(root)


def test_tables_marks_what_an_input_must_fill(tmp_path):
    from choicegraph.core.packages.columns import to_markdown
    from choicegraph.core.settings.project_decl import ProjectDecl

    root = project(tmp_path)
    g = describe(root)
    text = to_markdown(ProjectDecl.load(root).declarations(), g.needs)
    assert "| `income` |" in text and "yes, first read by use" in text
    assert "`work_zone` links to `zones` (input must fill it, first read by use)" in text
    assert "input must fill" not in to_markdown(ProjectDecl.load(root).declarations())


@pytest.mark.slow  # reading 47 specs
def test_a_column_a_location_step_keeps_is_not_asked_of_inputs():
    from pathlib import Path

    sandag = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/sandag"
    names = {n.name for n in describe(sandag).needs}
    assert "persons.ptype" in names and "persons.workplace_modechoice_logsum" not in names


def test_the_run_command_describes_the_project_once(tmp_path, monkeypatch, capsys):
    """`choicegraph run` lints, then checks the inputs against what the steps read: one describe serves both."""
    from choicegraph.cli import main
    from choicegraph.core.lint import graph

    root = project(tmp_path)
    calls = []
    inner = graph._describe
    monkeypatch.setattr(graph, "_describe", lambda *a, **k: (calls.append(a), inner(*a, **k))[1])
    assert main(["run", str(root), "-q", "--no-compile"]) == 0
    assert len(calls) == 1
    rewrite(root / "inputs" / "households.parquet", lambda df: df.with_columns(INC=pl.lit(None, pl.Float64)))
    capsys.readouterr()
    assert main(["run", str(root), "-q", "--no-compile", "--name", "blank"]) != 0  # the check still reads that graph
    assert "households.income: no row has a value; use reads it" in capsys.readouterr().err


def test_lint_names_a_renamed_column_that_the_file_does_not_have(tmp_path):
    root = project(tmp_path, INPUTS.replace("INC: income", "INCO: income"))
    (problem,) = describe(root).problems  # and not that the file has no income, too
    assert "inputs.households.rename: households.parquet has no 'INCO'; did you mean 'INC'?" in problem
