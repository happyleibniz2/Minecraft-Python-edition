"""Time-windowed visible-rendering policy — for TEST/VERIFICATION runs only.

SCOPE: this policy governs automated tests, verification scripts and any
visible-window QA run.  It is deliberately **not** applied to the shipped game:
:class:`game.host.PygletHost` (launched via ``start.py``) creates its window
exactly as requested, so real players always get a visible game at any hour.
The policy lives here as a standalone guard that test/QA tooling consults — and
that ``tests/test_render_policy.py`` locks down — so a verification run can be
held to the time windows and the kill switch without ever touching gameplay.

Two hard rules govern when a *verification* run may put pixels on a real screen
or make a sound:

1. **Audio is always disabled.**  The build is headless/audioless: no audio
   device is ever opened and no sound is ever played.  :func:`ensure_silent_audio`
   forces pyglet's audio backend onto its silent stub, and :func:`audio_is_disabled`
   reports whether that holds.

2. **Visible windows are only permitted during specific Beijing-time windows**
   — ``12:55–14:00`` and ``21:50–06:00`` (the evening window wraps past
   midnight).  Outside those windows a verification run must use a strict
   zero-window / invisible-WGL context.  :func:`visible_window_allowed` answers
   the question for a given instant and :func:`ensure_visible_window_allowed`
   raises :class:`RenderPolicyError` when a visible window is requested outside
   them.

   **Hard limit (absolute override).**  Setting ``MINECRAFT_NO_WINDOW`` to a
   truthy value makes :func:`hard_limit_no_window` true, and then *no* visible
   window may be opened at any hour — even midday or evening.  This is the
   user-level kill switch that sits above the clock, so a window cannot appear
   on a time-window or clock bug while the user has ordered none.

The policy is deliberately *time-injectable*: every check accepts an optional
``now`` so the guard is fully testable headlessly (see
``tests/test_render_policy.py``) without waiting on a real clock.
:func:`resolve_headless` is the pure decision a verification harness makes
before opening a window — honoured inside the windows, downgraded to headless
outside them or under the hard limit.
"""

import logging
import os

# Must run before pyglet.gl/pyglet.window are imported: pyglet 2.x otherwise
# creates a hidden 1x1 shadow window and a second GL context at import time.
# (This module only touches ``pyglet.options``, but the guard is a project-wide
# source invariant enforced by tests/test_audio_disabled.py.)
import pyglet
pyglet.options['shadow_window'] = False

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

__all__ = [
    "BEIJING",
    "BEIJING_UTC_OFFSET_HOURS",
    "VISIBLE_WINDOW_WINDOWS",
    "RenderPolicyError",
    "audio_is_disabled",
    "beijing_now",
    "ensure_silent_audio",
    "ensure_visible_window_allowed",
    "hard_limit_no_window",
    "seconds_since_beijing_midnight",
    "resolve_headless",
    "visible_window_allowed",
    "visible_window_session",
]

BEIJING_UTC_OFFSET_HOURS = 8
BEIJING = timezone(timedelta(hours=BEIJING_UTC_OFFSET_HOURS))

logging.getLogger(__name__)  # keep a module logger available for callers

# Inclusive [start, end] windows, in seconds since Beijing midnight.  The
# daytime window is a plain range; the evening window (21:50 -> 06:00 next day)
# wraps past midnight and is handled separately.
_DAYTIME_WINDOWS = ((12 * 3600 + 55 * 60, 14 * 3600),)  # 12:55:00 - 14:00:00
_EVENING_START = 21 * 3600 + 50 * 60                     # 21:50:00
_MORNING_END = 6 * 3600                                  # 06:00:00

#: Human-readable summary used in errors and logs.
VISIBLE_WINDOW_WINDOWS = "12:55-14:00 and 21:50-06:00 (Beijing time)"


class RenderPolicyError(RuntimeError):
    """Raised when a visible window or audio is requested outside policy."""


def beijing_now(now=None):
    """Return ``now`` normalised to the Beijing timezone (or the current time).

    A naive ``now`` is interpreted as already being Beijing local time, which
    keeps tests readable; an aware ``now`` is converted to Beijing.
    """
    if now is None:
        return datetime.now(BEIJING)
    if now.tzinfo is None:
        return now.replace(tzinfo=BEIJING)
    return now.astimezone(BEIJING)


def seconds_since_beijing_midnight(now=None):
    """Seconds elapsed since midnight in Beijing at ``now``."""
    dt = beijing_now(now)
    return dt.hour * 3600 + dt.minute * 60 + dt.second


_HARD_LIMIT_ENV = "MINECRAFT_NO_WINDOW"
_TRUTHY = ("1", "true", "yes", "on")


def hard_limit_no_window():
    """True when the user has ordered NO visible windows — the hard limit.

    This is the absolute override above the time windows: while it is set, a
    visible window is refused at *any* hour, even midday or evening.  It is
    triggered by setting the ``MINECRAFT_NO_WINDOW`` environment variable to a
    truthy value (``1``/``true``/``yes``/``on``).  The check is deliberately
    first and trivial so it cannot be bypassed by a clock or window bug.
    """
    return os.environ.get(_HARD_LIMIT_ENV, "").strip().lower() in _TRUTHY


def visible_window_allowed(now=None):
    """True when a visible window may be opened at this Beijing-time instant.

    The hard limit is consulted first: if the user has ordered no windows, this
    is ``False`` regardless of the clock.  Otherwise the Beijing-time windows
    (12:55-14:00 and 21:50-06:00) decide.
    """
    if hard_limit_no_window():
        return False
    seconds = seconds_since_beijing_midnight(now)
    for start, end in _DAYTIME_WINDOWS:
        if start <= seconds <= end:
            return True
    # Evening window wraps midnight: 21:50..24:00 today or 00:00..06:00 now.
    return seconds >= _EVENING_START or seconds <= _MORNING_END


def ensure_visible_window_allowed(context="visible window", now=None):
    """Raise :class:`RenderPolicyError` if a visible window is not permitted.

    ``context`` names the caller in the error message (for example the QA run
    that triggered it).  ``now`` injects the instant for testing.
    """
    if not visible_window_allowed(now):
        if hard_limit_no_window():
            raise RenderPolicyError(
                f"Refusing {context}: the {_HARD_LIMIT_ENV} hard limit is set, "
                f"so NO visible window may be opened at any hour. Use an "
                f"invisible or headless context instead."
            )
        raise RenderPolicyError(
            f"Refusing {context}: visible windows are only permitted during "
            f"{VISIBLE_WINDOW_WINDOWS}; current Beijing time is "
            f"{beijing_now(now).strftime('%H:%M:%S')}. Use an invisible or "
            f"headless context instead."
        )


def resolve_headless(requested_headless, now=None):
    """Apply the visible-window policy and return the effective headless flag.

    This is the pure decision :class:`game.host.PygletHost` makes before it
    creates a window, extracted so the guard is testable without a window:

    * a headless request stays headless;
    * a visible request is honoured only inside the allowed windows;
    * outside them it is downgraded to headless, so nothing is ever shown.

    ``now`` injects the instant for testing.
    """
    if requested_headless:
        return True
    return not visible_window_allowed(now)


def ensure_silent_audio():
    """Force pyglet's audio backend onto its silent stub.

    Never opens an audio device — it only sets ``pyglet.options["audio"]``.
    """
    pyglet.options["audio"] = ("silent",)


def audio_is_disabled():
    """True when pyglet's audio backend is the silent stub (policy-compliant)."""
    return tuple(pyglet.options.get("audio", ())) == ("silent",)


@contextmanager
def visible_window_session(label="verification", now=None):
    """Gate one short visible-window QA run.

    Enforces silent audio and the time-window policy on entry — raising
    :class:`RenderPolicyError` outside the windows — then yields.  Visible
    windows are for brief screenshot / visual-QA runs only: the caller must
    close any window it opens before the session ends.
    """
    ensure_silent_audio()
    ensure_visible_window_allowed(f"{label} visible-window session", now)
    yield