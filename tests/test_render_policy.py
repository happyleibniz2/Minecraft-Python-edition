"""Strict no-window tests for the time-windowed rendering policy.

Verifies the policy's hard rules and its absolute override, injecting fixed
instants and environment values so the guard is exercised without a real clock,
a visible window, or an audio device:

* audio is always forced onto the silent stub;
* visible windows are refused outside the Beijing-time windows
  (12:55-14:00 and 21:50-06:00, the latter wrapping past midnight);
* the ``MINECRAFT_NO_WINDOW`` hard limit refuses visible windows at *any* hour,
  including midday/inside an allowed window — the user-level kill switch.

Every test pins ``MINECRAFT_NO_WINDOW`` explicitly, so the suite is deterministic
whether or not the hard limit happens to be set in the surrounding environment.
"""

import os
import unittest
from datetime import datetime
from unittest import mock

# Project-wide source invariant: the shadow-window guard must be set before any
# pyglet import (enforced by tests/test_audio_disabled.py).
import pyglet
pyglet.options["shadow_window"] = False

from rendering.render_policy import (
    BEIJING, RenderPolicyError, audio_is_disabled, beijing_now,
    ensure_silent_audio, ensure_visible_window_allowed, hard_limit_no_window,
    resolve_headless, seconds_since_beijing_midnight, visible_window_allowed,
    visible_window_session,
)

_HARD_LIMIT = "MINECRAFT_NO_WINDOW"


def at(hour, minute, second=0):
    """A fixed Beijing-time instant for deterministic policy checks."""
    return datetime(2026, 12, 29, hour, minute, second, tzinfo=BEIJING)


def hard_limit(value):
    """Patch the hard-limit env var to ``value`` for the duration of a block."""
    return mock.patch.dict(os.environ, {_HARD_LIMIT: value})


class PolicyTestCase(unittest.TestCase):
    """Base that forces the hard limit OFF so time-window logic is what is
    under test, regardless of the surrounding environment."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {_HARD_LIMIT: "0"})
        patcher.start()
        self.addCleanup(patcher.stop)


class TimeWindowPolicyTests(PolicyTestCase):
    def test_daytime_window_allowed_including_boundaries(self):
        self.assertTrue(visible_window_allowed(at(12, 55)))    # start edge
        self.assertTrue(visible_window_allowed(at(13, 0)))
        self.assertTrue(visible_window_allowed(at(13, 59, 59)))
        self.assertTrue(visible_window_allowed(at(14, 0)))     # end edge

    def test_daytime_window_boundaries_are_exact(self):
        self.assertFalse(visible_window_allowed(at(12, 54, 59)))  # before start
        self.assertFalse(visible_window_allowed(at(14, 0, 1)))    # after end

    def test_evening_window_wraps_past_midnight(self):
        self.assertTrue(visible_window_allowed(at(21, 50)))    # start edge
        self.assertTrue(visible_window_allowed(at(23, 30)))
        self.assertTrue(visible_window_allowed(at(0, 0)))      # midnight
        self.assertTrue(visible_window_allowed(at(5, 59, 59)))
        self.assertTrue(visible_window_allowed(at(6, 0)))      # end edge

    def test_evening_window_boundaries_are_exact(self):
        self.assertFalse(visible_window_allowed(at(21, 49, 59)))  # before start
        self.assertFalse(visible_window_allowed(at(6, 0, 1)))     # after end

    def test_forbidden_gaps_are_refused(self):
        # 06:00-12:55 and 14:00-21:50 fall outside both windows.
        for hour, minute in ((6, 1), (9, 0), (12, 27), (14, 1), (18, 0), (21, 49)):
            self.assertFalse(visible_window_allowed(at(hour, minute)),
                             f"{hour:02d}:{minute:02d} should be refused")

    def test_seconds_since_midnight(self):
        self.assertEqual(seconds_since_beijing_midnight(at(12, 27)),
                         12 * 3600 + 27 * 60)
        self.assertEqual(seconds_since_beijing_midnight(at(0, 0)), 0)

    def test_naive_now_is_read_as_beijing(self):
        naive = datetime(2026, 12, 29, 13, 0)
        self.assertTrue(visible_window_allowed(naive))
        self.assertEqual(beijing_now(naive).tzinfo, BEIJING)


class HardLimitTests(unittest.TestCase):
    def test_hard_limit_refuses_visible_even_inside_a_window(self):
        with hard_limit("1"):
            self.assertTrue(hard_limit_no_window())
            # 13:00 is inside the 12:55-14:00 window, 23:00 inside the evening
            # window — the hard limit overrides both.
            self.assertFalse(visible_window_allowed(at(13, 0)))
            self.assertFalse(visible_window_allowed(at(23, 0)))
            self.assertTrue(resolve_headless(False, at(13, 0)))
            with self.assertRaises(RenderPolicyError) as ctx:
                ensure_visible_window_allowed("hard-limited window", at(13, 0))
            self.assertIn(_HARD_LIMIT, str(ctx.exception))

    def test_hard_limit_refuses_even_at_a_forbidden_hour(self):
        with hard_limit("yes"):
            self.assertFalse(visible_window_allowed(at(9, 0)))

    def test_truthy_and_falsy_values(self):
        for value in ("1", "true", "TRUE", "Yes", "on"):
            with hard_limit(value):
                self.assertTrue(hard_limit_no_window(), value)
        for value in ("0", "false", "", "no", "off", "maybe"):
            with hard_limit(value):
                self.assertFalse(hard_limit_no_window(), value)

    def test_session_refuses_when_hard_limited(self):
        with hard_limit("1"):
            with self.assertRaises(RenderPolicyError):
                with visible_window_session("unit", at(13, 0)):
                    self.fail("a hard-limited session must not open")


class ResolveHeadlessTests(PolicyTestCase):
    def test_headless_request_stays_headless(self):
        self.assertTrue(resolve_headless(True, at(13, 0)))
        self.assertTrue(resolve_headless(True, at(9, 0)))

    def test_visible_request_inside_window_stays_visible(self):
        self.assertFalse(resolve_headless(False, at(13, 0)))

    def test_visible_request_outside_window_is_downgraded(self):
        self.assertTrue(resolve_headless(False, at(12, 27)))
        self.assertTrue(resolve_headless(False, at(9, 0)))


class AudioPolicyTests(PolicyTestCase):
    def test_audio_is_forced_silent_and_reported_disabled(self):
        previous = pyglet.options.get("audio")
        try:
            pyglet.options["audio"] = ("default",)   # simulate a wrong backend
            self.assertFalse(audio_is_disabled())
            ensure_silent_audio()
            self.assertTrue(audio_is_disabled())
            self.assertEqual(tuple(pyglet.options["audio"]), ("silent",))
        finally:
            if previous is None:
                pyglet.options.pop("audio", None)
            else:
                pyglet.options["audio"] = previous


class VisibleWindowSessionTests(PolicyTestCase):
    def test_session_refuses_outside_window_without_yielding(self):
        with self.assertRaises(RenderPolicyError):
            with visible_window_session("unit", at(12, 27)):
                self.fail("the session must not open outside the window")

    def test_session_opens_inside_window_and_forces_silent_audio(self):
        with visible_window_session("unit", at(13, 0)):
            self.assertTrue(audio_is_disabled())


if __name__ == "__main__":
    unittest.main()