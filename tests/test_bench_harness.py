"""benchmarks/region/harness.py: the memory watchdog, the CPU/wall check and the thread variables, on tiny commands."""

import importlib.util
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the harness measures with Unix's `resource` module")

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "benchmarks" / "region" / "harness.py"


def _report():
    spec = importlib.util.spec_from_file_location("bench_report", ROOT / "benchmarks" / "region" / "report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(tmp_path: Path, code: str, *options: str, env: dict | None = None) -> tuple[int, dict]:
    script = tmp_path / "cmd.py"
    script.write_text(textwrap.dedent(code))
    out = tmp_path / "out.json"
    import os

    proc = subprocess.run(
        [sys.executable, "-I", str(HARNESS), *options, str(out), str(tmp_path), sys.executable, str(script)],
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        timeout=60,
    )
    return proc.returncode, json.loads(out.read_text())


def test_watchdog_stops_a_run_over_the_cap_and_everything_it_started(tmp_path):
    code = """
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", "import time; b = bytearray(300_000_000); time.sleep(60)"])
        print("child", child.pid, flush=True)
        time.sleep(60)
    """
    rc, result = _run(tmp_path, code, "--kill-above-gb", "0.2")
    assert rc == 1
    assert result["failed"] == "over 0.2 GB"
    assert result["wall_s"] < 30
    assert result["peak_sampled_gb"] > 0.2
    child_pid = int(next(line for _, line in result["lines"] if line.startswith("child")).split()[1])
    # the grandchild is gone too (a zombie of an exited process still answers kill 0, so read its state)
    state = Path(f"/proc/{child_pid}/stat")
    assert not state.exists() or state.read_text().rsplit(")", 1)[1].split()[0] == "Z"


def test_a_run_under_the_cap_passes(tmp_path):
    rc, result = _run(tmp_path, "print('hi')", "--kill-above-gb", "16")
    assert rc == 0
    assert result["failed"] is None
    assert result["cpu_wall"] > 0


def test_cpu_wall_check_fails_a_busy_run_and_passes_a_waiting_one(tmp_path):
    # The busy run gets only a share of a core when the machine is loaded (pytest-xdist puts a worker on
    # every core), so its cpu/wall can drop well below 1. A 0.1 limit still fails it on a machine running
    # several times more processes than cores, while the sleeping run below stays far under its limit.
    busy = "import time\nt = time.process_time()\nwhile time.process_time() - t < 0.4: pass\n"
    rc, result = _run(tmp_path, busy, "--max-cpu-ratio", "0.1")
    assert rc == 1
    assert result["failed"].startswith("cpu/wall") and "above 0.1" in result["failed"]
    rc, result = _run(tmp_path, "import time; time.sleep(0.5)", "--max-cpu-ratio", "1.05")
    assert rc == 0 and result["failed"] is None


def test_threads_all_sets_no_thread_variable(tmp_path):
    code = "import os; print(sorted(k for k in os.environ if k.endswith('NUM_THREADS')))"
    for threads, expect in (("all", "[]"), ("2", "NUMBA_NUM_THREADS")):
        _, result = _run(tmp_path, code, env={"BENCH_THREADS": threads, "NUMBA_NUM_THREADS": "9"})
        printed = next(line for _, line in result["lines"] if line.startswith("["))
        assert (printed == "[]") if threads == "all" else (expect in printed)


def test_report_lists_a_run_stopped_by_a_check_as_failed(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    ok = {"rc": 0, "failed": None, "wall_s": 10.0, "cpu_s": 10.2, "peak_sampled_gb": 1.0, "maxrss_gb": 1.0}
    (raw / "old_run1.json").write_text(json.dumps(ok))
    (raw / "old_run2.json").write_text(json.dumps({**ok, "rc": 1, "failed": "over 16 GB"}))
    side = _report().load_side(raw, "old", 2)
    assert side["failed"] == ["run2 (over 16 GB)"]
    assert len(side["warm"]) == 1
    assert _report().summarize(side)["warm_cpu_wall"] == 1.02
