"""The tests of the app in a tab, over and over until DEADLINE minutes have passed, in one browser."""
import os, subprocess, time
import pytest
BEGAN = time.monotonic()
TIMES = int(os.environ.get("TIMES", "1"))

@pytest.fixture(params=range(TIMES), autouse=True)
def again(request): return request.param

def pytest_collection_modifyitems(items):
    items.sort(key=lambda i: int(i.name.rpartition("[")[2].rstrip("]").split("-")[-1]))

def pytest_runtest_setup(item):
    if time.monotonic() - BEGAN > 60 * float(os.environ.get("DEADLINE", "45")): pytest.skip("time is up")

def pytest_runtest_logreport(report):
    if report.when == "call" or report.failed:
        ps = subprocess.run("ps -axo rss,comm | grep -i webkit | sort -rn | head -3 | awk '{printf \"%dMB \", $1/1024}'; memory_pressure -Q | tail -1", shell=True, capture_output=True, text=True).stdout
        print(f"\nTRIAL {time.strftime('%H:%M:%S')} {report.nodeid.split('::')[1]} {report.when} {report.outcome} | {ps.strip()}", flush=True)
