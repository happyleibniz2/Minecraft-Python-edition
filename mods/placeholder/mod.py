"""Placeholder API — native adaptation of Patbox's Placeholder library.

The original (``eu.pb4.placeholders``) is a large text-formatting library: a
registry of named providers resolved against ``%name%`` tags, wrapped in a
rich text-node/styling parser (legacy colour codes, markdown, hover/click
nodes, gradients, …).  The parsing-and-styling machinery has no counterpart in
this engine's rectangle-and-text renderer, so what is recreated here is the
part every other mod actually builds on — the **provider registry and
``%name%`` resolution** — exposed engine-wide through the mod API and filled
with placeholders that make sense for this game.

What a mod gets (via ``ForgeAPI`` / the sandboxed ``ModAPI``):

* ``api.register_placeholder(name, handler)`` — publish a ``%name%`` provider.
  ``handler(context, argument)`` returns the replacement text or ``None`` for
  "no value".  It is removed automatically when the mod unloads.
* ``api.resolve_placeholders(template, context)`` — substitute every ``%name%``
  tag in a string.  ``context`` is usually the game scene.
* ``api.list_placeholders()`` — every registered name.

Built-in placeholders (resolved against the scene passed as ``context``):

``world_time`` (``06:30``), ``world_time_alt`` (``06:30 AM``), ``world_day``,
``is_day`` (``day``/``night``), ``world_weather`` (``clear``/``rain``/
``thunderstorm``), ``player_name``, ``player_x``/``player_y``/``player_z`` and
``mod_count``.

Resolution behaviour is configurable and persists across restarts: whether
placeholders are enabled, whether unknown/invalid tags are kept verbatim or
blanked, and whether handler errors are logged.
"""

import math

# ---------------------------------------------------------------------------
# Built-in placeholder handlers.  Each is ``(context, argument) -> str|None``;
# ``context`` is the scene handed to resolve_placeholders.  Every read is
# defensive so a missing renderer component degrades to "no value" (None)
# rather than raising.
# ---------------------------------------------------------------------------

def _cycle(context):
    return getattr(context, "dayNight", None)


def _hours(context):
    """Hours elapsed since sunrise (time_ticks 0), or None without a cycle."""
    cycle = _cycle(context)
    if cycle is None:
        return None
    return float(getattr(cycle, "time_ticks", 0.0)) / 1000.0


def _world_time(context, argument):
    hours = _hours(context)
    if hours is None:
        return None
    return "%02d:%02d" % (int(hours + 6) % 24, int((hours % 1.0) * 60))


def _world_time_alt(context, argument):
    hours = _hours(context)
    if hours is None:
        return None
    hour24 = int(hours + 6) % 24
    suffix = "AM" if hour24 < 12 else "PM"
    return "%02d:%02d %s" % (hour24 % 12 or 12, int((hours % 1.0) * 60), suffix)


def _world_day(context, argument):
    cycle = _cycle(context)
    if cycle is None:
        return None
    per_day = float(getattr(cycle, "TICKS_PER_DAY", 24000.0)) or 24000.0
    return str(int(float(getattr(cycle, "total_ticks", 0.0)) // per_day))


def _is_day(context, argument):
    cycle = _cycle(context)
    if cycle is None:
        return None
    return "day" if math.sin(float(getattr(cycle, "sun_angle", 0.0))) > 0 else "night"


def _world_weather(context, argument):
    cycle = _cycle(context)
    if cycle is None:
        return None
    strength = float(getattr(cycle, "weather_strength", 0.0))
    if strength > 0.66:
        return "thunderstorm"
    if strength > 0.33:
        return "rain"
    return "clear"


def _player_axis(index):
    def handler(context, argument):
        player = getattr(context, "player", None)
        position = getattr(player, "position", None)
        if position is None or index >= len(position):
            return None
        value = float(position[index])
        return str(int(value)) if value.is_integer() else "%.2f" % value
    return handler


def _player_name(context, argument):
    player = getattr(context, "player", None)
    if player is None:
        return None
    for attribute in ("name", "username", "playerName", "skinName"):
        value = getattr(player, attribute, None)
        if isinstance(value, str) and value:
            return value
    return "Player"


def _mod_count(context, argument):
    loader = getattr(context, "mod_loader", None)
    loaded = getattr(loader, "loaded_mods", None)
    if isinstance(loaded, dict):
        return str(len(loaded))
    manager = getattr(context, "mod_manager", None)
    infos = getattr(manager, "infos", None)
    if isinstance(infos, dict):
        return str(len(infos))
    return None


BUILT_INS = {
    "world_time": _world_time,
    "world_time_alt": _world_time_alt,
    "world_day": _world_day,
    "is_day": _is_day,
    "world_weather": _world_weather,
    "player_name": _player_name,
    "player_x": _player_axis(0),
    "player_y": _player_axis(1),
    "player_z": _player_axis(2),
    "mod_count": _mod_count,
}

_SETTING_KEYS = ("enabled", "on_unknown", "log_errors")


class PlaceholderAPI:
    """Registers the built-ins and projects config onto the registry."""

    def __init__(self, api, mod_id="placeholder"):
        self.api = api
        self.mod_id = mod_id
        self.config = {}
        self._register_settings()
        self._load_config()
        self._apply()

    # -- configuration ----------------------------------------------------
    def _register_settings(self):
        api = self.api
        api.register_setting("enabled", "Placeholders enabled", "bool", True)
        api.register_setting("on_unknown", "Unknown placeholders", "choice",
                             "keep", choices=["keep", "empty"])
        api.register_setting("log_errors", "Log handler errors", "bool", False)

    def _load_config(self):
        for key in _SETTING_KEYS:
            self.config[key] = self.api.get_setting(key)

    def _apply(self):
        self.api.set_placeholder_options(
            enabled=self.config.get("enabled", True),
            on_unknown=self.config.get("on_unknown", "keep"),
            log_errors=self.config.get("log_errors", False))

    def on_setting_changed(self, mod_id, key, value):
        if mod_id == self.mod_id and key in self.config:
            self.config[key] = value
            self._apply()

    # -- registration -----------------------------------------------------
    def register_builtins(self):
        for name, handler in BUILT_INS.items():
            self.api.register_placeholder(name, handler)


def pre_init(api):
    placeholder = PlaceholderAPI(api)
    placeholder.register_builtins()
    api.subscribe("mod_setting_changed", placeholder.on_setting_changed)