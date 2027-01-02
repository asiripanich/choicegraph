"""segments.yaml: reading, checking and writing it (core.settings.segments), and `choicegraph compare --segment`."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.settings import extends, segments
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.segments import Segment
from choicegraph.core.start_run import NotRun, RunRequest, _check, execute
from choicegraph.errors import SpecError
from choicegraph.machine import files
from dashboard_city import make, seeds_of, shares, tours


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    return make(tmp_path_factory.mktemp("segments") / "city")


@pytest.fixture()
def city(two_runs, tmp_path):
    return shutil.copytree(two_runs, tmp_path / "city")


def write(folder: Path, text: str) -> Path:
    path = folder / "segments.yaml"
    path.write_bytes(text.encode())
    return path


# --------------------------------------------------------------------------- reading
def test_a_project_has_the_segments_of_the_one_it_extends_by_name(tmp_path):
    base, own = tmp_path / "base", tmp_path / "own"
    for folder, says in ((base, "name: base\n"), (own, "name: own\nextends: ../base\n")):
        folder.mkdir()
        (folder / "project.yaml").write_text(says)
    write(
        base, "low: {households: income < 1, persons: age > 5}\nold:\n  description: who is old\n  persons: age > 64\n"
    )
    write(own, "low:\n  households: income <\n    2\n")
    found = segments.read(extends.chain_of(own)[0])
    assert {n: s.filters for n, s in found.items()} == {
        "low": {"households": "income < 2"},  # whole, not mixed with the other's persons
        "old": {"persons": "age > 64"},
    }
    assert found["old"].description == "who is old" and Path(found["low"].at).as_posix().endswith("own/segments.yaml:1")
    with pytest.raises(SpecError, match="no segment 'lwo'; did you mean 'low'\\?; it has low, old"):
        segments.one(extends.chain_of(own)[0], "lwo")


@pytest.mark.parametrize(
    ("filters", "says"),
    [
        ({"households": "income < 1 & cars > 0"}, "write and, not &"),
        ({"households": "cars is None"}, "isnull"),
        ({"households": "cars in home_zone"}, "in takes a written-out list, as in county_id in"),
        ({"households": "income <"}, "cannot parse"),
        ({"persons": "work_zone != None"}, r"write isnull\(work_zone\) for the rows without a value, or not isnull"),
        ({"persons": "work_zone not in [None]"}, r"write isnull\(work_zone\)"),
        ({"persons": "not " * 200 + "worker"}, "nested too deep"),
        ({"persons": "(" * 500 + "worker" + ")" * 500}, "too many nested parentheses"),
        ({"households": ""}, "a filter over its columns, such as income < 50000"),
        ({"households": 5}, "a filter over its columns, such as income < 50000, not 5"),
        ({}, "has a filter for each table it narrows"),
    ],
)
def test_a_filter_that_can_not_be_read_says_what_to_write(filters, says):
    with pytest.raises(SpecError, match=says):
        segments.parse("low", filters)


@pytest.mark.parametrize("name", ["summaries", "Models", "a b", "../x", ""])
def test_a_name_is_a_folder_and_none_that_compare_has(name):
    with pytest.raises(SpecError, match="name"):
        segments.parse(name, {"households": "income < 1"})


# --------------------------------------------------------------------------- check
def test_check_says_what_is_wrong_and_on_which_line(city, capsys):
    capsys.readouterr()
    assert main(["check", str(city)]) == 0
    write(
        city,
        """\
good:
  households: income < 60000 and home_zone.is_cbd == 0
table:
  housholds: income < 1
zones_too:
  zones: is_cbd == 1
column:
  persons: agee > 3
path:
  tours: person.household.home_zone.county > 3
code:
  households: cars in [0, 7]
number:
  households:
    income / 2
texts:
  tours: mode in ['walk', 'Bus']
symbols:
  tours: mode == 'walk' | mode == 'bike'
summaries:
  tours: mode == 'walk'
""",
    )
    capsys.readouterr()
    assert main(["check", str(city)]) == 1
    said = capsys.readouterr()
    lines = [line for line in (said.out + said.err).splitlines() if "segments.yaml" in line]
    expected = {
        4: ("table: housholds:", "did you mean 'households'?"),
        6: ("zones_too: zones:", "does not belong to households"),
        8: ("column: persons:", "persons has no column 'agee'; did you mean 'age'?"),
        10: ("path: tours:", "person.household.home_zone.county leads to no column"),
        12: ("code: households:", "7"),
        14: ("number: households:", "true or false"),
        17: (
            "texts: tours:",
            "mode with 'Bus', which is not one of the alternatives of tour_mode; did you mean 'bus'?",
        ),
        19: ("symbols: tours:", "write or, not |"),
        20: ("summaries:", "has a folder of this name"),
    }
    assert len(lines) == len(expected)
    for line, (start, says) in expected.items():
        assert any(f"segments.yaml:{line}: {start}" in told and says in told for told in lines), line


def test_a_column_that_a_step_makes_is_one_to_filter_by(city):
    """`mode` is the as: of tour mode. A run and the screen ask without check, which has gone through the steps."""
    declared = ProjectDecl.load(city).declarations(None)

    def said(text: str, **made) -> list[str]:
        return segments.problems(Segment("s", {"tours": text}), declared, **made)

    assert said("mode == 'walk'") == said("mode == 'walk'", made={"*": {"mode"}}) == []
    assert "tours has no column 'mode'" in said("mode == 'walk'", made={})[0]
    assert "tours has no column 'moode'; did you mean 'mode'?" in said("moode == 'walk'")[0]


def test_a_text_is_checked_where_only_models_and_formulas_give_it(city):
    entities, steps = (city / "packages" / "travel" / name for name in ("entities.yaml", "steps.py"))
    how = "where(mode == 'walk', 'On foot', where(mode == 'bus', 'Bus', mode))"
    was = entities.read_text()
    entities.write_text(was.replace("      dest_zone: ", f'      how: "{how}"\n      dest_zone: ', 1))
    assert entities.read_text() != was

    def said(text: str) -> list[str]:
        return segments.problems(Segment("s", {"tours": text}), ProjectDecl.load(city).declarations(None))

    assert said("how in ['On foot', 'Bus', 'ferry'] and mode != 'ferry'") == []
    assert said("how == 'on foot'") == [
        "s: tours: compares how with 'on foot', which is not one of the values of its formula; did you mean 'On foot'?"
    ]
    assert said("mode == 'zeppelin'")[0].endswith(
        "of tour_mode (bike, bus, drive_alone, ferry, shared_ride, train, walk)"
    )
    # a model that leaves some rows as they were does not say what these hold
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    was = spec.read_text()
    spec.write_text(was + "filter: chooser.period == 'AM'\n")
    assert said("mode == 'zeppelin'") == []
    spec.write_text(was)
    # what the project's own Python writes may be of the column
    code = steps.read_text()
    steps.write_text(
        code
        + "\n\ndef more(step):\n    step.world.update('tours', step.table('tours').with_columns(mode='zeppelin'))\n"
    )
    package = city / "packages" / "travel" / "package.yaml"
    package.write_text(
        package.read_text().rstrip("\n") + "\n  - python: steps.more\n    reads: []\n    writes: [tours]\n"
    )
    assert said("mode == 'zeppelin'") == [] and said("mode == 'zepelin'")
    steps.write_text(steps.read_text().replace("(mode='zeppelin')", "(pl.col('a').alias('mode'))"))
    assert said("mode == 'zepelin'") == []


@pytest.mark.slow  # it reads every model of the MTC starter, which takes a slow machine 3 s
def test_the_steps_say_the_columns_that_check_finds(monkeypatch):
    found = []
    monkeypatch.setattr(segments, "check", lambda chain, decl, made: found.append((decl, made)) or [])
    describe(Path(__file__).parent.parent / "examples" / "own_code")
    decl, made = found[0]
    mine = segments.made_by_steps(decl)
    tables = {table for table in (*made, *mine) if not table.startswith("@")}  # @models: the models' names
    assert {"tours", "*"} <= tables
    for table in tables:  # the links that steps set are declared, whoever sets them
        assert {c for c in made.get(table, ()) if f"{table}.{c}" not in decl.links} == mine.get(table, set())


def test_a_file_that_is_no_file_of_segments_is_told_by_its_schema(city, capsys):
    for text, says in (
        ("- low\n", "segments.yaml"),
        ("low: income < 5\n", "segments.yaml:1"),
        ("low: [\n", "not valid YAML"),
    ):
        write(city, text)
        capsys.readouterr()
        assert main(["check", str(city)]) == 1
        said = capsys.readouterr()
        assert says in said.out + said.err


@pytest.mark.parametrize("text", ["low:\n  households: incomee < 5\n", "low: [\n"])
def test_only_a_run_that_leaves_its_tables_is_refused_for_a_mistake_in_segments(city, capsys, text):
    """Such a run works out every segment as it ends. Another does not read the file, which can be mended at any time."""
    write(city, text)
    _check(RunRequest(project=city))
    assert "segments.yaml" in capsys.readouterr().out
    with pytest.raises(NotRun, match="so nothing was run"):
        _check(RunRequest(project=city, options={"save.state": False}))
    _check(RunRequest(project=city, options={"save.state": False}, save=False))


def test_a_package_that_does_not_load_is_told_with_all_that_is_wrong(city):
    """Check comes first, so that every mistake is named and not only the first that stops the packages from loading."""
    (city / "packages" / "travel" / "models" / "tour_mode.yaml").unlink()
    summaries = city / "packages" / "travel" / "models" / "summaries.yaml"
    summaries.write_text(summaries.read_text() + "wrong_one: {fro: tours}\n")
    with pytest.raises(NotRun) as refused:
        execute(RunRequest(project=city, options={"save.state": False}))
    said = "\n".join(refused.value.problems)
    assert "tour_mode.yaml" in said and "wrong_one" in said


# --------------------------------------------------------------------------- writing
NEW = Segment("workers", {"persons": "worker", "tours": "purpose == 'work'"}, "who works: full time")
LINES = """\
workers:
  description: "who works: full time"
  persons: worker
  tours: purpose == 'work'
"""


@pytest.mark.parametrize("before", [None, "", "# nothing here yet\n", "low:\n  households: income < 1  # dollars\n"])
def test_a_segment_is_written_at_the_end(tmp_path, before):
    if before is not None:
        write(tmp_path, before)
    assert "\n".join(segments.write(tmp_path, NEW, dry=True)) + "\n" == LINES
    path = tmp_path / "segments.yaml"
    assert (path.read_text() if path.exists() else None) == before  # dry: nothing is written
    segments.write(tmp_path, NEW)
    assert path.read_text() == (before + "\n" if before else "") + LINES


MIDDLE = """\
# who we look at
low:
  households: income < 1


workers:   # as the survey has them
  # those who say so
  persons: worker == 1
  tours: purpose == 'work'  # not school

# the old
old:
  persons: >
    age
    > 64
"""


@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_a_segment_in_the_middle_is_replaced_and_nothing_else_changes(tmp_path, end):
    path = write(tmp_path, MIDDLE.replace("\n", end))
    with pytest.raises(SpecError, match="segments.yaml:6: the project has a segment 'workers' already"):
        segments.write(tmp_path, NEW)
    segments.write(tmp_path, NEW, replace=True)
    expected = MIDDLE.replace("persons: worker == 1", "persons: worker").replace(
        "# not school\n", '# not school\n  description: "who works: full time"\n'
    )
    assert path.read_bytes().decode() == expected.replace("\n", end)
    segments.write(tmp_path, Segment("workers", {"trips": "miles > 1"}), replace=True)
    assert "\nworkers:   # as the survey has them\n  trips: miles > 1\n\n# the old\n" in path.read_text()


def test_a_file_that_can_not_take_a_segment_is_left_as_it_is(tmp_path):
    for text, says in (
        ("- low\n", "maps the name of each segment"),
        ("low: [\n", "not valid YAML"),
        ("low:\n  households: income < 1\n...\n", "add it by hand"),
    ):
        path = write(tmp_path, text)
        with pytest.raises(SpecError, match=says):
            segments.write(tmp_path, NEW)
        assert path.read_text() == text
    path.write_bytes("low: {households: name == 'é'}\n".encode("latin-1"))
    with pytest.raises(SpecError, match="not UTF-8"):
        segments.write(tmp_path, NEW)


# --------------------------------------------------------------------------- choicegraph compare
def test_compare_a_segment(city, capsys):
    """The tables are of the segment's rows, in a folder of their own, and what it does not reach is said."""
    runs = city / "runs"
    assert main(["compare", "short_walks", str(city)]) == 0
    whole = {p.relative_to(runs): p.read_bytes() for p in (runs / "short_walks" / "compare").rglob("*") if p.is_file()}
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city), "--segment", "low_income"]) == 0
    out = capsys.readouterr().out
    was, now = (tours(runs / name).filter(pl.col("income") < 60000) for name in ("base", "short_walks"))
    head = out.split("\n\n")[0].split("\n")
    assert head[0] == "short_walks beside base, for low_income (households under $60,000)"
    assert head[1] == "  households: income < 60000" and f"{was.height} of 79 tours" in head[2]
    walk = [shares(df, "mode").get("walk", 0) for df in (was, now)]
    line = next(x for x in out.splitlines() if x.strip().startswith("walk "))
    assert line.split()[1:4] == [f"{walk[0]:.1%}", f"{walk[1]:.1%}", f"{100 * (walk[1] - walk[0]):+.1f}"]
    assert "a segment does not reach these" in out and "oldest" in out.split("does not reach")[1]
    assert all(len(line) <= 100 for line in out.splitlines() if str(city) not in line)
    folder = runs / "short_walks" / "compare" / "low_income"
    assert sorted(p.name for p in folder.iterdir()) == ["compare.json", "models", "summaries"]
    assert not (folder / "summaries" / "oldest.csv").exists()
    model = {r["mode"]: r for r in pl.read_csv(folder / "models" / "tour_mode.csv").iter_rows(named=True)}
    assert model["walk"]["count_base"] == was.filter(pl.col("mode") == "walk").height
    assert model["walk"]["share_change"] == pytest.approx(walk[1] - walk[0])
    about = json.loads((folder / "compare.json").read_text())["segment"]
    assert about["filters"] == {"households": "income < 60000"} and about["kept"]["tours"] == [was.height, 79]
    assert about["not_narrowed"] == ["oldest"]
    # what compare wrote for everyone is still there, and compare for everyone leaves the segment's
    assert all((runs / p).read_bytes() == b for p, b in whole.items())
    assert main(["compare", "short_walks", str(city)]) == 0
    assert (folder / "compare.json").is_file()


def test_compare_with_a_segment_that_is_not_there(city, capsys):
    capsys.readouterr()
    assert main(["compare", "short_walks", str(city), "--segment", "low_incom"]) == 2
    said = capsys.readouterr().err
    assert "no segment 'low_incom'; did you mean 'low_income'?; it has low_income, morning" in said
    (city / "segments.yaml").unlink()
    assert main(["compare", "short_walks", str(city), "--segment", "low"]) == 2
    assert "write it in segments.yaml, as low: {households: income < 50000}" in capsys.readouterr().err


def test_a_segment_over_seeds_has_the_range_of_each_change(city, capsys):
    runs = city / "runs"
    for name, run in (("many", "base"), ("less", "short_walks")):
        seeds_of(city, name, dict.fromkeys((42, 43, 44), runs / run))
    capsys.readouterr()
    assert main(["compare", "less", str(city), "--base", "many", "--segment", "morning"]) == 0
    out = capsys.readouterr().out
    assert "means over 3 seeds; ? marks a change that may be chance" in out and "tours_each" in out
    folder = runs / "less" / "compare" / "morning"
    table = pl.read_csv(folder / "models" / "tour_mode.csv")
    was, now = (tours(runs / n).filter(pl.col("period") == "AM", pl.col("age") > 30) for n in ("base", "short_walks"))
    walk = table.row(by_predicate=pl.col("mode") == "walk", named=True)
    change = shares(now, "mode").get("walk", 0) - shares(was, "mode")["walk"]
    assert (
        walk["share_change"] == walk["share_low"] == walk["share_high"] == pytest.approx(change)
    )  # the seeds are alike
    seeds = pl.read_csv(folder / "seeds.csv")
    assert set(seeds["measure"]) == {"tour_count", "people", "tours_each"} and seeds["seed"].unique().to_list() == [
        42,
        43,
        44,
    ]


@pytest.mark.parametrize("what", ["is taken away", "is replaced"])
def test_a_file_that_changes_while_it_is_read_is_no_error(tmp_path, monkeypatch, what):
    """The app reads it for the Results screen while it writes it, or takes it out with its last segment."""
    file = tmp_path / segments.FILE
    file.write_text("poor:\n  households: income < 60000\n", encoding="utf-8")
    real, asked = Path.read_text, []

    def read_text(self, *args, **more):
        asked.append(self)
        if len(asked) == 1 and what == "is replaced":
            raise PermissionError(13, "Permission denied", str(self))  # Windows, in the instant of an os.replace
        if len(asked) == 1:
            file.unlink()
        return real(self, *args, **more)

    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(Path, "read_text", read_text)
    assert [name for name, _, _ in segments._entries(file)] == ([] if what == "is taken away" else ["poor"])
