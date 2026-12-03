"""Pytest bootstrap: configure headless pyglet before any game import."""

import os

import pyglet
import pytest

from tests import headless
from tests.test_utils import (
    capture_screenshot,
    create_hidden_window,
    measure_frame_time,
    restore_context,
)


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


@pytest.fixture
def headless_pyglet():
    """Configure no-visible-window, silent pyglet before Window creation."""
    previous = {
        "headless": pyglet.options["headless"],
        "shadow_window": pyglet.options["shadow_window"],
        "audio": pyglet.options["audio"],
    }
    # This Windows installation only exposes ES through EGL/ANGLE. Invisible
    # WGL is its no-display fallback; desktop EGL platforms use true headless.
    pyglet.options["headless"] = os.name != "nt"
    pyglet.options["shadow_window"] = False
    pyglet.options["audio"] = ("silent",)
    try:
        yield
    finally:
        pyglet.options.update(previous)


@pytest.fixture
def test_window(headless_pyglet):
    """Yield a hidden window requesting GL 3.3, then close and restore GL."""
    previous_context = getattr(pyglet.gl, "current_context", None)
    window = create_hidden_window()
    try:
        yield window
    finally:
        window.close()
        restore_context(previous_context)


@pytest.fixture
def screenshot_capture():
    """Expose the verified PNG capture helper as a pytest fixture."""
    return capture_screenshot


@pytest.fixture
def frame_timer():
    """Expose the perf_counter frame timer as a pytest fixture."""
    return measure_frame_time
