"""A browser test whose page crashed is run once more, and the warnings at the end of the run say so.

WebKit 26.6 on macOS now and then crashes in code that it compiled itself while it runs Python in the tab (2 of 234 trials on
GitHub's Macs, 2 January 2027): no fault of choicegraph's, and no test can keep clear of it. The fixture that opens the page
sets CRASHED on the test when Playwright says the page crashed. This is the only failure that is run again: any other one
stays, and so does a second crash.
"""

import pytest
from _pytest.runner import runtestprotocol

CRASHED = pytest.StashKey[bool]()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    if "opened" not in getattr(item, "fixturenames", ()):
        return None  # pytest runs it as usual
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    reports = runtestprotocol(item, nextitem=nextitem, log=False)
    if item.stash.get(CRASHED, False) and any(report.failed for report in reports):
        why = next(report.longrepr for report in reports if report.failed)
        said = getattr(getattr(why, "reprcrash", None), "message", str(why))
        item.warn(pytest.PytestWarning(f"the page crashed, so the test was run once more. The first time: {said}"))
        del item.stash[CRASHED]
        reports = runtestprotocol(item, nextitem=nextitem, log=False)
    for report in reports:
        item.ihook.pytest_runtest_logreport(report=report)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True
