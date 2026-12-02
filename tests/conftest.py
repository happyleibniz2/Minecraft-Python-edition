"""Pytest bootstrap: configure headless pyglet before any game import."""

from tests import headless


def pytest_configure(config):
    headless.reset_log()
    headless.log("pytest session started")


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome == "failed"):
        headless.log(f"{report.nodeid}: {report.outcome}")
        if report.failed:
            headless.log(str(report.longrepr))


def pytest_sessionfinish(session, exitstatus):
    headless.log(f"pytest session finished; exitstatus={exitstatus}")
    headless.shutdown()
