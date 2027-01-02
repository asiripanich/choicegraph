"""save: in project.yaml, what a run keeps, and the machine's settings, which only local.yaml takes."""

import pytest
import yaml

from choicegraph.core.settings import local, save
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError


def project(root, more="", machine=""):
    root.mkdir(parents=True, exist_ok=True)
    (root / "project.yaml").write_text("run: [travel]\n" + more)
    (root / "local.yaml").write_text(machine)
    return root


def test_a_run_keeps_its_state_and_nothing_more_unless_asked(tmp_path):
    kept = ProjectDecl.load(project(tmp_path)).save
    assert kept == save.Save() and kept.state and kept.reasons.mode == "none" and not kept.checkpoints.on
    asked = "save: {reasons: 1%, checkpoints: {steps: [tour_mode], keep: latest}}\n"
    kept = ProjectDecl.load(project(tmp_path, asked)).save
    assert str(kept.reasons) == "1%" and kept.checkpoints.steps == ("tour_mode",) and kept.checkpoints.keep == "latest"
    assert not ProjectDecl.load(project(tmp_path, "save: {state: false}\n")).save.state


@pytest.mark.parametrize(
    "raw, says",
    [
        ("save: all", "save: takes reasons:, state:, checkpoints:, margin:, passes:"),
        ("save: {table: x}", "save: takes reasons:, state:, checkpoints:, margin:, passes:, not table"),
        ("save: {state: no thanks}", "save: state: is true or false, not 'no thanks'"),
        ("save: {reasons: lots}", "save: reasons:"),
        ("save: {checkpoints: 3}", "save: checkpoints: is all, stages, none or a list of step names, got 3"),
        ("save: {state: false, checkpoints: all}", "checkpoints need the tables and the choices, so not state: false"),
        ("log: {reasons: all}", r"log: what a run keeps goes under save: now; write save: \{reasons: 1%\}"),
        ("outputs: {saved_run: false}", r"write save: \{state: false\}"),
        ("checkpoint: all", r"write save: \{checkpoints: all\}"),
        ("memory: 16", "memory: is about the machine, not the project; move memory: to local.yaml"),
        ("chunk_mb: 100", "move chunk_mb: to local.yaml"),
    ],
)
def test_a_wrong_or_an_old_key_says_what_to_write(tmp_path, raw, says):
    with pytest.raises(SpecError, match=says):
        ProjectDecl.load(project(tmp_path, raw + "\n"))


def test_local_yaml_says_how_this_machine_runs_a_project(tmp_path):
    machine = {
        "memory": "16GB",
        "cores": 2,
        "chunk_mb": None,
        "heartbeat": 30,
        "max_workers": 4,
        "max_workers_cores": 8,
    }
    root = project(tmp_path, machine=yaml.safe_dump(machine))
    decl = ProjectDecl.load(root)
    assert (decl.memory_gb, decl.cores, decl.chunk_mb, decl.heartbeat) == (16.0, 2, None, 30.0)
    assert not decl.options, "a setting of the machine is no option of the run"
    assert decl.tuned == (4, 8)
    rows = {key: (value, source) for key, value, source in config_rows(decl)}
    assert rows["memory"] == ("16GB", "local.yaml") and rows["cores"] == ("2", "local.yaml")
    assert set(machine) == set(local.MACHINE)


def test_a_mistake_in_local_yaml_names_the_file(tmp_path):
    with pytest.raises(SpecError, match="local.yaml:2: chunk_mb: is a memory budget"):
        ProjectDecl.load(project(tmp_path, machine="cores: 2\nchunk_mb: 0\n"))
