"""scripts/ci_tests.py: which changes force a full test run on a pull request, and how the record is kept."""

import importlib.util
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_tests", ROOT / "scripts" / "ci_tests.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def test_python_files_of_the_package_and_tests_let_testmon_choose():
    assert ci.needs_full_run(["choicegraph/core/outputs.py", "tests/test_core_outputs.py", "tests/citydata.py"]) is None


def test_docs_and_text_files_no_test_runs_from_need_no_full_run():
    assert ci.needs_full_run(["docs/models/spec.md", "CHANGELOG.md", "README.md", "AGENTS.md", "LICENSE"]) is None
    assert ci.needs_full_run([]) is None


def test_a_file_testmon_cannot_see_forces_a_full_run():
    for path in [
        "choicegraph/extensions/activitysim/importer/wiring.yaml",
        "choicegraph/extensions/mtc/projects/mtc/models/cdap.csv",
        "tests/data/city/project.yaml",
        "uv.lock",
        "pyproject.toml",
        ".github/workflows/tests.yml",
        "scripts/data_pack.sh",
        "scripts/ci_tests.py",
        "benchmarks/region/harness.py",
        "examples/mtc_loop/project.yaml",
    ]:
        assert ci.needs_full_run(["choicegraph/core/outputs.py", path]), path


def test_code_that_runs_in_other_processes_and_conftest_force_a_full_run():
    for path in sorted(ci.ALWAYS_FULL):
        assert (ROOT / path).is_file(), f"{path} no longer exists: update ALWAYS_FULL in scripts/ci_tests.py"
        assert ci.needs_full_run([path]), path


def test_the_tests_that_read_other_files_exist():
    for path in ci.READ_OTHER_FILES:
        assert (ROOT / path).is_file(), path


def test_publish_keeps_the_current_and_the_previous_record(tmp_path):
    db = tmp_path / "work.db"
    with sqlite3.connect(db) as con:
        con.execute("create table t (x)")
        con.execute("insert into t values (1)")
    folder = tmp_path / "record"
    assert ci.current_record(folder) is None
    for sha in ["a" * 40, "b" * 40, "c" * 40]:
        ci.publish(db, folder, sha)
    sha, path = ci.current_record(folder)
    assert sha == "c" * 40 and path.is_file()
    assert sorted(p.name for p in folder.glob("testmon-*.db")) == [f"testmon-{'b' * 40}.db", f"testmon-{'c' * 40}.db"]
    assert sqlite3.connect(path).execute("select x from t").fetchall() == [(1,)]
